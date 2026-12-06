from __future__ import annotations

import io
import os
import subprocess
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from app.core.config import Settings
from app.main import create_app
from app.models.case import ScanAnalysis
from app.models.session import MovementInferenceJob, MovementModelPrediction
from app.services import movement_jobs, xray_jobs
from tests.test_phase4_xray_analyses import _create_tiny_valid_onnx_bundle
from tests.test_phase7_sessions import _make_sequence_payload, login, migrate_db, seed_user
from tests.test_phase9_models_serving import _train_temp_movement_registry


def _is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        proc = subprocess.run(
            ["tasklist.exe", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True,
            text=True,
            check=False,
        )
        return str(pid) in proc.stdout
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _setup_case_scan_and_session(tmp_path: Path, settings: Settings):
    migrate_db(settings)
    app = create_app(settings)
    clin_id = seed_user(app, "clin.t@test.local", "Dr. Test", "ClinPass123!", "clinician")
    seed_user(app, "admin.t@test.local", "Admin Test", "AdminPass123!", "admin")

    with TestClient(app) as client:
        reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "patient.t@test.local",
                "full_name": "Patient Test",
                "password": "PatientPass123!",
            },
        )
        p_csrf = reg.json()["csrf_token"]
        case_id = client.post(
            "/api/v1/cases",
            headers={"X-CSRF-Token": p_csrf},
            json={"title": "Hardening Job Case", "affected_side": "right"},
        ).json()["id"]

        buf = io.BytesIO()
        Image.new("L", (128, 128), color=130).save(buf, format="PNG")
        scan_id = client.post(
            f"/api/v1/cases/{case_id}/scans",
            headers={"X-CSRF-Token": p_csrf},
            files={"file": ("scan.png", buf.getvalue(), "image/png")},
        ).json()["id"]

        a_csrf = login(client, "admin.t@test.local", "AdminPass123!")
        client.post(
            f"/api/v1/cases/{case_id}/assignment",
            headers={"X-CSRF-Token": a_csrf},
            json={"clinician_id": clin_id},
        )
        c_csrf = login(client, "clin.t@test.local", "ClinPass123!")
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
                "stop_instructions": "Stop on pain",
                "exercises": [{"exercise_id": ex_id, "sets": 1, "reps_per_set": 5}],
            },
        ).json()
        assert (
            client.post(
                f"/api/v1/plans/{plan['id']}/approve",
                headers={"X-CSRF-Token": c_csrf},
                json={"activate_immediately": True},
            ).status_code
            == 200
        )

        p_csrf = login(client, "patient.t@test.local", "PatientPass123!")
        sess_id = client.post(
            "/api/v1/sessions",
            headers={"X-CSRF-Token": p_csrf},
            json={
                "case_id": case_id,
                "plan_id": plan["id"],
                "plan_exercise_id": plan["exercises"][0]["id"],
                "affected_side": "right",
            },
        ).json()["id"]
        assert (
            client.post(
                f"/api/v1/sessions/{sess_id}/sequence",
                headers={"X-CSRF-Token": p_csrf},
                json=_make_sequence_payload(frame_count=24, amplitude_deg=25.0, side="right"),
            ).status_code
            == 200
        )
    return app, case_id, scan_id, sess_id


def test_real_subprocess_timeout_kills_process_and_allows_subsequent_jobs(
    tmp_path: Path, monkeypatch
) -> None:
    manifest_path = _create_tiny_valid_onnx_bundle(
        tmp_path / "xray_bundle", bias_values=[2.5, 0.1, 0.1, 0.1]
    )
    registry_path, reports_dir = _train_temp_movement_registry(tmp_path / "ml_run")

    settings = Settings(
        APP_ENV="development",
        DATABASE_URL=f"sqlite:///{(tmp_path / 'subproc_timeout.db').as_posix()}",
        PRIVATE_STORAGE_DIR=str(tmp_path / "storage"),
        XRAY_MODEL_MANIFEST_PATH=str(manifest_path),
        MOVEMENT_MODEL_REGISTRY_PATH=str(registry_path),
        MOVEMENT_REPORTS_DIR=str(reports_dir),
        XRAY_INFERENCE_TIMEOUT_SECONDS=0.3,
        MOVEMENT_INFERENCE_TIMEOUT_SECONDS=0.3,
        JOB_STALE_GRACE_SECONDS=2.0,
    )
    app, case_id, scan_id, sess_id = _setup_case_scan_and_session(tmp_path, settings)
    sf = app.state.db_session_factory

    # Standalone slow child script simulating a CPU/sleep hang of 8.0s (far exceeding 0.3s timeout)
    marker_file = tmp_path / "hung_child_started.txt"
    hang_script = tmp_path / "hang_child.py"
    hang_script.write_text(
        (
            "import pathlib, sys, time\n"
            "sys.stdin.read()\n"
            f"pathlib.Path(r'{marker_file}').write_text('started', encoding='utf-8')\n"
            "while True:\n"
            "    time.sleep(0.2)\n"
        ),
        encoding="utf-8",
    )

    spawned_pids: list[int] = []
    monkeypatch.setattr(xray_jobs, "SUBPROCESS_MODULE_ARGS", [str(hang_script)])
    monkeypatch.setattr(movement_jobs, "SUBPROCESS_MODULE_ARGS", [str(hang_script)])
    monkeypatch.setattr(xray_jobs, "ON_SUBPROCESS_SPAWN", lambda pid: spawned_pids.append(pid))
    monkeypatch.setattr(movement_jobs, "ON_SUBPROCESS_SPAWN", lambda pid: spawned_pids.append(pid))

    with sf() as db:
        x_slow = ScanAnalysis(
            scan_id=scan_id, case_id=case_id, status="queued", timeout_seconds=0.3
        )
        m_slow = MovementInferenceJob(session_id=sess_id, status="queued", timeout_seconds=0.3)
        db.add_all([x_slow, m_slow])
        db.commit()
        x_slow_id, m_slow_id = x_slow.id, m_slow.id

    t0 = time.monotonic()
    xray_jobs._execute_analysis_job(x_slow_id, sf, settings)
    xray_elapsed = time.monotonic() - t0

    t1 = time.monotonic()
    movement_jobs._execute_movement_job(m_slow_id, sf, settings)
    movement_elapsed = time.monotonic() - t1

    # Bounded return check (must NOT wait 8s; timeout 0.3s + bounded OS cleanup < 1.8s)
    assert marker_file.is_file()
    assert xray_elapsed < 1.8, f"X-ray timeout took too long: {xray_elapsed:.3f}s"
    assert movement_elapsed < 1.8, f"Movement timeout took too long: {movement_elapsed:.3f}s"
    assert len(spawned_pids) == 2

    # Timed-out OS child processes are genuinely dead and no longer consuming resources
    for pid in spawned_pids:
        assert not _is_pid_alive(pid), f"Timed-out child PID {pid} is still alive!"

    with sf() as db:
        xr = db.get(ScanAnalysis, x_slow_id)
        mr = db.get(MovementInferenceJob, m_slow_id)
        assert xr is not None and xr.status == "failed" and "timed out" in (xr.error_message or "")
        assert mr is not None and mr.status == "failed" and "timed out" in (mr.error_message or "")

    # Subsequent real ONNX jobs execute cleanly in fresh subprocesses
    monkeypatch.setattr(xray_jobs, "SUBPROCESS_MODULE_ARGS", None)
    monkeypatch.setattr(movement_jobs, "SUBPROCESS_MODULE_ARGS", None)
    with sf() as db:
        x_ok = ScanAnalysis(scan_id=scan_id, case_id=case_id, status="queued", timeout_seconds=10.0)
        m_ok = MovementInferenceJob(session_id=sess_id, status="queued", timeout_seconds=10.0)
        db.add_all([x_ok, m_ok])
        db.commit()
        x_ok_id, m_ok_id = x_ok.id, m_ok.id

    xray_jobs._execute_analysis_job(x_ok_id, sf, settings)
    movement_jobs._execute_movement_job(m_ok_id, sf, settings)

    with sf() as db:
        x_done = db.get(ScanAnalysis, x_ok_id)
        m_done = db.get(MovementInferenceJob, m_ok_id)
        assert x_done is not None and x_done.status == "completed"
        assert x_done.predicted_label == "distal_fracture"
        assert m_done is not None and m_done.status == "completed"
        preds = db.query(MovementModelPrediction).filter_by(job_id=m_ok_id).all()
        assert len(preds) == 8
    print(f"ELAPSED_TIMEOUT_METRICS xray={xray_elapsed:.3f}s movement={movement_elapsed:.3f}s")


def test_late_results_cannot_overwrite_newer_claim_or_terminal_state(
    tmp_path: Path, monkeypatch
) -> None:
    manifest_path = _create_tiny_valid_onnx_bundle(
        tmp_path / "xray_bundle", bias_values=[2.5, 0.1, 0.1, 0.1]
    )
    registry_path, reports_dir = _train_temp_movement_registry(tmp_path / "ml_run")
    settings = Settings(
        APP_ENV="development",
        DATABASE_URL=f"sqlite:///{(tmp_path / 'late_write.db').as_posix()}",
        PRIVATE_STORAGE_DIR=str(tmp_path / "storage"),
        XRAY_MODEL_MANIFEST_PATH=str(manifest_path),
        MOVEMENT_MODEL_REGISTRY_PATH=str(registry_path),
        MOVEMENT_REPORTS_DIR=str(reports_dir),
    )
    app, case_id, scan_id, sess_id = _setup_case_scan_and_session(tmp_path, settings)
    sf = app.state.db_session_factory

    with sf() as db:
        x_job = ScanAnalysis(scan_id=scan_id, case_id=case_id, status="queued", timeout_seconds=5.0)
        m_job = MovementInferenceJob(session_id=sess_id, status="queued", timeout_seconds=5.0)
        db.add_all([x_job, m_job])
        db.commit()
        x_id, m_id = x_job.id, m_job.id

    # Steal X-ray claim and mark Movement job terminal 'failed' while worker runs inference
    real_xray = xray_jobs._DEFAULT_RUN_XRAY
    real_mov = movement_jobs._DEFAULT_RUN_MOVEMENT

    def _xray_with_claim_steal(img_path, bundle):
        with sf() as db:
            row = db.get(ScanAnalysis, x_id)
            assert row is not None
            row.worker_claim_token = "newer-worker-claim"
            row.attempt_count = 2
            db.commit()
        return real_xray(img_path, bundle)

    def _mov_with_terminal_flip(artifact, registry):
        with sf() as db:
            row = db.get(MovementInferenceJob, m_id)
            assert row is not None
            row.status = "failed"
            row.worker_claim_token = None
            row.error_message = "Terminated externally"
            db.commit()
        return real_mov(artifact, registry)

    monkeypatch.setattr(xray_jobs, "run_xray_inference", _xray_with_claim_steal)
    monkeypatch.setattr(movement_jobs, "run_movement_registry_inference", _mov_with_terminal_flip)

    xray_jobs._execute_analysis_job(x_id, sf, settings)
    movement_jobs._execute_movement_job(m_id, sf, settings)

    with sf() as db:
        x_final = db.get(ScanAnalysis, x_id)
        m_final = db.get(MovementInferenceJob, m_id)
        assert x_final is not None
        assert x_final.status == "running"
        assert x_final.worker_claim_token == "newer-worker-claim"
        assert x_final.predicted_label is None

        assert m_final is not None
        assert m_final.status == "failed"
        assert m_final.error_message == "Terminated externally"
        assert db.query(MovementModelPrediction).filter_by(job_id=m_id).count() == 0


def test_periodic_reconciliation_without_api_polling_and_duplicate_delivery(
    tmp_path: Path,
) -> None:
    manifest_path = _create_tiny_valid_onnx_bundle(
        tmp_path / "xray_bundle", bias_values=[2.5, 0.1, 0.1, 0.1]
    )
    registry_path, reports_dir = _train_temp_movement_registry(tmp_path / "ml_run")
    settings = Settings(
        APP_ENV="development",
        DATABASE_URL=f"sqlite:///{(tmp_path / 'reconcile.db').as_posix()}",
        PRIVATE_STORAGE_DIR=str(tmp_path / "storage"),
        XRAY_MODEL_MANIFEST_PATH=str(manifest_path),
        MOVEMENT_MODEL_REGISTRY_PATH=str(registry_path),
        MOVEMENT_REPORTS_DIR=str(reports_dir),
        XRAY_INFERENCE_TIMEOUT_SECONDS=10.0,
        MOVEMENT_INFERENCE_TIMEOUT_SECONDS=10.0,
        JOB_STALE_GRACE_SECONDS=0.05,
        JOB_MAX_ATTEMPTS=2,
        JOB_RECONCILE_INTERVAL_SECONDS=0.05,
        JOB_RECONCILE_QUEUED_GRACE_SECONDS=0.03,
        JOB_MAX_QUEUED_AGE_SECONDS=60.0,
    )
    app, case_id, scan_id, sess_id = _setup_case_scan_and_session(tmp_path, settings)
    sf = app.state.db_session_factory

    with TestClient(app):
        # Insert crashed mid-inference jobs + stranded queued job directly in DB.
        # Make ZERO HTTP/API polling requests while JobReconciler handles everything autonomously.
        stale_time = datetime.now(UTC) - timedelta(seconds=30)
        with sf() as db:
            xray_crashed = ScanAnalysis(
                scan_id=scan_id,
                case_id=case_id,
                status="running",
                worker_claim_token="dead-worker-x",
                attempt_count=1,
                timeout_seconds=15.0,
                started_at=stale_time,
                lease_expires_at=datetime.now(UTC) - timedelta(seconds=1),
            )
            mov_crashed = MovementInferenceJob(
                session_id=sess_id,
                status="running",
                worker_claim_token="dead-worker-m",
                attempt_count=1,
                timeout_seconds=15.0,
                started_at=stale_time,
                lease_expires_at=datetime.now(UTC) - timedelta(seconds=1),
            )
            xray_stranded = ScanAnalysis(
                scan_id=scan_id,
                case_id=case_id,
                status="queued",
                attempt_count=0,
                timeout_seconds=10.0,
                created_at=datetime.now(UTC) - timedelta(seconds=5),
            )
            xray_exhausted = ScanAnalysis(
                scan_id=scan_id,
                case_id=case_id,
                status="running",
                worker_claim_token="dead-worker-max",
                attempt_count=2,
                timeout_seconds=5.0,
                started_at=stale_time,
                lease_expires_at=datetime.now(UTC) - timedelta(seconds=1),
            )
            db.add_all([xray_crashed, mov_crashed, xray_stranded, xray_exhausted])
            db.commit()
            ids = (xray_crashed.id, mov_crashed.id, xray_stranded.id, xray_exhausted.id)

        settled = False
        for _ in range(200):
            with sf() as db:
                rows = [
                    db.get(ScanAnalysis, ids[0]),
                    db.get(MovementInferenceJob, ids[1]),
                    db.get(ScanAnalysis, ids[2]),
                    db.get(ScanAnalysis, ids[3]),
                ]
                statuses = [r.status if r else None for r in rows]
                if statuses == ["completed", "completed", "completed", "failed"]:
                    settled = True
                    break
            time.sleep(0.1)

        assert settled, f"Jobs did not settle autonomously: last statuses={statuses}"
        with sf() as db:
            # Verify no duplicate prediction rows and no stranded running/queued rows remain
            preds = db.query(MovementModelPrediction).filter_by(job_id=ids[1]).all()
            assert len(preds) == 8
            remaining_active_x = (
                db.query(ScanAnalysis)
                .filter(ScanAnalysis.status.in_(["queued", "running"]))
                .count()
            )
            remaining_active_m = (
                db.query(MovementInferenceJob)
                .filter(MovementInferenceJob.status.in_(["queued", "running"]))
                .count()
            )
            assert remaining_active_x == 0
            assert remaining_active_m == 0


def test_broker_outage_during_redispatch_delivers_on_recovery_and_xray_duplicate_delivery(
    tmp_path: Path, monkeypatch
) -> None:
    manifest_path = _create_tiny_valid_onnx_bundle(
        tmp_path / "xray_bundle", bias_values=[2.5, 0.1, 0.1, 0.1]
    )
    settings = Settings(
        APP_ENV="development",
        DATABASE_URL=f"sqlite:///{(tmp_path / 'broker_recover.db').as_posix()}",
        PRIVATE_STORAGE_DIR=str(tmp_path / "storage"),
        XRAY_MODEL_MANIFEST_PATH=str(manifest_path),
        JOB_BACKEND="celery",
        REDIS_URL="redis://127.0.0.1:6399/9",
        JOB_STALE_GRACE_SECONDS=0.05,
        JOB_MAX_ATTEMPTS=2,
        JOB_RECONCILE_INTERVAL_SECONDS=0.05,
        JOB_RECONCILE_QUEUED_GRACE_SECONDS=0.02,
        JOB_MAX_QUEUED_AGE_SECONDS=30.0,
    )
    app, case_id, scan_id, _ = _setup_case_scan_and_session(tmp_path, settings)
    sf = app.state.db_session_factory

    with sf() as db:
        stalled = ScanAnalysis(
            scan_id=scan_id,
            case_id=case_id,
            status="running",
            worker_claim_token="lost-celery-worker",
            attempt_count=1,
            timeout_seconds=5.0,
            started_at=datetime.now(UTC) - timedelta(seconds=20),
            lease_expires_at=datetime.now(UTC) - timedelta(seconds=2),
        )
        db.add(stalled)
        db.commit()
        stalled_id = stalled.id

    # 1. Re-dispatch during broker outage leaves job recoverable ('queued'), not dropped/failed
    app.state.job_reconciler.run_once()
    with sf() as db:
        mid = db.get(ScanAnalysis, stalled_id)
        assert mid is not None
        assert mid.status == "queued"

    # 2. Simulate broker recovery + worker pickup + concurrent duplicate delivery
    dispatched: list[str] = []

    class _MockCeleryApp:
        def send_task(self, name: str, args: list[str]):
            assert name == "app.workers.tasks.run_xray_analysis"
            dispatched.extend(args)

    import importlib

    celery_mod = importlib.import_module("app.workers.celery_app")
    monkeypatch.setattr("app.services.xray_jobs.verify_celery_broker", lambda _s: None)
    monkeypatch.setattr(celery_mod, "build_celery_app", lambda _b, _r: _MockCeleryApp())
    time.sleep(0.03)
    app.state.job_reconciler.run_once()
    assert stalled_id in dispatched

    # Execute concurrently twice to prove duplicate Celery redelivery runs inference once
    gate = threading.Barrier(2)

    def _dup():
        gate.wait(timeout=3.0)
        xray_jobs._execute_analysis_job(stalled_id, sf, settings)

    t1 = threading.Thread(target=_dup)
    t2 = threading.Thread(target=_dup)
    t1.start()
    t2.start()
    t1.join(timeout=10.0)
    t2.join(timeout=10.0)

    with sf() as db:
        done = db.get(ScanAnalysis, stalled_id)
        assert done is not None and done.status == "completed"
        assert done.attempt_count == 2
        assert done.predicted_label == "distal_fracture"
