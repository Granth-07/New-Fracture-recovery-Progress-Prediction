from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select

from alembic import command
from app.core.config import Settings
from app.core.security import hash_password
from app.main import create_app
from app.models.user import User, UserSession
from app.services.storage import ScanStorageError, resolve_safe_storage_path


def make_png_bytes(width: int = 128, height: int = 128) -> bytes:
    buf = BytesIO()
    img = Image.new("RGB", (width, height), color=(120, 140, 160))
    img.save(buf, format="PNG")
    return buf.getvalue()


def make_jpeg_bytes_with_exif(width: int = 128, height: int = 128) -> bytes:
    buf = BytesIO()
    img = Image.new("RGB", (width, height), color=(90, 110, 130))
    exif = Image.Exif()
    exif[0x010E] = "PATIENT_NAME_BURNED_EXIF"
    img.save(buf, format="JPEG", exif=exif.tobytes())
    return buf.getvalue()


def make_settings(tmp_path: Path, **overrides) -> Settings:
    db_path = tmp_path / "phase2.db"
    storage_path = tmp_path / "private_storage"
    defaults = {
        "APP_ENV": "development",
        "DATABASE_URL": f"sqlite:///{db_path.as_posix()}",
        "PRIVATE_STORAGE_DIR": str(storage_path),
        "MAX_SCAN_UPLOAD_BYTES": 2 * 1024 * 1024,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def migrate_db(settings: Settings) -> None:
    api_dir = Path(__file__).resolve().parents[1]
    alembic_cfg = Config(str(api_dir / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(api_dir / "alembic"))
    # Temporarily match Settings().database_url via env or direct sqlalchemy.url
    alembic_cfg.set_main_option("sqlalchemy.url", settings.database_url)
    import os

    prev = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = settings.database_url
    try:
        command.upgrade(alembic_cfg, "head")
    finally:
        if prev is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = prev


def seed_user(app, email: str, full_name: str, password: str, role: str) -> str:
    with app.state.db_session_factory() as db:
        user = User(
            email=email.lower(),
            full_name=full_name,
            password_hash=hash_password(password),
            role=role,
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return user.id


def test_public_registration_creates_patient_only_and_hashes_with_argon2id(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    migrate_db(settings)
    app = create_app(settings)

    with TestClient(app) as client:
        # Attempting to inject role is rejected
        bad = client.post(
            "/api/v1/auth/register",
            json={
                "email": "attacker@example.com",
                "full_name": "Attacker",
                "password": "Password123!",
                "role": "clinician",
            },
        )
        assert bad.status_code == 422

        ok = client.post(
            "/api/v1/auth/register",
            json={
                "email": "Patient1@Example.com",
                "full_name": "Patient One",
                "password": "StrongPassword1!",
            },
        )
        assert ok.status_code == 201
        data = ok.json()
        assert data["user"]["role"] == "patient"
        assert data["user"]["email"] == "patient1@example.com"
        assert data["csrf_token"]
        assert settings.session_cookie_name in client.cookies

        # Cannot access admin clinician provisioning
        forb = client.post(
            "/api/v1/admin/clinicians",
            headers={"X-CSRF-Token": data["csrf_token"]},
            json={
                "email": "fake_doc@example.com",
                "full_name": "Fake Doc",
                "password": "StrongPassword1!",
            },
        )
        assert forb.status_code == 403

    with app.state.db_session_factory() as db:
        user = db.scalar(select(User).where(User.email == "patient1@example.com"))
        assert user is not None
        assert user.password_hash.startswith("$argon2id$")


def test_admin_provisions_clinician_and_login_throttle_and_csrf(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, LOGIN_MAX_ATTEMPTS=2, LOGIN_WINDOW_SECONDS=60)
    migrate_db(settings)
    app = create_app(settings)
    seed_user(app, "admin@example.com", "Admin User", "AdminPass123!", "admin")

    with TestClient(app) as client:
        # Failed logins trigger throttle
        r1 = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@example.com", "password": "wrong1"},
        )
        assert r1.status_code == 401
        assert r1.json()["detail"] == "Invalid email or password."

        r2 = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@example.com", "password": "wrong2"},
        )
        assert r2.status_code == 401

        r3 = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@example.com", "password": "wrong3"},
        )
        assert r3.status_code == 429
        assert "Retry-After" in r3.headers

    # Reset client/app throttle and verify admin provisions clinician + CSRF check
    app2 = create_app(settings)
    with TestClient(app2) as admin_client:
        login_res = admin_client.post(
            "/api/v1/auth/login",
            json={"email": "admin@example.com", "password": "AdminPass123!"},
        )
        assert login_res.status_code == 200
        csrf = login_res.json()["csrf_token"]

        # Missing CSRF is blocked
        no_csrf = admin_client.post(
            "/api/v1/admin/clinicians",
            json={
                "email": "clinician1@example.com",
                "full_name": "Dr. Clinician One",
                "password": "ClinicianPass1!",
            },
        )
        assert no_csrf.status_code == 403

        # Valid CSRF creates clinician
        created = admin_client.post(
            "/api/v1/admin/clinicians",
            headers={"X-CSRF-Token": csrf},
            json={
                "email": "clinician1@example.com",
                "full_name": "Dr. Clinician One",
                "password": "ClinicianPass1!",
            },
        )
        assert created.status_code == 201
        assert created.json()["role"] == "clinician"

        # Logout revokes session
        logout_res = admin_client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
        assert logout_res.status_code == 200
        me_after = admin_client.get("/api/v1/auth/me")
        assert me_after.status_code == 401


def test_expired_session_is_rejected(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    migrate_db(settings)
    app = create_app(settings)

    with TestClient(app) as client:
        reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "exp@example.com",
                "full_name": "Expiry Patient",
                "password": "StrongPassword1!",
            },
        )
        assert reg.status_code == 201

        with app.state.db_session_factory() as db:
            sess = db.scalar(select(UserSession))
            assert sess is not None
            sess.expires_at = datetime.now(UTC) - timedelta(minutes=5)
            db.commit()

        me = client.get("/api/v1/auth/me")
        assert me.status_code == 401


def test_patient_upload_isolation_clinician_auth_and_restart_persistence(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    migrate_db(settings)
    app1 = create_app(settings)

    seed_user(app1, "admin@example.com", "Admin User", "AdminPass123!", "admin")
    clinician_a_id = seed_user(
        app1, "dr.a@example.com", "Dr. Assigned", "ClinicianPass1!", "clinician"
    )
    seed_user(app1, "dr.b@example.com", "Dr. Unassigned", "ClinicianPass2!", "clinician")

    with TestClient(app1) as patient1_client:
        reg1 = patient1_client.post(
            "/api/v1/auth/register",
            json={
                "email": "p1@example.com",
                "full_name": "Patient One",
                "password": "StrongPassword1!",
            },
        )
        assert reg1.status_code == 201
        p1_csrf = reg1.json()["csrf_token"]

        # Patient cannot self-assign a clinician during case creation
        self_assign_create = patient1_client.post(
            "/api/v1/cases",
            headers={"X-CSRF-Token": p1_csrf},
            json={
                "title": "Blocked Self Assign",
                "assigned_clinician_id": clinician_a_id,
            },
        )
        assert self_assign_create.status_code == 422

        # Create case leaving injury_date and affected_side unknown
        case_res = patient1_client.post(
            "/api/v1/cases",
            headers={"X-CSRF-Token": p1_csrf},
            json={
                "title": "Wrist Case Alpha",
                "affected_side": "unknown",
            },
        )
        assert case_res.status_code == 201
        case_data = case_res.json()
        case_id = case_data["id"]
        assert case_data["affected_side"] == "unknown"
        assert case_data["injury_date"] is None
        assert case_data["clinician_confirmed_diagnosis"] is None
        assert case_data["assigned_clinician"] is None

        # Patient cannot invoke clinician-review or assignment privileges
        forb_review = patient1_client.patch(
            f"/api/v1/cases/{case_id}/clinician-review",
            headers={"X-CSRF-Token": p1_csrf},
            json={"clinician_confirmed_diagnosis": "Self diagnosis"},
        )
        assert forb_review.status_code == 403

        forb_assign = patient1_client.post(
            f"/api/v1/cases/{case_id}/assignment",
            headers={"X-CSRF-Token": p1_csrf},
            json={"clinician_id": clinician_a_id},
        )
        assert forb_assign.status_code == 403
        assert patient1_client.get("/api/v1/clinicians").status_code == 403

        # Upload JPEG with EXIF and traversal filename; verify stored safely and reopened
        jpeg_bytes = make_jpeg_bytes_with_exif(160, 120)
        upload_res = patient1_client.post(
            f"/api/v1/cases/{case_id}/scans",
            headers={"X-CSRF-Token": p1_csrf},
            files={"file": ("../../clinic_xray.jpg", jpeg_bytes, "image/jpeg")},
            data={"notes": "Initial clinic X-ray"},
        )
        assert upload_res.status_code == 201
        scan_data = upload_res.json()
        scan_id = scan_data["id"]
        assert scan_data["analysis_status"] == "unavailable"
        assert scan_data["width_px"] == 160
        assert scan_data["height_px"] == 120
        assert ".." not in scan_data["original_filename"]

        # Patient reopens derivative & original
        deriv_res = patient1_client.get(scan_data["derivative_url"])
        assert deriv_res.status_code == 200
        assert deriv_res.headers["cache-control"] == "private, no-store"
        with Image.open(BytesIO(deriv_res.content)) as deriv_img:
            assert deriv_img.format == "PNG"
            assert len(deriv_img.getexif()) == 0
            assert b"PATIENT_NAME_BURNED_EXIF" not in deriv_res.content

        orig_res = patient1_client.get(scan_data["original_url"])
        assert orig_res.status_code == 200
        assert orig_res.content == jpeg_bytes

    # Administrator assigns Clinician A to Patient 1's case
    with TestClient(app1) as admin_client:
        admin_login = admin_client.post(
            "/api/v1/auth/login",
            json={"email": "admin@example.com", "password": "AdminPass123!"},
        )
        assert admin_login.status_code == 200
        admin_csrf = admin_login.json()["csrf_token"]
        assign_res = admin_client.post(
            f"/api/v1/cases/{case_id}/assignment",
            headers={"X-CSRF-Token": admin_csrf},
            json={"clinician_id": clinician_a_id},
        )
        assert assign_res.status_code == 200
        assert assign_res.json()["assigned_clinician"]["id"] == clinician_a_id
        # Admin still cannot download patient scan bytes directly
        assert admin_client.get(f"/api/v1/scans/{scan_id}/file").status_code == 403

    # Another patient cannot access case or scan by guessing ID
    with TestClient(app1) as patient2_client:
        reg2 = patient2_client.post(
            "/api/v1/auth/register",
            json={
                "email": "p2@example.com",
                "full_name": "Patient Two",
                "password": "StrongPassword2!",
            },
        )
        assert reg2.status_code == 201
        p2_csrf = reg2.json()["csrf_token"]

        assert patient2_client.get(f"/api/v1/cases/{case_id}").status_code == 403
        assert patient2_client.get(f"/api/v1/scans/{scan_id}/file").status_code == 403
        assert (
            patient2_client.post(
                f"/api/v1/cases/{case_id}/scans",
                headers={"X-CSRF-Token": p2_csrf},
                files={"file": ("x.png", make_png_bytes(), "image/png")},
            ).status_code
            == 403
        )

    # Unauthenticated access is denied
    with TestClient(app1) as anon_client:
        assert anon_client.get(f"/api/v1/scans/{scan_id}/file").status_code == 401
        assert anon_client.get(f"/api/v1/cases/{case_id}").status_code == 401

    # Unassigned clinician cannot view or review the case
    with TestClient(app1) as clin_b_client:
        login_b = clin_b_client.post(
            "/api/v1/auth/login",
            json={"email": "dr.b@example.com", "password": "ClinicianPass2!"},
        )
        assert login_b.status_code == 200
        b_csrf = login_b.json()["csrf_token"]
        assert clin_b_client.get("/api/v1/cases").json() == []
        assert clin_b_client.get(f"/api/v1/cases/{case_id}").status_code == 403
        assert clin_b_client.get(f"/api/v1/scans/{scan_id}/file").status_code == 403
        assert (
            clin_b_client.patch(
                f"/api/v1/cases/{case_id}/clinician-review",
                headers={"X-CSRF-Token": b_csrf},
                json={"clinician_confirmed_diagnosis": "Unauthorized"},
            ).status_code
            == 403
        )

    # Assigned clinician CAN view case/scan and confirm diagnosis + restrictions
    with TestClient(app1) as clin_a_client:
        login_a = clin_a_client.post(
            "/api/v1/auth/login",
            json={"email": "dr.a@example.com", "password": "ClinicianPass1!"},
        )
        assert login_a.status_code == 200
        a_csrf = login_a.json()["csrf_token"]
        assert len(clin_a_client.get("/api/v1/cases").json()) == 1
        assert clin_a_client.get(f"/api/v1/scans/{scan_id}/file").status_code == 200

        review_res = clin_a_client.patch(
            f"/api/v1/cases/{case_id}/clinician-review",
            headers={"X-CSRF-Token": a_csrf},
            json={
                "affected_side": "right",
                "clinician_confirmed_diagnosis": "Distal radius fracture (clinician confirmed)",
                "treatment_immobilization": "Volar splint",
                "restrictions": "No heavy lifting; active ROM within comfort",
            },
        )
        assert review_res.status_code == 200
        assert (
            review_res.json()["clinician_confirmed_diagnosis"]
            == "Distal radius fracture (clinician confirmed)"
        )

    # Simulate application restart with fresh FastAPI instance pointing at same DB & storage
    app2 = create_app(settings)
    with TestClient(app2) as restarted_client:
        login_again = restarted_client.post(
            "/api/v1/auth/login",
            json={"email": "p1@example.com", "password": "StrongPassword1!"},
        )
        assert login_again.status_code == 200
        persisted_case = restarted_client.get(f"/api/v1/cases/{case_id}")
        assert persisted_case.status_code == 200
        body = persisted_case.json()
        assert body["affected_side"] == "right"
        assert (
            body["clinician_confirmed_diagnosis"]
            == "Distal radius fracture (clinician confirmed)"
        )
        assert body["restrictions"] == "No heavy lifting; active ROM within comfort"
        assert len(body["scans"]) == 1
        reopened_img = restarted_client.get(body["scans"][0]["derivative_url"])
        assert reopened_img.status_code == 200


def test_invalid_dicom_misleading_and_oversized_uploads_rejected(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, MAX_SCAN_UPLOAD_BYTES=4096)
    migrate_db(settings)
    app = create_app(settings)

    with TestClient(app) as client:
        reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "uploadcheck@example.com",
                "full_name": "Upload Checker",
                "password": "StrongPassword1!",
            },
        )
        csrf = reg.json()["csrf_token"]
        case_id = client.post(
            "/api/v1/cases",
            headers={"X-CSRF-Token": csrf},
            json={"title": "Upload Validation Case"},
        ).json()["id"]

        # 1. Corrupt non-image with .jpg extension
        bad_img = client.post(
            f"/api/v1/cases/{case_id}/scans",
            headers={"X-CSRF-Token": csrf},
            files={"file": ("fake.jpg", b"not-a-real-jpeg-image", "image/jpeg")},
        )
        assert bad_img.status_code == 400

        # 2. PNG content disguised with .jpg extension
        png_bytes = make_png_bytes(96, 96)
        mismatch = client.post(
            f"/api/v1/cases/{case_id}/scans",
            headers={"X-CSRF-Token": csrf},
            files={"file": ("disguised.jpg", png_bytes, "image/jpeg")},
        )
        assert mismatch.status_code == 400
        assert "does not match" in mismatch.json()["detail"]

        # 3. DICOM file rejected clearly
        dicom_bytes = (b"\x00" * 128) + b"DICM" + (b"\x00" * 32)
        dicom_res = client.post(
            f"/api/v1/cases/{case_id}/scans",
            headers={"X-CSRF-Token": csrf},
            files={"file": ("wrist.dcm", dicom_bytes, "application/dicom")},
        )
        assert dicom_res.status_code == 415
        assert "DICOM" in dicom_res.json()["detail"]

        # 4. Oversized file rejected
        oversized = b"\x89PNG\r\n\x1a\n" + (b"0" * 5000)
        big_res = client.post(
            f"/api/v1/cases/{case_id}/scans",
            headers={"X-CSRF-Token": csrf},
            files={"file": ("huge.png", oversized, "image/png")},
        )
        assert big_res.status_code == 413

        # 5. Image below minimum dimension rejected
        tiny_png = make_png_bytes(16, 16)
        tiny_res = client.post(
            f"/api/v1/cases/{case_id}/scans",
            headers={"X-CSRF-Token": csrf},
            files={"file": ("tiny.png", tiny_png, "image/png")},
        )
        assert tiny_res.status_code == 400


def test_storage_path_traversal_guard(tmp_path: Path) -> None:
    with pytest.raises(ScanStorageError, match="escapes"):
        resolve_safe_storage_path(tmp_path, "../outside.png")
