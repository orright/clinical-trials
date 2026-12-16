import base64
import binascii
import hashlib
import hmac
import json
import logging
import os
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings, parse_pii_key_map
from app.core.database import AsyncSessionLocal, is_transient_db_error
from app.privacy.models import PiiVaultEntry

logger = logging.getLogger(__name__)

_KCV_CONTEXT = b"cra-ssistant-pii-kcv-v1"


class UnknownKeyVersionError(KeyError):
    """Raised when a PII vault row references a key_version absent from the configured keyring."""


class PiiKeyMismatchError(RuntimeError):
    """Raised on startup when configured PII keys fail KCV or existing-data verification."""


@dataclass(slots=True)
class EncryptedVaultPayload:
    ciphertext_b64: str
    nonce_b64: str
    key_version: int
    entity_count: int


def _derive_aes256_key(master_secret: str) -> bytes:
    """Derive a deterministic 256-bit AES key from a PII master secret via HKDF-SHA256."""
    raw = master_secret.encode("utf-8")
    try:
        decoded = base64.b64decode(master_secret, validate=True)
        if len(decoded) >= 32:
            raw = decoded
    except (binascii.Error, ValueError):
        pass

    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"cra-ssistant-pii-vault-v1",
        info=b"aes-256-gcm-pii-mapping",
    )
    return hkdf.derive(raw)


def compute_key_check_value(master_secret: str) -> str:
    """Compute a non-reversible 16-hex-char KCV fingerprint for a PII encryption key."""
    aes_key = _derive_aes256_key(master_secret)
    return hmac.new(aes_key, _KCV_CONTEXT, hashlib.sha256).hexdigest()[:16]


def parse_key_check_values(raw: str) -> dict[int, str]:
    """Parse PII_KEY_CHECK_VALUES ('1:<16hex>,2:<16hex>' or JSON object)."""
    parsed = parse_pii_key_map(raw)
    return {ver: val.strip().lower() for ver, val in parsed.items()}


@dataclass(frozen=True, slots=True)
class PiiKeyring:
    """Versioned keyring supporting seamless key rotation and multi-version decryption."""

    keys: dict[int, str]
    active_version: int

    def versions(self) -> list[int]:
        return sorted(self.keys.keys())

    def get_secret(self, version: int) -> str:
        secret = self.keys.get(version)
        if secret is None:
            raise UnknownKeyVersionError(
                f"PII encryption key_version={version} is not configured in keyring"
            )
        return secret

    def get_key_bytes(self, version: int) -> bytes:
        return _derive_aes256_key(self.get_secret(version))

    def key_check_value(self, version: int) -> str:
        return compute_key_check_value(self.get_secret(version))

    def all_key_check_values(self) -> dict[int, str]:
        return {ver: self.key_check_value(ver) for ver in self.versions()}


def build_pii_keyring(
    *,
    pii_encryption_keys: str = "",
    pii_encryption_key: str = "",
    active_version: int | None = None,
) -> PiiKeyring:
    """Build a PiiKeyring from PII_ENCRYPTION_KEYS with backward fallback to PII_ENCRYPTION_KEY."""
    keys = parse_pii_key_map(pii_encryption_keys)
    if not keys:
        fallback = pii_encryption_key.strip()
        if not fallback:
            raise ValueError("No PII encryption key configured")
        keys = {1: fallback}

    resolved_active = active_version if active_version is not None else max(keys.keys())
    if resolved_active not in keys:
        raise ValueError(
            f"Active PII key_version={resolved_active} is not present in configured keyring"
        )
    return PiiKeyring(keys=keys, active_version=resolved_active)


def get_pii_keyring() -> PiiKeyring:
    settings = get_settings()
    return build_pii_keyring(
        pii_encryption_keys=settings.pii_encryption_keys,
        pii_encryption_key=settings.pii_encryption_key,
        active_version=settings.pii_encryption_active_key_version,
    )


def verify_key_check_values(keyring: PiiKeyring, expected_kcvs_raw: str) -> None:
    """Verify configured keyring against expected KCV fingerprints; raise on any mismatch."""
    expected = parse_key_check_values(expected_kcvs_raw)
    if not expected:
        return

    mismatches: list[str] = []
    for version, expected_kcv in sorted(expected.items()):
        if version not in keyring.keys:
            mismatches.append(f"version={version}:missing_from_keyring")
            continue
        actual_kcv = keyring.key_check_value(version)
        if not hmac.compare_digest(actual_kcv, expected_kcv):
            mismatches.append(
                f"version={version}:kcv_mismatch(expected={expected_kcv},actual={actual_kcv})"
            )

    if mismatches:
        raise PiiKeyMismatchError(
            f"PII key check value verification failed: {', '.join(mismatches)}"
        )


def _build_aad(tenant_id: uuid.UUID, case_id: uuid.UUID) -> bytes:
    return f"tenant:{tenant_id}:case:{case_id}".encode("ascii")


def encrypt_pii_mapping(
    mapping: dict[str, str],
    *,
    tenant_id: uuid.UUID,
    case_id: uuid.UUID,
    master_secret: str | None = None,
    key_version: int | None = None,
    keyring: PiiKeyring | None = None,
) -> EncryptedVaultPayload:
    """Encrypt placeholder -> original PII mapping with AES-256-GCM (AAD: tenant_id:case_id)."""
    if master_secret is not None:
        version = key_version if key_version is not None else 1
        key = _derive_aes256_key(master_secret)
    else:
        ring = keyring if keyring is not None else get_pii_keyring()
        version = key_version if key_version is not None else ring.active_version
        key = ring.get_key_bytes(version)

    nonce = os.urandom(12)
    plaintext = json.dumps(mapping, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, _build_aad(tenant_id, case_id))
    return EncryptedVaultPayload(
        ciphertext_b64=base64.b64encode(ciphertext).decode("ascii"),
        nonce_b64=base64.b64encode(nonce).decode("ascii"),
        key_version=version,
        entity_count=len(mapping),
    )


def decrypt_pii_mapping(
    ciphertext_b64: str,
    nonce_b64: str,
    *,
    tenant_id: uuid.UUID,
    case_id: uuid.UUID,
    key_version: int = 1,
    master_secret: str | None = None,
    keyring: PiiKeyring | None = None,
) -> dict[str, str]:
    """Decrypt AES-256-GCM PII mapping by row key_version (raises InvalidTag on mismatch)."""
    if master_secret is not None:
        key = _derive_aes256_key(master_secret)
    else:
        ring = keyring if keyring is not None else get_pii_keyring()
        key = ring.get_key_bytes(key_version)

    ciphertext = base64.b64decode(ciphertext_b64)
    nonce = base64.b64decode(nonce_b64)
    plaintext = AESGCM(key).decrypt(nonce, ciphertext, _build_aad(tenant_id, case_id))
    loaded = json.loads(plaintext.decode("utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError("Decrypted PII vault payload is corrupted")
    return {str(k): str(v) for k, v in loaded.items()}


async def verify_pii_keyring_against_db(
    session: AsyncSession,
    keyring: PiiKeyring,
    *,
    sample_per_version: int = 3,
    strict: bool = True,
    entry_ids: Sequence[uuid.UUID] | None = None,
) -> list[str]:
    """Verify configured PII keyring can decrypt existing pii_vault_entries rows per key_version."""
    ver_stmt = select(PiiVaultEntry.key_version).distinct().order_by(PiiVaultEntry.key_version)
    if entry_ids is not None:
        ver_stmt = ver_stmt.where(PiiVaultEntry.id.in_(list(entry_ids)))
    versions = list((await session.execute(ver_stmt)).scalars().all())

    issues: list[str] = []
    for version in versions:
        if version not in keyring.keys:
            issues.append(f"missing_key_version:{version}")
            continue

        row_stmt = (
            select(PiiVaultEntry)
            .where(PiiVaultEntry.key_version == version)
            .order_by(PiiVaultEntry.updated_at.desc())
            .limit(max(1, sample_per_version))
        )
        if entry_ids is not None:
            row_stmt = row_stmt.where(PiiVaultEntry.id.in_(list(entry_ids)))
        sample_rows = list((await session.execute(row_stmt)).scalars().all())

        for row in sample_rows:
            try:
                decrypt_pii_mapping(
                    row.ciphertext_b64,
                    row.nonce_b64,
                    tenant_id=row.tenant_id,
                    case_id=row.case_id,
                    key_version=row.key_version,
                    keyring=keyring,
                )
            except (InvalidTag, UnknownKeyVersionError, ValueError):
                issues.append(f"decryption_mismatch:version={version}:case_id={row.case_id}")
                break

    if issues:
        log_fn = logger.error if strict else logger.warning
        log_fn(
            "PII encryption keyring does not match existing database vault entries",
            extra={
                "issues": issues,
                "configured_kcvs": keyring.all_key_check_values(),
                "strict": strict,
            },
        )
        if strict:
            raise PiiKeyMismatchError(
                f"PII keyring mismatch with existing database entries: {', '.join(issues)}"
            )
    return issues


async def verify_pii_keyring_on_startup(*, session_factory: Any = None) -> None:
    """Run startup KCV and DB vault verification honoring PII_KEY_STARTUP_CHECK_MODE."""
    settings = get_settings()
    keyring = get_pii_keyring()
    mode = settings.resolved_pii_key_startup_check_mode
    logger.info(
        "PII keyring initialized",
        extra={
            "active_key_version": keyring.active_version,
            "key_check_values": keyring.all_key_check_values(),
            "startup_check_mode": mode,
        },
    )

    if mode == "off":
        return

    try:
        verify_key_check_values(keyring, settings.pii_key_check_values)
    except PiiKeyMismatchError as exc:
        logger.error(
            "PII key check value (KCV) verification failed during startup",
            extra={
                "startup_check_mode": mode,
                "configured_kcvs": keyring.all_key_check_values(),
                "error_type": type(exc).__name__,
            },
        )
        if mode == "strict":
            raise

    factory = session_factory or AsyncSessionLocal
    try:
        async with factory() as session:
            await verify_pii_keyring_against_db(
                session,
                keyring,
                strict=(mode == "strict"),
            )
    except PiiKeyMismatchError:
        raise
    except Exception as exc:
        if is_transient_db_error(exc, include_timeout=True):
            logger.warning(
                "Skipped DB PII key verification during startup because database is unreachable",
                extra={"error_type": type(exc).__name__},
            )
            return
        logger.warning(
            "DB PII key startup verification could not complete",
            extra={"error_type": type(exc).__name__},
        )
