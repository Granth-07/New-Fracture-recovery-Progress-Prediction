from __future__ import annotations

import hashlib
import json
import math
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.config import Settings

try:
    import numpy as np
    import onnxruntime as ort
except ImportError:  # pragma: no cover - surfaced honestly as unavailable
    np = None  # type: ignore[assignment]
    ort = None  # type: ignore[assignment]

SUPPORTED_MOVEMENT_PREPROCESSING = "hand21_sideon_v1"
SUPPORTED_REGISTRY_SCHEMA = "movement_registry_v1"


class MovementSequenceError(ValueError):
    """Raised when an uploaded session sequence cannot produce valid model inputs."""


@dataclass(frozen=True)
class LoadedMovementModel:
    task_name: str
    model_name: str
    model_version: str
    preprocessing_version: str
    window_size: int
    input_kind: str
    classes: tuple[str, ...]
    mean: tuple[float, float, float]
    std: tuple[float, float, float]
    onnx_path: Path
    onnx_sha256: str
    limitations: tuple[str, ...]
    session: Any


@dataclass(frozen=True)
class LoadedMovementRegistry:
    registry_version: str
    preprocessing_version: str
    models: tuple[LoadedMovementModel, ...]


@dataclass(frozen=True)
class MovementModelPredictionOutput:
    task_name: str
    model_name: str
    model_version: str
    preprocessing_version: str
    onnx_sha256: str
    predicted_label: str
    class_scores: dict[str, float]
    max_score: float
    latency_ms: float
    limitations: list[str]


_MODEL_CACHE: dict[tuple[str, str], LoadedMovementRegistry] = {}
_CACHE_LOCK = threading.Lock()


def resolve_movement_registry_path(settings: Settings) -> Path:
    candidate = Path(settings.movement_model_registry_path)
    if candidate.is_absolute():
        return candidate
    api_root = Path(__file__).resolve().parents[2]
    return (api_root / candidate).resolve()


def resolve_movement_reports_dir(settings: Settings) -> Path:
    candidate = Path(settings.movement_reports_dir)
    if candidate.is_absolute():
        return candidate
    api_root = Path(__file__).resolve().parents[2]
    return (api_root / candidate).resolve()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_movement_registry(
    settings: Settings,
    *,
    load_sessions: bool = True,
) -> tuple[LoadedMovementRegistry | None, str | None]:
    """Load and verify ONNX movement models, preprocessing specs, and label schemas."""
    if not settings.movement_model_enabled:
        return None, "Experimental movement model inference is disabled by configuration."

    if ort is None or np is None:
        return None, "ONNX Runtime or NumPy is not installed in the backend environment."

    registry_path = resolve_movement_registry_path(settings)
    if not registry_path.is_file():
        return (
            None,
            "Trained movement ONNX registry is not present (no real movement dataset trained yet).",
        )

    try:
        raw_text = registry_path.read_text(encoding="utf-8")
        reg = json.loads(raw_text)
    except (OSError, json.JSONDecodeError):
        return None, "Movement model registry file could not be parsed."

    if reg.get("schema_version") != SUPPORTED_REGISTRY_SCHEMA:
        return (
            None,
            (
                f"Movement registry schema mismatch: expected '{SUPPORTED_REGISTRY_SCHEMA}', "
                f"got '{reg.get('schema_version')}'."
            ),
        )

    if reg.get("preprocessing_version") != SUPPORTED_MOVEMENT_PREPROCESSING:
        return (
            None,
            (
                f"Movement preprocessing mismatch: expected '{SUPPORTED_MOVEMENT_PREPROCESSING}', "
                f"got '{reg.get('preprocessing_version')}'."
            ),
        )

    raw_models = reg.get("models")
    if not isinstance(raw_models, list) or len(raw_models) == 0:
        return None, "Movement registry contains zero validated models."

    reg_hash = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
    cache_key = (str(registry_path), reg_hash)
    if load_sessions:
        with _CACHE_LOCK:
            cached = _MODEL_CACHE.get(cache_key)
            if cached is not None:
                return cached, None

    loaded_models: list[LoadedMovementModel] = []
    reg_root = registry_path.parent.resolve()

    for entry in raw_models:
        if not isinstance(entry, dict):
            return None, "Malformed model entry in movement registry."
        if entry.get("preprocessing_version") != SUPPORTED_MOVEMENT_PREPROCESSING:
            return (
                None,
                f"Model '{entry.get('model_name')}' preprocessing_version mismatch.",
            )

        classes = entry.get("classes")
        if (
            not isinstance(classes, list)
            or len(classes) < 2
            or not all(isinstance(c, str) and c for c in classes)
        ):
            return None, f"Invalid label schema for model '{entry.get('model_name')}'."

        prep = entry.get("preprocessor") or {}
        mean = prep.get("mean")
        std = prep.get("std")
        if (
            not prep.get("fitted")
            or not isinstance(mean, list)
            or not isinstance(std, list)
            or len(mean) != 3
            or len(std) != 3
        ):
            return (
                None,
                f"Missing or invalid preprocessor for model '{entry.get('model_name')}'.",
            )

        onnx_filename = entry.get("onnx_filename")
        expected_sha = entry.get("onnx_sha256")
        if not isinstance(onnx_filename, str) or not isinstance(expected_sha, str):
            return None, f"Missing ONNX filename/SHA-256 for '{entry.get('model_name')}'."

        onnx_path = (reg_root / onnx_filename).resolve()
        if not onnx_path.is_relative_to(reg_root) or not onnx_path.is_file():
            return None, f"ONNX file missing for model '{entry.get('model_name')}'."

        actual_sha = _sha256_file(onnx_path)
        if actual_sha != expected_sha:
            return None, f"ONNX SHA-256 mismatch for model '{entry.get('model_name')}'."

        if load_sessions:
            try:
                sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
                out_shape = sess.get_outputs()[0].shape
                if out_shape and len(out_shape) >= 2 and isinstance(out_shape[-1], int):
                    if out_shape[-1] != len(classes):
                        return (
                            None,
                            (
                                f"ONNX output dimension mismatch for '{entry.get('model_name')}': "
                                f"expected {len(classes)}, got {out_shape[-1]}."
                            ),
                        )
            except Exception as exc:
                return None, f"Failed loading ONNX model '{entry.get('model_name')}': {exc}"
        else:
            sess = None

        loaded_models.append(
            LoadedMovementModel(
                task_name=str(entry["task_name"]),
                model_name=str(entry["model_name"]),
                model_version=str(entry["model_version"]),
                preprocessing_version=str(entry["preprocessing_version"]),
                window_size=int(entry["window_size"]),
                input_kind=str(entry.get("input_kind", "landmark_sequence")),
                classes=tuple(classes),
                mean=(float(mean[0]), float(mean[1]), float(mean[2])),
                std=(float(std[0]), float(std[1]), float(std[2])),
                onnx_path=onnx_path,
                onnx_sha256=actual_sha,
                limitations=tuple(str(x) for x in (entry.get("limitations") or [])),
                session=sess,
            )
        )

    bundle = LoadedMovementRegistry(
        registry_version=str(reg.get("pipeline_version", "unknown")),
        preprocessing_version=str(reg["preprocessing_version"]),
        models=tuple(loaded_models),
    )
    if load_sessions:
        with _CACHE_LOCK:
            _MODEL_CACHE[cache_key] = bundle
    return bundle, None


def check_movement_model_availability(settings: Settings) -> tuple[str, str | None]:
    registry, reason = load_movement_registry(settings)
    if registry is None:
        return "unavailable", reason
    return "available", None


def _normalize_hand21_frame(
    hand: list[dict[str, Any]],
    *,
    frame_width: int,
    frame_height: int,
    input_mirrored: bool,
) -> np.ndarray:
    if len(hand) != 21:
        raise MovementSequenceError(f"Expected 21 hand landmarks, got {len(hand)}.")
    pts = np.array(
        [
            [
                float(pt["x"]),
                float(pt["y"]),
                float(pt.get("z") if pt.get("z") is not None else 0.0),
            ]
            for pt in hand
        ],
        dtype=np.float32,
    )
    if not np.all(np.isfinite(pts)):
        raise MovementSequenceError("Non-finite coordinates inside hand landmark frame.")

    aspect = float(frame_width) / float(max(1, frame_height))
    if input_mirrored:
        pts[:, 0] = 1.0 - pts[:, 0]
    pts[:, 0] *= aspect
    pts[:, 2] *= aspect

    centered = pts - pts[0:1, :]
    palm_span = float(np.linalg.norm(centered[9, :2]))
    scale = max(palm_span, 1e-3)
    return (centered / scale).astype(np.float32)


def _extract_summary_features_30(sequence: np.ndarray, valid_mask: np.ndarray) -> np.ndarray:
    """Matches `ml/src/features.py` 30-dim kinematic vector on standardized sequence."""
    total = max(1, sequence.shape[0])
    mask = valid_mask.astype(bool)
    valid_ratio = float(mask.sum()) / float(total)
    valid_seq = sequence[mask]
    if valid_seq.shape[0] == 0:
        return np.zeros((1, 30), dtype=np.float32)

    def _stats(vals: np.ndarray) -> list[float]:
        vmin = float(np.min(vals))
        vmax = float(np.max(vals))
        return [float(np.mean(vals)), float(np.std(vals)), vmin, vmax, vmax - vmin]

    def _seg_angles(p0: np.ndarray, p1: np.ndarray) -> np.ndarray:
        vec = p1[:, :2] - p0[:, :2]
        return np.degrees(np.arctan2(vec[:, 1], vec[:, 0]))

    def _curl(a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray:
        v1 = a[:, :2] - b[:, :2]
        v2 = c[:, :2] - b[:, :2]
        n1 = np.maximum(np.linalg.norm(v1, axis=1), 1e-6)
        n2 = np.maximum(np.linalg.norm(v2, axis=1), 1e-6)
        cos_t = np.clip(np.sum(v1 * v2, axis=1) / (n1 * n2), -1.0, 1.0)
        return np.degrees(np.arccos(cos_t))

    idx_ang = _seg_angles(valid_seq[:, 0, :], valid_seq[:, 5, :])
    mid_ang = _seg_angles(valid_seq[:, 0, :], valid_seq[:, 9, :])
    ring_ang = _seg_angles(valid_seq[:, 0, :], valid_seq[:, 13, :])
    idx_curl = _curl(valid_seq[:, 5, :], valid_seq[:, 6, :], valid_seq[:, 8, :])
    mid_curl = _curl(valid_seq[:, 9, :], valid_seq[:, 10, :], valid_seq[:, 12, :])

    if valid_seq.shape[0] >= 2:
        diffs = np.diff(valid_seq[:, 9, :2], axis=0)
        speeds = np.linalg.norm(diffs, axis=1)
        sp_mean, sp_std, sp_p95 = (
            float(np.mean(speeds)),
            float(np.std(speeds)),
            float(np.percentile(speeds, 95)),
        )
    else:
        sp_mean, sp_std, sp_p95 = 0.0, 0.0, 0.0

    spread = np.linalg.norm(valid_seq[:, 4, :2] - valid_seq[:, 20, :2], axis=1)
    vec = np.array(
        [
            valid_ratio,
            *_stats(idx_ang),
            *_stats(mid_ang),
            *_stats(ring_ang),
            float(np.mean(idx_curl)),
            float(np.std(idx_curl)),
            float(np.mean(mid_curl)),
            float(np.std(mid_curl)),
            sp_mean,
            sp_std,
            sp_p95,
            float(np.mean(spread)),
            float(np.std(spread)),
            float(np.mean(valid_seq[:, 9, 0])),
            float(np.std(valid_seq[:, 9, 0])),
            float(np.mean(valid_seq[:, 9, 1])),
            float(np.std(valid_seq[:, 9, 1])),
            float(np.std(valid_seq[:, 9, 2])),
        ],
        dtype=np.float32,
    )
    vec = np.nan_to_num(vec, nan=0.0, posinf=0.0, neginf=0.0).astype(np.float32)
    return vec.reshape(1, 30)


def _prepare_window_tensor(
    artifact: dict[str, Any],
    *,
    window_size: int,
) -> tuple[np.ndarray, np.ndarray]:
    frames = artifact.get("frames")
    if not isinstance(frames, list) or len(frames) == 0:
        raise MovementSequenceError("Sequence artifact contains zero frames.")

    frame_width = int(artifact.get("frame_width_px") or 0)
    frame_height = int(artifact.get("frame_height_px") or 0)
    if frame_width <= 0 or frame_height <= 0:
        raise MovementSequenceError("Sequence frame dimensions are invalid.")
    input_mirrored = bool(artifact.get("input_mirrored", False))

    raw_lm = np.zeros((len(frames), 21, 3), dtype=np.float32)
    valid_mask = np.zeros((len(frames),), dtype=bool)

    for idx, frame in enumerate(frames):
        if not isinstance(frame, dict):
            raise MovementSequenceError(f"Malformed frame at index {idx}.")
        hands = frame.get("hand_landmarks_list") or []
        if not frame.get("valid", True) or not hands:
            continue
        raw_lm[idx] = _normalize_hand21_frame(
            hands[0],
            frame_width=frame_width,
            frame_height=frame_height,
            input_mirrored=input_mirrored,
        )
        valid_mask[idx] = True

    if int(valid_mask.sum()) == 0:
        raise MovementSequenceError(
            "Sequence contains zero valid tracked hand frames for model inference."
        )

    # Pad or take tail/slice to match model fixed temporal window_size cleanly
    t_len = raw_lm.shape[0]
    if t_len >= window_size:
        win_lm = raw_lm[-window_size:]
        win_mask = valid_mask[-window_size:]
    else:
        pad = window_size - t_len
        win_lm = np.concatenate([raw_lm, np.zeros((pad, 21, 3), dtype=np.float32)], axis=0)
        win_mask = np.concatenate([valid_mask, np.zeros((pad,), dtype=bool)], axis=0)

    return win_lm, win_mask


def run_movement_registry_inference(
    sequence_artifact: dict[str, Any],
    registry: LoadedMovementRegistry,
) -> list[MovementModelPredictionOutput]:
    """Run all verified ONNX movement models over a single session landmark artifact."""
    if np is None:
        raise RuntimeError("NumPy unavailable.")

    outputs: list[MovementModelPredictionOutput] = []
    window_cache: dict[int, tuple[np.ndarray, np.ndarray]] = {}

    for model in registry.models:
        if model.window_size not in window_cache:
            window_cache[model.window_size] = _prepare_window_tensor(
                sequence_artifact, window_size=model.window_size
            )
        win_lm, win_mask = window_cache[model.window_size]

        mean_arr = np.array(model.mean, dtype=np.float32).reshape(1, 1, 3)
        std_arr = np.array(model.std, dtype=np.float32).reshape(1, 1, 3)
        std_arr = np.where(std_arr < 1e-4, 1.0, std_arr)
        norm_lm = np.where(
            win_mask[:, None, None],
            (win_lm - mean_arr) / std_arr,
            0.0,
        ).astype(np.float32)

        t0 = time.perf_counter()
        if model.input_kind == "summary_features_30":
            feats = _extract_summary_features_30(norm_lm, win_mask)
            logits = model.session.run(["logits"], {"features": feats})[0][0]
        else:
            lm_batch = norm_lm[None, ...]
            mask_batch = win_mask.astype(np.float32)[None, ...]
            logits = model.session.run(
                ["logits"], {"landmarks": lm_batch, "valid_mask": mask_batch}
            )[0][0]
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)

        max_logit = float(np.max(logits))
        exps = [math.exp(float(v) - max_logit) for v in logits]
        denom = sum(exps) or 1.0
        probs = [e / denom for e in exps]

        class_scores = {
            cls_name: round(float(probs[idx]), 6) for idx, cls_name in enumerate(model.classes)
        }
        best_idx = max(range(len(model.classes)), key=lambda i: probs[i])
        outputs.append(
            MovementModelPredictionOutput(
                task_name=model.task_name,
                model_name=model.model_name,
                model_version=model.model_version,
                preprocessing_version=model.preprocessing_version,
                onnx_sha256=model.onnx_sha256,
                predicted_label=model.classes[best_idx],
                class_scores=class_scores,
                max_score=round(float(probs[best_idx]), 6),
                latency_ms=latency_ms,
                limitations=list(model.limitations),
            )
        )

    return outputs
