import uuid
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import APIRouter, Cookie, Depends, HTTPException, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit_event
from app.auth.deps import AuthContext, get_auth_context
from app.auth.models import RefreshToken, Tenant, User
from app.auth.security import (
    create_access_token,
    decode_access_token,
    generate_refresh_token,
    hash_refresh_token,
    verify_password,
)
from app.core.config import get_settings
from app.core.database import get_db
from app.projects.models import StudyMembership

router = APIRouter(prefix="/auth", tags=["auth"])
_optional_bearer = HTTPBearer(auto_error=False)

REFRESH_COOKIE_NAME = "cra_refresh_token"
MAX_FAILED_ATTEMPTS = 5
LOCKOUT_MINUTES = 15


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(..., min_length=1, max_length=128)


class MembershipOut(BaseModel):
    study_id: uuid.UUID
    site_id: uuid.UUID | None
    role: str
    unredacted_pii_view: bool


class UserProfileOut(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    tenant_name: str
    tenant_code: str = ""
    email: str
    full_name: str
    is_tenant_admin: bool
    role_label: str
    memberships: list[MembershipOut]


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserProfileOut


def _refresh_cookie_path() -> str:
    return f"{get_settings().api_prefix}/auth"


def _set_refresh_cookie(response: Response, raw_token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=raw_token,
        httponly=True,
        samesite="lax",
        secure=settings.app_env not in {"development", "test"},
        max_age=settings.jwt_refresh_token_expire_days * 86400,
        path=_refresh_cookie_path(),
    )


async def _build_profile(db: AsyncSession, auth: AuthContext) -> UserProfileOut:
    _ = db
    return UserProfileOut(
        id=auth.user.id,
        tenant_id=auth.tenant.id,
        tenant_name=auth.tenant.name,
        tenant_code=auth.tenant.code,
        email=auth.user.email,
        full_name=auth.user.full_name,
        is_tenant_admin=auth.user.is_tenant_admin,
        role_label=auth.primary_role_label(),
        memberships=[
            MembershipOut(
                study_id=m.study_id,
                site_id=m.site_id,
                role=m.role,
                unredacted_pii_view=m.unredacted_pii_view,
            )
            for m in auth.memberships
        ],
    )


@router.post("/login", response_model=TokenResponse)
async def login(
    payload: LoginRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    email_norm = payload.email.strip().lower()
    result = await db.execute(select(User).where(User.email == email_norm).with_for_update())
    user = result.scalar_one_or_none()

    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="登录邮箱或密码错误",
        )

    now = datetime.now(UTC)
    if user.locked_until is not None and user.locked_until > now:
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail="连续登录失败次数过多，账号已临时锁定 15 分钟",
        )

    if not verify_password(payload.password, user.password_hash):
        user.failed_login_attempts += 1
        if user.failed_login_attempts >= MAX_FAILED_ATTEMPTS:
            user.locked_until = now + timedelta(minutes=LOCKOUT_MINUTES)
        await record_audit_event(
            db,
            tenant_id=user.tenant_id,
            actor_user_id=user.id,
            actor_name=user.full_name,
            actor_role="未认证会话",
            action_code="AUTH_LOGIN_FAILED",
            action_label="登录认证失败",
            target_label=user.email,
            detail=f"密码校验未通过（累计失败 {user.failed_login_attempts} 次）",
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="登录邮箱或密码错误",
        )

    user.failed_login_attempts = 0
    user.locked_until = None

    raw_refresh, token_hash = generate_refresh_token()
    settings = get_settings()
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=token_hash,
            expires_at=now + timedelta(days=settings.jwt_refresh_token_expire_days),
        )
    )

    tenant = await db.get(Tenant, user.tenant_id)
    if tenant is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="所属租户不存在",
        )
    mem_result = await db.execute(
        select(StudyMembership).where(
            StudyMembership.user_id == user.id,
            StudyMembership.tenant_id == tenant.id,
        )
    )
    auth_ctx = AuthContext(user=user, tenant=tenant, memberships=list(mem_result.scalars().all()))

    await record_audit_event(
        db,
        tenant_id=tenant.id,
        actor_user_id=user.id,
        actor_name=user.full_name,
        actor_role=auth_ctx.primary_role_label(),
        action_code="AUTH_LOGIN_SUCCESS",
        action_label="租户账号登录",
        target_label=user.email,
        detail="密码验证通过，已签发受控会话令牌",
    )
    await db.commit()

    access_token, expires_in = create_access_token(user.id, tenant.id)
    _set_refresh_cookie(response, raw_refresh)
    return TokenResponse(
        access_token=access_token,
        expires_in=expires_in,
        user=await _build_profile(db, auth_ctx),
    )


@router.post("/refresh", response_model=TokenResponse)
async def refresh_session(
    response: Response,
    cra_refresh_token: str | None = Cookie(default=None),
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    if not cra_refresh_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="缺少刷新令牌，请重新登录",
        )
    digest = hash_refresh_token(cra_refresh_token)
    result = await db.execute(
        select(RefreshToken).where(RefreshToken.token_hash == digest).with_for_update()
    )
    stored = result.scalar_one_or_none()
    now = datetime.now(UTC)

    if stored is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="刷新令牌已失效，请重新登录",
        )

    if stored.revoked_at is not None:
        await db.execute(
            update(RefreshToken)
            .where(
                RefreshToken.user_id == stored.user_id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        replayed_user = await db.get(User, stored.user_id)
        if replayed_user is not None:
            await record_audit_event(
                db,
                tenant_id=replayed_user.tenant_id,
                actor_user_id=replayed_user.id,
                actor_name=replayed_user.full_name,
                actor_role="安全告警",
                action_code="AUTH_REFRESH_REUSE_DETECTED",
                action_label="检测到刷新令牌重放",
                target_label=replayed_user.email,
                detail="检测到已撤销刷新令牌被重放，已强制吊销该账号全部活动会话",
            )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="检测到异常令牌重放，全部会话已失效，请重新登录",
        )

    if stored.expires_at <= now:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="刷新令牌已过期，请重新登录",
        )

    user = await db.get(User, stored.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="账号不可用")

    if user.locked_until is not None and user.locked_until > now:
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail="账号已临时锁定，无法刷新会话",
        )

    stored.revoked_at = now
    new_raw, new_hash = generate_refresh_token()
    settings = get_settings()
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=new_hash,
            expires_at=now + timedelta(days=settings.jwt_refresh_token_expire_days),
        )
    )

    tenant = await db.get(Tenant, user.tenant_id)
    if tenant is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="所属租户不存在",
        )
    mem_result = await db.execute(
        select(StudyMembership).where(
            StudyMembership.user_id == user.id,
            StudyMembership.tenant_id == tenant.id,
        )
    )
    auth_ctx = AuthContext(user=user, tenant=tenant, memberships=list(mem_result.scalars().all()))
    await db.commit()

    access_token, expires_in = create_access_token(user.id, tenant.id)
    _set_refresh_cookie(response, new_raw)
    return TokenResponse(
        access_token=access_token,
        expires_in=expires_in,
        user=await _build_profile(db, auth_ctx),
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    response: Response,
    cra_refresh_token: str | None = Cookie(default=None),
    credentials: HTTPAuthorizationCredentials | None = Depends(_optional_bearer),
    db: AsyncSession = Depends(get_db),
) -> None:
    bearer_user_id: uuid.UUID | None = None
    if credentials is not None and credentials.credentials:
        try:
            payload = decode_access_token(credentials.credentials)
            bearer_user_id = uuid.UUID(str(payload["sub"]))
        except (jwt.PyJWTError, KeyError, ValueError):
            bearer_user_id = None

    actor_user_id: uuid.UUID | None = bearer_user_id
    if cra_refresh_token:
        digest = hash_refresh_token(cra_refresh_token)
        result = await db.execute(
            select(RefreshToken).where(RefreshToken.token_hash == digest).with_for_update()
        )
        stored = result.scalar_one_or_none()
        if stored is not None and (bearer_user_id is None or stored.user_id == bearer_user_id):
            if stored.revoked_at is None:
                stored.revoked_at = datetime.now(UTC)
            if actor_user_id is None:
                actor_user_id = stored.user_id

    if actor_user_id is not None:
        user = await db.get(User, actor_user_id)
        tenant = await db.get(Tenant, user.tenant_id) if user is not None else None
        if user is not None and tenant is not None:
            mem_result = await db.execute(
                select(StudyMembership).where(
                    StudyMembership.user_id == user.id,
                    StudyMembership.tenant_id == tenant.id,
                )
            )
            auth_ctx = AuthContext(
                user=user, tenant=tenant, memberships=list(mem_result.scalars().all())
            )
            await record_audit_event(
                db,
                tenant_id=tenant.id,
                actor_user_id=user.id,
                actor_name=user.full_name,
                actor_role=auth_ctx.primary_role_label(),
                action_code="AUTH_LOGOUT",
                action_label="退出工作台会话",
                target_label=user.email,
                detail="用户主动注销并撤销当前刷新令牌",
            )
    await db.commit()
    response.delete_cookie(REFRESH_COOKIE_NAME, path=_refresh_cookie_path())


@router.get("/me", response_model=UserProfileOut)
async def get_me(
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> UserProfileOut:
    return await _build_profile(db, auth)
