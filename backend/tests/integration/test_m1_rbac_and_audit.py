import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.auth.models import Tenant, User
from app.auth.security import hash_password
from app.core.database import AsyncSessionLocal, engine
from app.main import app
from app.projects.models import StudyMembership, StudyRole


@pytest.fixture(autouse=True)
async def dispose_engine_per_test() -> None:
    await engine.dispose()


async def _create_tenant_and_user(
    prefix: str,
    password: str,
    *,
    is_tenant_admin: bool = False,
) -> tuple[uuid.UUID, uuid.UUID, str]:
    suffix = uuid.uuid4().hex[:8]
    email = f"{prefix}-{suffix}@synthetic-test.local"
    async with AsyncSessionLocal() as db:
        org = Tenant(code=f"ORG-{prefix}-{suffix}", name=f"测试租户-{suffix}")
        db.add(org)
        await db.flush()
        user = User(
            tenant_id=org.id,
            email=email,
            full_name=f"测试员{suffix[:4]}",
            password_hash=hash_password(password),
            is_tenant_admin=is_tenant_admin,
        )
        db.add(user)
        await db.commit()
        return org.id, user.id, email


async def _add_user_in_org(
    tenant_id: uuid.UUID,
    prefix: str,
    password: str,
) -> tuple[uuid.UUID, str]:
    suffix = uuid.uuid4().hex[:8]
    email = f"{prefix}-{suffix}@synthetic-test.local"
    async with AsyncSessionLocal() as db:
        user = User(
            tenant_id=tenant_id,
            email=email,
            full_name=f"成员{suffix[:4]}",
            password_hash=hash_password(password),
            is_tenant_admin=False,
        )
        db.add(user)
        await db.commit()
        return user.id, email


async def _login(client: AsyncClient, email: str, password: str) -> str:
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return str(resp.json()["access_token"])


async def test_auth_login_refresh_rotation_logout_and_lockout() -> None:
    pw = "SyntheticPass!2026"
    _, _, email = await _create_tenant_and_user("auth", pw, is_tenant_admin=True)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        login_resp = await client.post("/api/v1/auth/login", json={"email": email, "password": pw})
        assert login_resp.status_code == 200
        token = login_resp.json()["access_token"]
        old_refresh = login_resp.cookies.get("cra_refresh_token")
        assert old_refresh

        me_resp = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert me_resp.status_code == 200
        assert me_resp.json()["email"] == email

        # Refresh rotates cookie
        refresh_resp = await client.post("/api/v1/auth/refresh")
        assert refresh_resp.status_code == 200
        assert refresh_resp.json()["access_token"]
        new_refresh = refresh_resp.cookies.get("cra_refresh_token")
        assert new_refresh and new_refresh != old_refresh

        # Replaying revoked old refresh cookie must fail AND revoke all active sessions
        async with AsyncClient(transport=transport, base_url="http://test") as replay_client:
            replay_client.cookies.set("cra_refresh_token", old_refresh)
            replay_resp = await replay_client.post("/api/v1/auth/refresh")
            assert replay_resp.status_code == 401

        # The rotated new_refresh must also be invalidated due to replay detection
        async with AsyncClient(transport=transport, base_url="http://test") as victim_client:
            victim_client.cookies.set("cra_refresh_token", new_refresh)
            after_replay = await victim_client.post("/api/v1/auth/refresh")
            assert after_replay.status_code == 401

        # Fresh login then logout revokes active refresh cookie
        fresh_login = await client.post("/api/v1/auth/login", json={"email": email, "password": pw})
        assert fresh_login.status_code == 200
        fresh_token = fresh_login.json()["access_token"]
        fresh_refresh = fresh_login.cookies.get("cra_refresh_token")
        assert fresh_refresh
        client.cookies.set("cra_refresh_token", fresh_refresh)
        logout_resp = await client.post(
            "/api/v1/auth/logout",
            headers={"Authorization": f"Bearer {fresh_token}"},
        )
        assert logout_resp.status_code == 204

    # Lockout after 5 consecutive failures
    _, _, lock_email = await _create_tenant_and_user("lock", pw, is_tenant_admin=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        for _ in range(5):
            r = await client.post(
                "/api/v1/auth/login", json={"email": lock_email, "password": "wrong"}
            )
            assert r.status_code == 401
        locked = await client.post("/api/v1/auth/login", json={"email": lock_email, "password": pw})
        assert locked.status_code == 423


async def test_four_level_rbac_cross_org_cross_site_and_auditor_pii_invariant() -> None:
    pw = "SyntheticPass!2026"
    org_a, _, admin_a_email = await _create_tenant_and_user("orga", pw, is_tenant_admin=True)
    _, _, admin_b_email = await _create_tenant_and_user("orgb", pw, is_tenant_admin=True)

    crc_s1_id, crc_s1_email = await _add_user_in_org(org_a, "crc1", pw)
    crc_s2_id, crc_s2_email = await _add_user_in_org(org_a, "crc2", pw)
    cra_s2_id, cra_s2_email = await _add_user_in_org(org_a, "cra2", pw)
    auditor_id, auditor_email = await _add_user_in_org(org_a, "aud", pw)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        admin_a_tok = await _login(client, admin_a_email, pw)
        admin_b_tok = await _login(client, admin_b_email, pw)

        study_resp = await client.post(
            "/api/v1/studies",
            headers={"Authorization": f"Bearer {admin_a_tok}"},
            json={"code": f"ST-{uuid.uuid4().hex[:6]}", "name": "多中心隔离测试研究"},
        )
        assert study_resp.status_code == 201
        study_id = study_resp.json()["id"]

        s1_resp = await client.post(
            f"/api/v1/studies/{study_id}/sites",
            headers={"Authorization": f"Bearer {admin_a_tok}"},
            json={"code": "Site 01", "name": "中心一"},
        )
        s2_resp = await client.post(
            f"/api/v1/studies/{study_id}/sites",
            headers={"Authorization": f"Bearer {admin_a_tok}"},
            json={"code": "Site 02", "name": "中心二"},
        )
        site1_id = s1_resp.json()["id"]
        site2_id = s2_resp.json()["id"]

        # Cross-org admin B cannot see Org A's study -> 404
        cross_org = await client.get(
            f"/api/v1/studies/{study_id}",
            headers={"Authorization": f"Bearer {admin_b_tok}"},
        )
        assert cross_org.status_code == 404

        # Auditor with unredacted_pii_view=True MUST be rejected at API layer (422)
        bad_auditor = await client.post(
            f"/api/v1/studies/{study_id}/memberships",
            headers={"Authorization": f"Bearer {admin_a_tok}"},
            json={
                "user_id": str(auditor_id),
                "role": "auditor",
                "unredacted_pii_view": True,
            },
        )
        assert bad_auditor.status_code == 422

        # Also verify PostgreSQL CHECK constraint blocks it directly at DB layer
        async with AsyncSessionLocal() as db:
            db.add(
                StudyMembership(
                    tenant_id=org_a,
                    user_id=auditor_id,
                    study_id=uuid.UUID(study_id),
                    site_id=None,
                    role=StudyRole.AUDITOR.value,
                    unredacted_pii_view=True,
                )
            )
            with pytest.raises(IntegrityError):
                await db.commit()
            await db.rollback()

        # Grant legitimate memberships
        for uid, sid, role, pii in [
            (crc_s1_id, site1_id, "crc", True),
            (crc_s2_id, site2_id, "crc", True),
            (cra_s2_id, site2_id, "cra", False),
            (auditor_id, None, "auditor", False),
        ]:
            g = await client.post(
                f"/api/v1/studies/{study_id}/memberships",
                headers={"Authorization": f"Bearer {admin_a_tok}"},
                json={
                    "user_id": str(uid),
                    "site_id": sid,
                    "role": role,
                    "unredacted_pii_view": pii,
                },
            )
            assert g.status_code == 201, g.text

        crc1_tok = await _login(client, crc_s1_email, pw)
        crc2_tok = await _login(client, crc_s2_email, pw)
        cra2_tok = await _login(client, cra_s2_email, pw)
        aud_tok = await _login(client, auditor_email, pw)

        # Site 02 CRC allowed on Site 02, denied on Site 01 (cross-site IDOR blocked)
        ok_s2 = await client.get(
            f"/api/v1/studies/{study_id}/sites/{site2_id}/pii-access-check",
            headers={"Authorization": f"Bearer {crc2_tok}"},
        )
        assert ok_s2.status_code == 200

        idor_s1 = await client.get(
            f"/api/v1/studies/{study_id}/sites/{site1_id}/pii-access-check",
            headers={"Authorization": f"Bearer {crc2_tok}"},
        )
        assert idor_s1.status_code == 403

        # Site 01 CRC denied on Site 02
        idor_s2 = await client.get(
            f"/api/v1/studies/{study_id}/sites/{site2_id}/pii-access-check",
            headers={"Authorization": f"Bearer {crc1_tok}"},
        )
        assert idor_s2.status_code == 403

        # CRA without unredacted_pii_view denied PII check, Auditor permanently denied
        cra_pii = await client.get(
            f"/api/v1/studies/{study_id}/sites/{site2_id}/pii-access-check",
            headers={"Authorization": f"Bearer {cra2_tok}"},
        )
        assert cra_pii.status_code == 403

        aud_pii = await client.get(
            f"/api/v1/studies/{study_id}/sites/{site2_id}/pii-access-check",
            headers={"Authorization": f"Bearer {aud_tok}"},
        )
        assert aud_pii.status_code == 403


async def test_immutable_criteria_versions_json_import_and_append_only_audit_trigger() -> None:
    pw = "SyntheticPass!2026"
    _, _, admin_email = await _create_tenant_and_user("crit", pw, is_tenant_admin=True)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        tok = await _login(client, admin_email, pw)
        study = (
            await client.post(
                "/api/v1/studies",
                headers={"Authorization": f"Bearer {tok}"},
                json={"code": f"CR-{uuid.uuid4().hex[:6]}", "name": "不可变标准与审计测试"},
            )
        ).json()
        study_id = study["id"]

        # Import Chinese assessment table JSON with trailing backslash
        imp = await client.post(
            f"/api/v1/studies/{study_id}/criteria-versions/import-json",
            headers={"Authorization": f"Bearer {tok}"},
            json={
                "version_label": "V1.0",
                "auto_publish": False,
                "payload": {
                    "入选标准评估": [{"序号": "1", "评估内容": "血尿酸＞387μmol/L；\\"}],
                    "排除标准评估": [{"序号": "1", "评估内容": "已知对研究药物有既往过敏史者；"}],
                },
            },
        )
        assert imp.status_code == 201, imp.text
        version = imp.json()
        version_id = version["id"]
        assert version["status"] == "draft"
        assert not version["criteria"][0]["text"].endswith("\\")
        assert version["criteria"][1]["evidence_policy"] == "negative_if_unmentioned_pending_pi"

        # Publish version -> locked immutable
        pub = await client.post(
            f"/api/v1/studies/{study_id}/criteria-versions/{version_id}/publish",
            headers={"Authorization": f"Bearer {tok}"},
        )
        assert pub.status_code == 200
        assert pub.json()["status"] == "published"

        # Mutating published version MUST fail with 409 Conflict
        mutate_published = await client.put(
            f"/api/v1/studies/{study_id}/criteria-versions/{version_id}/criteria",
            headers={"Authorization": f"Bearer {tok}"},
            json={
                "criteria": [
                    {
                        "code": "INC-1",
                        "criterion_type": "inclusion",
                        "sort_order": 1,
                        "text": "试图篡改已发布标准",
                    }
                ]
            },
        )
        assert mutate_published.status_code == 409

        # Clone into editable V1.1 draft
        clone = await client.post(
            f"/api/v1/studies/{study_id}/criteria-versions",
            headers={"Authorization": f"Bearer {tok}"},
            json={"version_label": "V1.1", "clone_from_version_id": version_id},
        )
        assert clone.status_code == 201
        assert len(clone.json()["criteria"]) == 2

        # Audit logs recorded & CSV export works
        logs_resp = await client.get(
            "/api/v1/audit/logs", headers={"Authorization": f"Bearer {tok}"}
        )
        assert logs_resp.status_code == 200
        logs = logs_resp.json()
        assert len(logs) >= 3
        first_log_id = logs[0]["id"]

        csv_resp = await client.get(
            "/api/v1/audit/logs/export.csv", headers={"Authorization": f"Bearer {tok}"}
        )
        assert csv_resp.status_code == 200
        assert "事件编号" in csv_resp.text

    # Verify PostgreSQL append-only trigger blocks UPDATE and DELETE directly at SQL layer
    async with AsyncSessionLocal() as db:
        with pytest.raises(DBAPIError, match="append-only"):
            await db.execute(
                text("UPDATE audit_logs SET detail = 'tampered' WHERE id = :id"),
                {"id": uuid.UUID(first_log_id)},
            )
            await db.commit()
        await db.rollback()

        with pytest.raises(DBAPIError, match="append-only"):
            await db.execute(
                text("DELETE FROM audit_logs WHERE id = :id"),
                {"id": uuid.UUID(first_log_id)},
            )
            await db.commit()
        await db.rollback()
