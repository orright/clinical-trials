import asyncio
import uuid
from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.auth.models import Tenant, User
from app.auth.security import hash_password
from app.cases.models import CaseDocument, DocumentParseStatus, ScreeningCase
from app.core.database import AsyncSessionLocal, engine
from app.main import app
from app.workflow_engine.models import AssessmentRun


@pytest.fixture(autouse=True)
async def dispose_engine_per_test() -> AsyncIterator[None]:
    await engine.dispose()
    yield
    await engine.dispose()


async def _setup_m3_case(password: str) -> dict[str, object]:
    suffix = uuid.uuid4().hex[:8]
    admin_email = f"m3-adm-{suffix}@synthetic-m3.local"
    cra_email = f"m3-cra-{suffix}@synthetic-m3.local"
    crc_email = f"m3-crc-{suffix}@synthetic-m3.local"
    aud_email = f"m3-aud-{suffix}@synthetic-m3.local"

    async with AsyncSessionLocal() as db:
        org = Tenant(code=f"M3ORG-{suffix}", name=f"M3租户-{suffix}")
        db.add(org)
        await db.flush()
        pw_hash = hash_password(password)
        users: dict[str, User] = {}
        for key, email, is_admin in [
            ("admin", admin_email, True),
            ("cra", cra_email, False),
            ("crc", crc_email, False),
            ("aud", aud_email, False),
        ]:
            u = User(
                tenant_id=org.id,
                email=email,
                full_name=f"M3{key}{suffix[:3]}",
                password_hash=pw_hash,
                is_tenant_admin=is_admin,
            )
            db.add(u)
            await db.flush()
            users[key] = u
        await db.commit()
        user_ids = {k: str(v.id) for k, v in users.items()}

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        tokens: dict[str, str] = {}
        for key, email in [
            ("admin", admin_email),
            ("cra", cra_email),
            ("crc", crc_email),
            ("aud", aud_email),
        ]:
            tokens[key] = (
                await client.post("/api/v1/auth/login", json={"email": email, "password": password})
            ).json()["access_token"]

        study_id = (
            await client.post(
                "/api/v1/studies",
                headers={"Authorization": f"Bearer {tokens['admin']}"},
                json={"code": f"M3ST-{suffix}", "name": "M3审核工作流测试"},
            )
        ).json()["id"]
        site_id = (
            await client.post(
                f"/api/v1/studies/{study_id}/sites",
                headers={"Authorization": f"Bearer {tokens['admin']}"},
                json={"code": "Site 02", "name": "中心二"},
            )
        ).json()["id"]

        for uid, role, pii in [
            (user_ids["cra"], "cra", False),
            (user_ids["crc"], "crc", True),
            (user_ids["aud"], "auditor", False),
        ]:
            r = await client.post(
                f"/api/v1/studies/{study_id}/memberships",
                headers={"Authorization": f"Bearer {tokens['admin']}"},
                json={
                    "user_id": uid,
                    "site_id": None if role == "auditor" else site_id,
                    "role": role,
                    "unredacted_pii_view": pii,
                },
            )
            assert r.status_code == 201, r.text

        # Import & publish 5 representative criteria
        imp = await client.post(
            f"/api/v1/studies/{study_id}/criteria-versions/import-json",
            headers={"Authorization": f"Bearer {tokens['admin']}"},
            json={
                "version_label": "V1.0",
                "auto_publish": True,
                "payload": {
                    "入选标准评估": [
                        {"序号": "1", "评估内容": "年龄1~18岁（不含18岁）的儿童或青少年患者；"},
                        {"序号": "3", "评估内容": "筛选期基线血尿酸＞387μmol/L（<13岁）；"},
                    ],
                    "排除标准评估": [
                        {
                            "序号": "5",
                            "评估内容": (
                                "肝功能不全（ALT＞正常上限2.5倍）或正在使用肾毒性药物（糖肽类等）；"
                            ),
                        },
                        {"序号": "9", "评估内容": "已知对研究药物有既往过敏史者；"},
                        {"序号": "14", "评估内容": "对已有月经初潮的患儿妊娠检查结果阳性者；"},
                    ],
                },
            },
        )
        assert imp.status_code == 201, imp.text

        case_resp = await client.post(
            f"/api/v1/studies/{study_id}/sites/{site_id}/cases",
            headers={"Authorization": f"Bearer {tokens['crc']}"},
            json={
                "screening_id": f"S02-{suffix[:4].upper()}",
                "screening_date": "2026-07-15",
                "icf_date": "2026-07-13",
            },
        )
        assert case_resp.status_code == 201, case_resp.text
        case_id = case_resp.json()["id"]

        # Upload baseline clinical document (clean ALT, elevated uric acid, 2y3m male)
        baseline_txt = (
            f"受试者筛选号：{case_resp.json()['screening_id']}\n"
            "患者姓名：周合成\n"
            "性别：男  出生日期：2024-04-10  身高：92cm\n"
            "2026-07-14 血尿酸：456 μmol/L（参考值 120-387）\n"
            "2026-07-14 ALT：32 U/L（参考范围 0-40）\n"
            "2026-07-14 肌酐：28 μmol/L"
        ).encode()
        up = await client.post(
            f"/api/v1/cases/{case_id}/documents/upload?sync=true",
            headers={"Authorization": f"Bearer {tokens['crc']}"},
            files={"file": ("基线化验单.txt", baseline_txt, "text/plain")},
        )
        assert up.status_code == 201, up.text

    return {"case_id": case_id, "tokens": tokens}


async def test_m3_concurrent_double_click_creates_strictly_one_active_run() -> None:
    ctx = await _setup_m3_case("SyntheticM3!2026")
    case_id = str(ctx["case_id"])
    tokens: dict[str, str] = ctx["tokens"]  # type: ignore[assignment]

    # Fire 5 concurrent non-sync run creations -> only 1 succeeds (201), 4 fail (409)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:

        async def _trigger() -> int:
            r = await client.post(
                f"/api/v1/cases/{case_id}/runs?sync=false",
                headers={"Authorization": f"Bearer {tokens['cra']}"},
                json={},
            )
            return r.status_code

        statuses = await asyncio.gather(*[_trigger() for _ in range(5)])
        assert statuses.count(201) == 1
        assert statuses.count(409) == 4

    async with AsyncSessionLocal() as db:
        runs = (
            (
                await db.execute(
                    select(AssessmentRun).where(AssessmentRun.case_id == uuid.UUID(case_id))
                )
            )
            .scalars()
            .all()
        )
        assert len(runs) == 1


async def test_m3_run_v1_overrides_run_v2_smart_inheritance_and_finalization() -> None:
    ctx = await _setup_m3_case("SyntheticM3!2026")
    case_id = str(ctx["case_id"])
    tokens: dict[str, str] = ctx["tokens"]  # type: ignore[assignment]

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Trigger Run v1 synchronously
        r1 = await client.post(
            f"/api/v1/cases/{case_id}/runs?sync=true",
            headers={"Authorization": f"Bearer {tokens['cra']}"},
            json={},
        )
        assert r1.status_code == 201, r1.text
        run1 = r1.json()
        assert run1["status"] == "completed"
        assert run1["run_number"] == 1
        by_code = {c["criterion_code"]: c for c in run1["criteria_assessments"]}
        assert by_code["INC-1"]["eligibility_impact"] == "eligible_pass"
        assert by_code["INC-3"]["eligibility_impact"] == "eligible_pass"
        assert by_code["EXC-5"]["eligibility_impact"] == "exclusion_cleared"
        assert by_code["EXC-9"]["eligibility_impact"] == "pending_pi_confirmation"
        assert by_code["EXC-14"]["eligibility_impact"] == "not_applicable"

        # 2. Auditor & CRC CANNOT override criteria or finalize case (403)
        for forbidden_role in ("aud", "crc"):
            ov_bad = await client.patch(
                f"/api/v1/cases/{case_id}/runs/{run1['id']}/criteria/EXC-9",
                headers={"Authorization": f"Bearer {tokens[forbidden_role]}"},
                json={"human_verdict": "exclusion_cleared", "human_note": "越权改判"},
            )
            assert ov_bad.status_code == 403

        # 3. CRA overrides EXC-9 and EXC-5
        for code, note in [
            ("EXC-9", "已电话与主要研究者问诊确认无药物过敏史"),
            ("EXC-5", "核对基线肝酶及肌酐均在安全范围内"),
        ]:
            ov = await client.patch(
                f"/api/v1/cases/{case_id}/runs/{run1['id']}/criteria/{code}",
                headers={"Authorization": f"Bearer {tokens['cra']}"},
                json={"human_verdict": "exclusion_cleared", "human_note": note},
            )
            assert ov.status_code == 200, ov.text

        # 4. CRC uploads new medication order with nephrotoxic Vancomycin -> changes EXC-5 facts!
        med_txt = ("临时医嘱单\n2026-07-15 09:00 注射用盐酸万古霉素 0.25g ivgtt\n").encode()
        up2 = await client.post(
            f"/api/v1/cases/{case_id}/documents/upload?sync=true",
            headers={"Authorization": f"Bearer {tokens['crc']}"},
            files={"file": ("补充医嘱单.txt", med_txt, "text/plain")},
        )
        assert up2.status_code == 201, up2.text

        # 5. Trigger Run v2 -> EXC-9 inherits; EXC-5 must NOT inherit & sets needs_re_review
        r2 = await client.post(
            f"/api/v1/cases/{case_id}/runs?sync=true",
            headers={"Authorization": f"Bearer {tokens['cra']}"},
            json={},
        )
        assert r2.status_code == 201, r2.text
        run2 = r2.json()
        assert run2["run_number"] == 2
        by_code2 = {c["criterion_code"]: c for c in run2["criteria_assessments"]}

        # Unchanged evidence -> smartly inherited
        assert by_code2["EXC-9"]["inherited_from_run_id"] == run1["id"]
        assert by_code2["EXC-9"]["human_verdict"] == "exclusion_cleared"
        assert by_code2["EXC-9"]["needs_re_review"] is False

        # Underlying clinical facts changed -> refused silent overwrite, flagged needs_re_review!
        assert by_code2["EXC-5"]["eligibility_impact"] == "excluded_fail"
        assert by_code2["EXC-5"]["human_verdict"] is None
        assert by_code2["EXC-5"]["needs_re_review"] is True

        # 6. Finalize case -> immutable (409 on override) until explicit Amendment
        fin = await client.post(
            f"/api/v1/cases/{case_id}/workflow",
            headers={"Authorization": f"Bearer {tokens['cra']}"},
            json={"target_status": "finalized", "expected_version": 1, "comment": "初筛定稿"},
        )
        assert fin.status_code == 200, fin.text
        assert fin.json()["version"] == 2

        blocked_ov = await client.patch(
            f"/api/v1/cases/{case_id}/runs/{run2['id']}/criteria/EXC-5",
            headers={"Authorization": f"Bearer {tokens['cra']}"},
            json={"human_verdict": "exclusion_cleared", "human_note": "试图修改已定稿案例"},
        )
        assert blocked_ov.status_code == 409

        # Stale optimistic lock version rejected (409)
        stale = await client.post(
            f"/api/v1/cases/{case_id}/workflow",
            headers={"Authorization": f"Bearer {tokens['cra']}"},
            json={"target_status": "amended", "expected_version": 1, "comment": "旧版本重开"},
        )
        assert stale.status_code == 409

        # Authorized Amendment with current version unlocks case
        amend = await client.post(
            f"/api/v1/cases/{case_id}/workflow",
            headers={"Authorization": f"Bearer {tokens['cra']}"},
            json={
                "target_status": "amended",
                "expected_version": 2,
                "comment": "核实医嘱停用万古霉素",
            },
        )
        assert amend.status_code == 200, amend.text
        assert amend.json()["workflow_status"] == "amended"

        # 7. Supplemental doc still parsing -> triggering a new run must be blocked with 409
        async with AsyncSessionLocal() as db:
            case_obj = await db.get(ScreeningCase, uuid.UUID(case_id))
            assert case_obj is not None
            db.add(
                CaseDocument(
                    tenant_id=case_obj.tenant_id,
                    study_id=case_obj.study_id,
                    site_id=case_obj.site_id,
                    case_id=case_obj.id,
                    original_filename="supplemental_lab_parsing.pdf",
                    mime_type="application/pdf",
                    detected_extension=".pdf",
                    file_size_bytes=1234,
                    sha256_hash=uuid.uuid4().hex,
                    quarantine_key=f"quarantine/{case_obj.tenant_id}/{case_obj.id}/supp.pdf",
                    parse_status=DocumentParseStatus.PARSING.value,
                )
            )
            await db.commit()

        blocked_run = await client.post(
            f"/api/v1/cases/{case_id}/runs?sync=false",
            headers={"Authorization": f"Bearer {tokens['cra']}"},
            json={},
        )
        assert blocked_run.status_code == 409
        assert "解析中" in blocked_run.json()["detail"]
