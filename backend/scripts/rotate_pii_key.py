#!/usr/bin/env python3
"""Offline PII vault key rotation script (dry-run by default; pass --apply to persist).

Usage:
    # Preview rotation and verify all existing rows decrypt cleanly (zero DB writes):
    cd backend && uv run python scripts/rotate_pii_key.py

    # Apply re-encryption to the active (or specified) key version:
    cd backend && uv run python scripts/rotate_pii_key.py --apply [--target-version 2]

    # Print configured key versions and their safe KCV fingerprints (never prints secrets):
    cd backend && uv run python scripts/rotate_pii_key.py --print-kcv
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

# Allow running directly as `python scripts/rotate_pii_key.py` from backend/
_BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

from sqlalchemy import select  # noqa: E402

from app.cases.models import ScreeningCase  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.database import AsyncSessionLocal, engine  # noqa: E402
from app.core.models_registry import register_all_models  # noqa: E402
from app.privacy.models import PiiVaultEntry  # noqa: E402
from app.privacy.vault import (  # noqa: E402
    PiiKeyMismatchError,
    PiiKeyring,
    decrypt_pii_mapping,
    encrypt_pii_mapping,
    get_pii_keyring,
    verify_key_check_values,
)


@dataclass(slots=True)
class RotationSummary:
    mode: Literal["dry-run", "apply"]
    target_version: int
    target_kcv: str
    scanned: int = 0
    already_at_target: int = 0
    would_rotate: int = 0
    rotated: int = 0
    failed: int = 0


async def rotate_pii_vault_entries(
    session_factory: Any = AsyncSessionLocal,
    *,
    keyring: PiiKeyring | None = None,
    target_version: int | None = None,
    apply: bool = False,
    batch_size: int = 100,
    entry_ids: Sequence[uuid.UUID] | None = None,
    case_ids: Sequence[uuid.UUID] | None = None,
) -> RotationSummary:
    """Re-encrypt pii_vault_entries to target_version. Defaults to non-mutating dry-run."""
    register_all_models()
    ring = keyring if keyring is not None else get_pii_keyring()
    resolved_target = target_version if target_version is not None else ring.active_version
    # Validate target version exists in keyring up front
    target_kcv = ring.key_check_value(resolved_target)

    summary = RotationSummary(
        mode="apply" if apply else "dry-run",
        target_version=resolved_target,
        target_kcv=target_kcv,
    )

    eff_batch = max(1, batch_size)
    last_id: uuid.UUID | None = None

    while True:
        async with session_factory() as db:
            id_stmt = (
                select(PiiVaultEntry.id, PiiVaultEntry.case_id)
                .order_by(PiiVaultEntry.id.asc())
                .limit(eff_batch)
            )
            if last_id is not None:
                id_stmt = id_stmt.where(PiiVaultEntry.id > last_id)
            if entry_ids is not None:
                id_stmt = id_stmt.where(PiiVaultEntry.id.in_(list(entry_ids)))
            if case_ids is not None:
                id_stmt = id_stmt.where(PiiVaultEntry.case_id.in_(list(case_ids)))

            batch_pairs = list((await db.execute(id_stmt)).all())
            if not batch_pairs:
                break

            batch_ids = [pair[0] for pair in batch_pairs]
            last_id = batch_ids[-1]

            if apply:
                # Follow global parent->child FOR UPDATE lock order (ScreeningCase -> PiiVaultEntry)
                # to prevent deadlocks and lost updates against concurrent worker/retention writes.
                batch_case_ids = sorted({pair[1] for pair in batch_pairs})
                await db.execute(
                    select(ScreeningCase.id)
                    .where(ScreeningCase.id.in_(batch_case_ids))
                    .order_by(ScreeningCase.id.asc())
                    .with_for_update()
                )
                row_stmt = (
                    select(PiiVaultEntry)
                    .where(PiiVaultEntry.id.in_(batch_ids))
                    .order_by(PiiVaultEntry.id.asc())
                    .with_for_update()
                )
            else:
                row_stmt = (
                    select(PiiVaultEntry)
                    .where(PiiVaultEntry.id.in_(batch_ids))
                    .order_by(PiiVaultEntry.id.asc())
                )

            rows = list((await db.execute(row_stmt)).scalars().all())

            mutated_in_batch = 0
            for row in rows:
                summary.scanned += 1
                if row.key_version == resolved_target:
                    summary.already_at_target += 1
                    continue

                try:
                    mapping = decrypt_pii_mapping(
                        row.ciphertext_b64,
                        row.nonce_b64,
                        tenant_id=row.tenant_id,
                        case_id=row.case_id,
                        key_version=row.key_version,
                        keyring=ring,
                    )
                    re_encrypted = encrypt_pii_mapping(
                        mapping,
                        tenant_id=row.tenant_id,
                        case_id=row.case_id,
                        key_version=resolved_target,
                        keyring=ring,
                    )
                    # Round-trip verify with target key before persisting
                    verified = decrypt_pii_mapping(
                        re_encrypted.ciphertext_b64,
                        re_encrypted.nonce_b64,
                        tenant_id=row.tenant_id,
                        case_id=row.case_id,
                        key_version=resolved_target,
                        keyring=ring,
                    )
                    if verified != mapping:
                        raise ValueError("Re-encrypted payload failed round-trip verification")
                except Exception as exc:
                    summary.failed += 1
                    print(
                        json.dumps(
                            {
                                "event": "rotate_entry_failed",
                                "entry_id": str(row.id),
                                "case_id": str(row.case_id),
                                "source_key_version": row.key_version,
                                "error_type": type(exc).__name__,
                            },
                            ensure_ascii=False,
                        ),
                        file=sys.stderr,
                    )
                    continue

                if apply:
                    row.ciphertext_b64 = re_encrypted.ciphertext_b64
                    row.nonce_b64 = re_encrypted.nonce_b64
                    row.key_version = re_encrypted.key_version
                    row.entity_count = re_encrypted.entity_count
                    mutated_in_batch += 1
                    summary.rotated += 1
                else:
                    summary.would_rotate += 1

            if apply and mutated_in_batch > 0:
                await db.commit()

    return summary


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Offline PII vault key rotation tool (dry-run by default; pass --apply to write)."
        )
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Persist re-encrypted ciphertexts and updated key_version to PostgreSQL.",
    )
    parser.add_argument(
        "--target-version",
        type=int,
        default=None,
        help="Target key_version to rotate to (defaults to active version in keyring).",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=100,
        help="Number of pii_vault_entries rows processed per batch (default: 100).",
    )
    parser.add_argument(
        "--case-id",
        action="append",
        default=None,
        help="Optional screening case UUID filter (can be repeated for canary rotation).",
    )
    parser.add_argument(
        "--print-kcv",
        action="store_true",
        help="Print configured key versions and their safe KCV fingerprints, then exit.",
    )
    return parser


async def _run_cli(args: argparse.Namespace) -> int:
    try:
        ring = get_pii_keyring()
        if args.print_kcv:
            kcvs = ring.all_key_check_values()
            print(
                json.dumps(
                    {
                        "active_key_version": ring.active_version,
                        "key_check_values": kcvs,
                        "env_value": ",".join(f"{v}:{kcv}" for v, kcv in kcvs.items()),
                    },
                    ensure_ascii=False,
                )
            )
            return 0

        # Always verify configured KCV fingerprints before running rotation (especially --apply)
        settings = get_settings()
        try:
            verify_key_check_values(ring, settings.pii_key_check_values)
        except PiiKeyMismatchError as exc:
            print(
                json.dumps(
                    {
                        "event": "kcv_verification_failed",
                        "error_type": type(exc).__name__,
                        "configured_kcvs": ring.all_key_check_values(),
                    },
                    ensure_ascii=False,
                ),
                file=sys.stderr,
            )
            return 2

        parsed_case_ids = [uuid.UUID(cid) for cid in args.case_id] if args.case_id else None
        summary = await rotate_pii_vault_entries(
            AsyncSessionLocal,
            keyring=ring,
            target_version=args.target_version,
            apply=bool(args.apply),
            batch_size=int(args.batch_size),
            case_ids=parsed_case_ids,
        )
        print(json.dumps(asdict(summary), ensure_ascii=False))
        return 1 if summary.failed > 0 else 0
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    return asyncio.run(_run_cli(args))


if __name__ == "__main__":
    raise SystemExit(main())
