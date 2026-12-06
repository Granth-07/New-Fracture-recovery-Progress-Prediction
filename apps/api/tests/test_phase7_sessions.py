import json
import math
from pathlib import Path

from alembic.config import Config
from fastapi.testclient import TestClient

from alembic import command
from app.core.config import Settings
from app.core.security import hash_password
from app.main import create_app
from app.models.user import User
from app.services.wrist_features import compute_sequence_features, evaluate_side_on_wrist_frame

FIXTURES_PATH = (
    Path(__file__).resolve().parents[3] / "ml" / "data" / "fixtures" / "wrist_parity_fixtures.json"
)


def make_settings(tmp_path: Path) -> Settings:
    db_path = tmp_path / "phase7.db"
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


def _make_sequence_payload(
    *,
    frame_count: int = 30,
    amplitude_deg: float = 30.0,
    baseline_deg: float = 0.0,
    drop_indices: set[int] | None = None,
    side: str = "right",
) -> dict:
    drop_indices = drop_indices or set()
    elbow_idx = 13 if side == "left" else 14
    wrist_idx = 15 if side == "left" else 16
    timestamps_ms: list[int] = []
    valid_mask: list[bool] = []
    pose_list: list[list[dict]] = []
    hands_list: list[list[list[dict]]] = []

    for i in range(frame_count):
        timestamps_ms.append(i * 33)
        is_drop = i in drop_indices
        valid_mask.append(not is_drop)
        angle_deg = baseline_deg + amplitude_deg * math.sin(2 * math.pi * 0.5 * i / 30.0)
        rad = math.radians(angle_deg)

        pose = [{"x": 0.0, "y": 0.0, "visibility": 0.0} for _ in range(33)]
        pose[elbow_idx] = {"x": 0.25, "y": 0.5, "visibility": 0.98}
        pose[wrist_idx] = {"x": 0.49, "y": 0.5, "visibility": 0.15 if is_drop else 0.98}

        hand = [{"x": 0.0, "y": 0.0} for _ in range(21)]
        hand[0] = {"x": 0.49, "y": 0.5}
        mcp_x = 0.49 + 0.14 * math.cos(rad)
        mcp_y = 0.5 + 0.14 * math.sin(rad)
        hand[5] = {"x": mcp_x, "y": mcp_y - 0.015}
        hand[9] = {"x": mcp_x, "y": mcp_y}
        hand[13] = {"x": mcp_x, "y": mcp_y + 0.015}
        hand[17] = {"x": mcp_x, "y": mcp_y + 0.03}

        pose_list.append(pose)
        hands_list.append([hand])

    return {
        "capture_protocol": "side_on_sagittal_v1",
        "preprocessing_version": "wrist_sagittal_iso_v1",
        "angle_unit": "degrees",
        "coordinate_convention": "isotropic_normalized_image_xy",
        "frame_width_px": 640,
        "frame_height_px": 640,
        "input_mirrored": False,
        "neutral_baseline_deg": baseline_deg,
        "timestamps_ms": timestamps_ms,
        "valid_mask": valid_mask,
        "pose_landmarks": pose_list,
        "hand_landmarks_list": hands_list,
    }


def _setup_active_plan_fixture(tmp_path: Path):
    settings = make_settings(tmp_path)
    migrate_db(settings)
    app = create_app(settings)

    seed_user(app, "admin@test.local", "Test Admin", "AdminPass123!", "admin")
    clin_id = seed_user(
        app, "clinician.p7@test.local", "Dr. Assigned", "ClinPass123!", "clinician"
    )
    seed_user(app, "clinician.other@test.local", "Dr. Other", "ClinPass456!", "clinician")

    with TestClient(app) as p1, TestClient(app) as p2:
        reg1 = p1.post(
            "/api/v1/auth/register",
            json={
                "email": "patient1.p7@test.local",
                "full_name": "Patient One",
                "password": "PatientPass123!",
            },
        )
        assert reg1.status_code == 201
        p1_csrf = reg1.json()["csrf_token"]

        p2.post(
            "/api/v1/auth/register",
            json={
                "email": "patient2.p7@test.local",
                "full_name": "Patient Two",
                "password": "PatientPass456!",
            },
        )

        case_res = p1.post(
            "/api/v1/cases",
            headers={"X-CSRF-Token": p1_csrf},
            json={"title": "Phase 7 Right Wrist Case", "affected_side": "right"},
        )
        assert case_res.status_code == 201
        case_id = case_res.json()["id"]

    with TestClient(app) as admin:
        admin_csrf = login(admin, "admin@test.local", "AdminPass123!")
        assign = admin.post(
            f"/api/v1/cases/{case_id}/assignment",
            headers={"X-CSRF-Token": admin_csrf},
            json={"clinician_id": clin_id},
        )
        assert assign.status_code == 200

    with TestClient(app) as clin:
        clin_csrf = login(clin, "clinician.p7@test.local", "ClinPass123!")
        catalog = clin.get("/api/v1/exercises").json()
        flex_ex = next(e for e in catalog if e["slug"] == "wrist_flexion_extension")
        dev_ex = next(e for e in catalog if e["tracking_support_status"] == "unavailable")

        plan_res = clin.post(
            f"/api/v1/cases/{case_id}/plans",
            headers={"X-CSRF-Token": clin_csrf},
            json={
                "effective_start_date": "2025-01-01",
                "effective_end_date": "2030-12-31",
                "review_date": "2027-01-15",
                "permitted_rom_min_deg": -35.0,
                "permitted_rom_max_deg": 35.0,
                "restrictions": "Active flexion/extension within comfort.",
                "stop_instructions": "Stop on sharp pain or tingling.",
                "flag_pain_threshold": 6,
                "flag_completeness_min": 0.7,
                "flag_rom_drop_deg": 10.0,
                "exercises": [
                    {
                        "exercise_id": flex_ex["id"],
                        "sets": 2,
                        "reps_per_set": 5,
                        "hold_seconds": 1,
                        "frequency_per_day": 2,
                        "target_rom_deg": 30.0,
                    },
                    {
                        "exercise_id": dev_ex["id"],
                        "sets": 2,
                        "reps_per_set": 5,
                        "hold_seconds": 1,
                        "frequency_per_day": 1,
                    },
                ],
            },
        )
        assert plan_res.status_code == 201
        plan_id = plan_res.json()["id"]

        approved = clin.post(
            f"/api/v1/plans/{plan_id}/approve",
            headers={"X-CSRF-Token": clin_csrf},
            json={"activate_immediately": True},
        )
        assert approved.status_code == 200
        active_plan = approved.json()

    return settings, app, case_id, active_plan


def test_python_wrist_feature_parity_on_shared_fixtures() -> None:
    fixtures = json.loads(FIXTURES_PATH.read_text(encoding="utf-8"))
    single_results = {}
    for item in fixtures["single_frames"]:
        res = evaluate_side_on_wrist_frame(
            pose_landmarks=item["pose_landmarks"],
            hand_landmarks_list=item["hand_landmarks_list"],
            frame_width=item["frame_width"],
            frame_height=item["frame_height"],
            affected_side=item["affected_side"],
            input_mirrored=item["input_mirrored"],
        )
        single_results[item["name"]] = res

    assert single_results["neutral_right"].valid is True
    assert abs((single_results["neutral_right"].raw_angle_deg or 0.0) - 0.0) < 0.01

    assert single_results["flexion_35_right_16_9"].valid is True
    # Notice isotropic aspect scaling (1280/720) -> matches exact TS value within < 0.01 deg
    assert 21.0 < (single_results["flexion_35_right_16_9"].raw_angle_deg or 0.0) < 22.0

    assert single_results["extension_28_left_mirrored"].valid is True
    assert -17.5 < (single_results["extension_28_left_mirrored"].raw_angle_deg or 0.0) < -16.0

    assert single_results["low_visibility_drop"].valid is False
    assert single_results["low_visibility_drop"].quality_issue == "low_landmark_visibility"
    assert single_results["foreshortened_view_drop"].valid is False
    assert single_results["foreshortened_view_drop"].quality_issue == "foreshortened_view"

    seq_cfg = fixtures["sequence"]
    summary = compute_sequence_features(
        seq_cfg["frames"],
        frame_width=seq_cfg["frame_width"],
        frame_height=seq_cfg["frame_height"],
        affected_side=seq_cfg["affected_side"],
        neutral_baseline_deg=seq_cfg["neutral_baseline_deg"],
        input_mirrored=seq_cfg["input_mirrored"],
    )
    assert summary["frame_count"] == 60
    assert summary["valid_frame_count"] == 56
    assert summary["dropped_frame_count"] == 4
    assert summary["tracking_completeness_ratio"] == round(56 / 60, 4)
    assert summary["measured_rom_min_deg"] == -19.25
    assert summary["measured_rom_max_deg"] == 16.0
    assert summary["measured_rom_span_deg"] == 35.25


def test_session_validation_permissions_idempotency_baseline_flags_and_restart_persistence(
    tmp_path: Path,
) -> None:
    settings, app, case_id, active_plan = _setup_active_plan_fixture(tmp_path)
    plan_id = active_plan["id"]
    flex_item = next(
        item
        for item in active_plan["exercises"]
        if item["exercise_slug"] == "wrist_flexion_extension"
    )
    unsupported_item = next(
        item
        for item in active_plan["exercises"]
        if item["tracking_support_status"] == "unavailable"
    )

    with TestClient(app) as p1, TestClient(app) as p2, TestClient(app) as clin:
        p1_csrf = login(p1, "patient1.p7@test.local", "PatientPass123!")
        p2_csrf = login(p2, "patient2.p7@test.local", "PatientPass456!")
        clin_csrf = login(clin, "clinician.p7@test.local", "ClinPass123!")

        # 1. Validation & permission errors
        # Another patient cannot start a session for patient1's case (403)
        assert (
            p2.post(
                "/api/v1/sessions",
                headers={"X-CSRF-Token": p2_csrf},
                json={
                    "case_id": case_id,
                    "plan_id": plan_id,
                    "plan_exercise_id": flex_item["id"],
                    "affected_side": "right",
                },
            ).status_code
            == 403
        )
        # Clinician cannot create patient session (403)
        assert (
            clin.post(
                "/api/v1/sessions",
                headers={"X-CSRF-Token": clin_csrf},
                json={
                    "case_id": case_id,
                    "plan_id": plan_id,
                    "plan_exercise_id": flex_item["id"],
                    "affected_side": "right",
                },
            ).status_code
            == 403
        )
        # Mismatched anatomical side rejected (422)
        assert (
            p1.post(
                "/api/v1/sessions",
                headers={"X-CSRF-Token": p1_csrf},
                json={
                    "case_id": case_id,
                    "plan_id": plan_id,
                    "plan_exercise_id": flex_item["id"],
                    "affected_side": "left",
                },
            ).status_code
            == 422
        )
        # Unsupported exercise rejected (422)
        assert (
            p1.post(
                "/api/v1/sessions",
                headers={"X-CSRF-Token": p1_csrf},
                json={
                    "case_id": case_id,
                    "plan_id": plan_id,
                    "plan_exercise_id": unsupported_item["id"],
                    "affected_side": "right",
                },
            ).status_code
            == 422
        )
        # Stale plan version rejected (409)
        assert (
            p1.post(
                "/api/v1/sessions",
                headers={"X-CSRF-Token": p1_csrf},
                json={
                    "case_id": case_id,
                    "plan_id": plan_id,
                    "plan_version_number": 99,
                    "plan_exercise_id": flex_item["id"],
                    "affected_side": "right",
                },
            ).status_code
            == 409
        )

        # Helper to record one full session cleanly
        def record_session(
            *,
            idem_key: str,
            amplitude_deg: float,
            pain_score: int,
            reps: int = 10,
            drop_indices: set[int] | None = None,
            input_source: str = "live_webcam",
        ) -> dict:
            create_res = p1.post(
                "/api/v1/sessions",
                headers={"X-CSRF-Token": p1_csrf},
                json={
                    "case_id": case_id,
                    "plan_id": plan_id,
                    "plan_version_number": 1,
                    "plan_exercise_id": flex_item["id"],
                    "exercise_id": flex_item["exercise_id"],
                    "affected_side": "right",
                    "capture_protocol": "side_on_sagittal_v1",
                    "input_source": input_source,
                    "idempotency_key": idem_key,
                },
            )
            assert create_res.status_code == 201
            sid = create_res.json()["id"]

            # Retry create with identical idempotency key returns same session ID
            retry_res = p1.post(
                "/api/v1/sessions",
                headers={"X-CSRF-Token": p1_csrf},
                json={
                    "case_id": case_id,
                    "plan_id": plan_id,
                    "plan_version_number": 1,
                    "plan_exercise_id": flex_item["id"],
                    "exercise_id": flex_item["exercise_id"],
                    "affected_side": "right",
                    "capture_protocol": "side_on_sagittal_v1",
                    "input_source": input_source,
                    "idempotency_key": idem_key,
                },
            )
            assert retry_res.json()["id"] == sid

            seq_payload = _make_sequence_payload(
                frame_count=30,
                amplitude_deg=amplitude_deg,
                drop_indices=drop_indices,
                side="right",
            )
            up_res = p1.post(
                f"/api/v1/sessions/{sid}/sequence",
                headers={"X-CSRF-Token": p1_csrf},
                json=seq_payload,
            )
            assert up_res.status_code == 200

            comp_payload = {
                "completed_reps": reps,
                "measured_rom_min_deg": round(-amplitude_deg, 2),
                "measured_rom_max_deg": round(amplitude_deg, 2),
                "calibration_neutral_deg": 0.0,
                "calibration_std_deg": 1.1,
                "patient_pain_score": pain_score,
                "patient_pain_notes": "Synthetic test check-in",
                "stopped_early": False,
                "rep_events": [
                    {
                        "rep_index": r + 1,
                        "started_ms": r * 2000,
                        "ended_ms": (r + 1) * 2000,
                        "peak_flexion_deg": amplitude_deg,
                        "peak_extension_deg": -amplitude_deg,
                        "within_clinician_rom": amplitude_deg <= 35.0,
                    }
                    for r in range(reps)
                ],
            }
            comp1 = p1.post(
                f"/api/v1/sessions/{sid}/complete",
                headers={"X-CSRF-Token": p1_csrf},
                json=comp_payload,
            )
            assert comp1.status_code == 200
            # Idempotent retry of complete & analyze must not duplicate rep_events or flags
            comp2 = p1.post(
                f"/api/v1/sessions/{sid}/complete",
                headers={"X-CSRF-Token": p1_csrf},
                json=comp_payload,
            )
            assert comp2.status_code == 200
            assert len(comp2.json()["rep_events"]) == len(comp1.json()["rep_events"])

            an1 = p1.post(f"/api/v1/sessions/{sid}/analyze", headers={"X-CSRF-Token": p1_csrf})
            an2 = p1.post(f"/api/v1/sessions/{sid}/analyze", headers={"X-CSRF-Token": p1_csrf})
            assert an1.status_code == 200
            assert an2.status_code == 200
            assert len(an2.json()["flags"]) == len(an1.json()["flags"])
            return an2.json()

        # Sequence validation checks (non-monotonic timestamp + invalid landmark count)
        tmp_sess = p1.post(
            "/api/v1/sessions",
            headers={"X-CSRF-Token": p1_csrf},
            json={
                "case_id": case_id,
                "plan_id": plan_id,
                "plan_exercise_id": flex_item["id"],
                "affected_side": "right",
                "idempotency_key": "bad-seq-test",
            },
        ).json()
        bad_seq = _make_sequence_payload(frame_count=5)
        bad_seq["timestamps_ms"] = [0, 50, 40, 80, 90]  # non-monotonic
        assert (
            p1.post(
                f"/api/v1/sessions/{tmp_sess['id']}/sequence",
                headers={"X-CSRF-Token": p1_csrf},
                json=bad_seq,
            ).status_code
            == 422
        )
        bad_dims = _make_sequence_payload(frame_count=5)
        bad_dims["pose_landmarks"][0] = bad_dims["pose_landmarks"][0][:10]  # wrong count != 33
        assert (
            p1.post(
                f"/api/v1/sessions/{tmp_sess['id']}/sequence",
                headers={"X-CSRF-Token": p1_csrf},
                json=bad_dims,
            ).status_code
            == 422
        )

        # 2. Record Sessions 1 & 2 + 1 low-completeness + 1 replay -> still < 3 valid comparable
        s1 = record_session(idem_key="valid-1", amplitude_deg=25.0, pain_score=2, reps=10)
        s2 = record_session(idem_key="valid-2", amplitude_deg=26.0, pain_score=2, reps=10)
        low_q = record_session(
            idem_key="low-quality",
            amplitude_deg=24.0,
            pain_score=2,
            drop_indices=set(range(0, 15)),  # 50% < 70% threshold
        )
        replay = record_session(
            idem_key="replay-only",
            amplitude_deg=28.0,
            pain_score=1,
            input_source="recorded_replay",
        )
        assert s1["is_valid_comparable"] is True
        assert s2["is_valid_comparable"] is True
        assert low_q["is_valid_comparable"] is False
        assert replay["is_valid_comparable"] is False
        assert any(f["flag_code"] == "low_tracking_completeness" for f in low_q["flags"])

        trend_early = p1.get(f"/api/v1/cases/{case_id}/trend").json()
        assert trend_early["baseline_status"] == "insufficient_baseline_data"
        assert trend_early["baseline"] is None
        assert trend_early["comparable_session_count"] == 2
        assert trend_early["excluded_session_count"] == 2

        # 3. Record Session 3 (comparable) -> establishes 3-session baseline (~51.3 deg mean span)
        record_session(idem_key="valid-3", amplitude_deg=26.0, pain_score=2, reps=10)
        trend_base = p1.get(f"/api/v1/cases/{case_id}/trend").json()
        assert trend_base["baseline_status"] == "established"
        assert trend_base["baseline"]["session_count"] == 3
        assert trend_base["outcome_forecasting_status"] == "unavailable"

        # 4. Session 4: ROM drops sharply to +/- 10 deg (span 20 vs ~51.3 baseline), pain 7/10
        s4 = record_session(idem_key="valid-4-flag", amplitude_deg=10.0, pain_score=7, reps=4)
        codes = {f["flag_code"] for f in s4["flags"]}
        assert "high_pain_reported" in codes
        assert "significant_rom_drop" in codes

        # Record Session 5: exceeds clinician permitted +/- 35 deg limit (+/- 42 deg)
        s5 = record_session(idem_key="valid-5-over-rom", amplitude_deg=42.0, pain_score=2, reps=8)
        assert "rom_exceeded_clinician_limit" in {f["flag_code"] for f in s5["flags"]}

        # Patient cannot resolve clinician flags (403); assigned clinician CAN without altering plan
        flag_id = s4["flags"][0]["id"]
        assert (
            p1.patch(
                f"/api/v1/flags/{flag_id}",
                headers={"X-CSRF-Token": p1_csrf},
                json={"status": "resolved"},
            ).status_code
            == 403
        )
        res_flag = clin.patch(
            f"/api/v1/flags/{flag_id}",
            headers={"X-CSRF-Token": clin_csrf},
            json={
                "status": "resolved",
                "clinician_notes": "Reviewed with patient; schedule follow-up",
            },
        )
        assert res_flag.status_code == 200
        assert res_flag.json()["status"] == "resolved"

        # Active plan status was NOT automatically mutated by any flag
        plans_after = clin.get(f"/api/v1/cases/{case_id}/plans").json()
        assert plans_after[0]["status"] == "active"

        # P2 isolation check on trend/sessions
        assert p2.get(f"/api/v1/cases/{case_id}/trend").status_code == 403
        assert p2.get(f"/api/v1/cases/{case_id}/sessions").status_code == 403

    # 5. Restart app and verify persistence across restart
    restarted_app = create_app(settings)
    with TestClient(restarted_app) as clin_restarted:
        login(clin_restarted, "clinician.p7@test.local", "ClinPass123!")
        persisted_trend = clin_restarted.get(f"/api/v1/cases/{case_id}/trend").json()
        assert persisted_trend["baseline_status"] == "established"
        assert persisted_trend["comparable_session_count"] == 5
        assert persisted_trend["excluded_session_count"] == 2


def test_sequence_upload_accepts_extrapolated_off_frame_pose_landmarks(tmp_path: Path) -> None:
    """Seated webcam PoseLandmarker predicts lower-body coordinates beyond [0, 1.25]."""
    _, app, case_id, active_plan = _setup_active_plan_fixture(tmp_path)
    flex_item = next(
        item
        for item in active_plan["exercises"]
        if item["exercise_slug"] == "wrist_flexion_extension"
    )
    with TestClient(app) as p1:
        p1_csrf = login(p1, "patient1.p7@test.local", "PatientPass123!")
        sess = p1.post(
            "/api/v1/sessions",
            headers={"X-CSRF-Token": p1_csrf},
            json={
                "case_id": case_id,
                "plan_id": active_plan["id"],
                "plan_version_number": active_plan["version_number"],
                "plan_exercise_id": flex_item["id"],
                "affected_side": "right",
                "capture_protocol": "side_on_sagittal_v1",
                "input_source": "live_webcam",
            },
        )
        assert sess.status_code == 201
        sess_id = sess.json()["id"]

        payload = _make_sequence_payload(frame_count=12, amplitude_deg=20.0, side="right")
        # Simulate extrapolated knee/ankle keypoints far below seated webcam crop (y=2.45)
        for pose in payload["pose_landmarks"]:
            if pose is not None:
                pose[25]["y"] = 2.45
                pose[28]["y"] = 3.15
                pose[28]["x"] = -0.45

        seq_res = p1.post(
            f"/api/v1/sessions/{sess_id}/sequence",
            headers={"X-CSRF-Token": p1_csrf},
            json=payload,
        )
        assert seq_res.status_code == 200, seq_res.text

        # Wildly out-of-range adversarial payloads (>10.0) are still rejected with 422
        payload["pose_landmarks"][0][28]["y"] = 50.0
        bad_res = p1.post(
            f"/api/v1/sessions/{sess_id}/sequence",
            headers={"X-CSRF-Token": p1_csrf},
            json=payload,
        )
        assert bad_res.status_code == 422


def test_out_of_range_reps_are_flagged_and_excluded_from_adherence(tmp_path: Path) -> None:
    """Out-of-range cycles preserve data and flag reps without crediting plan adherence."""
    _, app, case_id, active_plan = _setup_active_plan_fixture(tmp_path)
    # Fixture active_plan permits [-35.0, +35.0] and prescribes 1 set x 10 reps.
    flex_item = next(
        item
        for item in active_plan["exercises"]
        if item["exercise_slug"] == "wrist_flexion_extension"
    )
    with TestClient(app) as p1:
        p1_csrf = login(p1, "patient1.p7@test.local", "PatientPass123!")
        sess = p1.post(
            "/api/v1/sessions",
            headers={"X-CSRF-Token": p1_csrf},
            json={
                "case_id": case_id,
                "plan_id": active_plan["id"],
                "plan_version_number": active_plan["version_number"],
                "plan_exercise_id": flex_item["id"],
                "affected_side": "right",
                "capture_protocol": "side_on_sagittal_v1",
                "input_source": "live_webcam",
                "idempotency_key": "incomplete-rom-check",
            },
        )
        assert sess.status_code == 201
        sess_id = sess.json()["id"]

        seq_payload = _make_sequence_payload(frame_count=24, amplitude_deg=30.0, side="right")
        assert (
            p1.post(
                f"/api/v1/sessions/{sess_id}/sequence",
                headers={"X-CSRF-Token": p1_csrf},
                json=seq_payload,
            ).status_code
            == 200
        )

        # 6 detected cycles: 4 within [-35, +35], 2 exceeding (-74.7 deg),
        # with one out-of-range rep misreported as within_clinician_rom=True.
        rep_events = [
            {
                "rep_index": i + 1,
                "started_ms": i * 2000,
                "ended_ms": (i + 1) * 2000,
                "peak_flexion_deg": 28.0,
                "peak_extension_deg": -74.7 if i >= 4 else -28.0,
                "within_clinician_rom": True if i == 4 else (i < 4),
            }
            for i in range(6)
        ]
        comp_res = p1.post(
            f"/api/v1/sessions/{sess_id}/complete",
            headers={"X-CSRF-Token": p1_csrf},
            json={
                "completed_reps": 6,
                "measured_rom_min_deg": -74.7,
                "measured_rom_max_deg": 28.0,
                "calibration_neutral_deg": 0.0,
                "calibration_std_deg": 1.0,
                "patient_pain_score": 3,
                "stopped_early": True,
                "stop_reason": "Paused after exceeding clinician ROM boundary",
                "rep_events": rep_events,
            },
        )
        assert comp_res.status_code == 200
        body = comp_res.json()
        assert body["stopped_early"] is True
        assert body["completed_reps"] == 6
        assert body["compliant_reps"] == 4
        assert body["out_of_range_reps"] == 2
        assert body["unverified_reps"] == 0
        # Only the 4 compliant reps count toward the 10-rep plan (0.4), NOT 6/10 (0.6).
        assert body["adherence_ratio"] == 0.4
        assert body["rep_events"][4]["within_clinician_rom"] is False
        assert body["rep_events"][4]["compliance_status"] == "verified_outside_rom"
        assert body["rep_events"][5]["within_clinician_rom"] is False
        assert body["rep_events"][5]["compliance_status"] == "verified_outside_rom"
        assert any(f["flag_code"] == "rom_exceeded_clinician_limit" for f in body["flags"])


def test_rep_compliance_three_states_and_event_validation(tmp_path: Path) -> None:
    """Verify missing peaks, fewer events, duplicates, mixed states, and full valid reps."""
    _, app, case_id, active_plan = _setup_active_plan_fixture(tmp_path)
    # Active plan permits [-35.0, +35.0] and prescribes 1 set x 10 reps.
    flex_item = next(
        item
        for item in active_plan["exercises"]
        if item["exercise_slug"] == "wrist_flexion_extension"
    )
    with TestClient(app) as p1:
        p1_csrf = login(p1, "patient1.p7@test.local", "PatientPass123!")

        def start_and_upload(idem_key: str) -> str:
            res = p1.post(
                "/api/v1/sessions",
                headers={"X-CSRF-Token": p1_csrf},
                json={
                    "case_id": case_id,
                    "plan_id": active_plan["id"],
                    "plan_version_number": active_plan["version_number"],
                    "plan_exercise_id": flex_item["id"],
                    "affected_side": "right",
                    "capture_protocol": "side_on_sagittal_v1",
                    "input_source": "live_webcam",
                    "idempotency_key": idem_key,
                },
            )
            assert res.status_code == 201
            sid = res.json()["id"]
            up = p1.post(
                f"/api/v1/sessions/{sid}/sequence",
                headers={"X-CSRF-Token": p1_csrf},
                json=_make_sequence_payload(frame_count=16, amplitude_deg=25.0, side="right"),
            )
            assert up.status_code == 200
            return sid

        # 1. Duplicate repetition indices and event counts > completed_reps -> 422
        sid_val = start_and_upload("val-dup-count")
        dup_res = p1.post(
            f"/api/v1/sessions/{sid_val}/complete",
            headers={"X-CSRF-Token": p1_csrf},
            json={
                "completed_reps": 2,
                "measured_rom_min_deg": -25.0,
                "measured_rom_max_deg": 25.0,
                "patient_pain_score": 1,
                "rep_events": [
                    {
                        "rep_index": 1,
                        "started_ms": 0,
                        "ended_ms": 1000,
                        "peak_flexion_deg": 25.0,
                        "peak_extension_deg": -25.0,
                        "within_clinician_rom": True,
                    },
                    {
                        "rep_index": 1,
                        "started_ms": 1000,
                        "ended_ms": 2000,
                        "peak_flexion_deg": 25.0,
                        "peak_extension_deg": -25.0,
                        "within_clinician_rom": True,
                    },
                ],
            },
        )
        assert dup_res.status_code == 422

        too_many_res = p1.post(
            f"/api/v1/sessions/{sid_val}/complete",
            headers={"X-CSRF-Token": p1_csrf},
            json={
                "completed_reps": 1,
                "measured_rom_min_deg": -25.0,
                "measured_rom_max_deg": 25.0,
                "patient_pain_score": 1,
                "rep_events": [
                    {
                        "rep_index": 1,
                        "started_ms": 0,
                        "ended_ms": 1000,
                        "peak_flexion_deg": 25.0,
                        "peak_extension_deg": -25.0,
                        "within_clinician_rom": True,
                    },
                    {
                        "rep_index": 2,
                        "started_ms": 1000,
                        "ended_ms": 2000,
                        "peak_flexion_deg": 25.0,
                        "peak_extension_deg": -25.0,
                        "within_clinician_rom": True,
                    },
                ],
            },
        )
        assert too_many_res.status_code == 422

        # 2. Missing peak angles: neither credited as compliant NOR flagged out of range
        sid_missing_peaks = start_and_upload("missing-peaks")
        res_missing = p1.post(
            f"/api/v1/sessions/{sid_missing_peaks}/complete",
            headers={"X-CSRF-Token": p1_csrf},
            json={
                "completed_reps": 2,
                "measured_rom_min_deg": -25.0,
                "measured_rom_max_deg": 25.0,
                "patient_pain_score": 1,
                "stopped_early": True,
                "rep_events": [
                    {
                        "rep_index": 1,
                        "started_ms": 0,
                        "ended_ms": 1500,
                        "peak_flexion_deg": 25.0,
                        "peak_extension_deg": None,
                        "within_clinician_rom": True,
                    },
                    {
                        "rep_index": 2,
                        "started_ms": 1500,
                        "ended_ms": 3000,
                        "peak_flexion_deg": None,
                        "peak_extension_deg": None,
                        "within_clinician_rom": True,
                    },
                ],
            },
        )
        assert res_missing.status_code == 200
        body_missing = res_missing.json()
        assert body_missing["completed_reps"] == 2
        assert body_missing["compliant_reps"] == 0
        assert body_missing["out_of_range_reps"] == 0
        assert body_missing["unverified_reps"] == 2
        assert body_missing["adherence_ratio"] == 0.0
        assert [e["compliance_status"] for e in body_missing["rep_events"]] == [
            "unverified",
            "unverified",
        ]
        assert not any(
            f["flag_code"] == "rom_exceeded_clinician_limit" for f in body_missing["flags"]
        )

        # Verify read-back via GET preserves unverified status cleanly without re-labeling
        fetched_missing = p1.get(f"/api/v1/sessions/{sid_missing_peaks}").json()
        assert fetched_missing["unverified_reps"] == 2
        assert fetched_missing["out_of_range_reps"] == 0
        assert fetched_missing["compliant_reps"] == 0

        # 3. Fewer events than reported repetitions (completed=10, only 4 valid events)
        sid_fewer = start_and_upload("fewer-events")
        res_fewer = p1.post(
            f"/api/v1/sessions/{sid_fewer}/complete",
            headers={"X-CSRF-Token": p1_csrf},
            json={
                "completed_reps": 10,
                "measured_rom_min_deg": -28.0,
                "measured_rom_max_deg": 28.0,
                "patient_pain_score": 1,
                "rep_events": [
                    {
                        "rep_index": i + 1,
                        "started_ms": i * 1500,
                        "ended_ms": (i + 1) * 1500,
                        "peak_flexion_deg": 28.0,
                        "peak_extension_deg": -28.0,
                        "within_clinician_rom": True,
                    }
                    for i in range(4)
                ],
            },
        )
        assert res_fewer.status_code == 200
        body_fewer = res_fewer.json()
        assert body_fewer["completed_reps"] == 10
        assert body_fewer["compliant_reps"] == 4
        assert body_fewer["out_of_range_reps"] == 0
        assert body_fewer["unverified_reps"] == 6
        assert body_fewer["adherence_ratio"] == 0.4

        # 4. Mixed compliant (3), out-of-range (2), missing-angle unverified (1), missing events (2)
        sid_mixed = start_and_upload("mixed-states")
        res_mixed = p1.post(
            f"/api/v1/sessions/{sid_mixed}/complete",
            headers={"X-CSRF-Token": p1_csrf},
            json={
                "completed_reps": 8,
                "measured_rom_min_deg": -74.7,
                "measured_rom_max_deg": 28.0,
                "patient_pain_score": 2,
                "stopped_early": True,
                "rep_events": [
                    *[
                        {
                            "rep_index": i + 1,
                            "started_ms": i * 1500,
                            "ended_ms": (i + 1) * 1500,
                            "peak_flexion_deg": 26.0,
                            "peak_extension_deg": -26.0,
                            "within_clinician_rom": True,
                        }
                        for i in range(3)
                    ],
                    {
                        "rep_index": 4,
                        "started_ms": 4500,
                        "ended_ms": 6000,
                        "peak_flexion_deg": 26.0,
                        "peak_extension_deg": -74.7,
                        "within_clinician_rom": True,  # server overrides to verified_outside_rom
                    },
                    {
                        "rep_index": 5,
                        "started_ms": 6000,
                        "ended_ms": 7500,
                        "peak_flexion_deg": 26.0,
                        "peak_extension_deg": -50.0,
                        "within_clinician_rom": False,
                    },
                    {
                        "rep_index": 6,
                        "started_ms": 7500,
                        "ended_ms": 9000,
                        "peak_flexion_deg": 26.0,
                        "peak_extension_deg": None,  # unverified
                        "within_clinician_rom": True,
                    },
                ],
            },
        )
        assert res_mixed.status_code == 200
        body_mixed = res_mixed.json()
        assert body_mixed["completed_reps"] == 8
        assert body_mixed["compliant_reps"] == 3
        assert body_mixed["out_of_range_reps"] == 2
        assert body_mixed["unverified_reps"] == 3  # 1 missing peak + 2 missing events
        assert body_mixed["adherence_ratio"] == 0.3
        assert [e["compliance_status"] for e in body_mixed["rep_events"]] == [
            "verified_within_rom",
            "verified_within_rom",
            "verified_within_rom",
            "verified_outside_rom",
            "verified_outside_rom",
            "unverified",
        ]
        rom_flags = [
            f for f in body_mixed["flags"] if f["flag_code"] == "rom_exceeded_clinician_limit"
        ]
        assert len(rom_flags) == 1
        assert "2/8 repetition(s)" in rom_flags[0]["evidence_summary"]

        # 5. Fully recorded valid repetitions -> full adherence 1.0
        sid_full = start_and_upload("full-valid")
        res_full = p1.post(
            f"/api/v1/sessions/{sid_full}/complete",
            headers={"X-CSRF-Token": p1_csrf},
            json={
                "completed_reps": 10,
                "measured_rom_min_deg": -28.0,
                "measured_rom_max_deg": 28.0,
                "patient_pain_score": 1,
                "rep_events": [
                    {
                        "rep_index": i + 1,
                        "started_ms": i * 1500,
                        "ended_ms": (i + 1) * 1500,
                        "peak_flexion_deg": 28.0,
                        "peak_extension_deg": -28.0,
                        "within_clinician_rom": True,
                    }
                    for i in range(10)
                ],
            },
        )
        assert res_full.status_code == 200
        body_full = res_full.json()
        assert body_full["completed_reps"] == 10
        assert body_full["compliant_reps"] == 10
        assert body_full["out_of_range_reps"] == 0
        assert body_full["unverified_reps"] == 0
        assert body_full["adherence_ratio"] == 1.0
        assert all(e["compliance_status"] == "verified_within_rom" for e in body_full["rep_events"])
