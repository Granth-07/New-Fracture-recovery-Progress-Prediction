"""ONNX export and PyTorch vs ONNX Runtime parity verification for movement models."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import numpy as np
import onnxruntime as ort
import torch
from torch import nn


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def export_feature_baseline_to_onnx(
    module: nn.Module,
    *,
    sample_features: np.ndarray,
    onnx_path: Path,
    atol: float = 1e-3,
) -> dict[str, Any]:
    """Export FeatureBaselineModule `(B, D)` and verify PyTorch vs ONNX Runtime parity."""
    onnx_path.parent.mkdir(parents=True, exist_ok=True)
    module.eval()
    x_t = torch.tensor(sample_features, dtype=torch.float32)

    torch.onnx.export(
        module,
        (x_t,),
        str(onnx_path),
        input_names=["features"],
        output_names=["logits"],
        dynamic_axes={"features": {0: "batch"}, "logits": {0: "batch"}},
        opset_version=17,
        dynamo=False,
    )

    with torch.no_grad():
        torch_logits = module(x_t).cpu().numpy()

    session = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    ort_logits = session.run(["logits"], {"features": sample_features.astype(np.float32)})[0]
    max_abs_diff = float(np.max(np.abs(torch_logits - ort_logits)))
    if max_abs_diff > atol:
        raise AssertionError(
            f"ONNX parity failure for {onnx_path.name}: max_abs_diff={max_abs_diff} > atol={atol}"
        )

    return {
        "onnx_path": str(onnx_path),
        "onnx_sha256": sha256_file(onnx_path),
        "max_abs_diff": max_abs_diff,
        "atol": atol,
        "parity_passed": True,
    }


def export_sequence_model_to_onnx(
    module: nn.Module,
    *,
    sample_landmarks: np.ndarray,
    sample_valid_mask: np.ndarray,
    onnx_path: Path,
    atol: float = 1e-3,
) -> dict[str, Any]:
    """Export `(B, T, 21, 3)` + `(B, T)` PyTorch sequence model to ONNX & verify parity."""
    onnx_path.parent.mkdir(parents=True, exist_ok=True)
    module.eval()
    lm_t = torch.tensor(sample_landmarks, dtype=torch.float32)
    mask_t = torch.tensor(sample_valid_mask, dtype=torch.float32)

    torch.onnx.export(
        module,
        (lm_t, mask_t),
        str(onnx_path),
        input_names=["landmarks", "valid_mask"],
        output_names=["logits"],
        dynamic_axes={
            "landmarks": {0: "batch"},
            "valid_mask": {0: "batch"},
            "logits": {0: "batch"},
        },
        opset_version=17,
        dynamo=False,
    )

    with torch.no_grad():
        torch_logits = module(lm_t, mask_t).cpu().numpy()

    session = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    ort_logits = session.run(
        ["logits"],
        {
            "landmarks": sample_landmarks.astype(np.float32),
            "valid_mask": sample_valid_mask.astype(np.float32),
        },
    )[0]

    max_abs_diff = float(np.max(np.abs(torch_logits - ort_logits)))
    if max_abs_diff > atol:
        raise AssertionError(
            f"ONNX parity failure for {onnx_path.name}: max_abs_diff={max_abs_diff} > atol={atol}"
        )

    return {
        "onnx_path": str(onnx_path),
        "onnx_sha256": sha256_file(onnx_path),
        "max_abs_diff": max_abs_diff,
        "atol": atol,
        "parity_passed": True,
    }
