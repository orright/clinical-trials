import uuid
from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.audit.models import AuditLog
from app.auth.models import Organization, User
from app.auth.security import hash_password
from app.core.database import AsyncSessionLocal, engine
from app.main import app


@pytest.fixture(autouse=True)
async def dispose_engine_per_test() -> AsyncIterator[None]:
    await engine.dispose()
    yield
    await engine.dispose()


@pytest.mark.asyncio
async def test_org_and_project_management_crud_and_security_guards() -> None:
    suffix = uuid.uuid4().hex[:8]
    password = f"OrgAdm!{suffix}"
    admin_email = f"org-adm-{suffix}@synthetic-org.local"
    other_org_email = f"other-adm-{suffix}@synthetic-org.local"

    async with AsyncSessionLocal() as db:
        org1 = Organization(code=f"ORG1-{suffix}", name=f"机构一-{suffix}")
        org2 = Organization(code=f"ORG2-{suffix}", name=f"机构二-{suffix}")
        db.add_all([org1, org2])
        await db.flush()
        pw_hash = hash_password(password)
        u_adm = User(
            org_id=org1.id,
            email=admin_email,
            full_name="机构管理员甲",
            password_hash=pw_hash,
            is_org_admin=True,
        )
        u_other = User(
            org_id=org2.id,
            email=other_org_email,
            full_name="他机构管理员",
            password_hash=pw_hash,
            is_org_admin=True,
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
        ov = await client.get("/api/v1/org", headers=adm_h)
        assert ov.status_code == 200
        assert ov.json()["can_manage_org"] is True

        renamed = await client.patch(
            "/api/v1/org",
            headers=adm_h,
            json={"name": f"华东临床研究中心-{suffix}"},
        )
        assert renamed.status_code == 200
        assert renamed.json()["name"] == f"华东临床研究中心-{suffix}"

        # 2. Admin creates a PM user and a CRA user in org1
        pm_email = f"pm-{suffix}@synthetic-org.local"
        cra_email = f"cra-{suffix}@synthetic-org.local"
        pm_res = await client.post(
            "/api/v1/org/users",
            headers=adm_h,
            json={
                "email": pm_email,
                "full_name": "项目经理乙",
                "password": password,
                "is_org_admin": False,
            },
        )
        assert pm_res.status_code == 201, pm_res.text
        pm_id = pm_res.json()["id"]

        cra_res = await client.post(
            "/api/v1/org/users",
            headers=adm_h,
            json={
                "email": cra_email,
                "full_name": "监查员丙",
                "password": password,
                "is_org_admin": False,
            },
        )
        assert cra_res.status_code == 201, cra_res.text
        cra_id = cra_res.json()["id"]

        # Anti-lockout guard: org admin cannot deactivate self or remove own admin flag
        assert (
            await client.patch(
                f"/api/v1/org/users/{admin_id}",
                headers=adm_h,
                json={"is_active": False},
            )
        ).status_code == 422
        assert (
            await client.patch(
                f"/api/v1/org/users/{admin_id}",
                headers=adm_h,
                json={"is_org_admin": False},
            )
        ).status_code == 422

        # Cross-org isolation: cannot patch user from org2
        assert (
            await client.patch(
                f"/api/v1/org/users/{other_user_id}",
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

        # PM can list org directory & study memberships, but CANNOT create org users or revoke PII
        pm_tok = (
            await client.post("/api/v1/auth/login", json={"email": pm_email, "password": password})
        ).json()["access_token"]
        pm_h = {"Authorization": f"Bearer {pm_tok}"}

        assert (await client.get("/api/v1/org/users", headers=pm_h)).status_code == 200
        assert (
            await client.post(
                "/api/v1/org/users",
                headers=pm_h,
                json={"email": f"x-{suffix}@a.b", "full_name": "X", "password": password},
            )
        ).status_code == 403
        mem_list = await client.get(f"/api/v1/studies/{study_id}/memberships", headers=pm_h)
        assert mem_list.status_code == 200
        assert len(mem_list.json()) == 2
        assert (
            await client.delete(
                f"/api/v1/studies/{study_id}/memberships/{cra_membership_id}",
                headers=pm_h,
            )
        ).status_code == 403

        # Org Admin CAN revoke membership cleanly
        rev = await client.delete(
            f"/api/v1/studies/{study_id}/memberships/{cra_membership_id}",
            headers=adm_h,
        )
        assert rev.status_code == 204

        # Deactivating CRA blocks subsequent login
        deact = await client.patch(
            f"/api/v1/org/users/{cra_id}",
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
                (await db.execute(select(AuditLog.action_code).where(AuditLog.org_id == org1_id)))
                .scalars()
                .all()
            )
            assert {
                "ORG_UPDATED",
                "ORG_USER_CREATED",
                "ORG_USER_UPDATED",
                "STUDY_UPDATED",
                "SITE_UPDATED",
                "MEMBERSHIP_REVOKED",
            }.issubset(codes)
