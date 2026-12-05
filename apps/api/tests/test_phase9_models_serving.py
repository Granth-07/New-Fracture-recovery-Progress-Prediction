import json
import time
from pathlib import Path

import pandas as pd
from fastapi.testclient import TestClient
from ml.src.extract import build_sequence_from_raw_frames, save_extracted_sequence
from ml.src.train import run_movement_pipeline
from ml.tests.test_movement_pipeline import _synthetic_hand_sequence

from app.core.config import Settings
from app.main import create_app
from app.services import movement_jobs
from tests.test_phase7_sessions import (
    _make_sequence_payload,
    login,
    migrate_db,
    seed_user,
)


def _train_temp_movement_registry(base_dir: Path) -> tuple[Path, Path]:
    """Train genuine lightweight movement ONNX models in tmp_path for Phase 9 integration tests."""
    rows = []
    for subj_i in range(6):
        subject_id = f"subj_p9_{subj_i}"
        cohort = (
            "healthy_volunteer_simulated_limitation"
            if subj_i % 2 == 0
            else "patient_wrist_fracture"
        )
        for ex in ("wrist_flexion_extension", "wrist_radial_ulnar_deviation"):
            for qual in ("adequate_form", "restricted_rom_observed"):
                sess_id = f"{subject_id}_{ex[:5]}_{qual[:4]}"
                npz_path = base_dir / "landmarks" / f"{sess_id}.npz"
                raw_f, ts = _synthetic_hand_sequence(
                    num_frames=36,
                    exercise=ex,
                    quality=qual,
                    seed=subj_i * 50 + len(rows),
                )
                seq = build_sequence_from_raw_frames(
                    raw_f, ts, frame_width=640, frame_height=480
                )
                save_extracted_sequence(seq, npz_path)
                rows.append(
                    {
                        "session_id": sess_id,
                        "subject_id": subject_id,
                        "cohort_type": cohort,
                        "consent_verified": True,
                        "consent_id": f"c-{subj_i}",
                        "consent_timestamp_utc": "2026-01-01T00:00:00Z",
                        "exercise_label": ex,
                        "quality_label": qual,
                        "affected_side": "right",
                        "captured_at_utc": "2026-01-05T10:00:00Z",
                        "reviewer_id": "clin_1",
                        "landmark_or_video_path": str(npz_path),
                    }
                )

    manifest_path = base_dir / "manifest.csv"
    pd.DataFrame(rows).to_csv(manifest_path, index=False)

    repo_root = Path(__file__).resolve().parents[3]
    config = json.loads(
        (repo_root / "ml" / "configs" / "movement_pipeline.json").read_text(encoding="utf-8")
    )
    config["window_size"] = 32
    config["window_stride"] = 16
    config["n_splits"] = 3
    config["training"]["epochs"] = 2
    config["training"]["batch_size"] = 8
    config["training"]["hidden_dim"] = 32

    artifacts_dir = base_dir / "movement_models"
    reports_dir = base_dir / "reports"
    splits_dir = base_dir / "splits"

    res = run_movement_pipeline(
        config,
        manifest_override=manifest_path,
        artifacts_override=artifacts_dir,
        reports_override=reports_dir,
        splits_override=splits_dir,
    )
    assert res["status"] == "completed"
    return Path(res["registry_path"]), reports_dir


def _setup_completed_patient_session(tmp_path: Path, settings: Settings):
    migrate_db(settings)
    app = create_app(settings)
    seed_user(app, "admin@test.local", "Admin", "AdminPass123!", "admin")
    clin_id = seed_user(app, "clin.p9@test.local", "Dr. Clinician", "ClinPass123!", "clinician")

    with TestClient(app) as client:
        reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "patient.p9@test.local",
                "full_name": "Patient Nine",
                "password": "PatientPass123!",
            },
        )
        assert reg.status_code == 201
        p_csrf = reg.json()["csrf_token"]
        case_id = client.post(
            "/api/v1/cases",
            headers={"X-CSRF-Token": p_csrf},
            json={"title": "Phase 9 Case", "affected_side": "right"},
        ).json()["id"]

    with TestClient(app) as admin:
        a_csrf = login(admin, "admin@test.local", "AdminPass123!")
        admin.post(
            f"/api/v1/cases/{case_id}/assignment",
            headers={"X-CSRF-Token": a_csrf},
            json={"clinician_id": clin_id},
        )

    with TestClient(app) as clin:
        c_csrf = login(clin, "clin.p9@test.local", "ClinPass123!")
        ex_id = next(
            e["id"]
            for e in clin.get("/api/v1/exercises").json()
            if e["slug"] == "wrist_flexion_extension"
        )
        plan = clin.post(
            f"/api/v1/cases/{case_id}/plans",
            headers={"X-CSRF-Token": c_csrf},
            json={
                "effective_start_date": "2025-01-01",
                "effective_end_date": "2030-12-31",
                "restrictions": "Active ROM within tolerance",
                "stop_instructions": "Stop on sharp pain",
                "exercises": [{"exercise_id": ex_id, "sets": 2, "reps_per_set": 5}],
            },
        ).json()
        approved = clin.post(
            f"/api/v1/plans/{plan['id']}/approve",
            headers={"X-CSRF-Token": c_csrf},
            json={"activate_immediately": True},
        ).json()
        plan_item = approved["exercises"][0]

    with TestClient(app) as p_client:
        p_csrf = login(p_client, "patient.p9@test.local", "PatientPass123!")
        sess = p_client.post(
            "/api/v1/sessions",
            headers={"X-CSRF-Token": p_csrf},
            json={
                "case_id": case_id,
                "plan_id": approved["id"],
                "plan_exercise_id": plan_item["id"],
                "affected_side": "right",
            },
        ).json()
        seq_payload = _make_sequence_payload(frame_count=32, amplitude_deg=28.0, side="right")
        p_client.post(
            f"/api/v1/sessions/{sess['id']}/sequence",
            headers={"X-CSRF-Token": p_csrf},
            json=seq_payload,
        )
        p_client.post(
            f"/api/v1/sessions/{sess['id']}/complete",
            headers={"X-CSRF-Token": p_csrf},
            json={
                "completed_reps": 10,
                "measured_rom_min_deg": -28.0,
                "measured_rom_max_deg": 28.0,
                "patient_pain_score": 2,
                "stopped_early": False,
                "rep_events": [],
            },
        )

    return app, case_id, sess["id"]


def test_missing_registry_and_schema_mismatch_report_unavailable(tmp_path: Path) -> None:
    missing_reg = tmp_path / "missing_registry.json"
    empty_reports = tmp_path / "empty_reports"
    settings = Settings(
        APP_ENV="development",
        DATABASE_URL=f"sqlite:///{(tmp_path / 'p9_missing.db').as_posix()}",
        PRIVATE_STORAGE_DIR=str(tmp_path / "storage"),
        MOVEMENT_MODEL_REGISTRY_PATH=str(missing_reg),
        MOVEMENT_REPORTS_DIR=str(empty_reports),
    )
    app, _, session_id = _setup_completed_patient_session(tmp_path, settings)

    with TestClient(app) as client:
        csrf = login(client, "patient.p9@test.local", "PatientPass123!")
        health = client.get("/api/v1/health").json()
        assert health["capabilities"]["movement_analysis"] == "unavailable"
        assert health["capabilities"]["outcome_forecasting"] == "unavailable"

        comp = client.get("/api/v1/models/comparison").json()
        assert comp["movement_pipeline_status"] == "unavailable"
        assert comp["movement_serving_status"] == "unavailable"
        assert comp["outcome_forecasting"]["status"] == "unavailable"

        inf_res = client.post(
            f"/api/v1/sessions/{session_id}/inference",
            headers={"X-CSRF-Token": csrf},
        )
        assert inf_res.status_code == 202
        assert inf_res.json()["status"] == "unavailable"

        # Schema mismatch registry is rejected cleanly as unavailable
        bad_reg = tmp_path / "bad_registry.json"
        bad_reg.write_text(
            json.dumps(
                {
                    "schema_version": "wrong_schema_v99",
                    "preprocessing_version": "hand21_sideon_v1",
                    "models": [],
                }
            ),
            encoding="utf-8",
        )
        app.state.settings.movement_model_registry_path = str(bad_reg)
        health_bad = client.get("/api/v1/health").json()
        assert health_bad["capabilities"]["movement_analysis"] == "unavailable"


def test_real_onnx_serving_comparison_idempotency_invalid_seq_and_worker_failure(
    tmp_path: Path, monkeypatch
) -> None:
    registry_path, reports_dir = _train_temp_movement_registry(tmp_path / "ml_run")
    settings = Settings(
        APP_ENV="development",
        DATABASE_URL=f"sqlite:///{(tmp_path / 'p9_real.db').as_posix()}",
        PRIVATE_STORAGE_DIR=str(tmp_path / "storage"),
        MOVEMENT_MODEL_REGISTRY_PATH=str(registry_path),
        MOVEMENT_REPORTS_DIR=str(reports_dir),
    )
    app, case_id, session_id = _setup_completed_patient_session(tmp_path, settings)

    with TestClient(app) as client:
        csrf = login(client, "patient.p9@test.local", "PatientPass123!")
        health_avail = client.get("/api/v1/health").json()
        assert health_avail["capabilities"]["movement_analysis"] == "available"

        # 1. Enqueue ONNX inference and poll until completed
        queued = client.post(
            f"/api/v1/sessions/{session_id}/inference",
            headers={"X-CSRF-Token": csrf},
            json={"idempotency_key": "run-once"},
        )
        assert queued.status_code == 202

        jobs = []
        for _ in range(50):
            jobs = client.get(f"/api/v1/sessions/{session_id}/inference").json()
            if jobs and jobs[0]["status"] in {"completed", "failed", "unavailable"}:
                break
            time.sleep(0.1)

        assert jobs[0]["status"] == "completed"
        preds = jobs[0]["predictions"]
        assert len(preds) == 8  # 4 models x 2 tasks
        for pred in preds:
            assert pred["status"] == "completed"
            assert pred["predicted_label"] is not None
            assert pred["latency_ms"] >= 0.0
            assert pred["preprocessing_version"] == "hand21_sideon_v1"

        # 2. Duplicate/idempotent retry reuses the same completed job without duplicating rows
        dup1 = client.post(
            f"/api/v1/sessions/{session_id}/inference",
            headers={"X-CSRF-Token": csrf},
            json={"idempotency_key": "run-once"},
        ).json()
        dup2 = client.post(
            f"/api/v1/sessions/{session_id}/inference",
            headers={"X-CSRF-Token": csrf},
        ).json()
        assert dup1["id"] == jobs[0]["id"]
        assert dup2["id"] == jobs[0]["id"]

        # 3. Comparison endpoint reflects generated metrics + observed DB serving latency
        comp = client.get("/api/v1/models/comparison").json()
        assert comp["movement_pipeline_status"] == "evaluated"
        assert comp["movement_serving_status"] == "available"
        assert comp["outcome_forecasting"]["status"] == "unavailable"
        ex_models = comp["tasks"]["exercise_recognition"]["models"]
        assert len(ex_models) == 4
        assert all(m["observed_prediction_count"] == 1 for m in ex_models)
        assert all(m["observed_mean_latency_ms"] is not None for m in ex_models)

        # 4. Invalid sequence (0 valid tracked frames) fails cleanly in worker
        # Create second session with all-dropped sequence
        case_data = client.get(f"/api/v1/cases/{case_id}").json()
        assert case_data["id"] == case_id
        plans = client.get(f"/api/v1/cases/{case_id}/plans").json()
        s_bad = client.post(
            "/api/v1/sessions",
            headers={"X-CSRF-Token": csrf},
            json={
                "case_id": case_id,
                "plan_id": plans[0]["id"],
                "plan_exercise_id": plans[0]["exercises"][0]["id"],
                "affected_side": "right",
            },
        ).json()
        bad_seq = _make_sequence_payload(
            frame_count=12, amplitude_deg=15.0, drop_indices=set(range(12)), side="right"
        )
        client.post(
            f"/api/v1/sessions/{s_bad['id']}/sequence",
            headers={"X-CSRF-Token": csrf},
            json=bad_seq,
        )
        client.post(
            f"/api/v1/sessions/{s_bad['id']}/inference",
            headers={"X-CSRF-Token": csrf},
        )
        bad_jobs = []
        for _ in range(40):
            bad_jobs = client.get(f"/api/v1/sessions/{s_bad['id']}/inference").json()
            if bad_jobs and bad_jobs[0]["status"] in {"failed", "completed", "unavailable"}:
                break
            time.sleep(0.1)
        assert bad_jobs[0]["status"] == "failed"
        assert "zero valid tracked hand frames" in (bad_jobs[0]["error_message"] or "")

        # 5. Simulated worker failure records clean 'failed' state without leaking stack traces
        def _boom(_artifact, _registry):
            raise RuntimeError("Simulated ONNX runtime failure")

        monkeypatch.setattr(movement_jobs, "run_movement_registry_inference", _boom)
        client.post(
            f"/api/v1/sessions/{session_id}/inference",
            headers={"X-CSRF-Token": csrf},
            json={"idempotency_key": "force-worker-fail"},
        )
        fail_jobs = []
        for _ in range(40):
            fail_jobs = client.get(f"/api/v1/sessions/{session_id}/inference").json()
            if fail_jobs and fail_jobs[0]["status"] in {"failed", "completed"}:
                break
            time.sleep(0.1)
        assert fail_jobs[0]["status"] == "failed"
        assert "Simulated ONNX runtime failure" in (fail_jobs[0]["error_message"] or "")
