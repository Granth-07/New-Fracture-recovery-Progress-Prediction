"""Operator CLI for administrator-controlled account provisioning."""

import argparse
import getpass
import hashlib
import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, or_, select

from app.core.config import get_settings
from app.core.db import build_engine, build_session_factory
from app.core.security import hash_password
from app.models.case import AuditEvent, WristCase, XrayScan
from app.models.plan import RehabilitationPrescription
from app.models.session import ExerciseSession
from app.models.user import User, UserSession
from app.schemas.auth import normalize_and_validate_email
from app.services.deletion import cleanup_expired_demo_workspaces, delete_case_with_files
from app.services.storage import ScanStorageError, resolve_safe_storage_path


def _provision_user(email: str, full_name: str, password: str, role: str) -> int:
    normalized_email = normalize_and_validate_email(email)
    if len(password) < 8:
        print("Error: Password must be at least 8 characters.", file=sys.stderr)
        return 1

    settings = get_settings()
    engine = build_engine(settings.database_url)
    session_factory = build_session_factory(engine)
    try:
        with session_factory() as db:
            existing = db.scalar(select(User).where(User.email == normalized_email))
            if existing is not None:
                print(
                    f"Error: User with email '{normalized_email}' already exists.",
                    file=sys.stderr,
                )
                return 1

            user = User(
                email=normalized_email,
                full_name=full_name.strip(),
                password_hash=hash_password(password),
                role=role,
                is_active=True,
            )
            db.add(user)
            db.flush()
            db.add(
                AuditEvent(
                    actor_user_id=None,
                    action=f"cli.create_{role}",
                    resource_type="user",
                    resource_id=user.id,
                )
            )
            db.commit()
            print(f"Created {role} account: id={user.id} email={user.email}")
            return 0
    finally:
        engine.dispose()


def _list_users() -> int:
    settings = get_settings()
    engine = build_engine(settings.database_url)
    session_factory = build_session_factory(engine)
    try:
        with session_factory() as db:
            users = db.scalars(select(User).order_by(User.created_at.asc())).all()
            if not users:
                print("No users found.")
                return 0
            for user in users:
                print(
                    f"{user.id} | {user.role:9s} | active={user.is_active} | "
                    f"{user.email} | {user.full_name}"
                )
            return 0
    finally:
        engine.dispose()


def _prune_expired_sessions(days: int | None) -> int:
    settings = get_settings()
    retention_days = days if days is not None else settings.retention_session_days
    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    engine = build_engine(settings.database_url)
    session_factory = build_session_factory(engine)
    try:
        with session_factory() as db:
            result = db.execute(
                delete(UserSession).where(
                    or_(
                        UserSession.expires_at < cutoff,
                        UserSession.revoked_at < cutoff,
                    )
                )
            )
            deleted = int(result.rowcount or 0)
            db.add(
                AuditEvent(
                    actor_user_id=None,
                    action=f"cli.prune_sessions:{deleted}",
                    resource_type="user_session",
                    resource_id=f"retention_days:{retention_days}",
                )
            )
            db.commit()
            print(
                f"Pruned {deleted} expired/revoked auth session token(s) "
                f"older than {retention_days} day(s) "
                "(clinical scans, sessions, and backups untouched)."
            )
            return 0
    finally:
        engine.dispose()


def _delete_case(case_id: str) -> int:
    settings = get_settings()
    engine = build_engine(settings.database_url)
    session_factory = build_session_factory(engine)
    try:
        with session_factory() as db:
            case = db.get(WristCase, case_id)
            if case is None:
                print(f"Error: Case '{case_id}' not found.", file=sys.stderr)
                return 1
            summary = delete_case_with_files(db, case, None, settings)
            print(
                f"Deleted case={case_id}: scans={summary.deleted_scans}, "
                f"sessions={summary.deleted_sessions}, removed_files={summary.removed_files}"
            )
            return 0
    finally:
        engine.dispose()


def _sha256_file(path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _verify_storage_consistency() -> int:
    settings = get_settings()
    engine = build_engine(settings.database_url)
    session_factory = build_session_factory(engine)
    errors: list[str] = []
    scan_count = 0
    session_seq_count = 0
    try:
        with session_factory() as db:
            scans = db.scalars(select(XrayScan)).all()
            for scan in scans:
                scan_count += 1
                try:
                    orig = resolve_safe_storage_path(settings.storage_root, scan.original_rel_path)
                    deriv = resolve_safe_storage_path(
                        settings.storage_root, scan.derivative_rel_path
                    )
                except ScanStorageError as exc:
                    errors.append(f"scan {scan.id}: unsafe path ({exc.message})")
                    continue
                if not orig.is_file():
                    errors.append(f"scan {scan.id}: missing original file {scan.original_rel_path}")
                elif _sha256_file(orig) != scan.sha256_hex:
                    errors.append(f"scan {scan.id}: original SHA-256 mismatch")
                if not deriv.is_file():
                    errors.append(
                        f"scan {scan.id}: missing derivative file {scan.derivative_rel_path}"
                    )

            sessions = db.scalars(
                select(ExerciseSession).where(ExerciseSession.sequence_rel_path.is_not(None))
            ).all()
            for sess in sessions:
                session_seq_count += 1
                rel = sess.sequence_rel_path or ""
                try:
                    seq_path = resolve_safe_storage_path(settings.storage_root, rel)
                except ScanStorageError as exc:
                    errors.append(f"session {sess.id}: unsafe sequence path ({exc.message})")
                    continue
                if not seq_path.is_file():
                    errors.append(f"session {sess.id}: missing sequence file {rel}")
                elif sess.sequence_sha256 and _sha256_file(seq_path) != sess.sequence_sha256:
                    errors.append(f"session {sess.id}: sequence SHA-256 mismatch")

            prescriptions = db.scalars(
                select(RehabilitationPrescription).where(
                    RehabilitationPrescription.document_rel_path.is_not(None)
                )
            ).all()
            rx_doc_count = 0
            for rx in prescriptions:
                rx_doc_count += 1
                rel = rx.document_rel_path or ""
                try:
                    rx_path = resolve_safe_storage_path(settings.storage_root, rel)
                except ScanStorageError as exc:
                    errors.append(f"prescription {rx.id}: unsafe path ({exc.message})")
                    continue
                if not rx_path.is_file():
                    errors.append(f"prescription {rx.id}: missing document file {rel}")
                elif rx.sha256_hex and _sha256_file(rx_path) != rx.sha256_hex:
                    errors.append(f"prescription {rx.id}: document SHA-256 mismatch")

        if errors:
            for err in errors:
                print(f"CONSISTENCY_ERROR: {err}", file=sys.stderr)
            return 1
        print(
            f"Storage consistency verified: {scan_count} scan(s), "
            f"{session_seq_count} session sequence file(s), "
            f"{rx_doc_count} prescription document(s) present and checksum-valid."
        )
        return 0
    finally:
        engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Wrist Rehab Admin & Operations CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    for cmd_name in ("create-admin", "create-clinician"):
        sub = subparsers.add_parser(cmd_name)
        sub.add_argument("--email", required=True)
        sub.add_argument("--full-name", required=True)
        sub.add_argument("--password", default=None)

    subparsers.add_parser("list-users")
    prune_sub = subparsers.add_parser(
        "prune-expired-sessions",
        help="Prune expired/revoked authentication session tokens only (never clinical data)",
    )
    prune_sub.add_argument("--days", type=int, default=None)

    del_case = subparsers.add_parser(
        "delete-case",
        help="Permanently delete a wrist case, dependent DB records, and private storage files",
    )
    del_case.add_argument("--case-id", required=True)

    subparsers.add_parser(
        "verify-storage-consistency",
        help="Verify every DB scan and session sequence matches stored files and SHA-256 digests",
    )
    subparsers.add_parser(
        "cleanup-expired-demos",
        help="Delete expired temporary demo accounts, cases, and private uploaded files",
    )

    args = parser.parse_args(argv)
    if args.command == "list-users":
        return _list_users()
    if args.command == "prune-expired-sessions":
        return _prune_expired_sessions(args.days)
    if args.command == "delete-case":
        return _delete_case(args.case_id)
    if args.command == "verify-storage-consistency":
        return _verify_storage_consistency()
    if args.command == "cleanup-expired-demos":
        settings = get_settings()
        engine = build_engine(settings.database_url)
        session_factory = build_session_factory(engine)
        try:
            with session_factory() as db:
                removed = cleanup_expired_demo_workspaces(db, settings)
                print(f"Removed {removed} expired temporary demo workspace(s).")
                return 0
        finally:
            engine.dispose()

    password = args.password or getpass.getpass("Password (min 8 chars): ")
    role = "admin" if args.command == "create-admin" else "clinician"
    return _provision_user(args.email, args.full_name, password, role)


if __name__ == "__main__":
    raise SystemExit(main())
