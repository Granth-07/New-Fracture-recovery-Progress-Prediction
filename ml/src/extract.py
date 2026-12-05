"""Video-to-landmark extraction pipeline for wrist movement sequences (Phase 8).

Uses OpenCV for frame decoding and MediaPipe Hand Landmarker (`hand21_sideon_v1`)
to extract 21-joint hand landmark sequences without retaining raw video frames.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

MOVEMENT_PREPROCESSING_VERSION = "hand21_sideon_v1"
DEFAULT_HAND_MODEL_PATH = Path("apps/web/public/mediapipe/models/hand_landmarker.task")
NUM_HAND_JOINTS = 21
NUM_CHANNELS = 3


@dataclass(frozen=True)
class ExtractedSequence:
    landmarks: np.ndarray  # (T, 21, 3), wrist-centered and palm-scaled
    valid_mask: np.ndarray  # (T,) bool
    timestamps_ms: np.ndarray  # (T,) int64
    metadata: dict[str, Any]


def normalize_hand_frame(
    raw_joints_xyz: np.ndarray,
    *,
    frame_width: int,
    frame_height: int,
    input_mirrored: bool = False,
) -> np.ndarray:
    """Convert one 21-joint normalized MediaPipe hand frame to wrist-relative scale-invariant coords.

    Computes aspect-corrected coordinates purely within the Hand model's image space,
    translates so wrist landmark 0 sits at the origin, and divides by palm span
    ||landmark[9] - landmark[0]|| (minimum epsilon 1e-4 to avoid division by zero).
    """
    pts = np.asarray(raw_joints_xyz, dtype=np.float32)
    if pts.shape != (NUM_HAND_JOINTS, NUM_CHANNELS):
        raise ValueError(f"Expected frame shape (21, 3), got {pts.shape}")
    if not np.all(np.isfinite(pts)):
        raise ValueError("Hand frame contains non-finite landmark coordinates.")

    aspect = float(frame_width) / float(max(1, frame_height))
    iso = pts.copy()
    if input_mirrored:
        iso[:, 0] = 1.0 - iso[:, 0]
    iso[:, 0] *= aspect
    iso[:, 2] *= aspect  # Keep MediaPipe z roughly comparable to horizontal image span

    wrist = iso[0:1, :].copy()
    centered = iso - wrist
    palm_span = float(np.linalg.norm(centered[9, :2]))
    scale = max(palm_span, 1e-3)
    return (centered / scale).astype(np.float32)


def build_sequence_from_raw_frames(
    raw_frames: list[np.ndarray | None],
    timestamps_ms: list[int],
    *,
    frame_width: int,
    frame_height: int,
    input_mirrored: bool = False,
    metadata: dict[str, Any] | None = None,
) -> ExtractedSequence:
    """Validate and normalize a sequence of optional 21x3 landmark arrays into fixed tensors."""
    if len(raw_frames) != len(timestamps_ms):
        raise ValueError("raw_frames and timestamps_ms must have identical lengths.")
    if len(raw_frames) == 0:
        raise ValueError("Cannot build sequence from zero frames.")

    num_frames = len(raw_frames)
    landmarks = np.zeros((num_frames, NUM_HAND_JOINTS, NUM_CHANNELS), dtype=np.float32)
    valid_mask = np.zeros((num_frames,), dtype=bool)
    ts_arr = np.asarray(timestamps_ms, dtype=np.int64)
    if np.any(ts_arr < 0) or np.any(np.diff(ts_arr) < 0):
        raise ValueError("timestamps_ms must be non-negative and non-decreasing.")

    for idx, frame in enumerate(raw_frames):
        if frame is None:
            continue
        arr = np.asarray(frame, dtype=np.float32)
        if arr.shape != (NUM_HAND_JOINTS, NUM_CHANNELS) or not np.all(np.isfinite(arr)):
            continue
        landmarks[idx] = normalize_hand_frame(
            arr,
            frame_width=frame_width,
            frame_height=frame_height,
            input_mirrored=input_mirrored,
        )
        valid_mask[idx] = True

    meta = {
        "preprocessing_version": MOVEMENT_PREPROCESSING_VERSION,
        "frame_width_px": int(frame_width),
        "frame_height_px": int(frame_height),
        "input_mirrored": bool(input_mirrored),
        "frame_count": int(num_frames),
        "valid_frame_count": int(valid_mask.sum()),
        "raw_video_retained": False,
        **(metadata or {}),
    }
    return ExtractedSequence(
        landmarks=landmarks,
        valid_mask=valid_mask,
        timestamps_ms=ts_arr,
        metadata=meta,
    )


def save_extracted_sequence(seq: ExtractedSequence, out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out_path,
        landmarks=seq.landmarks,
        valid_mask=seq.valid_mask,
        timestamps_ms=seq.timestamps_ms,
        metadata_json=np.array(json.dumps(seq.metadata)),
    )
    return out_path


def extract_landmarks_from_video(
    video_path: Path,
    *,
    hand_model_path: Path = DEFAULT_HAND_MODEL_PATH,
    input_mirrored: bool = False,
    max_frames: int = 7200,
) -> ExtractedSequence:
    """Decode a local video with OpenCV and extract 21-joint MediaPipe Hand landmarks."""
    if not video_path.exists():
        raise FileNotFoundError(f"Video file not found: {video_path}")
    if not hand_model_path.exists():
        raise FileNotFoundError(
            f"MediaPipe hand_landmarker.task not found at {hand_model_path}. "
            "Supply --hand-model-path to a valid .task model binary."
        )

    import cv2
    import mediapipe as mp
    from mediapipe.tasks import python as mp_python
    from mediapipe.tasks.python import vision as mp_vision

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"OpenCV could not open video file: {video_path}")

    fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
    if fps <= 0.0 or not np.isfinite(fps):
        fps = 30.0
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 640)
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 480)

    options = mp_vision.HandLandmarkerOptions(
        base_options=mp_python.BaseOptions(model_asset_path=str(hand_model_path)),
        running_mode=mp_vision.RunningMode.VIDEO,
        num_hands=1,
        min_hand_detection_confidence=0.5,
        min_hand_presence_confidence=0.5,
        min_tracking_confidence=0.5,
    )

    raw_frames: list[np.ndarray | None] = []
    timestamps_ms: list[int] = []
    last_ts = -1

    try:
        with mp_vision.HandLandmarker.create_from_options(options) as landmarker:
            frame_idx = 0
            while frame_idx < max_frames:
                ok, bgr_frame = cap.read()
                if not ok:
                    break
                rgb_frame = cv2.cvtColor(bgr_frame, cv2.COLOR_BGR2RGB)
                ts_ms = max(last_ts + 1, round((frame_idx * 1000.0) / fps))
                last_ts = ts_ms

                mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)
                result = landmarker.detect_for_video(mp_image, ts_ms)

                timestamps_ms.append(ts_ms)
                if result.hand_landmarks:
                    hand = result.hand_landmarks[0]
                    coords = np.array(
                        [[float(pt.x), float(pt.y), float(pt.z)] for pt in hand],
                        dtype=np.float32,
                    )
                    raw_frames.append(coords)
                else:
                    raw_frames.append(None)
                frame_idx += 1
    finally:
        cap.release()

    if not raw_frames:
        raise RuntimeError(f"Decoded 0 video frames from {video_path}")

    return build_sequence_from_raw_frames(
        raw_frames,
        timestamps_ms,
        frame_width=width,
        frame_height=height,
        input_mirrored=input_mirrored,
        metadata={"camera_fps": round(fps, 2)},
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Extract de-identified 21-joint hand landmark .npz tensors from video."
    )
    parser.add_argument("--video", type=Path, required=True, help="Input video file path")
    parser.add_argument("--out", type=Path, required=True, help="Output .npz path")
    parser.add_argument(
        "--hand-model-path",
        type=Path,
        default=DEFAULT_HAND_MODEL_PATH,
        help="Path to MediaPipe hand_landmarker.task",
    )
    parser.add_argument("--mirrored", action="store_true", help="Flip X if video is mirrored")
    args = parser.parse_args()

    seq = extract_landmarks_from_video(
        args.video,
        hand_model_path=args.hand_model_path,
        input_mirrored=args.mirrored,
    )
    save_extracted_sequence(seq, args.out)
    print(json.dumps({"saved": str(args.out), "metadata": seq.metadata}, indent=2))


if __name__ == "__main__":
    main()
