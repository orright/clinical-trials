import uuid
from collections.abc import AsyncIterator
from datetime import date

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.audit.models import AuditLog
from app.auth.models import Tenant, User
from app.auth.security import hash_password
from app.cases.models import ScreeningCase
from app.core.database import AsyncSessionLocal, engine
from app.main import app
from app.workflow_engine.models import AssessmentRun, AssessmentRunStatus


@pytest.fixture(autouse=True)
async def dispose_engine_per_test() -> AsyncIterator[None]:
    await engine.dispose()
    yield
    await engine.dispose()


@pytest.mark.asyncio
async def test_tenant_and_project_management_crud_and_security_guards() -> None:
    suffix = uuid.uuid4().hex[:8]
    password = f"OrgAdm!{suffix}"
    admin_email = f"org-adm-{suffix}@synthetic-org.local"
    other_org_email = f"other-adm-{suffix}@synthetic-org.local"

    async with AsyncSessionLocal() as db:
        org1 = Tenant(code=f"ORG1-{suffix}", name=f"租户一-{suffix}")
        org2 = Tenant(code=f"ORG2-{suffix}", name=f"租户二-{suffix}")
        db.add_all([org1, org2])
        await db.flush()
        pw_hash = hash_password(password)
        u_adm = User(
            tenant_id=org1.id,
            email=admin_email,
            full_name="租户管理员甲",
            password_hash=pw_hash,
            is_tenant_admin=True,
        )
        u_other = User(
            tenant_id=org2.id,
            email=other_org_email,
            full_name="他租户管理员",
            password_hash=pw_hash,
            is_tenant_admin=True,
        )
        db.add_all([u_adm, u_other])
        await db.commit()
        org1_id = org1.id
        admin_id = str(u_adm.id)
        other_user_id = str(u_other.id)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        adm_tok = (
            await client.post(
                "/api/v1/auth/login", json={"email": admin_email, "password": password}
            )
        ).json()["access_token"]
        adm_h = {"Authorization": f"Bearer {adm_tok}"}

        # 1. Org overview + rename
        ov = await client.get("/api/v1/tenant", headers=adm_h)
        assert ov.status_code == 200
        assert ov.json()["can_manage_tenant"] is True

        renamed = await client.patch(
            "/api/v1/tenant",
            headers=adm_h,
            json={"name": f"华东临床研究中心-{suffix}"},
        )
        assert renamed.status_code == 200
        assert renamed.json()["name"] == f"华东临床研究中心-{suffix}"

        # 2. Admin creates a PM user and a CRA user in org1
        pm_email = f"pm-{suffix}@synthetic-org.local"
        cra_email = f"cra-{suffix}@synthetic-org.local"
        pm_res = await client.post(
            "/api/v1/tenant/users",
            headers=adm_h,
            json={
                "email": pm_email,
                "full_name": "项目经理乙",
                "password": password,
                "is_tenant_admin": False,
            },
        )
        assert pm_res.status_code == 201, pm_res.text
        pm_id = pm_res.json()["id"]

        cra_res = await client.post(
            "/api/v1/tenant/users",
            headers=adm_h,
            json={
                "email": cra_email,
                "full_name": "监查员丙",
                "password": password,
                "is_tenant_admin": False,
            },
        )
        assert cra_res.status_code == 201, cra_res.text
        cra_id = cra_res.json()["id"]

        # Anti-lockout guard: org admin cannot deactivate self or remove own admin flag
        assert (
            await client.patch(
                f"/api/v1/tenant/users/{admin_id}",
                headers=adm_h,
                json={"is_active": False},
            )
        ).status_code == 422
        assert (
            await client.patch(
                f"/api/v1/tenant/users/{admin_id}",
                headers=adm_h,
                json={"is_tenant_admin": False},
            )
        ).status_code == 422

        # Cross-org isolation: cannot patch user from org2
        assert (
            await client.patch(
                f"/api/v1/tenant/users/{other_user_id}",
                headers=adm_h,
                json={"full_name": "越权修改"},
            )
        ).status_code == 404

        # 3. Create & update study + site + memberships
        study_id = (
            await client.post(
                "/api/v1/studies",
                headers=adm_h,
                json={"code": f"PROJ-{suffix}", "name": "初始项目名", "strict_pii_redaction": True},
            )
        ).json()["id"]

        upd_study = await client.patch(
            f"/api/v1/studies/{study_id}",
            headers=adm_h,
            json={"name": "更新后项目名", "strict_pii_redaction": False},
        )
        assert upd_study.status_code == 200
        assert upd_study.json()["name"] == "更新后项目名"
        assert upd_study.json()["strict_pii_redaction"] is False

        site_id = (
            await client.post(
                f"/api/v1/studies/{study_id}/sites",
                headers=adm_h,
                json={"code": "S01", "name": "老中心名", "coordinator_name": "张一"},
            )
        ).json()["id"]
        upd_site = await client.patch(
            f"/api/v1/studies/{study_id}/sites/{site_id}",
            headers=adm_h,
            json={"name": "新中心名", "coordinator_name": "李二"},
        )
        assert upd_site.status_code == 200
        assert upd_site.json()["name"] == "新中心名"
        assert upd_site.json()["coordinator_name"] == "李二"

        # Assign PM (study-wide) and CRA (Site 01 + unredacted_pii_view=True)
        pm_grant = await client.post(
            f"/api/v1/studies/{study_id}/memberships",
            headers=adm_h,
            json={"user_id": pm_id, "site_id": None, "role": "pm", "unredacted_pii_view": False},
        )
        assert pm_grant.status_code == 201
        cra_grant = await client.post(
            f"/api/v1/studies/{study_id}/memberships",
            headers=adm_h,
            json={
                "user_id": cra_id,
                "site_id": site_id,
                "role": "cra",
                "unredacted_pii_view": True,
            },
        )
        assert cra_grant.status_code == 201
        cra_membership_id = cra_grant.json()["id"]

        # Non-admin (even study-wide PM) ONLY has enrollment screening access:
        # tenant admin, audit, membership management, and study/site/criteria writes MUST be 403.
        pm_tok = (
            await client.post("/api/v1/auth/login", json={"email": pm_email, "password": password})
        ).json()["access_token"]
        pm_h = {"Authorization": f"Bearer {pm_tok}"}

        # Read-only Portal / study metadata still works for enrollment screening
        assert (await client.get("/api/v1/studies", headers=pm_h)).status_code == 200
        assert (await client.get(f"/api/v1/studies/{study_id}", headers=pm_h)).status_code == 200

        # Governance, audit, tenant, and study configuration endpoints are strictly admin-only (403)
        assert (await client.get("/api/v1/tenant", headers=pm_h)).status_code == 403
        assert (
            await client.patch("/api/v1/tenant", headers=pm_h, json={"name": "越权改名"})
        ).status_code == 403
        assert (await client.get("/api/v1/tenant/list", headers=pm_h)).status_code == 403
        assert (await client.get("/api/v1/tenant/users", headers=pm_h)).status_code == 403
        assert (
            await client.post(
                "/api/v1/tenant/users",
                headers=pm_h,
                json={"email": f"x-{suffix}@a.b", "full_name": "X", "password": password},
            )
        ).status_code == 403
        assert (
            await client.get(f"/api/v1/studies/{study_id}/memberships", headers=pm_h)
        ).status_code == 403
        assert (
            await client.post(
                f"/api/v1/studies/{study_id}/memberships",
                headers=pm_h,
                json={"user_id": cra_id, "site_id": site_id, "role": "cra"},
            )
        ).status_code == 403
        assert (
            await client.delete(
                f"/api/v1/studies/{study_id}/memberships/{cra_membership_id}",
                headers=pm_h,
            )
        ).status_code == 403
        assert (
            await client.patch(
                f"/api/v1/studies/{study_id}",
                headers=pm_h,
                json={"name": "非管理员越权改项目"},
            )
        ).status_code == 403
        assert (
            await client.post(
                f"/api/v1/studies/{study_id}/sites",
                headers=pm_h,
                json={"code": "S99", "name": "越权中心"},
            )
        ).status_code == 403
        assert (
            await client.patch(
                f"/api/v1/studies/{study_id}/sites/{site_id}",
                headers=pm_h,
                json={"name": "越权改中心"},
            )
        ).status_code == 403
        assert (
            await client.post(
                f"/api/v1/studies/{study_id}/criteria-versions",
                headers=pm_h,
                json={"version_label": "V-PM-DENY"},
            )
        ).status_code == 403
        assert (await client.get("/api/v1/audit/logs", headers=pm_h)).status_code == 403
        assert (await client.get("/api/v1/audit/logs/export.csv", headers=pm_h)).status_code == 403

        # Org Admin CAN revoke membership cleanly
        rev = await client.delete(
            f"/api/v1/studies/{study_id}/memberships/{cra_membership_id}",
            headers=adm_h,
        )
        assert rev.status_code == 204

        # Deactivating CRA blocks subsequent login
        deact = await client.patch(
            f"/api/v1/tenant/users/{cra_id}",
            headers=adm_h,
            json={"is_active": False},
        )
        assert deact.status_code == 200
        assert deact.json()["is_active"] is False
        assert (
            await client.post("/api/v1/auth/login", json={"email": cra_email, "password": password})
        ).status_code == 401

        # Verify append-only audit logs recorded
        async with AsyncSessionLocal() as db:
            codes = set(
                (
                    await db.execute(
                        select(AuditLog.action_code).where(AuditLog.tenant_id == org1_id)
                    )
                )
                .scalars()
                .all()
            )
            assert {
                "TENANT_UPDATED",
                "TENANT_USER_CREATED",
                "TENANT_USER_UPDATED",
                "STUDY_UPDATED",
                "SITE_UPDATED",
                "MEMBERSHIP_REVOKED",
            }.issubset(codes)


@pytest.mark.asyncio
async def test_tenant_create_delete_study_delete_and_criteria_delete() -> None:
    suffix = uuid.uuid4().hex[:8]
    password = f"DelAdm!{suffix}"
    admin_email = f"del-adm-{suffix}@synthetic-org.local"
    pm_email = f"del-pm-{suffix}@synthetic-org.local"

    async with AsyncSessionLocal() as db:
        org = Tenant(code=f"ORG-MAIN-{suffix}", name=f"主租户-{suffix}")
        db.add(org)
        await db.flush()
        pw_hash = hash_password(password)
        u_adm = User(
            tenant_id=org.id,
            email=admin_email,
            full_name="主租户管理员",
            password_hash=pw_hash,
            is_tenant_admin=True,
        )
        u_pm = User(
            tenant_id=org.id,
            email=pm_email,
            full_name="普通成员",
            password_hash=pw_hash,
            is_tenant_admin=False,
        )
        db.add_all([u_adm, u_pm])
        await db.commit()
        tenant_id = org.id

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        adm_tok = (
            await client.post(
                "/api/v1/auth/login", json={"email": admin_email, "password": password}
            )
        ).json()["access_token"]
        adm_h = {"Authorization": f"Bearer {adm_tok}"}

        pm_tok = (
            await client.post("/api/v1/auth/login", json={"email": pm_email, "password": password})
        ).json()["access_token"]
        pm_h = {"Authorization": f"Bearer {pm_tok}"}

        # 1. Org create/list/delete + guards
        assert (await client.get("/api/v1/tenant/list", headers=pm_h)).status_code == 403
        assert (
            await client.post(
                "/api/v1/tenant",
                headers=pm_h,
                json={"code": f"NO-{suffix}", "name": "无权租户"},
            )
        ).status_code == 403

        new_org_admin_email = f"sub-adm-{suffix}@synthetic-org.local"
        created_org = await client.post(
            "/api/v1/tenant",
            headers=adm_h,
            json={
                "code": f"ORG-SUB-{suffix}",
                "name": f"新建子租户-{suffix}",
                "admin_email": new_org_admin_email,
                "admin_full_name": "子租户管理员",
                "admin_password": password,
            },
        )
        assert created_org.status_code == 201, created_org.text
        sub_tenant_id = created_org.json()["id"]
        assert created_org.json()["user_count"] == 1

        # Duplicate org code -> 409
        dup_org = await client.post(
            "/api/v1/tenant",
            headers=adm_h,
            json={"code": f"ORG-SUB-{suffix}", "name": "重复编号"},
        )
        assert dup_org.status_code == 409

        # List includes both main & sub org
        org_list = await client.get("/api/v1/tenant/list", headers=adm_h)
        assert org_list.status_code == 200
        ids = {o["id"] for o in org_list.json()}
        assert str(tenant_id) in ids and sub_tenant_id in ids

        # Cannot delete current org -> 422
        assert (
            await client.delete(f"/api/v1/tenant/{tenant_id}", headers=adm_h)
        ).status_code == 422

        # Delete newly created unused org -> 204
        del_org = await client.delete(f"/api/v1/tenant/{sub_tenant_id}", headers=adm_h)
        assert del_org.status_code == 204, del_org.text

        # 2. Study + Criteria import + Criteria delete (unused OK, referenced by run 409)
        study_id = (
            await client.post(
                "/api/v1/studies",
                headers=adm_h,
                json={"code": f"DEL-STD-{suffix}", "name": "待删除测试项目"},
            )
        ).json()["id"]
        site_id = (
            await client.post(
                f"/api/v1/studies/{study_id}/sites",
                headers=adm_h,
                json={"code": "S01", "name": "中心一"},
            )
        ).json()["id"]

        sample_table = {
            "入选标准评估": [{"序号": "1", "评估内容": "年龄 1-18 岁"}],
            "排除标准评估": [{"序号": "1", "评估内容": "合并严重感染"}],
        }
        v_draft = await client.post(
            f"/api/v1/studies/{study_id}/criteria-versions/import-json",
            headers=adm_h,
            json={"version_label": "V1.0-draft", "payload": sample_table, "auto_publish": False},
        )
        assert v_draft.status_code == 201
        v_draft_id = v_draft.json()["id"]

        # Delete unused draft version -> 204
        del_draft = await client.delete(
            f"/api/v1/studies/{study_id}/criteria-versions/{v_draft_id}",
            headers=adm_h,
        )
        assert del_draft.status_code == 204, del_draft.text

        # Import & publish V2.0 -> attach an AssessmentRun -> delete must be blocked (409)
        v_pub = await client.post(
            f"/api/v1/studies/{study_id}/criteria-versions/import-json",
            headers=adm_h,
            json={"version_label": "V2.0-pub", "payload": sample_table, "auto_publish": True},
        )
        assert v_pub.status_code == 201
        v_pub_id = v_pub.json()["id"]

        async with AsyncSessionLocal() as db:
            case = ScreeningCase(
                tenant_id=tenant_id,
                study_id=uuid.UUID(study_id),
                site_id=uuid.UUID(site_id),
                screening_id=f"SC-{suffix}",
                screening_date=date(2026, 6, 1),
            )
            db.add(case)
            await db.flush()
            run = AssessmentRun(
                tenant_id=tenant_id,
                study_id=uuid.UUID(study_id),
                site_id=uuid.UUID(site_id),
                case_id=case.id,
                run_number=1,
                criteria_version_id=uuid.UUID(v_pub_id),
                criteria_version_label="V2.0-pub",
                status=AssessmentRunStatus.COMPLETED.value,
            )
            db.add(run)
            await db.commit()

        blocked_del = await client.delete(
            f"/api/v1/studies/{study_id}/criteria-versions/{v_pub_id}",
            headers=adm_h,
        )
        assert blocked_del.status_code == 409

        # 3. Delete study (non-admin 403; org admin cleanly cascades cases + runs + criteria)
        assert (await client.delete(f"/api/v1/studies/{study_id}", headers=pm_h)).status_code == 403

        del_study = await client.delete(f"/api/v1/studies/{study_id}", headers=adm_h)
        assert del_study.status_code == 200, del_study.text
        assert del_study.json()["deleted_cases"] == 1
        assert (await client.get(f"/api/v1/studies/{study_id}", headers=adm_h)).status_code == 404

        # Verify audit events were appended cleanly
        async with AsyncSessionLocal() as db:
            codes = set(
                (
                    await db.execute(
                        select(AuditLog.action_code).where(AuditLog.tenant_id == tenant_id)
                    )
                )
                .scalars()
                .all()
            )
            assert {
                "TENANT_CREATED",
                "TENANT_DELETED",
                "CRITERIA_VERSION_DELETED",
                "STUDY_DELETED",
            }.issubset(codes)
