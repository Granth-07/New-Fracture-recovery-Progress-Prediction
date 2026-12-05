from __future__ import annotations

import hashlib
import json
import math
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

from app.core.config import Settings

try:
    import numpy as np
    import onnxruntime as ort
except ImportError:  # pragma: no cover - surfaced honestly as unavailable
    np = None  # type: ignore[assignment]
    ort = None  # type: ignore[assignment]


@dataclass(frozen=True)
class XrayModelBundle:
    model_id: str
    model_version: str
    task_name: str
    preprocessing_version: str
    input_size: int
    imagenet_mean: tuple[float, float, float]
    imagenet_std: tuple[float, float, float]
    class_names: tuple[str, ...]
    temperature: float
    abstain_min_max_score: float
    abstain_max_normalized_entropy: float
    limitations: tuple[str, ...]
    onnx_path: Path
    onnx_sha256: str
    session: Any


@dataclass(frozen=True)
class XrayInferenceResult:
    predicted_label: str
    class_scores: dict[str, float]
    max_score: float
    normalized_entropy: float
    is_uncertain: bool
    uncertainty_reason: str | None
    model_id: str
    model_version: str
    preprocessing_version: str
    task_name: str
    limitations: list[str]


_SESSION_CACHE: dict[tuple[str, str], XrayModelBundle] = {}
_CACHE_LOCK = threading.Lock()


def _resolve_manifest_path(settings: Settings) -> Path:
    candidate = Path(settings.xray_model_manifest_path)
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


def load_xray_model_bundle(
    settings: Settings,
    *,
    load_sessions: bool = True,
) -> tuple[XrayModelBundle | None, str | None]:
    """Load and checksum-verify the ONNX X-ray model manifest, or report unavailability."""
    if not settings.xray_model_enabled:
        return None, "Experimental X-ray analysis is disabled by configuration."

    if ort is None or np is None:
        return None, "ONNX Runtime or NumPy is not installed in the backend environment."

    manifest_path = _resolve_manifest_path(settings)
    if not manifest_path.is_file():
        return None, "Trained X-ray ONNX model manifest is not present."

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None, "X-ray model manifest could not be parsed."

    onnx_filename = manifest.get("onnx_filename")
    expected_sha = manifest.get("onnx_sha256")
    if not isinstance(onnx_filename, str) or not isinstance(expected_sha, str):
        return None, "X-ray model manifest is missing onnx_filename or onnx_sha256."

    onnx_path = (manifest_path.parent / onnx_filename).resolve()
    if not onnx_path.is_relative_to(manifest_path.parent.resolve()) or not onnx_path.is_file():
        return None, "X-ray ONNX artifact file is missing."

    actual_sha = _sha256_file(onnx_path)
    if actual_sha != expected_sha:
        return None, "X-ray ONNX artifact SHA-256 verification failed."

    if not load_sessions:
        return (
            XrayModelBundle(
                model_id=str(manifest["model_id"]),
                model_version=str(manifest["model_version"]),
                task_name=str(manifest["task_name"]),
                preprocessing_version=str(manifest["preprocessing_version"]),
                input_size=int(manifest["input_size"]),
                imagenet_mean=tuple(float(x) for x in manifest["imagenet_mean"]),  # type: ignore[arg-type]
                imagenet_std=tuple(float(x) for x in manifest["imagenet_std"]),  # type: ignore[arg-type]
                class_names=tuple(str(c) for c in manifest["class_names"]),
                temperature=float(manifest["temperature"]),
                abstain_min_max_score=float(manifest["abstain_min_max_score"]),
                abstain_max_normalized_entropy=float(manifest["abstain_max_normalized_entropy"]),
                limitations=tuple(str(item) for item in manifest.get("limitations", [])),
                onnx_path=onnx_path,
                onnx_sha256=actual_sha,
                session=None,
            ),
            None,
        )

    cache_key = (str(onnx_path), actual_sha)
    with _CACHE_LOCK:
        cached = _SESSION_CACHE.get(cache_key)
        if cached is not None:
            return cached, None

        sess_opts = ort.SessionOptions()
        sess_opts.intra_op_num_threads = 2
        sess_opts.inter_op_num_threads = 1
        session = ort.InferenceSession(
            str(onnx_path), sess_options=sess_opts, providers=["CPUExecutionProvider"]
        )

        bundle = XrayModelBundle(
            model_id=str(manifest["model_id"]),
            model_version=str(manifest["model_version"]),
            task_name=str(manifest["task_name"]),
            preprocessing_version=str(manifest["preprocessing_version"]),
            input_size=int(manifest["input_size"]),
            imagenet_mean=tuple(float(x) for x in manifest["imagenet_mean"]),  # type: ignore[arg-type]
            imagenet_std=tuple(float(x) for x in manifest["imagenet_std"]),  # type: ignore[arg-type]
            class_names=tuple(str(c) for c in manifest["class_names"]),
            temperature=float(manifest["temperature"]),
            abstain_min_max_score=float(manifest["abstain_min_max_score"]),
            abstain_max_normalized_entropy=float(manifest["abstain_max_normalized_entropy"]),
            limitations=tuple(str(item) for item in manifest.get("limitations", [])),
            onnx_path=onnx_path,
            onnx_sha256=actual_sha,
            session=session,
        )
        _SESSION_CACHE[cache_key] = bundle
        return bundle, None


def check_xray_model_availability(settings: Settings) -> tuple[str, str | None]:
    bundle, reason = load_xray_model_bundle(settings)
    if bundle is None:
        return "unavailable", reason
    return "available", None


def preprocess_xray_image(image_path: Path, bundle: XrayModelBundle):
    """Apply exact versioned preprocessing matching ml/src/xray_preprocess.py."""
    assert np is not None
    with Image.open(image_path) as raw_img:
        oriented = ImageOps.exif_transpose(raw_img).convert("RGB")
        width, height = oriented.size
        max_dim = max(width, height)
        if width != height:
            canvas = Image.new("RGB", (max_dim, max_dim), color=(0, 0, 0))
            canvas.paste(oriented, ((max_dim - width) // 2, (max_dim - height) // 2))
        else:
            canvas = oriented
        resized = canvas.resize((bundle.input_size, bundle.input_size), Image.Resampling.BILINEAR)
        arr = np.asarray(resized, dtype=np.float32) / 255.0
        mean = np.asarray(bundle.imagenet_mean, dtype=np.float32)
        std = np.asarray(bundle.imagenet_std, dtype=np.float32)
        normed = (arr - mean) / std
        chw = np.transpose(normed, (2, 0, 1)).astype(np.float32)
        return np.expand_dims(chw, axis=0)


def run_xray_inference(image_path: Path, bundle: XrayModelBundle) -> XrayInferenceResult:
    """Run temperature-calibrated ONNX classification with validation-tuned abstention."""
    assert np is not None
    batch = preprocess_xray_image(image_path, bundle)
    logits = bundle.session.run(["logits"], {"input": batch})[0][0].astype(np.float64)

    scaled = logits / max(bundle.temperature, 1e-4)
    shifted = scaled - np.max(scaled)
    exp = np.exp(shifted)
    probs = exp / np.sum(exp)

    num_classes = len(bundle.class_names)
    entropy = -float(np.sum(probs * np.log(np.clip(probs, 1e-12, 1.0))))
    norm_entropy = entropy / math.log(num_classes) if num_classes > 1 else 0.0

    best_idx = int(np.argmax(probs))
    max_score = float(probs[best_idx])
    class_scores = {
        name: round(float(prob), 6)
        for name, prob in zip(bundle.class_names, probs, strict=True)
    }

    reasons: list[str] = []
    if max_score < bundle.abstain_min_max_score:
        reasons.append(
            f"max calibrated score ({max_score:.3f}) is below threshold "
            f"({bundle.abstain_min_max_score:.2f})"
        )
    if norm_entropy > bundle.abstain_max_normalized_entropy:
        reasons.append(
            f"normalized entropy ({norm_entropy:.3f}) exceeds threshold "
            f"({bundle.abstain_max_normalized_entropy:.2f})"
        )

    is_uncertain = len(reasons) > 0
    predicted_label = "uncertain" if is_uncertain else bundle.class_names[best_idx]
    uncertainty_reason = "; ".join(reasons) if reasons else None

    return XrayInferenceResult(
        predicted_label=predicted_label,
        class_scores=class_scores,
        max_score=round(max_score, 6),
        normalized_entropy=round(norm_entropy, 6),
        is_uncertain=is_uncertain,
        uncertainty_reason=uncertainty_reason,
        model_id=bundle.model_id,
        model_version=bundle.model_version,
        preprocessing_version=bundle.preprocessing_version,
        task_name=bundle.task_name,
        limitations=list(bundle.limitations),
    )
