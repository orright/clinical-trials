import uuid

from httpx import ASGITransport, AsyncClient

from app.auth.models import Tenant, User
from app.auth.security import hash_password
from app.core.database import AsyncSessionLocal
from app.main import app


async def setup_p1a_case(password: str = "SyntheticP1a!2026") -> dict[str, object]:
    """Create a synthetic tenant/study/site/case with published criteria and one parsed document."""
    suffix = uuid.uuid4().hex[:8]
    admin_email = f"p1a-adm-{suffix}@synthetic-p1a.local"
    cra_email = f"p1a-cra-{suffix}@synthetic-p1a.local"
    crc_email = f"p1a-crc-{suffix}@synthetic-p1a.local"

    async with AsyncSessionLocal() as db:
        tenant = Tenant(code=f"P1AORG-{suffix}", name=f"P1A租户-{suffix}")
        db.add(tenant)
        await db.flush()
        pw_hash = hash_password(password)
        users: dict[str, User] = {}
        for key, email, is_admin in [
            ("admin", admin_email, True),
            ("cra", cra_email, False),
            ("crc", crc_email, False),
        ]:
            u = User(
                tenant_id=tenant.id,
                email=email,
                full_name=f"P1a{key}{suffix[:3]}",
                password_hash=pw_hash,
                is_tenant_admin=is_admin,
            )
            db.add(u)
            await db.flush()
            users[key] = u
        await db.commit()
        tenant_id = tenant.id
        user_ids = {k: str(v.id) for k, v in users.items()}

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        tokens: dict[str, str] = {}
        for key, email in [
            ("admin", admin_email),
            ("cra", cra_email),
            ("crc", crc_email),
        ]:
            tokens[key] = (
                await client.post("/api/v1/auth/login", json={"email": email, "password": password})
            ).json()["access_token"]

        study_id = (
            await client.post(
                "/api/v1/studies",
                headers={"Authorization": f"Bearer {tokens['admin']}"},
                json={"code": f"P1AST-{suffix}", "name": "P1A任务恢复集成测试"},
            )
        ).json()["id"]
        site_id = (
            await client.post(
                f"/api/v1/studies/{study_id}/sites",
                headers={"Authorization": f"Bearer {tokens['admin']}"},
                json={"code": "Site 01", "name": "中心一"},
            )
        ).json()["id"]

        for uid, role, pii in [
            (user_ids["cra"], "cra", False),
            (user_ids["crc"], "crc", True),
        ]:
            r = await client.post(
                f"/api/v1/studies/{study_id}/memberships",
                headers={"Authorization": f"Bearer {tokens['admin']}"},
                json={
                    "user_id": uid,
                    "site_id": site_id,
                    "role": role,
                    "unredacted_pii_view": pii,
                },
            )
            assert r.status_code == 201, r.text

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
                        {"序号": "9", "评估内容": "已知对研究药物有既往过敏史者；"},
                    ],
                },
            },
        )
        assert imp.status_code == 201, imp.text

        case_resp = await client.post(
            f"/api/v1/studies/{study_id}/sites/{site_id}/cases",
            headers={"Authorization": f"Bearer {tokens['crc']}"},
            json={
                "screening_id": f"P1A-{suffix[:4].upper()}",
                "screening_date": "2026-07-15",
                "icf_date": "2026-07-13",
            },
        )
        assert case_resp.status_code == 201, case_resp.text
        case_id = case_resp.json()["id"]

        baseline_txt = (
            f"受试者筛选号：{case_resp.json()['screening_id']}\n"
            "患者姓名：赵合成\n"
            "性别：男  出生日期：2024-04-10  身高：92cm\n"
            "联系电话：13800138000  身份证号：310104202404101119\n"
            "2026-07-14 血尿酸：456 μmol/L（参考值 120-387）\n"
        ).encode()
        up = await client.post(
            f"/api/v1/cases/{case_id}/documents/upload?sync=true",
            headers={"Authorization": f"Bearer {tokens['crc']}"},
            files={"file": ("基线化验单.txt", baseline_txt, "text/plain")},
        )
        assert up.status_code == 201, up.text

    return {
        "tenant_id": tenant_id,
        "study_id": study_id,
        "site_id": site_id,
        "case_id": case_id,
        "baseline_doc_id": up.json()["id"],
        "tokens": tokens,
    }
