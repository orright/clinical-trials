import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime

import pytest
from httpx import ASGITransport, AsyncClient

from app.auth.models import Tenant, User
from app.auth.security import hash_password
from app.cases.models import CaseWorkflowStatus, ScreeningCase
from app.core.database import AsyncSessionLocal, engine
from app.main import app
from app.projects.models import CriteriaVersion, CriteriaVersionStatus
from app.workflow_engine.models import AssessmentRun, AssessmentRunStatus


@pytest.fixture(autouse=True)
async def dispose_engine_per_test() -> AsyncIterator[None]:
    await engine.dispose()
    yield
    await engine.dispose()


@pytest.mark.asyncio
async def test_portal_study_metadata_pi_resolution_and_site_scoped_stats() -> None:
    """Verify sponsor/PI CRUD, site-PI fallback, site-scoped stats, and audit study_id filter."""
    suffix = uuid.uuid4().hex[:8]
    password = f"Portal!{suffix}"
    admin_email = f"portal-adm-{suffix}@synthetic-org.local"
    cra_s2_email = f"portal-cra-s2-{suffix}@synthetic-org.local"
    cra_s3_email = f"portal-cra-s3-{suffix}@synthetic-org.local"

    async with AsyncSessionLocal() as db:
        org = Tenant(code=f"ORG-P-{suffix}", name=f"星海临床研发-{suffix}")
        db.add(org)
        await db.flush()
        pw_hash = hash_password(password)
        u_adm = User(
            tenant_id=org.id,
            email=admin_email,
            full_name="管理员甲",
            password_hash=pw_hash,
            is_tenant_admin=True,
        )
        u_cra_s2 = User(
            tenant_id=org.id,
            email=cra_s2_email,
            full_name="监查员二中心",
            password_hash=pw_hash,
            is_tenant_admin=False,
        )
        u_cra_s3 = User(
            tenant_id=org.id,
            email=cra_s3_email,
            full_name="监查员三中心",
            password_hash=pw_hash,
            is_tenant_admin=False,
        )
        db.add_all([u_adm, u_cra_s2, u_cra_s3])
        await db.commit()
        tenant_id = org.id
        adm_uid = u_adm.id
        cra_s2_uid = str(u_cra_s2.id)
        cra_s3_uid = str(u_cra_s3.id)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Login admin and verify tenant_code returned on profile
        login_res = await client.post(
            "/api/v1/auth/login", json={"email": admin_email, "password": password}
        )
        assert login_res.status_code == 200
        assert login_res.json()["user"]["tenant_code"] == f"ORG-P-{suffix}"
        adm_h = {"Authorization": f"Bearer {login_res.json()['access_token']}"}

        # 1. Create study with sponsor_name & principal_investigator
        create_s1 = await client.post(
            "/api/v1/studies",
            headers=adm_h,
            json={
                "code": f"CT-P1-{suffix}",
                "name": "儿科肿瘤多中心临床研究",
                "sponsor_name": "华东生物制药有限公司",
                "principal_investigator": "张明远 主任医师",
                "strict_pii_redaction": True,
            },
        )
        assert create_s1.status_code == 201, create_s1.text
        s1_data = create_s1.json()
        s1_id = s1_data["id"]
        assert s1_data["sponsor_name"] == "华东生物制药有限公司"
        assert s1_data["principal_investigator"] == "张明远 主任医师"
        assert s1_data["display_pi"] == "张明远 主任医师"
        assert s1_data["tenant_name"] == f"星海临床研发-{suffix}"
        assert s1_data["tenant_code"] == f"ORG-P-{suffix}"

        # Create a second study to verify audit study_id filtering isolation
        create_s2 = await client.post(
            "/api/v1/studies",
            headers=adm_h,
            json={
                "code": f"CT-P2-{suffix}",
                "name": "第二试验项目",
                "sponsor_name": "星辰医药",
                "principal_investigator": "高明哲 教授",
            },
        )
        assert create_s2.status_code == 201
        s2_id = create_s2.json()["id"]

        # Update study sponsor & lead PI
        patch_s1 = await client.patch(
            f"/api/v1/studies/{s1_id}",
            headers=adm_h,
            json={
                "sponsor_name": "华东儿科生物制药有限公司",
                "principal_investigator": "张明远 教授",
            },
        )
        assert patch_s1.status_code == 200
        assert patch_s1.json()["sponsor_name"] == "华东儿科生物制药有限公司"
        assert patch_s1.json()["principal_investigator"] == "张明远 教授"

        # 2. Create Site 01 (with site PI), Site 02 (with site PI), Site 03 (blank site PI)
        site1 = (
            await client.post(
                f"/api/v1/studies/{s1_id}/sites",
                headers=adm_h,
                json={
                    "code": "Site 01",
                    "name": "京津中心",
                    "coordinator_name": "周敏",
                    "principal_investigator": "王志远 主任医师",
                },
            )
        ).json()
        site2 = (
            await client.post(
                f"/api/v1/studies/{s1_id}/sites",
                headers=adm_h,
                json={
                    "code": "Site 02",
                    "name": "华东中心",
                    "coordinator_name": "陈宁",
                    "principal_investigator": "李明华 主任医师",
                },
            )
        ).json()
        site3 = (
            await client.post(
                f"/api/v1/studies/{s1_id}/sites",
                headers=adm_h,
                json={
                    "code": "Site 03",
                    "name": "华南中心",
                    "coordinator_name": "吴越",
                    "principal_investigator": "",
                },
            )
        ).json()
        assert site2["principal_investigator"] == "李明华 主任医师"
        assert site3["principal_investigator"] == ""

        # Update site PI
        upd_site1 = await client.patch(
            f"/api/v1/studies/{s1_id}/sites/{site1['id']}",
            headers=adm_h,
            json={"principal_investigator": "王志远 教授"},
        )
        assert upd_site1.status_code == 200
        assert upd_site1.json()["principal_investigator"] == "王志远 教授"

        # Grant Site 02 CRA and Site 03 CRA memberships
        for uid, sid in [(cra_s2_uid, site2["id"]), (cra_s3_uid, site3["id"])]:
            res = await client.post(
                f"/api/v1/studies/{s1_id}/memberships",
                headers=adm_h,
                json={
                    "user_id": uid,
                    "site_id": sid,
                    "role": "cra",
                    "unredacted_pii_view": False,
                },
            )
            assert res.status_code == 201, res.text

        # 3. Seed synthetic cases across Site 01 & Site 02 (including deleting case!)
        async with AsyncSessionLocal() as db:
            cv = CriteriaVersion(
                tenant_id=tenant_id,
                study_id=uuid.UUID(s1_id),
                version_label="V1.0",
                status=CriteriaVersionStatus.PUBLISHED.value,
                created_by=adm_uid,
                published_at=datetime.now(UTC),
            )
            db.add(cv)
            await db.flush()

            # Site 01: 1 finalized (reviewed) + 1 deleting (must be excluded)
            c_s1_done = ScreeningCase(
                tenant_id=tenant_id,
                study_id=uuid.UUID(s1_id),
                site_id=uuid.UUID(site1["id"]),
                screening_id=f"S01-{suffix[:4]}1",
                screening_date=date(2026, 12, 10),
                workflow_status=CaseWorkflowStatus.FINALIZED.value,
            )
            c_s1_del = ScreeningCase(
                tenant_id=tenant_id,
                study_id=uuid.UUID(s1_id),
                site_id=uuid.UUID(site1["id"]),
                screening_id=f"S01-{suffix[:4]}9",
                screening_date=date(2026, 12, 10),
                workflow_status=CaseWorkflowStatus.DELETING.value,
            )
            # Site 02: 1 pending + 1 in_review (open + completed run) + 1 reviewed (finalized)
            c_s2_pend = ScreeningCase(
                tenant_id=tenant_id,
                study_id=uuid.UUID(s1_id),
                site_id=uuid.UUID(site2["id"]),
                screening_id=f"S02-{suffix[:4]}1",
                screening_date=date(2026, 12, 11),
                workflow_status=CaseWorkflowStatus.OPEN.value,
            )
            c_s2_inrev = ScreeningCase(
                tenant_id=tenant_id,
                study_id=uuid.UUID(s1_id),
                site_id=uuid.UUID(site2["id"]),
                screening_id=f"S02-{suffix[:4]}2",
                screening_date=date(2026, 12, 12),
                workflow_status=CaseWorkflowStatus.OPEN.value,
            )
            c_s2_done = ScreeningCase(
                tenant_id=tenant_id,
                study_id=uuid.UUID(s1_id),
                site_id=uuid.UUID(site2["id"]),
                screening_id=f"S02-{suffix[:4]}3",
                screening_date=date(2026, 12, 13),
                workflow_status=CaseWorkflowStatus.FINALIZED.value,
            )
            db.add_all([c_s1_done, c_s1_del, c_s2_pend, c_s2_inrev, c_s2_done])
            await db.flush()

            run_s1 = AssessmentRun(
                tenant_id=tenant_id,
                study_id=uuid.UUID(s1_id),
                site_id=uuid.UUID(site1["id"]),
                case_id=c_s1_done.id,
                run_number=1,
                criteria_version_id=cv.id,
                criteria_version_label="V1.0",
                status=AssessmentRunStatus.COMPLETED.value,
                completed_at=datetime(2026, 12, 14, 10, 0, tzinfo=UTC),
            )
            run_s2_inrev = AssessmentRun(
                tenant_id=tenant_id,
                study_id=uuid.UUID(s1_id),
                site_id=uuid.UUID(site2["id"]),
                case_id=c_s2_inrev.id,
                run_number=1,
                criteria_version_id=cv.id,
                criteria_version_label="V1.0",
                status=AssessmentRunStatus.COMPLETED.value,
                completed_at=datetime(2026, 12, 15, 8, 0, tzinfo=UTC),
            )
            run_s2_done = AssessmentRun(
                tenant_id=tenant_id,
                study_id=uuid.UUID(s1_id),
                site_id=uuid.UUID(site2["id"]),
                case_id=c_s2_done.id,
                run_number=1,
                criteria_version_id=cv.id,
                criteria_version_label="V1.0",
                status=AssessmentRunStatus.COMPLETED.value,
                completed_at=datetime(2026, 12, 15, 9, 30, tzinfo=UTC),
            )
            db.add_all([run_s1, run_s2_inrev, run_s2_done])
            await db.commit()

        # 4. Admin sees full-study stats (4 active cases: 1 pending, 1 in_review, 2 reviewed)
        #    and study Lead PI ("张明远 教授")
        adm_studies = (await client.get("/api/v1/studies", headers=adm_h)).json()
        adm_s1 = next(s for s in adm_studies if s["id"] == s1_id)
        assert adm_s1["display_pi"] == "张明远 教授"
        assert adm_s1["is_study_wide_scope"] is True
        assert adm_s1["case_stats"]["total_cases"] == 4
        assert adm_s1["case_stats"]["pending_cases"] == 1
        assert adm_s1["case_stats"]["in_review_cases"] == 1
        assert adm_s1["case_stats"]["reviewed_cases"] == 2
        assert adm_s1["case_stats"]["report_ready_cases"] == 3

        # 5. Site 02 CRA sees ONLY Site 02 counts (3 cases: 1 pending, 1 in_review, 1 reviewed)
        #    and Site 02 PI ("李明华 主任医师")
        cra2_tok = (
            await client.post(
                "/api/v1/auth/login", json={"email": cra_s2_email, "password": password}
            )
        ).json()["access_token"]
        cra2_h = {"Authorization": f"Bearer {cra2_tok}"}
        cra2_studies = (await client.get("/api/v1/studies", headers=cra2_h)).json()
        assert len(cra2_studies) == 1
        cra2_s1 = cra2_studies[0]
        assert cra2_s1["display_pi"] == "李明华 主任医师"
        assert cra2_s1["is_study_wide_scope"] is False
        assert cra2_s1["case_stats"]["total_cases"] == 3
        assert cra2_s1["case_stats"]["pending_cases"] == 1
        assert cra2_s1["case_stats"]["in_review_cases"] == 1
        assert cra2_s1["case_stats"]["reviewed_cases"] == 1
        assert cra2_s1["case_stats"]["report_ready_cases"] == 2

        # 6. Site 03 CRA (blank site PI, 0 cases at Site 03) falls back to Lead PI ("张明远 教授")
        #    and sees 0 counts (no leakage from Site 01 or Site 02!)
        cra3_tok = (
            await client.post(
                "/api/v1/auth/login", json={"email": cra_s3_email, "password": password}
            )
        ).json()["access_token"]
        cra3_h = {"Authorization": f"Bearer {cra3_tok}"}
        cra3_studies = (await client.get("/api/v1/studies", headers=cra3_h)).json()
        assert len(cra3_studies) == 1
        cra3_s1 = cra3_studies[0]
        assert cra3_s1["display_pi"] == "张明远 教授"
        assert cra3_s1["case_stats"]["total_cases"] == 0
        assert cra3_s1["case_stats"]["report_ready_cases"] == 0

        # 7. Audit logs filtered by study_id
        s1_logs = (await client.get(f"/api/v1/audit/logs?study_id={s1_id}", headers=adm_h)).json()
        assert len(s1_logs) >= 1
        assert all(row["study_id"] == s1_id for row in s1_logs)

        s2_logs = (await client.get(f"/api/v1/audit/logs?study_id={s2_id}", headers=adm_h)).json()
        assert len(s2_logs) >= 1
        assert all(row["study_id"] == s2_id for row in s2_logs)

        # Non-admin (Site 02 CRA) is blocked from audit logs & CSV export (403)
        cra2_s2_logs_resp = await client.get(
            f"/api/v1/audit/logs?study_id={s2_id}", headers=cra2_h
        )
        assert cra2_s2_logs_resp.status_code == 403
        cra2_csv_resp = await client.get(
            f"/api/v1/audit/logs/export.csv?study_id={s2_id}", headers=cra2_h
        )
        assert cra2_csv_resp.status_code == 403

        # CSV export respects study_id
        csv_res = await client.get(f"/api/v1/audit/logs/export.csv?study_id={s2_id}", headers=adm_h)
        assert csv_res.status_code == 200
        assert f"CT-P2-{suffix}" in csv_res.text
        assert f"CT-P1-{suffix}" not in csv_res.text
