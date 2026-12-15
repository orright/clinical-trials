import base64
import json
import os
import uuid
from dataclasses import dataclass

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import get_settings


@dataclass(slots=True)
class EncryptedVaultPayload:
    ciphertext_b64: str
    nonce_b64: str
    key_version: int
    entity_count: int


def _derive_aes256_key(master_secret: str) -> bytes:
    """Derive a deterministic 256-bit AES key from PII_ENCRYPTION_KEY via HKDF-SHA256."""
    raw = master_secret.encode("utf-8")
    try:
        decoded = base64.b64decode(master_secret, validate=True)
        if len(decoded) >= 32:
            raw = decoded
    except Exception:
        pass

    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"cra-ssistant-pii-vault-v1",
        info=b"aes-256-gcm-pii-mapping",
    )
    return hkdf.derive(raw)


def _build_aad(tenant_id: uuid.UUID, case_id: uuid.UUID) -> bytes:
    return f"tenant:{tenant_id}:case:{case_id}".encode("ascii")


def encrypt_pii_mapping(
    mapping: dict[str, str],
    *,
    tenant_id: uuid.UUID,
    case_id: uuid.UUID,
    master_secret: str | None = None,
) -> EncryptedVaultPayload:
    """Encrypt placeholder -> original PII mapping with AES-256-GCM (AAD: tenant_id:case_id)."""
    secret = master_secret if master_secret is not None else get_settings().pii_encryption_key
    key = _derive_aes256_key(secret)
    nonce = os.urandom(12)
    plaintext = json.dumps(mapping, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, _build_aad(tenant_id, case_id))
    return EncryptedVaultPayload(
        ciphertext_b64=base64.b64encode(ciphertext).decode("ascii"),
        nonce_b64=base64.b64encode(nonce).decode("ascii"),
        key_version=1,
        entity_count=len(mapping),
    )


def decrypt_pii_mapping(
    ciphertext_b64: str,
    nonce_b64: str,
    *,
    tenant_id: uuid.UUID,
    case_id: uuid.UUID,
    master_secret: str | None = None,
) -> dict[str, str]:
    """Decrypt AES-256-GCM PII mapping. Raises InvalidTag if tampered or AAD mismatched."""
    secret = master_secret if master_secret is not None else get_settings().pii_encryption_key
    key = _derive_aes256_key(secret)
    ciphertext = base64.b64decode(ciphertext_b64)
    nonce = base64.b64decode(nonce_b64)
    plaintext = AESGCM(key).decrypt(nonce, ciphertext, _build_aad(tenant_id, case_id))
    loaded = json.loads(plaintext.decode("utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError("Decrypted PII vault payload is corrupted")
    return {str(k): str(v) for k, v in loaded.items()}
