import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.audit.models import AuditLog
from app.audit.router import _safe_csv_cell
from app.audit.service import record_audit_event
from app.auth.models import Tenant, User
from app.auth.security import hash_password
from app.core.database import AsyncSessionLocal, engine
from app.main import app
from app.projects.models import Site, StudyMembership


@pytest.fixture(autouse=True)
async def dispose_engine_per_test() -> None:
    await engine.dispose()


async def _setup_tenant_admin(prefix: str, password: str) -> tuple[uuid.UUID, uuid.UUID, str]:
    suffix = uuid.uuid4().hex[:8]
    email = f"{prefix}-{suffix}@synthetic-sec.local"
    async with AsyncSessionLocal() as db:
        org = Tenant(code=f"SEC-{prefix}-{suffix}", name=f"安全测试租户-{suffix}")
        db.add(org)
        await db.flush()
        user = User(
            tenant_id=org.id,
            email=email,
            full_name=f"管理员{suffix[:4]}",
            password_hash=hash_password(password),
            is_tenant_admin=True,
        )
        db.add(user)
        await db.commit()
        return org.id, user.id, email


async def _add_member(tenant_id: uuid.UUID, prefix: str, password: str) -> tuple[uuid.UUID, str]:
    suffix = uuid.uuid4().hex[:8]
    email = f"{prefix}-{suffix}@synthetic-sec.local"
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


async def test_p0_1_cross_study_audit_log_isolation_and_like_escaping() -> None:
    pw = "SyntheticSec!2026"
    tenant_id, _, admin_email = await _setup_tenant_admin("auditiso", pw)
    _, _, other_admin_email = await _setup_tenant_admin("auditother", pw)
    pm_a_id, pm_a_email = await _add_member(tenant_id, "pma", pw)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        admin_tok = await _login(client, admin_email, pw)
        other_admin_tok = await _login(client, other_admin_email, pw)

        study_a = (
            await client.post(
                "/api/v1/studies",
                headers={"Authorization": f"Bearer {admin_tok}"},
                json={"code": f"STA-{uuid.uuid4().hex[:6]}", "name": "研究A"},
            )
        ).json()
        study_b = (
            await client.post(
                "/api/v1/studies",
                headers={"Authorization": f"Bearer {admin_tok}"},
                json={"code": f"STB-{uuid.uuid4().hex[:6]}", "name": "研究B_机密"},
            )
        ).json()

        # Grant study-wide PM on Study A ONLY (site_id=None)
        g = await client.post(
            f"/api/v1/studies/{study_a['id']}/memberships",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"user_id": str(pm_a_id), "site_id": None, "role": "pm"},
        )
        assert g.status_code == 201, g.text

        pm_a_tok = await _login(client, pm_a_email, pw)

        # Non-tenant-admin (including study-wide PM) MUST be denied audit logs & export (403)
        pm_logs_resp = await client.get(
            "/api/v1/audit/logs", headers={"Authorization": f"Bearer {pm_a_tok}"}
        )
        assert pm_logs_resp.status_code == 403
        pm_csv_resp = await client.get(
            "/api/v1/audit/logs/export.csv", headers={"Authorization": f"Bearer {pm_a_tok}"}
        )
        assert pm_csv_resp.status_code == 403

        # Tenant admin sees own tenant logs filtered by study_id; cross-tenant admin sees none
        study_a_logs = await client.get(
            "/api/v1/audit/logs",
            params={"study_id": study_a["id"]},
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert study_a_logs.status_code == 200
        targets = {row["target_label"] for row in study_a_logs.json()}
        assert study_a["code"] in targets
        assert study_b["code"] not in targets

        other_logs = await client.get(
            "/api/v1/audit/logs",
            headers={"Authorization": f"Bearer {other_admin_tok}"},
        )
        assert other_logs.status_code == 200
        other_targets = {row["target_label"] for row in other_logs.json()}
        assert study_a["code"] not in other_targets
        assert study_b["code"] not in other_targets

        # ILIKE wildcard escaping: searching literal "%" must NOT return unrelated logs
        pct_resp = await client.get(
            "/api/v1/audit/logs",
            params={"keyword": "%"},
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert pct_resp.status_code == 200
        assert pct_resp.json() == []


async def test_p0_2_and_p0_3_privilege_escalation_partial_unique_and_auditor_conflict() -> None:
    pw = "SyntheticSec!2026"
    tenant_id, _, admin_email = await _setup_tenant_admin("privesc", pw)
    site_pm_id, site_pm_email = await _add_member(tenant_id, "sitepm", pw)
    study_pm_id, study_pm_email = await _add_member(tenant_id, "studypm", pw)
    target_id, _ = await _add_member(tenant_id, "target", pw)
    auditor_id, _ = await _add_member(tenant_id, "aud", pw)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        admin_tok = await _login(client, admin_email, pw)
        study_id = (
            await client.post(
                "/api/v1/studies",
                headers={"Authorization": f"Bearer {admin_tok}"},
                json={"code": f"PE-{uuid.uuid4().hex[:6]}", "name": "越权防护测试"},
            )
        ).json()["id"]
        site1_id = (
            await client.post(
                f"/api/v1/studies/{study_id}/sites",
                headers={"Authorization": f"Bearer {admin_tok}"},
                json={"code": "S01", "name": "中心1"},
            )
        ).json()["id"]

        # Grant site-scoped PM, study-wide PM, and study-wide Auditor
        for uid, sid, role in [
            (site_pm_id, site1_id, "pm"),
            (study_pm_id, None, "pm"),
            (auditor_id, None, "auditor"),
        ]:
            r = await client.post(
                f"/api/v1/studies/{study_id}/memberships",
                headers={"Authorization": f"Bearer {admin_tok}"},
                json={"user_id": str(uid), "site_id": sid, "role": role},
            )
            assert r.status_code == 201, r.text

        # P0-3: Duplicate study-wide (site_id=None) membership MUST fail with 409
        dup_study_wide = await client.post(
            f"/api/v1/studies/{study_id}/memberships",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"user_id": str(study_pm_id), "site_id": None, "role": "pm"},
        )
        assert dup_study_wide.status_code == 409

        # P0-2a: Site-scoped PM MUST be blocked from create_site, grant_membership, criteria writes
        site_pm_tok = await _login(client, site_pm_email, pw)
        assert (
            await client.post(
                f"/api/v1/studies/{study_id}/sites",
                headers={"Authorization": f"Bearer {site_pm_tok}"},
                json={"code": "S02", "name": "越权中心"},
            )
        ).status_code == 403
        assert (
            await client.post(
                f"/api/v1/studies/{study_id}/memberships",
                headers={"Authorization": f"Bearer {site_pm_tok}"},
                json={"user_id": str(target_id), "site_id": None, "role": "cra"},
            )
        ).status_code == 403
        assert (
            await client.post(
                f"/api/v1/studies/{study_id}/criteria-versions",
                headers={"Authorization": f"Bearer {site_pm_tok}"},
                json={"version_label": "V-ROGUE"},
            )
        ).status_code == 403

        # P0-2b: Study-wide PM cannot grant ADMIN, unredacted_pii_view, or self-grant
        study_pm_tok = await _login(client, study_pm_email, pw)
        assert (
            await client.post(
                f"/api/v1/studies/{study_id}/memberships",
                headers={"Authorization": f"Bearer {study_pm_tok}"},
                json={"user_id": str(target_id), "site_id": None, "role": "admin"},
            )
        ).status_code == 403
        assert (
            await client.post(
                f"/api/v1/studies/{study_id}/memberships",
                headers={"Authorization": f"Bearer {study_pm_tok}"},
                json={
                    "user_id": str(target_id),
                    "site_id": site1_id,
                    "role": "crc",
                    "unredacted_pii_view": True,
                },
            )
        ).status_code == 403
        assert (
            await client.post(
                f"/api/v1/studies/{study_id}/memberships",
                headers={"Authorization": f"Bearer {study_pm_tok}"},
                json={"user_id": str(study_pm_id), "site_id": site1_id, "role": "cra"},
            )
        ).status_code == 403

        # P0-2c: Existing AUDITOR cannot be granted a conflicting business role in the same study
        conflict_aud = await client.post(
            f"/api/v1/studies/{study_id}/memberships",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"user_id": str(auditor_id), "site_id": site1_id, "role": "cra"},
        )
        assert conflict_aud.status_code == 422

    # P0-3 DB CHECK constraint rejects arbitrary role strings
    async with AsyncSessionLocal() as db:
        db.add(
            StudyMembership(
                tenant_id=tenant_id,
                user_id=target_id,
                study_id=uuid.UUID(study_id),
                site_id=None,
                role="super_hacker",
                unredacted_pii_view=False,
            )
        )
        with pytest.raises(IntegrityError):
            await db.commit()
        await db.rollback()


async def test_p0_4_deleting_site_preserves_append_only_audit_snapshot() -> None:
    pw = "SyntheticSec!2026"
    _, _, admin_email = await _setup_tenant_admin("delsite", pw)
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        tok = await _login(client, admin_email, pw)
        study_id = (
            await client.post(
                "/api/v1/studies",
                headers={"Authorization": f"Bearer {tok}"},
                json={"code": f"DS-{uuid.uuid4().hex[:6]}", "name": "快照删除测试"},
            )
        ).json()["id"]
        site_id = (
            await client.post(
                f"/api/v1/studies/{study_id}/sites",
                headers={"Authorization": f"Bearer {tok}"},
                json={"code": "S-TMP", "name": "临时中心"},
            )
        ).json()["id"]

    # Deleting the Site must NOT trip trg_audit_logs_append_only, and audit snapshot retains site_id
    async with AsyncSessionLocal() as db:
        await db.execute(delete(Site).where(Site.id == uuid.UUID(site_id)))
        await db.commit()

        preserved = (
            await db.execute(select(AuditLog).where(AuditLog.site_id == uuid.UUID(site_id)))
        ).scalar_one_or_none()
        assert preserved is not None
        assert preserved.action_code == "SITE_CREATED"


async def test_p1_5_p1_6_logout_without_bearer_locked_refresh_and_cookie_path() -> None:
    pw = "SyntheticSec!2026"
    _, user_id, email = await _setup_tenant_admin("toksec", pw)
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        login_resp = await client.post("/api/v1/auth/login", json={"email": email, "password": pw})
        assert login_resp.status_code == 200
        set_cookie = login_resp.headers.get("set-cookie", "")
        assert "Path=/api/v1/auth" in set_cookie
        refresh_val = login_resp.cookies.get("cra_refresh_token")
        assert refresh_val

        # Logout with NO Bearer token (simulating expired Access Token) MUST still revoke cookie
        async with AsyncClient(transport=transport, base_url="http://test") as logout_client:
            logout_client.cookies.set("cra_refresh_token", refresh_val)
            out = await logout_client.post("/api/v1/auth/logout")
            assert out.status_code == 204

        # Using the logged-out refresh token must fail
        async with AsyncClient(transport=transport, base_url="http://test") as after_client:
            after_client.cookies.set("cra_refresh_token", refresh_val)
            ref = await after_client.post("/api/v1/auth/refresh")
            assert ref.status_code == 401

    # Locked account cannot refresh even with a valid refresh cookie
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        login_resp = await client.post("/api/v1/auth/login", json={"email": email, "password": pw})
        assert login_resp.status_code == 200
        valid_refresh = login_resp.cookies.get("cra_refresh_token")
        assert valid_refresh

        async with AsyncSessionLocal() as db:
            user = await db.get(User, user_id)
            assert user is not None
            user.locked_until = datetime.now(UTC) + timedelta(minutes=10)
            await db.commit()

        client.cookies.set("cra_refresh_token", valid_refresh)
        locked_ref = await client.post("/api/v1/auth/refresh")
        assert locked_ref.status_code == 423


async def test_p1_7_and_p1_8_empty_draft_publish_dup_codes_and_csv_sanitization() -> None:
    pw = "SyntheticSec!2026"
    tenant_id, user_id, admin_email = await _setup_tenant_admin("critsec", pw)

    # Unit checks for CSV formula injection edge cases
    assert _safe_csv_cell("\t=1+1").startswith("'")
    assert _safe_csv_cell("  =CMD()").startswith("'")
    assert _safe_csv_cell("\r\n+SUM(A1)").startswith("'")
    assert _safe_csv_cell("正常临床摘要") == "正常临床摘要"

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        tok = await _login(client, admin_email, pw)
        study_id = (
            await client.post(
                "/api/v1/studies",
                headers={"Authorization": f"Bearer {tok}"},
                json={"code": f"CS-{uuid.uuid4().hex[:6]}", "name": "草稿校验测试"},
            )
        ).json()["id"]

        # Invalid clone_from_version_id fails 404 without leaving an orphan V-BAD draft
        bad_clone = await client.post(
            f"/api/v1/studies/{study_id}/criteria-versions",
            headers={"Authorization": f"Bearer {tok}"},
            json={"version_label": "V-BAD", "clone_from_version_id": str(uuid.uuid4())},
        )
        assert bad_clone.status_code == 404

        # Create empty draft V1.0 (reusing label shouldn't conflict with failed clone)
        draft_id = (
            await client.post(
                f"/api/v1/studies/{study_id}/criteria-versions",
                headers={"Authorization": f"Bearer {tok}"},
                json={"version_label": "V-BAD"},
            )
        ).json()["id"]

        # Publishing empty draft MUST fail with 422
        pub_empty = await client.post(
            f"/api/v1/studies/{study_id}/criteria-versions/{draft_id}/publish",
            headers={"Authorization": f"Bearer {tok}"},
        )
        assert pub_empty.status_code == 422

        # Duplicate criterion codes MUST fail with 422
        dup_codes = await client.put(
            f"/api/v1/studies/{study_id}/criteria-versions/{draft_id}/criteria",
            headers={"Authorization": f"Bearer {tok}"},
            json={
                "criteria": [
                    {
                        "code": "INC-1",
                        "criterion_type": "inclusion",
                        "sort_order": 1,
                        "text": "条件一",
                    },
                    {
                        "code": "INC-1",
                        "criterion_type": "inclusion",
                        "sort_order": 2,
                        "text": "条件二",
                    },
                ]
            },
        )
        assert dup_codes.status_code == 422

        # Record a synthetic audit log with leading whitespace formula and verify CSV neutralizes it
        async with AsyncSessionLocal() as db:
            await record_audit_event(
                db,
                tenant_id=tenant_id,
                study_id=uuid.UUID(study_id),
                actor_user_id=user_id,
                actor_name="管理员",
                actor_role="项目管理员",
                action_code="CSV_FORMULA_TEST",
                action_label="公式注入测试",
                target_label=" =HYPERLINK()",
                detail="\t=1+1",
            )
            await db.commit()

        csv_resp = await client.get(
            "/api/v1/audit/logs/export.csv",
            params={"keyword": "公式注入测试"},
            headers={"Authorization": f"Bearer {tok}"},
        )
        assert csv_resp.status_code == 200
        assert "' =HYPERLINK()" in csv_resp.text
        assert "'\t=1+1" in csv_resp.text
