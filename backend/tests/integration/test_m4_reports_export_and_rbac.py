import json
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


@pytest.fixture(autouse=True)
async def dispose_engine_per_test() -> AsyncIterator[None]:
    await engine.dispose()
    yield
    await engine.dispose()


@pytest.mark.asyncio
async def test_m4_report_preview_pdf_md_json_export_zero_phi_and_rbac() -> None:
    suffix = uuid.uuid4().hex[:8]
    password = f"M4Pass!{suffix}"
    emails = {
        "admin": f"m4-adm-{suffix}@synthetic-m4.local",
        "cra": f"m4-cra-{suffix}@synthetic-m4.local",
        "crc_other": f"m4-crc2-{suffix}@synthetic-m4.local",
        "aud": f"m4-aud-{suffix}@synthetic-m4.local",
    }

    async with AsyncSessionLocal() as db:
        org = Tenant(code=f"M4ORG-{suffix}", name=f"M4租户-{suffix}")
        db.add(org)
        await db.flush()
        pw_hash = hash_password(password)
        user_ids: dict[str, str] = {}
        for key, email in emails.items():
            u = User(
                tenant_id=org.id,
                email=email,
                full_name=f"M4{key}{suffix[:3]}",
                password_hash=pw_hash,
                is_tenant_admin=(key == "admin"),
            )
            db.add(u)
            await db.flush()
            user_ids[key] = str(u.id)
        tenant_id = org.id
        await db.commit()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        tokens: dict[str, str] = {}
        for key, email in emails.items():
            resp = await client.post(
                "/api/v1/auth/login", json={"email": email, "password": password}
            )
            assert resp.status_code == 200
            tokens[key] = resp.json()["access_token"]

        study_id = (
            await client.post(
                "/api/v1/studies",
                headers={"Authorization": f"Bearer {tokens['admin']}"},
                json={"code": f"M4ST-{suffix}", "name": "M4正式报告导出试验"},
            )
        ).json()["id"]
        site1_id = (
            await client.post(
                f"/api/v1/studies/{study_id}/sites",
                headers={"Authorization": f"Bearer {tokens['admin']}"},
                json={"code": "Site 01", "name": "中心一"},
            )
        ).json()["id"]
        site2_id = (
            await client.post(
                f"/api/v1/studies/{study_id}/sites",
                headers={"Authorization": f"Bearer {tokens['admin']}"},
                json={"code": "Site 02", "name": "中心二"},
            )
        ).json()["id"]

        for uid, role, sid in [
            (user_ids["cra"], "cra", site1_id),
            (user_ids["crc_other"], "crc", site2_id),
            (user_ids["aud"], "auditor", None),
        ]:
            m_resp = await client.post(
                f"/api/v1/studies/{study_id}/memberships",
                headers={"Authorization": f"Bearer {tokens['admin']}"},
                json={
                    "user_id": uid,
                    "role": role,
                    "site_id": sid,
                    "unredacted_pii_view": False,
                },
            )
            assert m_resp.status_code == 201, m_resp.text

        # Import & publish criteria version with inclusion + exclusion items + protocol_version
        imp = await client.post(
            f"/api/v1/studies/{study_id}/criteria-versions/import-json",
            headers={"Authorization": f"Bearer {tokens['admin']}"},
            json={
                "version_label": "V1.0",
                "protocol_version": "Protocol-M4-V1.0",
                "auto_publish": True,
                "payload": {
                    "入选标准评估": [
                        {"序号": "1", "评估内容": "年龄 1-18 岁（不含 18 岁）"},
                    ],
                    "排除标准评估": [
                        {"序号": "1", "评估内容": "肝功能不全（ALT > 2.5×ULN）"},
                        {"序号": "2", "评估内容": "已知存在 G-6-PD 缺乏症病史"},
                    ],
                },
            },
        )
        assert imp.status_code == 201, imp.text
        assert imp.json()["protocol_version"] == "Protocol-M4-V1.0"

        # Create case in Site 01 & upload synthetic clinical text containing fake PII name "周虚拟"
        created_case_resp = await client.post(
            f"/api/v1/studies/{study_id}/sites/{site1_id}/cases",
            headers={"Authorization": f"Bearer {tokens['cra']}"},
            json={
                "screening_id": "S01-4001",
                "screening_date": "2026-07-15",
                "icf_date": "2026-07-13",
            },
        )
        assert created_case_resp.status_code == 201, created_case_resp.text
        created_case = created_case_resp.json()
        case_id = created_case["id"]
        # Before any run: review_status = 待审核, review_date = None, protocol_version inherited
        assert created_case["review_status"] == "pending"
        assert created_case["review_status_zh"] == "待审核"
        assert created_case["review_date"] is None
        assert created_case["protocol_version"] == "Protocol-M4-V1.0"

        clinical_text = (
            "受试者姓名：周虚拟 性别：男 出生日期：2023-05-10\n"
            "住院诊断：急性淋巴细胞白血病\n"
            "2026-07-14 化验单：ALT 28 U/L（参考范围 0-40）\n"
            "2026-07-13 监护人已签署知情同意书 ICF\n"
        ).encode()
        up = await client.post(
            f"/api/v1/cases/{case_id}/documents/upload?sync=true",
            headers={"Authorization": f"Bearer {tokens['cra']}"},
            files={"file": ("S01-4001-病历.txt", clinical_text, "text/plain")},
        )
        assert up.status_code == 201, up.text

        # Execute Run v1 synchronously + add human override + open query
        run_resp = await client.post(
            f"/api/v1/cases/{case_id}/runs?sync=true",
            headers={"Authorization": f"Bearer {tokens['cra']}"},
            json={},
        )
        assert run_resp.status_code == 201, run_resp.text
        run_json = run_resp.json()
        run_id = run_json["id"]
        assert run_json["protocol_version"] == "Protocol-M4-V1.0"
        assert "patient_profile" in run_json["report_synthesis"]
        assert "final_conclusion" in run_json["report_synthesis"]

        # After run completes (not finalized): review_status = 审核中, review_date populated
        after_run_case = (
            await client.get(
                f"/api/v1/cases/{case_id}",
                headers={"Authorization": f"Bearer {tokens['cra']}"},
            )
        ).json()
        assert after_run_case["review_status"] == "in_review"
        assert after_run_case["review_status_zh"] == "审核中"
        assert after_run_case["review_date"] is not None

        ov = await client.patch(
            f"/api/v1/cases/{case_id}/runs/{run_id}/criteria/EXC-2",
            headers={"Authorization": f"Bearer {tokens['cra']}"},
            json={
                "human_verdict": "exclusion_cleared",
                "human_note": "经研究者问诊确认无蚕豆病及家族溶血史",
            },
        )
        assert ov.status_code == 200

        q_resp = await client.post(
            f"/api/v1/cases/{case_id}/queries",
            headers={"Authorization": f"Bearer {tokens['cra']}"},
            json={"text": "请补充外院 G6PD 纸质报告原件扫描"},
        )
        assert q_resp.status_code == 201

        # 1. Archive list respects site isolation: Site 02 CRC sees 0; Auditor sees S01-4001
        crc2_list = await client.get(
            f"/api/v1/studies/{study_id}/reports",
            headers={"Authorization": f"Bearer {tokens['crc_other']}"},
        )
        assert crc2_list.status_code == 200
        assert crc2_list.json() == []

        aud_list = await client.get(
            f"/api/v1/studies/{study_id}/reports",
            headers={"Authorization": f"Bearer {tokens['aud']}"},
        )
        assert aud_list.status_code == 200
        assert len(aud_list.json()) == 1
        assert aud_list.json()[0]["screening_id"] == "S01-4001"
        assert aud_list.json()[0]["latest_run_number"] == 1

        # 2. Cross-site CRC is strictly 403 on report preview & export
        crc2_prev = await client.get(
            f"/api/v1/cases/{case_id}/report",
            headers={"Authorization": f"Bearer {tokens['crc_other']}"},
        )
        assert crc2_prev.status_code == 403

        crc2_export = await client.get(
            f"/api/v1/cases/{case_id}/report/export?format=pdf",
            headers={"Authorization": f"Bearer {tokens['crc_other']}"},
        )
        assert crc2_export.status_code == 403

        # 3. Auditor CAN preview redacted report and export PDF/Markdown/JSON (zero PHI!)
        prev = await client.get(
            f"/api/v1/cases/{case_id}/report",
            headers={"Authorization": f"Bearer {tokens['aud']}"},
        )
        assert prev.status_code == 200, prev.text
        preview_json = prev.json()
        assert preview_json["screening_id"] == "S01-4001"
        assert preview_json["stats"]["human_overridden_count"] == 1
        assert len(preview_json["queries"]) == 1
        assert "周虚拟" not in json.dumps(preview_json, ensure_ascii=False)

        pdf_resp = await client.get(
            f"/api/v1/cases/{case_id}/report/export?format=pdf",
            headers={"Authorization": f"Bearer {tokens['aud']}"},
        )
        assert pdf_resp.status_code == 200, pdf_resp.text
        assert pdf_resp.headers["content-type"].startswith("application/pdf")
        assert pdf_resp.headers.get("x-report-engine") in {"weasyprint", "reportlab"}
        assert pdf_resp.content.startswith(b"%PDF-")
        assert len(pdf_resp.content) > 2000

        md_resp = await client.get(
            f"/api/v1/cases/{case_id}/report/export?format=markdown",
            headers={"Authorization": f"Bearer {tokens['cra']}"},
        )
        assert md_resp.status_code == 200
        md_text = md_resp.text
        assert "# 筛选期入选评估" in md_text
        assert "## 一、 患者基本医学画像" in md_text
        assert "## 二、 纳入标准审核（Inclusion Criteria）" in md_text
        assert "## 三、 排除标准审核（Exclusion Criteria）" in md_text
        assert "## 四、 综合医学分析与最终结论" in md_text
        assert "S01-4001" in md_text
        assert "Protocol-M4-V1.0" in md_text
        assert "经研究者问诊确认无蚕豆病及家族溶血史" in md_text
        assert "GCP 合规" in md_text
        assert "周虚拟" not in md_text

        # Finalize case -> review_status becomes 已审核
        fin_resp = await client.post(
            f"/api/v1/cases/{case_id}/workflow",
            headers={"Authorization": f"Bearer {tokens['cra']}"},
            json={
                "target_status": "finalized",
                "expected_version": after_run_case["version"],
                "comment": "确认定稿",
            },
        )
        assert fin_resp.status_code == 200, fin_resp.text
        finalized_case = (
            await client.get(
                f"/api/v1/cases/{case_id}",
                headers={"Authorization": f"Bearer {tokens['cra']}"},
            )
        ).json()
        assert finalized_case["review_status"] == "reviewed"
        assert finalized_case["review_status_zh"] == "已审核"

        json_resp = await client.get(
            f"/api/v1/cases/{case_id}/report/export?format=json",
            headers={"Authorization": f"Bearer {tokens['cra']}"},
        )
        assert json_resp.status_code == 200
        exported_json = json_resp.json()
        assert "评估表兼容视图" in exported_json
        assert len(exported_json["评估表兼容视图"]["入选标准评估"]) == 1
        assert len(exported_json["评估表兼容视图"]["排除标准评估"]) == 2
        assert "周虚拟" not in json.dumps(exported_json, ensure_ascii=False)

        # 4. Verify append-only REPORT_EXPORTED audit events recorded with zero PHI
        async with AsyncSessionLocal() as db:
            audits = list(
                (
                    await db.execute(
                        select(AuditLog).where(
                            AuditLog.tenant_id == tenant_id,
                            AuditLog.action_code == "REPORT_EXPORTED",
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(audits) == 3
            for log in audits:
                assert "S01-4001" in log.target_label
                assert "周虚拟" not in log.detail
