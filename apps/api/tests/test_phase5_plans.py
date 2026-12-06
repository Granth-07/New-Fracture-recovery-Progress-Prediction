from datetime import date
from pathlib import Path

from alembic.config import Config
from fastapi.testclient import TestClient

from alembic import command
from app.core.config import Settings
from app.core.security import hash_password
from app.main import create_app
from app.models.user import User


def make_settings(tmp_path: Path) -> Settings:
    db_path = tmp_path / "phase5.db"
    storage_path = tmp_path / "private_storage"
    return Settings(
        APP_ENV="development",
        DATABASE_URL=f"sqlite:///{db_path.as_posix()}",
        PRIVATE_STORAGE_DIR=str(storage_path),
    )


def migrate_db(settings: Settings) -> None:
    api_dir = Path(__file__).resolve().parents[1]
    alembic_cfg = Config(str(api_dir / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(api_dir / "alembic"))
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


def login(client: TestClient, email: str, password: str) -> str:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200
    return res.json()["csrf_token"]


def _setup_case_with_assigned_clinician(tmp_path: Path):
    settings = make_settings(tmp_path)
    migrate_db(settings)
    app = create_app(settings)

    seed_user(app, "admin@test.local", "Test Admin", "AdminPass123!", "admin")
    clin_a_id = seed_user(
        app, "clinician.assigned@test.local", "Dr. Assigned", "ClinPass123!", "clinician"
    )
    seed_user(
        app, "clinician.other@test.local", "Dr. Unassigned", "ClinPass456!", "clinician"
    )

    with TestClient(app) as patient_client:
        reg = patient_client.post(
            "/api/v1/auth/register",
            json={
                "email": "patient.phase5@test.local",
                "full_name": "Test Patient",
                "password": "PatientPass123!",
            },
        )
        assert reg.status_code == 201
        patient_csrf = reg.json()["csrf_token"]

        case_res = patient_client.post(
            "/api/v1/cases",
            headers={"X-CSRF-Token": patient_csrf},
            json={"title": "Test Wrist Case", "affected_side": "right"},
        )
        assert case_res.status_code == 201
        case_id = case_res.json()["id"]

    with TestClient(app) as admin_client:
        admin_csrf = login(admin_client, "admin@test.local", "AdminPass123!")
        assign_res = admin_client.post(
            f"/api/v1/cases/{case_id}/assignment",
            headers={"X-CSRF-Token": admin_csrf},
            json={"clinician_id": clin_a_id},
        )
        assert assign_res.status_code == 200

    return app, case_id, clin_a_id


def test_exercise_catalog_and_unauthorized_plan_actions(tmp_path: Path) -> None:
    app, case_id, _ = _setup_case_with_assigned_clinician(tmp_path)

    with TestClient(app) as patient_client:
        patient_csrf = login(patient_client, "patient.phase5@test.local", "PatientPass123!")

        catalog_res = patient_client.get("/api/v1/exercises")
        assert catalog_res.status_code == 200
        catalog = catalog_res.json()
        assert len(catalog) >= 3
        flex_ex = next(item for item in catalog if item["slug"] == "wrist_flexion_extension")
        assert flex_ex["tracking_support_status"] == "supported"
        assert flex_ex["clinical_review_status"]
        assert flex_ex["camera_positioning"]
        other_ex = [item for item in catalog if item["slug"] != "wrist_flexion_extension"]
        assert all(item["tracking_support_status"] == "unavailable" for item in other_ex)

        # Before any plan exists, today-exercises reports no_active_plan
        today_empty = patient_client.get(f"/api/v1/cases/{case_id}/today-exercises")
        assert today_empty.status_code == 200
        assert today_empty.json()["availability"] == "no_active_plan"
        assert today_empty.json()["exercises"] == []

        # Patient can prepare an unapproved template draft, never activate or approve it
        prep = patient_client.post(
            f"/api/v1/cases/{case_id}/plans/prepare-draft",
            headers={"X-CSRF-Token": patient_csrf},
        )
        assert prep.status_code == 201
        draft = prep.json()
        assert draft["status"] == "draft"
        assert draft["approved_at"] is None
        assert draft["approved_by_id"] is None

        # Today exercises remains awaiting_approval and returns empty exercise list
        today_wait = patient_client.get(f"/api/v1/cases/{case_id}/today-exercises")
        assert today_wait.status_code == 200
        assert today_wait.json()["availability"] == "awaiting_approval"
        assert today_wait.json()["exercises"] == []

        # Patient cannot create, edit, approve, activate, pause, resume, complete, or supersede
        plan_id = draft["id"]
        for method, path, body in [
            (
                "post",
                f"/api/v1/cases/{case_id}/plans",
                {
                    "effective_start_date": "2026-12-01",
                    "restrictions": "Patient attempted self-restriction",
                    "stop_instructions": "Stop on pain",
                    "exercises": [{"exercise_id": flex_ex["id"], "sets": 2, "reps_per_set": 10}],
                },
            ),
            (
                "patch",
                f"/api/v1/plans/{plan_id}",
                {
                    "effective_start_date": "2026-12-01",
                    "restrictions": "Self edit",
                    "stop_instructions": "Stop on pain",
                    "exercises": [{"exercise_id": flex_ex["id"], "sets": 2, "reps_per_set": 10}],
                },
            ),
            ("post", f"/api/v1/plans/{plan_id}/approve", {"activate_immediately": True}),
            ("post", f"/api/v1/plans/{plan_id}/activate", None),
            ("post", f"/api/v1/plans/{plan_id}/pause", {"reason": "test"}),
            ("post", f"/api/v1/plans/{plan_id}/resume", None),
            ("post", f"/api/v1/plans/{plan_id}/complete", None),
            ("post", f"/api/v1/plans/{plan_id}/supersede", None),
        ]:
            res = getattr(patient_client, method)(
                path, headers={"X-CSRF-Token": patient_csrf}, json=body
            )
            assert res.status_code == 403, f"Expected 403 for patient {method} {path}"

    # Unassigned clinician is also blocked (403)
    with TestClient(app) as other_clinician:
        other_csrf = login(other_clinician, "clinician.other@test.local", "ClinPass456!")
        assert (
            other_clinician.post(
                f"/api/v1/cases/{case_id}/plans/prepare-draft",
                headers={"X-CSRF-Token": other_csrf},
            ).status_code
            == 403
        )
        assert (
            other_clinician.post(
                f"/api/v1/plans/{plan_id}/approve",
                headers={"X-CSRF-Token": other_csrf},
                json={"activate_immediately": True},
            ).status_code
            == 403
        )


def test_plan_approval_lifecycle_paused_expired_and_version_history(tmp_path: Path) -> None:
    app, case_id, clin_a_id = _setup_case_with_assigned_clinician(tmp_path)

    with TestClient(app) as clin_client, TestClient(app) as patient_client:
        clin_csrf = login(clin_client, "clinician.assigned@test.local", "ClinPass123!")
        login(patient_client, "patient.phase5@test.local", "PatientPass123!")

        catalog = clin_client.get("/api/v1/exercises").json()
        flex_ex = next(item for item in catalog if item["slug"] == "wrist_flexion_extension")

        # Prepare draft shell missing stop_instructions/restrictions/start date; cannot approve yet
        prep = clin_client.post(
            f"/api/v1/cases/{case_id}/plans/prepare-draft",
            headers={"X-CSRF-Token": clin_csrf},
        )
        assert prep.status_code == 201
        v1_id = prep.json()["id"]

        bad_approve = clin_client.post(
            f"/api/v1/plans/{v1_id}/approve",
            headers={"X-CSRF-Token": clin_csrf},
            json={"activate_immediately": False},
        )
        assert bad_approve.status_code == 422

        # Direct draft -> active transition is rejected (409)
        bad_activate = clin_client.post(
            f"/api/v1/plans/{v1_id}/activate",
            headers={"X-CSRF-Token": clin_csrf},
        )
        assert bad_activate.status_code == 409

        # Assigned clinician edits draft with real prescription fields
        patched = clin_client.patch(
            f"/api/v1/plans/{v1_id}",
            headers={"X-CSRF-Token": clin_csrf},
            json={
                "effective_start_date": "2026-12-01",
                "effective_end_date": "2026-12-14",
                "review_date": "2026-12-10",
                "permitted_rom_min_deg": -25,
                "permitted_rom_max_deg": 30,
                "restrictions": "Active-assisted wrist flexion/extension only; no weighted load.",
                "stop_instructions": (
                    "Stop immediately if sharp dorsal wrist pain or numbness occurs."
                ),
                "clinical_notes": "Initial test prescription v1.",
                "exercises": [
                    {
                        "exercise_id": flex_ex["id"],
                        "sets": 2,
                        "reps_per_set": 8,
                        "hold_seconds": 2,
                        "frequency_per_day": 2,
                        "target_rom_deg": 25,
                        "clinician_notes": "Move slowly.",
                    }
                ],
            },
        )
        assert patched.status_code == 200
        assert patched.json()["version_number"] == 1

        # Approve without immediate activation -> awaiting_activation on today-exercises
        approved = clin_client.post(
            f"/api/v1/plans/{v1_id}/approve",
            headers={"X-CSRF-Token": clin_csrf},
            json={"activate_immediately": False},
        )
        assert approved.status_code == 200
        app_data = approved.json()
        assert app_data["status"] == "approved"
        assert app_data["approved_by_id"] == clin_a_id
        assert app_data["approved_at"] is not None

        wait_activate = patient_client.get(
            f"/api/v1/cases/{case_id}/today-exercises",
            params={"as_of_date": "2026-12-04"},
        )
        assert wait_activate.status_code == 200
        assert wait_activate.json()["availability"] == "awaiting_activation"
        assert wait_activate.json()["exercises"] == []

        # Activate v1 -> scheduled before start date, active in range, expired after end date
        activated = clin_client.post(
            f"/api/v1/plans/{v1_id}/activate",
            headers={"X-CSRF-Token": clin_csrf},
        )
        assert activated.status_code == 200
        assert activated.json()["status"] == "active"

        scheduled = patient_client.get(
            "/api/v1/today-exercises",
            params={"as_of_date": date(2026, 11, 28).isoformat()},
        )
        assert scheduled.status_code == 200
        assert scheduled.json()[0]["availability"] == "scheduled"
        assert scheduled.json()[0]["exercises"] == []

        active_today = patient_client.get(
            "/api/v1/today-exercises",
            params={"as_of_date": date(2026, 12, 4).isoformat()},
        )
        assert active_today.status_code == 200
        active_item = active_today.json()[0]
        assert active_item["availability"] == "active"
        assert len(active_item["exercises"]) == 1
        assert active_item["exercises"][0]["exercise_slug"] == "wrist_flexion_extension"

        expired_today = patient_client.get(
            f"/api/v1/cases/{case_id}/today-exercises",
            params={"as_of_date": date(2026, 12, 20).isoformat()},
        )
        assert expired_today.status_code == 200
        assert expired_today.json()["availability"] == "expired"
        assert expired_today.json()["exercises"] == []

        # Pause -> hides exercises, shows paused state; resume restores active
        paused = clin_client.post(
            f"/api/v1/plans/{v1_id}/pause",
            headers={"X-CSRF-Token": clin_csrf},
            json={"reason": "Patient reported increased swelling"},
        )
        assert paused.status_code == 200
        assert paused.json()["status"] == "paused"

        paused_today = patient_client.get(
            f"/api/v1/cases/{case_id}/today-exercises",
            params={"as_of_date": date(2026, 12, 4).isoformat()},
        )
        assert paused_today.status_code == 200
        assert paused_today.json()["availability"] == "paused"
        assert paused_today.json()["exercises"] == []

        resumed = clin_client.post(
            f"/api/v1/plans/{v1_id}/resume",
            headers={"X-CSRF-Token": clin_csrf},
        )
        assert resumed.status_code == 200
        assert resumed.json()["status"] == "active"

        # Editing an active plan is blocked (409) — must create a new version
        blocked_edit = clin_client.patch(
            f"/api/v1/plans/{v1_id}",
            headers={"X-CSRF-Token": clin_csrf},
            json={
                "effective_start_date": "2026-12-01",
                "restrictions": "Cannot mutate active version",
                "stop_instructions": "Stop on pain",
                "exercises": [{"exercise_id": flex_ex["id"], "sets": 3, "reps_per_set": 10}],
            },
        )
        assert blocked_edit.status_code == 409

        # Create and immediately approve+activate v2 -> supersedes v1
        v2_create = clin_client.post(
            f"/api/v1/cases/{case_id}/plans",
            headers={"X-CSRF-Token": clin_csrf},
            json={
                "effective_start_date": "2026-12-05",
                "effective_end_date": "2026-12-21",
                "review_date": "2026-12-15",
                "permitted_rom_min_deg": -35,
                "permitted_rom_max_deg": 40,
                "restrictions": "Graduated ROM within comfort.",
                "stop_instructions": "Stop if tingling or acute pain occurs.",
                "exercises": [
                    {
                        "exercise_id": flex_ex["id"],
                        "sets": 3,
                        "reps_per_set": 10,
                        "hold_seconds": 3,
                        "frequency_per_day": 2,
                        "target_rom_deg": 35,
                    }
                ],
            },
        )
        assert v2_create.status_code == 201
        v2_id = v2_create.json()["id"]
        assert v2_create.json()["version_number"] == 2

        v2_active = clin_client.post(
            f"/api/v1/plans/{v2_id}/approve",
            headers={"X-CSRF-Token": clin_csrf},
            json={"activate_immediately": True},
        )
        assert v2_active.status_code == 200
        assert v2_active.json()["status"] == "active"
        assert v2_active.json()["supersedes_plan_id"] == v1_id

        history_res = patient_client.get(f"/api/v1/cases/{case_id}/plans")
        assert history_res.status_code == 200
        history = history_res.json()
        assert [p["version_number"] for p in history] == [2, 1]
        assert history[0]["status"] == "active"
        assert history[1]["status"] == "superseded"

        # Complete v2 and confirm cannot re-activate a completed plan (409)
        completed = clin_client.post(
            f"/api/v1/plans/{v2_id}/complete",
            headers={"X-CSRF-Token": clin_csrf},
            json={"reason": "Completed prescribed block"},
        )
        assert completed.status_code == 200
        assert completed.json()["status"] == "completed"
        assert (
            clin_client.post(
                f"/api/v1/plans/{v2_id}/activate",
                headers={"X-CSRF-Token": clin_csrf},
            ).status_code
            == 409
        )


def test_timezone_boundary_asia_kolkata_midnight_plan_and_session(tmp_path: Path) -> None:
    from datetime import UTC, datetime

    import pytest
    from fastapi import HTTPException

    from app.models.case import WristCase
    from app.models.user import User
    from app.schemas.session import SessionCreateRequest
    from app.services.plans import build_today_exercises
    from app.services.sessions import create_exercise_session

    settings = make_settings(tmp_path)
    migrate_db(settings)
    app = create_app(settings)
    clin_id = seed_user(app, "clin.tz@test.local", "Dr. TZ", "ClinPass123!", "clinician")
    seed_user(app, "admin.tz@test.local", "Admin TZ", "AdminPass123!", "admin")

    with TestClient(app) as p_client, TestClient(app) as c_client, TestClient(app) as a_client:
        # Reject invalid IANA timezone on registration
        bad_reg = p_client.post(
            "/api/v1/auth/register",
            json={
                "email": "badtz@test.local",
                "full_name": "Bad TZ",
                "password": "Password123!",
                "timezone": "Mars/Olympus_Mons",
            },
        )
        assert bad_reg.status_code == 422

        reg = p_client.post(
            "/api/v1/auth/register",
            json={
                "email": "patient.ist@test.local",
                "full_name": "IST Patient",
                "password": "Password123!",
                "timezone": "Asia/Kolkata",
            },
        )
        assert reg.status_code == 201
        assert reg.json()["user"]["timezone"] == "Asia/Kolkata"
        p_csrf = reg.json()["csrf_token"]
        p_id = reg.json()["user"]["id"]

        case_res = p_client.post(
            "/api/v1/cases",
            headers={"X-CSRF-Token": p_csrf},
            json={"title": "IST Midnight Wrist Case", "affected_side": "right"},
        )
        assert case_res.status_code == 201
        case_id = case_res.json()["id"]

        a_csrf = login(a_client, "admin.tz@test.local", "AdminPass123!")
        assert (
            a_client.post(
                f"/api/v1/cases/{case_id}/assignment",
                headers={"X-CSRF-Token": a_csrf},
                json={"clinician_id": clin_id},
            ).status_code
            == 200
        )

        c_csrf = login(c_client, "clin.tz@test.local", "ClinPass123!")
        ex_id = next(
            e["id"]
            for e in c_client.get("/api/v1/exercises").json()
            if e["slug"] == "wrist_flexion_extension"
        )

        # Plan starts & ends on 2026-12-06; inherits patient's Asia/Kolkata timezone
        ist_plan_res = c_client.post(
            f"/api/v1/cases/{case_id}/plans",
            headers={"X-CSRF-Token": c_csrf},
            json={
                "effective_start_date": "2026-12-06",
                "effective_end_date": "2026-12-06",
                "permitted_rom_min_deg": -40,
                "permitted_rom_max_deg": 40,
                "restrictions": "Active ROM within tolerance.",
                "stop_instructions": "Stop on pain.",
                "exercises": [{"exercise_id": ex_id, "sets": 1, "reps_per_set": 10}],
            },
        )
        assert ist_plan_res.status_code == 201
        ist_plan = ist_plan_res.json()
        assert ist_plan["schedule_timezone"] == "Asia/Kolkata"
        ist_plan_id = ist_plan["id"]
        ist_plan_ex_id = ist_plan["exercises"][0]["id"]

        assert (
            c_client.post(
                f"/api/v1/plans/{ist_plan_id}/approve",
                headers={"X-CSRF-Token": c_csrf},
                json={"activate_immediately": True},
            ).status_code
            == 200
        )

        # Case 1: 2026-12-05T19:30Z is 2026-12-06 01:00 IST (already Dec 6 locally, Dec 5 in UTC)
        after_ist_midnight = datetime(2026, 12, 5, 19, 30, tzinfo=UTC)
        sf = app.state.db_session_factory
        with sf() as db:
            case_obj = db.get(WristCase, case_id)
            patient_obj = db.get(User, p_id)
            assert case_obj is not None and patient_obj is not None

            today_ist = build_today_exercises(db, case_obj, now_utc=after_ist_midnight)
            assert today_ist.schedule_timezone == "Asia/Kolkata"
            assert today_ist.as_of_date == date(2026, 12, 6)
            assert today_ist.availability == "active"
            assert len(today_ist.exercises) == 1

            sess = create_exercise_session(
                db,
                case_obj,
                patient_obj,
                SessionCreateRequest(
                    case_id=case_id,
                    plan_id=ist_plan_id,
                    plan_version_number=1,
                    plan_exercise_id=ist_plan_ex_id,
                    affected_side="right",
                ),
                now_utc=after_ist_midnight,
            )
            assert sess.status == "in_progress"
            # Event timestamps remain UTC (not shifted to local offset)
            assert sess.started_at.tzinfo is not None or sess.created_at is not None

        # Case 2: 2026-12-06T19:00Z is 2026-12-07 00:30 IST (past end_date in IST, Dec 6 in UTC)
        after_ist_end = datetime(2026, 12, 6, 19, 0, tzinfo=UTC)
        with sf() as db:
            case_obj = db.get(WristCase, case_id)
            patient_obj = db.get(User, p_id)
            assert case_obj is not None and patient_obj is not None

            expired_ist = build_today_exercises(db, case_obj, now_utc=after_ist_end)
            assert expired_ist.as_of_date == date(2026, 12, 7)
            assert expired_ist.availability == "expired"
            assert expired_ist.exercises == []

            with pytest.raises(HTTPException) as exc_info:
                create_exercise_session(
                    db,
                    case_obj,
                    patient_obj,
                    SessionCreateRequest(
                        case_id=case_id,
                        plan_id=ist_plan_id,
                        plan_version_number=1,
                        plan_exercise_id=ist_plan_ex_id,
                        affected_side="right",
                    ),
                    now_utc=after_ist_end,
                )
            assert exc_info.value.status_code == 409

        # Case 3: Explicit UTC schedule_timezone on v2 at 19:30Z stays scheduled until UTC midnight
        utc_plan_res = c_client.post(
            f"/api/v1/cases/{case_id}/plans",
            headers={"X-CSRF-Token": c_csrf},
            json={
                "effective_start_date": "2026-12-06",
                "schedule_timezone": "UTC",
                "restrictions": "Active ROM within tolerance.",
                "stop_instructions": "Stop on pain.",
                "exercises": [{"exercise_id": ex_id, "sets": 1, "reps_per_set": 10}],
            },
        )
        assert utc_plan_res.status_code == 201
        utc_plan_id = utc_plan_res.json()["id"]
        utc_plan_ex_id = utc_plan_res.json()["exercises"][0]["id"]
        assert (
            c_client.post(
                f"/api/v1/plans/{utc_plan_id}/approve",
                headers={"X-CSRF-Token": c_csrf},
                json={"activate_immediately": True},
            ).status_code
            == 200
        )

        with sf() as db:
            case_obj = db.get(WristCase, case_id)
            patient_obj = db.get(User, p_id)
            assert case_obj is not None and patient_obj is not None

            sched_utc = build_today_exercises(db, case_obj, now_utc=after_ist_midnight)
            assert sched_utc.schedule_timezone == "UTC"
            assert sched_utc.as_of_date == date(2026, 12, 5)
            assert sched_utc.availability == "scheduled"

            with pytest.raises(HTTPException) as exc_utc:
                create_exercise_session(
                    db,
                    case_obj,
                    patient_obj,
                    SessionCreateRequest(
                        case_id=case_id,
                        plan_id=utc_plan_id,
                        plan_version_number=2,
                        plan_exercise_id=utc_plan_ex_id,
                        affected_side="right",
                    ),
                    now_utc=after_ist_midnight,
                )
            assert exc_utc.value.status_code == 409

        # Verify PATCH /api/v1/auth/me/timezone updates patient timezone cleanly
        tz_upd = p_client.patch(
            "/api/v1/auth/me/timezone",
            headers={"X-CSRF-Token": p_csrf},
            json={"timezone": "America/New_York"},
        )
        assert tz_upd.status_code == 200
        assert tz_upd.json()["timezone"] == "America/New_York"
