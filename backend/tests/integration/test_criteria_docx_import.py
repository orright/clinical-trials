from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.audit.models import AuditLog
from app.auth.models import Tenant, User
from app.auth.security import hash_password
from app.core.database import AsyncSessionLocal, engine
from app.main import app
from app.projects.models import Study, StudyMembership, StudyRole
from tests.unit.test_criteria_docx_parser import (
    _build_raw_docx,
    build_synthetic_single_table_docx,
)

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@pytest.fixture(autouse=True)
async def dispose_engine_per_test() -> AsyncIterator[None]:
    await engine.dispose()
    yield
    await engine.dispose()


@pytest.mark.asyncio
async def test_criteria_docx_parse_import_rbac_and_audit() -> None:
    suffix = uuid.uuid4().hex[:8]
    password = f"DocxTest!{suffix}"
    admin_email = f"adm-docx-{suffix}@synthetic.local"
    pm_email = f"pm-docx-{suffix}@synthetic.local"
    cra_email = f"cra-docx-{suffix}@synthetic.local"
    other_admin_email = f"other-docx-{suffix}@synthetic.local"

    async with AsyncSessionLocal() as db:
        tenant1 = Tenant(code=f"DOCX1-{suffix}", name=f"租户甲-{suffix}")
        tenant2 = Tenant(code=f"DOCX2-{suffix}", name=f"租户乙-{suffix}")
        db.add_all([tenant1, tenant2])
        await db.flush()

        pw_hash = hash_password(password)
        u_admin = User(
            tenant_id=tenant1.id,
            email=admin_email,
            full_name="测试租户管理员",
            password_hash=pw_hash,
            is_tenant_admin=True,
        )
        u_pm = User(
            tenant_id=tenant1.id,
            email=pm_email,
            full_name="测试项目经理",
            password_hash=pw_hash,
            is_tenant_admin=False,
        )
        u_cra = User(
            tenant_id=tenant1.id,
            email=cra_email,
            full_name="测试监查员",
            password_hash=pw_hash,
            is_tenant_admin=False,
        )
        u_other = User(
            tenant_id=tenant2.id,
            email=other_admin_email,
            full_name="他租户管理员",
            password_hash=pw_hash,
            is_tenant_admin=True,
        )
        db.add_all([u_admin, u_pm, u_cra, u_other])
        await db.flush()

        study = Study(
            tenant_id=tenant1.id,
            code=f"DOCX-ST-{suffix}",
            name="合成测试项目",
            strict_pii_redaction=True,
        )
        db.add(study)
        await db.flush()

        db.add_all(
            [
                StudyMembership(
                    tenant_id=tenant1.id,
                    user_id=u_pm.id,
                    study_id=study.id,
                    site_id=None,
                    role=StudyRole.PM.value,
                    unredacted_pii_view=False,
                ),
                StudyMembership(
                    tenant_id=tenant1.id,
                    user_id=u_cra.id,
                    study_id=study.id,
                    site_id=None,
                    role=StudyRole.CRA.value,
                    unredacted_pii_view=False,
                ),
            ]
        )
        await db.commit()
        study_id = str(study.id)
        study_uuid = study.id

    synthetic_docx = build_synthetic_single_table_docx()
    filename = "04-【测试版】入组审核表-适用于V2.1版本方案-.docx"

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        adm_tok = (
            await client.post(
                "/api/v1/auth/login", json={"email": admin_email, "password": password}
            )
        ).json()["access_token"]
        pm_tok = (
            await client.post("/api/v1/auth/login", json={"email": pm_email, "password": password})
        ).json()["access_token"]
        cra_tok = (
            await client.post("/api/v1/auth/login", json={"email": cra_email, "password": password})
        ).json()["access_token"]
        other_tok = (
            await client.post(
                "/api/v1/auth/login", json={"email": other_admin_email, "password": password}
            )
        ).json()["access_token"]

        adm_h = {"Authorization": f"Bearer {adm_tok}"}
        pm_h = {"Authorization": f"Bearer {pm_tok}"}
        cra_h = {"Authorization": f"Bearer {cra_tok}"}
        other_h = {"Authorization": f"Bearer {other_tok}"}

        # 1. Admin-only RBAC checks: non-admin PM and CRA get 403; cross-tenant admin gets 404
        for non_admin_h in (pm_h, cra_h):
            res_parse = await client.post(
                f"/api/v1/studies/{study_id}/criteria-versions/parse-docx",
                headers=non_admin_h,
                files={"file": (filename, synthetic_docx, DOCX_MIME)},
            )
            assert res_parse.status_code == 403

            res_import = await client.post(
                f"/api/v1/studies/{study_id}/criteria-versions/import-docx",
                headers=non_admin_h,
                files={"file": (filename, synthetic_docx, DOCX_MIME)},
            )
            assert res_import.status_code == 403

        other_parse = await client.post(
            f"/api/v1/studies/{study_id}/criteria-versions/parse-docx",
            headers=other_h,
            files={"file": (filename, synthetic_docx, DOCX_MIME)},
        )
        assert other_parse.status_code == 404

        other_import = await client.post(
            f"/api/v1/studies/{study_id}/criteria-versions/import-docx",
            headers=other_h,
            files={"file": (filename, synthetic_docx, DOCX_MIME)},
        )
        assert other_import.status_code == 404

        # 2. Tenant admin pre-parses synthetic DOCX without mutating DB
        parse_res = await client.post(
            f"/api/v1/studies/{study_id}/criteria-versions/parse-docx",
            headers=adm_h,
            files={"file": (filename, synthetic_docx, DOCX_MIME)},
        )
        assert parse_res.status_code == 200, parse_res.text
        parsed_body = parse_res.json()
        assert parsed_body["detected_version_label"] == "V2.1"
        assert parsed_body["version_source"] == "filename"
        assert parsed_body["summary"]["inclusion_count"] == 2
        assert parsed_body["summary"]["exclusion_count"] == 3
        assert parsed_body["summary"]["total_count"] == 5
        assert len(parsed_body["criteria"]) == 5
        assert parsed_body["criteria"][0]["note"] == "核对身份证或出生日期"
        assert "入选标准评估" in parsed_body["payload"]
        assert "排除标准评估" in parsed_body["payload"]

        # Confirm parse-docx did not create any CriteriaVersion
        versions_before = (
            await client.get(f"/api/v1/studies/{study_id}/criteria-versions", headers=adm_h)
        ).json()
        assert versions_before == []

        # 3. Invalid file rejected with 422
        bad_res = await client.post(
            f"/api/v1/studies/{study_id}/criteria-versions/parse-docx",
            headers=adm_h,
            files={"file": ("legacy.doc", b"not-a-docx", "application/msword")},
        )
        assert bad_res.status_code == 422

        # 4. Tenant admin imports DOCX using auto-detected version_label (draft)
        imp_res = await client.post(
            f"/api/v1/studies/{study_id}/criteria-versions/import-docx",
            headers=adm_h,
            files={"file": (filename, synthetic_docx, DOCX_MIME)},
        )
        assert imp_res.status_code == 201, imp_res.text
        draft_version = imp_res.json()
        assert draft_version["version_label"] == "V2.1"
        assert draft_version["status"] == "draft"
        assert len(draft_version["criteria"]) == 5
        assert draft_version["criteria"][0]["code"] == "INC-1"
        assert draft_version["criteria"][0]["metadata"]["note"] == "核对身份证或出生日期"

        # 5. Duplicate version_label returns 409
        dup_res = await client.post(
            f"/api/v1/studies/{study_id}/criteria-versions/import-docx",
            headers=adm_h,
            files={"file": (filename, synthetic_docx, DOCX_MIME)},
            data={"version_label": "V2.1"},
        )
        assert dup_res.status_code == 409

        # 6. Explicit version_label + auto_publish=true
        pub_res = await client.post(
            f"/api/v1/studies/{study_id}/criteria-versions/import-docx",
            headers=adm_h,
            files={"file": (filename, synthetic_docx, DOCX_MIME)},
            data={"version_label": "V2.2", "auto_publish": "true"},
        )
        assert pub_res.status_code == 201, pub_res.text
        assert pub_res.json()["version_label"] == "V2.2"
        assert pub_res.json()["status"] == "published"

        # 7. Missing version in both document/filename and form field -> 422
        no_ver_docx = _build_raw_docx(
            "<w:p><w:r><w:t>入选标准</w:t></w:r></w:p>"
            "<w:p><w:r><w:t>1. 年龄大于18岁。</w:t></w:r></w:p>"
        )
        no_ver_res = await client.post(
            f"/api/v1/studies/{study_id}/criteria-versions/import-docx",
            headers=adm_h,
            files={"file": ("criteria_no_version.docx", no_ver_docx, DOCX_MIME)},
        )
        assert no_ver_res.status_code == 422

    # 8. Verify append-only audit logs recorded
    async with AsyncSessionLocal() as db:
        actions = list(
            (
                await db.execute(
                    select(AuditLog.action_code).where(AuditLog.study_id == study_uuid)
                )
            )
            .scalars()
            .all()
        )
    assert "CRITERIA_DOCX_IMPORTED" in actions
    assert "CRITERIA_VERSION_PUBLISHED" in actions
