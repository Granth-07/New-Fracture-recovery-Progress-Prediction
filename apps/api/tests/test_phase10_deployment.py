from __future__ import annotations

import types
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from app import cli
from app.core.config import Settings
from app.core.db import build_engine, build_session_factory
from app.main import create_app
from app.models.user import UserSession
from tests.test_phase4_xray_analyses import _create_tiny_valid_onnx_bundle
from tests.test_phase7_sessions import _make_sequence_payload, login, migrate_db, seed_user
from tests.test_phase9_models_serving import _train_temp_movement_registry


def test_readiness_endpoint_and_dependency_outage_reporting(
    tmp_path: Path, monkeypatch
) -> None:
    db_path = tmp_path / "p10_ready.db"
    settings = Settings(
        APP_ENV="development",
        DATABASE_URL=f"sqlite:///{db_path.as_posix()}",
        PRIVATE_STORAGE_DIR=str(tmp_path / "storage"),
        JOB_BACKEND="local",
    )
    migrate_db(settings)
    app = create_app(settings)

    with TestClient(app) as client:
        ready = client.get("/api/v1/ready")
        assert ready.status_code == 200
        body = ready.json()
        assert body["status"] == "ready"
        assert body["job_backend"] == "local"
        assert body["checks"]["database"] == "connected"
        assert body["checks"]["storage"] == "writable"
        assert body["checks"]["broker"] == "not_configured"
        assert body["capabilities"]["outcome_forecasting"] == "unavailable"

        # Simulate Celery/Redis broker outage -> /ready must return 503 not_ready cleanly
        app.state.settings = Settings(
            APP_ENV="development",
            DATABASE_URL=f"sqlite:///{db_path.as_posix()}",
            PRIVATE_STORAGE_DIR=str(tmp_path / "storage"),
            JOB_BACKEND="celery",
            REDIS_URL="redis://127.0.0.1:6399/9",
        )
        outage = client.get("/api/v1/ready")
        assert outage.status_code == 503
        outage_body = outage.json()
        assert outage_body["status"] == "not_ready"
        assert outage_body["checks"]["broker"] == "unavailable"

        # Simulated DB outage -> /ready returns 503 cleanly without exposing credentials
        monkeypatch.setattr(
            "app.api.v1.health.check_database_status",
            lambda _engine, _settings: ("unavailable", "sqlite"),
        )
        db_outage = client.get("/api/v1/ready")
        assert db_outage.status_code == 503
        assert db_outage.json()["checks"]["database"] == "unavailable"


def test_celery_broker_unavailable_records_failed_job_never_simulated(
    tmp_path: Path, monkeypatch
) -> None:
    import time

    db_path = tmp_path / "p10_celery_fail.db"
    manifest_dir = tmp_path / "xray_bundle"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    # Use a minimal valid fake bundle via monkeypatch to exercise broker dispatch path
    settings = Settings(
        APP_ENV="development",
        DATABASE_URL=f"sqlite:///{db_path.as_posix()}",
        PRIVATE_STORAGE_DIR=str(tmp_path / "storage"),
        JOB_BACKEND="celery",
        REDIS_URL="redis://127.0.0.1:6399/9",
        JOB_RECONCILE_INTERVAL_SECONDS=0.05,
        JOB_RECONCILE_QUEUED_GRACE_SECONDS=0.02,
        JOB_MAX_QUEUED_AGE_SECONDS=0.25,
    )
    migrate_db(settings)
    app = create_app(settings)
    seed_user(app, "p10@test.local", "Patient Ten", "PatientPass123!", "patient")

    with TestClient(app) as client:
        csrf = login(client, "p10@test.local", "PatientPass123!")
        case_res = client.post(
            "/api/v1/cases",
            headers={"X-CSRF-Token": csrf},
            json={"title": "Broker Outage Case", "affected_side": "left"},
        )
        assert case_res.status_code == 201
        case_id = case_res.json()["id"]

        import io

        from PIL import Image

        buf = io.BytesIO()
        Image.new("L", (128, 128), color=120).save(buf, format="PNG")
        scan_res = client.post(
            f"/api/v1/cases/{case_id}/scans",
            headers={"X-CSRF-Token": csrf},
            files={"file": ("synthetic.png", buf.getvalue(), "image/png")},
        )
        assert scan_res.status_code == 201
        scan_id = scan_res.json()["id"]

        dummy_bundle = types.SimpleNamespace(
            task_name="wrist_fracture_presence",
            model_id="test-xray",
            model_version="v0",
            preprocessing_version="xray_pad224_v1",
            limitations=["Experimental test bundle."],
        )
        monkeypatch.setattr(
            "app.api.v1.analyses.load_xray_model_bundle",
            lambda _settings: (dummy_bundle, None),
        )

        # Unreachable Redis port 6399 -> remains recoverable briefly, never simulates findings,
        # and transitions cleanly to terminal 'failed' once max queued age expires.
        trig = client.post(
            f"/api/v1/scans/{scan_id}/analyses",
            headers={"X-CSRF-Token": csrf},
        )
        assert trig.status_code == 202
        jobs = []
        for _ in range(30):
            jobs = client.get(f"/api/v1/scans/{scan_id}/analyses").json()
            if jobs and jobs[0]["status"] == "failed":
                break
            time.sleep(0.05)
        assert len(jobs) == 1
        assert jobs[0]["status"] == "failed"
        assert "Background broker unavailable" in (jobs[0]["error_message"] or "")
        assert jobs[0]["predicted_label"] is None


def test_cookie_secure_flag_and_session_retention_pruning(
    tmp_path: Path, monkeypatch
) -> None:
    db_path = tmp_path / "p10_retention.db"
    prod_url = f"sqlite:///{db_path.as_posix()}"

    # Production defaults Secure=True; COOKIE_SECURE=false overrides for local HTTP Docker tests
    prod_default = Settings(APP_ENV="production", DATABASE_URL=prod_url)
    assert prod_default.cookies_secure is True
    prod_local_http = Settings(APP_ENV="production", COOKIE_SECURE=False, DATABASE_URL=prod_url)
    assert prod_local_http.cookies_secure is False

    migrate_db(prod_local_http)
    app = create_app(prod_local_http)
    uid = seed_user(app, "ret@test.local", "Retention User", "PatientPass123!", "patient")

    engine = build_engine(prod_url)
    session_factory = build_session_factory(engine)
    try:
        with session_factory() as db:
            now = datetime.now(UTC)
            db.add_all(
                [
                    UserSession(
                        id=str(uuid.uuid4()),
                        user_id=uid,
                        token_hash="old-expired-hash",
                        csrf_token="csrf-1",
                        expires_at=now - timedelta(days=45),
                    ),
                    UserSession(
                        id=str(uuid.uuid4()),
                        user_id=uid,
                        token_hash="active-hash",
                        csrf_token="csrf-2",
                        expires_at=now + timedelta(days=5),
                    ),
                ]
            )
            db.commit()

        monkeypatch.setattr(cli, "get_settings", lambda: prod_local_http)
        rc = cli.main(["prune-expired-sessions", "--days", "30"])
        assert rc == 0

        with session_factory() as db:
            remaining = db.query(UserSession).all()
            assert [s.token_hash for s in remaining] == ["active-hash"]
    finally:
        engine.dispose()


def test_atomic_claim_duplicate_delivery_stale_recovery_and_timeout_mid_inference(
    tmp_path: Path, monkeypatch
) -> None:
    import io
    import threading
    import time

    from PIL import Image

    from app.models.case import ScanAnalysis
    from app.models.session import MovementInferenceJob, MovementModelPrediction
    from app.services import movement_jobs, xray_jobs

    manifest_path = _create_tiny_valid_onnx_bundle(
        tmp_path / "xray_bundle", bias_values=[2.5, 0.1, 0.1, 0.1]
    )
    registry_path, reports_dir = _train_temp_movement_registry(tmp_path / "ml_run")

    db_path = tmp_path / "p10_jobs_hardening.db"
    settings = Settings(
        APP_ENV="development",
        DATABASE_URL=f"sqlite:///{db_path.as_posix()}",
        PRIVATE_STORAGE_DIR=str(tmp_path / "storage"),
        XRAY_MODEL_MANIFEST_PATH=str(manifest_path),
        MOVEMENT_MODEL_REGISTRY_PATH=str(registry_path),
        MOVEMENT_REPORTS_DIR=str(reports_dir),
        XRAY_INFERENCE_TIMEOUT_SECONDS=0.15,
        MOVEMENT_INFERENCE_TIMEOUT_SECONDS=0.15,
        JOB_STALE_GRACE_SECONDS=0.05,
        JOB_MAX_ATTEMPTS=2,
    )
    migrate_db(settings)
    app = create_app(settings)
    clin_id = seed_user(app, "clin.jobs@test.local", "Dr. Jobs", "ClinPass123!", "clinician")
    seed_user(app, "admin.jobs@test.local", "Admin Jobs", "AdminPass123!", "admin")

    with TestClient(app) as client:
        reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "patient.jobs@test.local",
                "full_name": "Patient Jobs",
                "password": "PatientPass123!",
            },
        )
        p_csrf = reg.json()["csrf_token"]
        case_id = client.post(
            "/api/v1/cases",
            headers={"X-CSRF-Token": p_csrf},
            json={"title": "Jobs Hardening Case", "affected_side": "right"},
        ).json()["id"]

        buf = io.BytesIO()
        Image.new("L", (128, 128), color=140).save(buf, format="PNG")
        scan_id = client.post(
            f"/api/v1/cases/{case_id}/scans",
            headers={"X-CSRF-Token": p_csrf},
            files={"file": ("scan.png", buf.getvalue(), "image/png")},
        ).json()["id"]

        # Create active plan + session + sequence for movement job tests
        a_csrf = login(client, "admin.jobs@test.local", "AdminPass123!")
        client.post(
            f"/api/v1/cases/{case_id}/assignment",
            headers={"X-CSRF-Token": a_csrf},
            json={"clinician_id": clin_id},
        )
        c_csrf = login(client, "clin.jobs@test.local", "ClinPass123!")
        ex_id = next(
            e["id"]
            for e in client.get("/api/v1/exercises").json()
            if e["slug"] == "wrist_flexion_extension"
        )
        plan = client.post(
            f"/api/v1/cases/{case_id}/plans",
            headers={"X-CSRF-Token": c_csrf},
            json={
                "effective_start_date": "2025-01-01",
                "effective_end_date": "2030-12-31",
                "restrictions": "Active ROM within tolerance",
                "stop_instructions": "Stop on sharp pain",
                "exercises": [{"exercise_id": ex_id, "sets": 1, "reps_per_set": 5}],
            },
        ).json()
        approve_res = client.post(
            f"/api/v1/plans/{plan['id']}/approve",
            headers={"X-CSRF-Token": c_csrf},
            json={"activate_immediately": True},
        )
        assert approve_res.status_code == 200, approve_res.text
        p_csrf = login(client, "patient.jobs@test.local", "PatientPass123!")
        sess_res = client.post(
            "/api/v1/sessions",
            headers={"X-CSRF-Token": p_csrf},
            json={
                "case_id": case_id,
                "plan_id": plan["id"],
                "plan_exercise_id": plan["exercises"][0]["id"],
                "affected_side": "right",
            },
        )
        assert sess_res.status_code == 201, sess_res.text
        sess_id = sess_res.json()["id"]
        client.post(
            f"/api/v1/sessions/{sess_id}/sequence",
            headers={"X-CSRF-Token": p_csrf},
            json=_make_sequence_payload(frame_count=24, amplitude_deg=25.0, side="right"),
        )

        # 1. Duplicate delivery protection + atomic claiming on MovementInferenceJob
        sf = app.state.db_session_factory
        with sf() as db:
            mov_job = MovementInferenceJob(
                session_id=sess_id,
                status="queued",
                timeout_seconds=10.0,
            )
            db.add(mov_job)
            db.commit()
            mov_job_id = mov_job.id

        call_counter = {"count": 0}
        real_run_mov = movement_jobs.run_movement_registry_inference
        gate = threading.Barrier(2)

        def _counted_mov(artifact, registry):
            call_counter["count"] += 1
            return real_run_mov(artifact, registry)

        monkeypatch.setattr(movement_jobs, "run_movement_registry_inference", _counted_mov)

        def _worker_call():
            gate.wait(timeout=3.0)
            movement_jobs._execute_movement_job(mov_job_id, sf, settings)

        t1 = threading.Thread(target=_worker_call)
        t2 = threading.Thread(target=_worker_call)
        t1.start()
        t2.start()
        t1.join(timeout=10.0)
        t2.join(timeout=10.0)
        assert call_counter["count"] == 1

        with sf() as db:
            preds = db.query(MovementModelPrediction).filter_by(job_id=mov_job_id).all()
            assert len(preds) == 8
            finished = db.get(MovementInferenceJob, mov_job_id)
            assert finished is not None and finished.status == "completed"
            assert finished.attempt_count == 1
            assert finished.worker_claim_token is None

        # 2. Simulate worker crash/termination MID-INFERENCE (stale 'running' with expired lease)
        with sf() as db:
            stalled_xray = ScanAnalysis(
                scan_id=scan_id,
                case_id=case_id,
                status="running",
                worker_claim_token="crashed-worker-token-1",
                attempt_count=1,
                timeout_seconds=15.0,
                started_at=datetime.now(UTC) - timedelta(seconds=30),
                lease_expires_at=datetime.now(UTC) - timedelta(seconds=5),
            )
            stalled_mov = MovementInferenceJob(
                session_id=sess_id,
                status="running",
                worker_claim_token="crashed-worker-token-2",
                attempt_count=2,  # Already at JOB_MAX_ATTEMPTS -> should transition to failed
                timeout_seconds=5.0,
                started_at=datetime.now(UTC) - timedelta(seconds=30),
                lease_expires_at=datetime.now(UTC) - timedelta(seconds=5),
            )
            db.add_all([stalled_xray, stalled_mov])
            db.commit()
            stalled_xray_id = stalled_xray.id
            stalled_mov_id = stalled_mov.id

        # Polling analyses endpoint triggers stale recovery + re-queue & completion for stalled_xray
        for _ in range(80):
            items = client.get(f"/api/v1/scans/{scan_id}/analyses").json()
            row = next(x for x in items if x["id"] == stalled_xray_id)
            if row["status"] == "completed":
                break
            time.sleep(0.1)
        assert row["status"] == "completed"

        mov_items = client.get(f"/api/v1/sessions/{sess_id}/inference").json()
        mov_row = next(x for x in mov_items if x["id"] == stalled_mov_id)
        assert mov_row["status"] == "failed"

        with sf() as db:
            recovered_xray = db.get(ScanAnalysis, stalled_xray_id)
            assert recovered_xray is not None and recovered_xray.attempt_count == 2
            failed_mov = db.get(MovementInferenceJob, stalled_mov_id)
            assert failed_mov is not None and failed_mov.status == "failed"
            assert "exceeded maximum bounded attempts" in (failed_mov.error_message or "")

        # 3. Inference timeout mid-execution sets 'failed' cleanly and drops claim token
        monkeypatch.setattr(
            xray_jobs,
            "run_xray_inference",
            lambda _path, _bundle: (time.sleep(0.6), None)[1],
        )
        with sf() as db:
            slow_xray = ScanAnalysis(
                scan_id=scan_id,
                case_id=case_id,
                status="queued",
                timeout_seconds=0.1,
            )
            db.add(slow_xray)
            db.commit()
            slow_id = slow_xray.id

        xray_jobs._execute_analysis_job(slow_id, sf, settings)
        with sf() as db:
            timed_out = db.get(ScanAnalysis, slow_id)
            assert timed_out is not None and timed_out.status == "failed"
            assert "timed out" in (timed_out.error_message or "").lower()
            assert timed_out.worker_claim_token is None


def test_authorized_deletion_workflow_and_storage_consistency(
    tmp_path: Path, monkeypatch
) -> None:
    import io

    from PIL import Image

    from app.models.case import WristCase, XrayScan
    from app.models.session import ExerciseSession

    db_path = tmp_path / "p10_deletion.db"
    storage_dir = tmp_path / "storage"
    settings = Settings(
        APP_ENV="development",
        DATABASE_URL=f"sqlite:///{db_path.as_posix()}",
        PRIVATE_STORAGE_DIR=str(storage_dir),
    )
    migrate_db(settings)
    app = create_app(settings)
    clin_id = seed_user(app, "clin.del@test.local", "Dr. Del", "ClinPass123!", "clinician")
    seed_user(app, "admin.del@test.local", "Admin Del", "AdminPass123!", "admin")

    with TestClient(app) as client:
        p1 = client.post(
            "/api/v1/auth/register",
            json={
                "email": "p1.del@test.local",
                "full_name": "Patient One",
                "password": "PatientPass123!",
            },
        )
        p1_csrf = p1.json()["csrf_token"]
        case_id = client.post(
            "/api/v1/cases",
            headers={"X-CSRF-Token": p1_csrf},
            json={"title": "Deletion Case", "affected_side": "left"},
        ).json()["id"]

        buf = io.BytesIO()
        Image.new("L", (128, 128), color=95).save(buf, format="PNG")
        scan_id = client.post(
            f"/api/v1/cases/{case_id}/scans",
            headers={"X-CSRF-Token": p1_csrf},
            files={"file": ("wrist.png", buf.getvalue(), "image/png")},
        ).json()["id"]

        a_csrf = login(client, "admin.del@test.local", "AdminPass123!")
        client.post(
            f"/api/v1/cases/{case_id}/assignment",
            headers={"X-CSRF-Token": a_csrf},
            json={"clinician_id": clin_id},
        )
        c_csrf = login(client, "clin.del@test.local", "ClinPass123!")
        ex_id = next(
            e["id"]
            for e in client.get("/api/v1/exercises").json()
            if e["slug"] == "wrist_flexion_extension"
        )
        plan = client.post(
            f"/api/v1/cases/{case_id}/plans",
            headers={"X-CSRF-Token": c_csrf},
            json={
                "effective_start_date": "2025-01-01",
                "effective_end_date": "2030-12-31",
                "restrictions": "Active ROM within tolerance",
                "stop_instructions": "Stop on sharp pain",
                "exercises": [{"exercise_id": ex_id, "sets": 1, "reps_per_set": 5}],
            },
        ).json()
        approve_res = client.post(
            f"/api/v1/plans/{plan['id']}/approve",
            headers={"X-CSRF-Token": c_csrf},
            json={"activate_immediately": True},
        )
        assert approve_res.status_code == 200, approve_res.text

        p1_csrf = login(client, "p1.del@test.local", "PatientPass123!")
        sess_res = client.post(
            "/api/v1/sessions",
            headers={"X-CSRF-Token": p1_csrf},
            json={
                "case_id": case_id,
                "plan_id": plan["id"],
                "plan_exercise_id": plan["exercises"][0]["id"],
                "affected_side": "left",
            },
        )
        assert sess_res.status_code == 201, sess_res.text
        sess_id = sess_res.json()["id"]
        client.post(
            f"/api/v1/sessions/{sess_id}/sequence",
            headers={"X-CSRF-Token": p1_csrf},
            json=_make_sequence_payload(frame_count=20, amplitude_deg=20.0, side="left"),
        )

        # CLI session cleanup leaves clinical scans, sessions, and storage untouched
        monkeypatch.setattr(cli, "get_settings", lambda: settings)
        assert cli.main(["prune-expired-sessions", "--days", "1"]) == 0
        assert cli.main(["verify-storage-consistency"]) == 0

        # Clinician and other patients cannot delete another user's case/scan/session
        clin_del = client.delete(f"/api/v1/scans/{scan_id}", headers={"X-CSRF-Token": c_csrf})
        assert clin_del.status_code == 403
        p2 = client.post(
            "/api/v1/auth/register",
            json={
                "email": "p2.del@test.local",
                "full_name": "Patient Two",
                "password": "PatientPass123!",
            },
        )
        p2_csrf = p2.json()["csrf_token"]
        other_del = client.delete(f"/api/v1/cases/{case_id}", headers={"X-CSRF-Token": p2_csrf})
        assert other_del.status_code == 403

        # Owning patient deletes session, scan, and full case cleanly (including stored files)
        p1_csrf = login(client, "p1.del@test.local", "PatientPass123!")
        with app.state.db_session_factory() as db:
            scan_row = db.get(XrayScan, scan_id)
            sess_row = db.get(ExerciseSession, sess_id)
            orig_path = settings.storage_root / scan_row.original_rel_path
            deriv_path = settings.storage_root / scan_row.derivative_rel_path
            seq_path = settings.storage_root / sess_row.sequence_rel_path
            assert orig_path.is_file() and deriv_path.is_file() and seq_path.is_file()

        del_sess = client.delete(f"/api/v1/sessions/{sess_id}", headers={"X-CSRF-Token": p1_csrf})
        assert del_sess.status_code == 200
        assert not seq_path.exists()

        del_case = client.delete(f"/api/v1/cases/{case_id}", headers={"X-CSRF-Token": p1_csrf})
        assert del_case.status_code == 200
        assert not orig_path.exists()
        assert not deriv_path.exists()

        with app.state.db_session_factory() as db:
            assert db.get(WristCase, case_id) is None
        assert cli.main(["verify-storage-consistency"]) == 0
