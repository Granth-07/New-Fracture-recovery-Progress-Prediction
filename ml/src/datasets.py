"""Dataset manifest validation, windowing, subject-level splits, and training-only preprocessing."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.model_selection import GroupKFold, GroupShuffleSplit, StratifiedGroupKFold

REQUIRED_MANIFEST_COLUMNS: tuple[str, ...] = (
    "session_id",
    "subject_id",
    "cohort_type",
    "consent_verified",
    "consent_id",
    "consent_timestamp_utc",
    "exercise_label",
    "quality_label",
    "affected_side",
    "captured_at_utc",
    "reviewer_id",
    "landmark_or_video_path",
)

ALLOWED_COHORT_TYPES = {
    "patient_wrist_fracture",
    "healthy_volunteer_simulated_limitation",
}

FORBIDDEN_HEALING_STAGE_TOKENS = {
    "early",
    "mid",
    "late",
    "remodelling",
    "remodeling",
    "healing_stage",
    "stage_1",
    "stage_2",
    "stage_3",
}


class DatasetValidationError(ValueError):
    """Raised when a manifest, consent flag, label schema, or tensor violates protocol."""


@dataclass(frozen=True)
class WindowRecord:
    session_id: str
    subject_id: str
    cohort_type: str
    exercise_label: str
    quality_label: str
    affected_side: str
    captured_at_utc: str
    landmarks: np.ndarray  # (T, 21, 3) float32
    valid_mask: np.ndarray  # (T,) bool


def _parse_bool(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    text = str(raw).strip().lower()
    return text in {"true", "1", "yes"}


def _assert_no_forbidden_labels(labels: list[str], task_name: str) -> None:
    for lbl in labels:
        norm = str(lbl).strip().lower()
        if norm in FORBIDDEN_HEALING_STAGE_TOKENS:
            raise DatasetValidationError(
                f"Forbidden biological healing stage label '{lbl}' detected in task '{task_name}'. "
                "Heuristic ROM bands must never be labeled as healing stages."
            )


def validate_landmark_tensor(
    landmarks: np.ndarray,
    valid_mask: np.ndarray,
    timestamps_ms: np.ndarray,
) -> None:
    if landmarks.ndim != 3 or landmarks.shape[1:] != (21, 3):
        raise DatasetValidationError(
            f"Invalid landmark tensor shape {landmarks.shape}; expected (T, 21, 3)."
        )
    t_len = landmarks.shape[0]
    if t_len == 0:
        raise DatasetValidationError("Empty sequence with T=0 frames.")
    if valid_mask.shape != (t_len,):
        raise DatasetValidationError(
            f"valid_mask shape {valid_mask.shape} does not match T={t_len}."
        )
    if timestamps_ms.shape != (t_len,):
        raise DatasetValidationError(
            f"timestamps_ms shape {timestamps_ms.shape} does not match T={t_len}."
        )
    if np.any(timestamps_ms < 0) or np.any(np.diff(timestamps_ms) < 0):
        raise DatasetValidationError("timestamps_ms must be non-negative and non-decreasing.")

    mask_bool = valid_mask.astype(bool)
    if np.any(mask_bool) and not np.all(np.isfinite(landmarks[mask_bool])):
        raise DatasetValidationError("Non-finite values found inside valid_mask == True frames.")


def load_manifest_and_windows(
    manifest_path: Path,
    *,
    data_root: Path | None = None,
    window_size: int = 64,
    window_stride: int = 32,
    min_valid_frame_ratio: float = 0.7,
    allow_simulated_cohorts: bool = True,
) -> tuple[list[WindowRecord], dict[str, Any]]:
    """Validate manifest, enforce consent & tensor contracts, and slice within-session windows."""
    if not manifest_path.exists():
        raise FileNotFoundError(f"Movement manifest not found: {manifest_path}")

    df = pd.read_csv(manifest_path)
    missing_cols = [col for col in REQUIRED_MANIFEST_COLUMNS if col not in df.columns]
    if missing_cols:
        raise DatasetValidationError(
            f"Movement manifest missing required columns: {', '.join(missing_cols)}"
        )
    if df.empty:
        raise DatasetValidationError("Movement manifest contains 0 rows.")

    base_root = data_root or manifest_path.parent
    windows: list[WindowRecord] = []
    cohort_counts: dict[str, int] = {}
    subjects_by_cohort: dict[str, set[str]] = {}

    for row_idx, row in df.iterrows():
        session_id = str(row["session_id"]).strip()
        subject_id = str(row["subject_id"]).strip()
        cohort_type = str(row["cohort_type"]).strip()
        if not session_id or not subject_id or subject_id.lower() == "nan":
            raise DatasetValidationError(f"Missing session_id or subject_id at row {row_idx}.")
        if cohort_type not in ALLOWED_COHORT_TYPES:
            raise DatasetValidationError(
                f"Invalid cohort_type '{cohort_type}' at row {row_idx}. "
                f"Allowed: {sorted(ALLOWED_COHORT_TYPES)}"
            )
        if not allow_simulated_cohorts and cohort_type != "patient_wrist_fracture":
            continue

        if not _parse_bool(row["consent_verified"]):
            raise DatasetValidationError(
                f"Row {row_idx} ({session_id}) lacks verified consent (consent_verified != true)."
            )
        consent_id = str(row["consent_id"]).strip()
        if not consent_id or consent_id.lower() == "nan":
            raise DatasetValidationError(f"Row {row_idx} ({session_id}) missing consent_id.")

        exercise_label = str(row["exercise_label"]).strip()
        quality_label = str(row["quality_label"]).strip()
        _assert_no_forbidden_labels([exercise_label], "exercise_recognition")
        _assert_no_forbidden_labels([quality_label], "movement_quality")

        affected_side = str(row["affected_side"]).strip().lower()
        if affected_side not in {"left", "right"}:
            raise DatasetValidationError(
                f"Row {row_idx} ({session_id}) must specify 'left' or 'right' affected_side."
            )

        rel_or_abs = Path(str(row["landmark_or_video_path"]))
        npz_path = rel_or_abs if rel_or_abs.is_absolute() else (base_root / rel_or_abs)
        if not npz_path.exists():
            raise FileNotFoundError(
                f"Landmark tensor file missing for session '{session_id}': {npz_path}"
            )
        if npz_path.suffix.lower() != ".npz":
            raise DatasetValidationError(
                f"Expected pre-extracted .npz landmark tensor at row {row_idx}, got {npz_path}."
            )

        with np.load(npz_path, allow_pickle=False) as archive:
            landmarks = archive["landmarks"].astype(np.float32)
            valid_mask = archive["valid_mask"].astype(bool)
            timestamps_ms = archive["timestamps_ms"].astype(np.int64)

        validate_landmark_tensor(landmarks, valid_mask, timestamps_ms)

        cohort_counts[cohort_type] = cohort_counts.get(cohort_type, 0) + 1
        subjects_by_cohort.setdefault(cohort_type, set()).add(subject_id)

        # Slice windows strictly within a single session (never across sessions or subjects)
        t_len = landmarks.shape[0]
        starts = [0] if t_len <= window_size else list(range(0, max(1, t_len - window_size + 1), window_stride))
        if t_len > window_size and starts[-1] + window_size < t_len:
            starts.append(t_len - window_size)

        for start in starts:
            end = min(t_len, start + window_size)
            chunk = landmarks[start:end]
            chunk_mask = valid_mask[start:end]
            if chunk.shape[0] < window_size:
                pad_len = window_size - chunk.shape[0]
                chunk = np.concatenate(
                    [chunk, np.zeros((pad_len, 21, 3), dtype=np.float32)], axis=0
                )
                chunk_mask = np.concatenate(
                    [chunk_mask, np.zeros((pad_len,), dtype=bool)], axis=0
                )

            valid_ratio = float(chunk_mask.sum()) / float(window_size)
            # Keep uninterpretable_capture windows even if high-dropout so quality model sees them
            if quality_label != "uninterpretable_capture" and valid_ratio < min_valid_frame_ratio:
                continue

            windows.append(
                WindowRecord(
                    session_id=session_id,
                    subject_id=subject_id,
                    cohort_type=cohort_type,
                    exercise_label=exercise_label,
                    quality_label=quality_label,
                    affected_side=affected_side,
                    captured_at_utc=str(row["captured_at_utc"]).strip(),
                    landmarks=chunk,
                    valid_mask=chunk_mask,
                )
            )

    if not windows:
        raise DatasetValidationError("No valid movement windows produced after protocol filtering.")

    summary = {
        "session_count": int(sum(cohort_counts.values())),
        "window_count": len(windows),
        "unique_subjects": len({w.subject_id for w in windows}),
        "sessions_by_cohort": cohort_counts,
        "subjects_by_cohort": {k: len(v) for k, v in subjects_by_cohort.items()},
        "contains_simulated_volunteer_data": (
            cohort_counts.get("healthy_volunteer_simulated_limitation", 0) > 0
        ),
    }
    return windows, summary


@dataclass
class SubjectFold:
    fold_index: int
    train_idx: np.ndarray
    val_idx: np.ndarray
    test_idx: np.ndarray
    train_subjects: list[str]
    val_subjects: list[str]
    test_subjects: list[str]


def create_subject_splits(
    windows: list[WindowRecord],
    labels: list[str],
    *,
    protocol: str = "grouped_kfold",
    n_splits: int = 5,
    seed: int = 42,
) -> list[SubjectFold]:
    """Generate subject-disjoint cross-validation folds (zero subject leakage)."""
    groups = np.array([w.subject_id for w in windows])
    unique_subjects = sorted(set(groups.tolist()))
    y = np.array(labels)
    indices = np.arange(len(windows))

    if len(unique_subjects) < 3:
        raise DatasetValidationError(
            f"Need at least 3 distinct subjects for train/val/test separation; got {len(unique_subjects)}."
        )

    folds: list[SubjectFold] = []

    if protocol == "leave_one_subject_out":
        for fold_idx, test_subj in enumerate(unique_subjects):
            test_idx = indices[groups == test_subj]
            rem_idx = indices[groups != test_subj]
            rem_groups = groups[rem_idx]
            rem_y = y[rem_idx]
            gss = GroupShuffleSplit(
                n_splits=1,
                test_size=max(1, round(0.2 * len(set(rem_groups)))),
                random_state=seed + fold_idx,
            )
            tr_rel, val_rel = next(gss.split(rem_idx, rem_y, rem_groups))
            train_idx = rem_idx[tr_rel]
            val_idx = rem_idx[val_rel]
            _assert_disjoint_subjects(groups, train_idx, val_idx, test_idx)
            folds.append(
                SubjectFold(
                    fold_index=fold_idx,
                    train_idx=train_idx,
                    val_idx=val_idx,
                    test_idx=test_idx,
                    train_subjects=sorted(set(groups[train_idx].tolist())),
                    val_subjects=sorted(set(groups[val_idx].tolist())),
                    test_subjects=sorted(set(groups[test_idx].tolist())),
                )
            )
        return folds

    effective_splits = min(n_splits, len(unique_subjects))
    try:
        splitter = StratifiedGroupKFold(n_splits=effective_splits, shuffle=True, random_state=seed)
        raw_folds = list(splitter.split(indices, y, groups))
    except ValueError:
        splitter = GroupKFold(n_splits=effective_splits)
        raw_folds = list(splitter.split(indices, y, groups))

    for fold_idx, (tr_val_idx, test_idx) in enumerate(raw_folds):
        rem_groups = groups[tr_val_idx]
        rem_y = y[tr_val_idx]
        rem_unique_subjects = len(set(rem_groups.tolist()))
        if rem_unique_subjects < 2:
            raise DatasetValidationError(
                "Each fold requires at least 2 training+validation subjects."
            )
        val_subj_count = max(1, round(0.2 * rem_unique_subjects))
        gss = GroupShuffleSplit(n_splits=1, test_size=val_subj_count, random_state=seed + fold_idx)
        tr_rel, val_rel = next(gss.split(tr_val_idx, rem_y, rem_groups))
        train_idx = tr_val_idx[tr_rel]
        val_idx = tr_val_idx[val_rel]

        _assert_disjoint_subjects(groups, train_idx, val_idx, test_idx)
        folds.append(
            SubjectFold(
                fold_index=fold_idx,
                train_idx=train_idx,
                val_idx=val_idx,
                test_idx=test_idx,
                train_subjects=sorted(set(groups[train_idx].tolist())),
                val_subjects=sorted(set(groups[val_idx].tolist())),
                test_subjects=sorted(set(groups[test_idx].tolist())),
            )
        )
    return folds


def _assert_disjoint_subjects(
    groups: np.ndarray,
    train_idx: np.ndarray,
    val_idx: np.ndarray,
    test_idx: np.ndarray,
) -> None:
    tr = set(groups[train_idx].tolist())
    va = set(groups[val_idx].tolist())
    te = set(groups[test_idx].tolist())
    if (tr & va) or (tr & te) or (va & te):
        raise DatasetValidationError(
            "Subject leakage detected across train/validation/test split boundaries."
        )


class SequencePreprocessor:
    """Fits channel-wise normalization strictly on training valid frames."""

    def __init__(self) -> None:
        self.mean_: np.ndarray | None = None
        self.std_: np.ndarray | None = None

    def fit(self, sequences: np.ndarray, valid_masks: np.ndarray) -> SequencePreprocessor:
        mask = valid_masks.astype(bool)
        if not np.any(mask):
            raise DatasetValidationError("Training split contains zero valid frames.")
        valid_points = sequences[mask]  # (K, 21, 3)
        self.mean_ = np.mean(valid_points, axis=(0, 1)).astype(np.float32)  # (3,)
        std = np.std(valid_points, axis=(0, 1)).astype(np.float32)
        self.std_ = np.where(std < 1e-4, 1.0, std).astype(np.float32)
        return self

    def transform(self, sequences: np.ndarray, valid_masks: np.ndarray) -> np.ndarray:
        if self.mean_ is None or self.std_ is None:
            raise RuntimeError("SequencePreprocessor must be fit on training data before transform().")
        seq = np.asarray(sequences, dtype=np.float32).copy()
        norm = (seq - self.mean_.reshape(1, 1, 1, 3)) / self.std_.reshape(1, 1, 1, 3)
        mask_4d = valid_masks.astype(bool)[:, :, None, None]
        return np.where(mask_4d, norm, 0.0).astype(np.float32)

    def to_dict(self) -> dict[str, Any]:
        if self.mean_ is None or self.std_ is None:
            return {"fitted": False}
        return {
            "fitted": True,
            "mean": [float(x) for x in self.mean_.tolist()],
            "std": [float(x) for x in self.std_.tolist()],
        }


def save_split_manifest(folds: list[SubjectFold], out_path: Path, metadata: dict[str, Any]) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "metadata": metadata,
        "folds": [
            {
                "fold_index": f.fold_index,
                "train_subjects": f.train_subjects,
                "val_subjects": f.val_subjects,
                "test_subjects": f.test_subjects,
                "train_windows": len(f.train_idx),
                "val_windows": len(f.val_idx),
                "test_windows": len(f.test_idx),
            }
            for f in folds
        ],
    }
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def verify_forecasting_task_eligibility(
    manifest_df: pd.DataFrame | None,
    *,
    outcome_column: str | None = None,
    horizon_days: int | None = None,
) -> dict[str, Any]:
    """Verify whether longitudinal clinical outcome forecasting has genuine follow-up labels."""
    if manifest_df is None or manifest_df.empty:
        return {
            "status": "unavailable",
            "reason": "No longitudinal patient movement manifest is present.",
        }
    if not outcome_column or outcome_column not in manifest_df.columns:
        return {
            "status": "unavailable",
            "reason": "Defined clinical outcome label column is missing.",
        }
    if horizon_days is None or horizon_days <= 0:
        return {
            "status": "unavailable",
            "reason": "Positive prediction horizon (horizon_days > 0) is required.",
        }
    if "outcome_captured_at_utc" not in manifest_df.columns:
        return {
            "status": "unavailable",
            "reason": "Longitudinal follow-up timestamp column 'outcome_captured_at_utc' is missing.",
        }

    patient_rows = manifest_df[manifest_df["cohort_type"] == "patient_wrist_fracture"]
    if patient_rows.empty:
        return {
            "status": "unavailable",
            "reason": "Healthy volunteer simulated limitations cannot train clinical outcome forecasting.",
        }

    eligible_count = 0
    for _, row in patient_rows.iterrows():
        raw_out = row.get(outcome_column)
        if pd.isna(raw_out):
            continue
        t_in = datetime.fromisoformat(str(row["captured_at_utc"]))
        t_out = datetime.fromisoformat(str(row["outcome_captured_at_utc"]))
        if t_out < t_in + timedelta(days=horizon_days):
            raise DatasetValidationError(
                f"Future-session leakage detected: outcome timestamp {t_out.isoformat()} is earlier "
                f"than session timestamp {t_in.isoformat()} + {horizon_days} days."
            )
        eligible_count += 1

    if eligible_count == 0:
        return {
            "status": "unavailable",
            "reason": "Zero longitudinal patient follow-up rows satisfy the prediction horizon.",
        }
    return {
        "status": "available",
        "eligible_patient_records": eligible_count,
        "horizon_days": horizon_days,
    }
