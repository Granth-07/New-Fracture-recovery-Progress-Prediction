from pathlib import Path

import numpy as np
from PIL import Image

from ml.src.xray_baseline import (
    build_resnet18_classifier,
    compute_ece,
    export_and_verify_onnx,
    fit_temperature_on_validation,
    select_abstention_threshold_on_validation,
    softmax_with_temperature,
)
from ml.src.xray_preprocess import preprocess_pil_to_nchw


def test_preprocess_pad_resize_shape_and_normalization() -> None:
    img = Image.new("RGB", (300, 150), color=(128, 64, 32))
    batch = preprocess_pil_to_nchw(img, target_size=224)
    assert batch.shape == (1, 3, 224, 224)
    assert batch.dtype == np.float32
    assert np.isfinite(batch).all()


def test_validation_calibration_and_onnx_parity(tmp_path: Path) -> None:
    rng = np.random.default_rng(42)
    val_logits = rng.normal(loc=0.0, scale=2.0, size=(40, 4)).astype(np.float32)
    val_labels = np.argmax(val_logits, axis=1)

    temp = fit_temperature_on_validation(val_logits, val_labels)
    assert 0.1 <= temp <= 10.0

    probs = softmax_with_temperature(val_logits, temp)
    assert np.allclose(np.sum(probs, axis=1), 1.0, atol=1e-5)

    ece = compute_ece(probs, val_labels)
    assert 0.0 <= ece <= 1.0

    sel = select_abstention_threshold_on_validation(probs, val_labels, [0.4, 0.5, 0.6])
    assert sel.val_coverage >= 0.5

    model = build_resnet18_classifier(num_classes=4, pretrained=False)
    sample = rng.normal(size=(2, 3, 224, 224)).astype(np.float32)
    diff = export_and_verify_onnx(model, tmp_path / "test_resnet18.onnx", sample)
    assert diff <= 1e-3
