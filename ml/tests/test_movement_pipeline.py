import json
from pathlib import Path

import numpy as np
import pytest

from ml.src.datasets import (
    DatasetValidationError,
    SequencePreprocessor,
    create_subject_splits,
    load_manifest_and_windows,
    verify_forecasting_task_eligibility,
)
from ml.src.extract import (
    DEFAULT_HAND_MODEL_PATH,
    build_sequence_from_raw_frames,
    extract_landmarks_from_video,
    save_extracted_sequence,
)
from ml.src.train import run_movement_pipeline


def _synthetic_hand_sequence(
    *,
    num_frames: int,
    exercise: str,
    quality: str,
    seed: int,
) -> tuple[list[np.ndarray | None], list[int]]:
    rng = np.random.default_rng(seed)
    frames: list[np.ndarray | None] = []
    timestamps: list[int] = []

    for t in range(num_frames):
        timestamps.append(t * 33)
        if quality == "uninterpretable_capture" and t % 2 == 0:
            frames.append(None)
            continue

        pts = np.zeros((21, 3), dtype=np.float32)
        # Wrist at center
        pts[0] = [0.4, 0.5, 0.0]
        phase = 2.0 * np.pi * (t / 24.0)
        amp = 0.05 if quality == "restricted_rom_observed" else 0.14

        if exercise == "wrist_flexion_extension":
            dy = amp * np.sin(phase)
            dx = 0.14 * np.cos(phase * 0.3)
        else:  # wrist_radial_ulnar_deviation
            dx = amp * np.sin(phase)
            dy = 0.04 * np.cos(phase)

        for finger_idx, base in enumerate((1, 5, 9, 13, 17)):
            offset_y = (finger_idx - 2) * 0.015
            for k in range(4):
                pts[base + k] = [
                    0.4 + (dx + 0.04 * (k + 1)),
                    0.5 + offset_y + dy * (0.4 + 0.2 * k),
                    0.01 * k,
                ]
        pts += rng.normal(0.0, 0.002, size=(21, 3)).astype(np.float32)
        frames.append(pts)

    return frames, timestamps


def test_opencv_video_extraction_and_validation(tmp_path: Path) -> None:
    import cv2

    video_path = tmp_path / "synthetic_blank.avi"
    writer = cv2.VideoWriter(
        str(video_path),
        cv2.VideoWriter_fourcc(*"MJPG"),
        15.0,
        (160, 120),
    )
    for i in range(6):
        frame = np.full((120, 160, 3), fill_value=20 + i * 10, dtype=np.uint8)
        writer.write(frame)
    writer.release()

    if DEFAULT_HAND_MODEL_PATH.exists():
        extracted = extract_landmarks_from_video(video_path, hand_model_path=DEFAULT_HAND_MODEL_PATH)
        assert extracted.landmarks.shape == (6, 21, 3)
        assert extracted.valid_mask.shape == (6,)
        assert extracted.metadata["raw_video_retained"] is False
    else:
        pytest.skip("Local hand_landmarker.task not staged in test environment.")


def test_manifest_guards_subject_splits_and_forecasting_leakage(tmp_path: Path) -> None:
    import pandas as pd

    # 1. Forecasting rejects missing labels / simulated-only cohorts / future leakage
    assert verify_forecasting_task_eligibility(None)["status"] == "unavailable"
    sim_df = pd.DataFrame(
        [
            {
                "cohort_type": "healthy_volunteer_simulated_limitation",
                "captured_at_utc": "2026-01-01T00:00:00Z",
                "outcome_captured_at_utc": "2026-02-01T00:00:00Z",
                "follow_up_rom": 45.0,
            }
        ]
    )
    assert (
        verify_forecasting_task_eligibility(
            sim_df, outcome_column="follow_up_rom", horizon_days=14
        )["status"]
        == "unavailable"
    )

    leak_df = pd.DataFrame(
        [
            {
                "cohort_type": "patient_wrist_fracture",
                "captured_at_utc": "2026-01-10T00:00:00Z",
                "outcome_captured_at_utc": "2026-01-12T00:00:00Z",
                "follow_up_rom": 45.0,
            }
        ]
    )
    with pytest.raises(DatasetValidationError, match="Future-session leakage"):
        verify_forecasting_task_eligibility(
            leak_df, outcome_column="follow_up_rom", horizon_days=14
        )

    # 2. SequencePreprocessor rejects transform before fit
    prep = SequencePreprocessor()
    with pytest.raises(RuntimeError):
        prep.transform(np.zeros((2, 8, 21, 3), dtype=np.float32), np.ones((2, 8), dtype=bool))

    # 3. Manifest rejects forbidden healing stage label ("Early")
    npz_path = tmp_path / "s1.npz"
    raw_f, ts = _synthetic_hand_sequence(
        num_frames=32,
        exercise="wrist_flexion_extension",
        quality="adequate_form",
        seed=1,
    )
    seq = build_sequence_from_raw_frames(raw_f, ts, frame_width=640, frame_height=480)
    save_extracted_sequence(seq, npz_path)

    bad_manifest = tmp_path / "bad_manifest.csv"
    pd.DataFrame(
        [
            {
                "session_id": "sess_1",
                "subject_id": "subj_1",
                "cohort_type": "patient_wrist_fracture",
                "consent_verified": True,
                "consent_id": "c-1",
                "consent_timestamp_utc": "2026-01-01T00:00:00Z",
                "exercise_label": "wrist_flexion_extension",
                "quality_label": "Early",
                "affected_side": "right",
                "captured_at_utc": "2026-01-02T00:00:00Z",
                "reviewer_id": "clin_1",
                "landmark_or_video_path": str(npz_path),
            }
        ]
    ).to_csv(bad_manifest, index=False)

    with pytest.raises(DatasetValidationError, match="Forbidden biological healing stage"):
        load_manifest_and_windows(bad_manifest)


def test_missing_dataset_reports_blocked_without_mock_artifacts(tmp_path: Path) -> None:
    config = json.loads(Path("ml/configs/movement_pipeline.json").read_text(encoding="utf-8"))
    missing_manifest = tmp_path / "does_not_exist.csv"
    reports_dir = tmp_path / "reports"
    artifacts_dir = tmp_path / "artifacts"

    res = run_movement_pipeline(
        config,
        manifest_override=missing_manifest,
        artifacts_override=artifacts_dir,
        reports_override=reports_dir,
        splits_override=tmp_path / "splits",
    )
    assert res["status"] == "blocked"
    assert res["checkpoints_created"] == []
    assert res["outcome_forecasting"]["status"] == "unavailable"
    assert not artifacts_dir.exists()
    assert (reports_dir / "movement_training_status.json").exists()


def test_end_to_end_four_models_subject_splits_eval_and_onnx_parity(tmp_path: Path) -> None:
    import pandas as pd

    rows = []
    # Create 6 distinct subjects with multiple sessions & cohorts separated explicitly
    for subj_i in range(6):
        subject_id = f"subj_test_{subj_i}"
        cohort = (
            "healthy_volunteer_simulated_limitation"
            if subj_i % 2 == 0
            else "patient_wrist_fracture"
        )
        for ex in ("wrist_flexion_extension", "wrist_radial_ulnar_deviation"):
            for qual in ("adequate_form", "restricted_rom_observed"):
                sess_id = f"{subject_id}_{ex[:5]}_{qual[:4]}"
                npz_path = tmp_path / "landmarks" / f"{sess_id}.npz"
                raw_f, ts = _synthetic_hand_sequence(
                    num_frames=36,
                    exercise=ex,
                    quality=qual,
                    seed=subj_i * 100 + len(rows),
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
                        "consent_id": f"irb-{subj_i}",
                        "consent_timestamp_utc": "2026-01-01T00:00:00Z",
                        "exercise_label": ex,
                        "quality_label": qual,
                        "affected_side": "right",
                        "captured_at_utc": "2026-01-05T10:00:00Z",
                        "reviewer_id": "clin_rev_1",
                        "landmark_or_video_path": str(npz_path),
                    }
                )

    manifest_path = tmp_path / "manifest.csv"
    pd.DataFrame(rows).to_csv(manifest_path, index=False)

    # Verify subject split zero-leakage explicitly
    windows, summary = load_manifest_and_windows(
        manifest_path,
        window_size=32,
        window_stride=16,
        min_valid_frame_ratio=0.7,
    )
    assert summary["unique_subjects"] == 6
    folds = create_subject_splits(
        windows, [w.exercise_label for w in windows], protocol="grouped_kfold", n_splits=3, seed=42
    )
    for fold in folds:
        assert not (set(fold.train_subjects) & set(fold.val_subjects))
        assert not (set(fold.train_subjects) & set(fold.test_subjects))
        assert not (set(fold.val_subjects) & set(fold.test_subjects))

    # Run all 4 models, reports, confusion matrices, ROC curves & ONNX parity
    config = json.loads(Path("ml/configs/movement_pipeline.json").read_text(encoding="utf-8"))
    config["window_size"] = 32
    config["window_stride"] = 16
    config["n_splits"] = 3
    config["training"]["epochs"] = 4
    config["training"]["batch_size"] = 8
    config["training"]["hidden_dim"] = 32

    reports_dir = tmp_path / "reports"
    artifacts_dir = tmp_path / "artifacts"
    splits_dir = tmp_path / "splits"

    result = run_movement_pipeline(
        config,
        manifest_override=manifest_path,
        artifacts_override=artifacts_dir,
        reports_override=reports_dir,
        splits_override=splits_dir,
    )

    assert result["status"] == "completed"
    assert result["outcome_forecasting"]["status"] == "unavailable"
    assert (reports_dir / "movement_metrics.json").exists()
    assert (reports_dir / "movement_comparison_table.csv").exists()

    for task_name in ("exercise_recognition", "movement_quality"):
        task_res = result["tasks"][task_name]
        assert task_res["status"] == "evaluated"
        assert set(task_res["models"].keys()) == {
            "feature_baseline",
            "stgcn",
            "bilstm",
            "temporal_transformer",
        }
        for model_name, model_eval in task_res["models"].items():
            assert model_eval["onnx"]["parity_passed"] is True
            assert model_eval["onnx"]["max_abs_diff"] < 1e-3
            assert Path(model_eval["artifacts"]["confusion_matrix_png"]).exists()
            assert model_eval["uncertainty"]["status"] == "available"
            assert model_eval["roc"]["status"] == "available"
            assert Path(model_eval["artifacts"]["roc_curve_png"]).exists()
            assert Path(model_eval["onnx"]["onnx_path"]).exists(), model_name
