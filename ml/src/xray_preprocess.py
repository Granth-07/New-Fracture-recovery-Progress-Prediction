"""Shared deterministic X-ray image preprocessing for training and ONNX Runtime inference.

Preprocessing version: xray_rgb_pad_resize_224_v1
- Applies EXIF orientation normalization (ImageOps.exif_transpose)
- Converts to RGB (drops alpha/EXIF metadata)
- Pads image symmetrically to square with black (0) border to preserve bone aspect ratio
- Resizes with bicubic/bilinear resampling to 224x224
- Scales to [0, 1] float32 and normalizes with ImageNet mean/std in NCHW layout (1, 3, 224, 224)
"""

from __future__ import annotations

from typing import Final

import numpy as np
from PIL import Image, ImageOps

PREPROCESSING_VERSION: Final[str] = "xray_rgb_pad_resize_224_v1"
INPUT_IMAGE_SIZE: Final[int] = 224
IMAGENET_MEAN: Final[tuple[float, float, float]] = (0.485, 0.456, 0.406)
IMAGENET_STD: Final[tuple[float, float, float]] = (0.229, 0.224, 0.225)


def pad_to_square_rgb(img: Image.Image, target_size: int = INPUT_IMAGE_SIZE) -> Image.Image:
    """Normalize orientation, convert to RGB, pad symmetrically to square, and resize."""
    oriented = ImageOps.exif_transpose(img).convert("RGB")
    width, height = oriented.size
    max_dim = max(width, height)
    if width != height:
        canvas = Image.new("RGB", (max_dim, max_dim), color=(0, 0, 0))
        offset_x = (max_dim - width) // 2
        offset_y = (max_dim - height) // 2
        canvas.paste(oriented, (offset_x, offset_y))
    else:
        canvas = oriented
    return canvas.resize((target_size, target_size), Image.Resampling.BILINEAR)


def preprocess_pil_to_chw(img: Image.Image, target_size: int = INPUT_IMAGE_SIZE) -> np.ndarray:
    """Convert a PIL image to normalized float32 CHW array (3, H, W)."""
    resized = pad_to_square_rgb(img, target_size=target_size)
    arr = np.asarray(resized, dtype=np.float32) / 255.0
    mean = np.asarray(IMAGENET_MEAN, dtype=np.float32)
    std = np.asarray(IMAGENET_STD, dtype=np.float32)
    normed = (arr - mean) / std
    return np.transpose(normed, (2, 0, 1)).astype(np.float32)


def preprocess_pil_to_nchw(img: Image.Image, target_size: int = INPUT_IMAGE_SIZE) -> np.ndarray:
    """Convert a PIL image to normalized float32 NCHW batch (1, 3, H, W)."""
    return np.expand_dims(preprocess_pil_to_chw(img, target_size=target_size), axis=0)
