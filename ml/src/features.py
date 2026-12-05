"""Deterministic kinematic summary feature extraction for baseline comparison (Phase 8).

All features are computed exclusively from the masked `(T, 21, 3)` normalized hand landmark
sequence and `(T,)` boolean `valid_mask` so the feature baseline uses comparable input
information to the deep sequence models (ST-GCN, BiLSTM, Temporal Transformer).
"""

from __future__ import annotations

import numpy as np

FEATURE_NAMES: list[str] = [
    "valid_frame_ratio",
    "index_mcp_angle_mean",
    "index_mcp_angle_std",
    "index_mcp_angle_min",
    "index_mcp_angle_max",
    "index_mcp_angle_range",
    "middle_mcp_angle_mean",
    "middle_mcp_angle_std",
    "middle_mcp_angle_min",
    "middle_mcp_angle_max",
    "middle_mcp_angle_range",
    "ring_mcp_angle_mean",
    "ring_mcp_angle_std",
    "ring_mcp_angle_min",
    "ring_mcp_angle_max",
    "ring_mcp_angle_range",
    "index_pip_curl_mean",
    "index_pip_curl_std",
    "middle_pip_curl_mean",
    "middle_pip_curl_std",
    "wrist_speed_mean",
    "wrist_speed_std",
    "wrist_speed_p95",
    "fingertip_spread_mean",
    "fingertip_spread_std",
    "x_excursion_mean",
    "x_excursion_std",
    "y_excursion_mean",
    "y_excursion_std",
    "z_excursion_std",
]


def _summary_stats(values: np.ndarray) -> tuple[float, float, float, float, float]:
    if values.size == 0:
        return 0.0, 0.0, 0.0, 0.0, 0.0
    vmin = float(np.min(values))
    vmax = float(np.max(values))
    return (
        float(np.mean(values)),
        float(np.std(values)),
        vmin,
        vmax,
        vmax - vmin,
    )


def _segment_angles_deg(p0: np.ndarray, p1: np.ndarray) -> np.ndarray:
    vec = p1[:, :2] - p0[:, :2]
    return np.degrees(np.arctan2(vec[:, 1], vec[:, 0]))


def _joint_curl_deg(a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray:
    v1 = a[:, :2] - b[:, :2]
    v2 = c[:, :2] - b[:, :2]
    n1 = np.maximum(np.linalg.norm(v1, axis=1), 1e-6)
    n2 = np.maximum(np.linalg.norm(v2, axis=1), 1e-6)
    cos_theta = np.clip(np.sum(v1 * v2, axis=1) / (n1 * n2), -1.0, 1.0)
    return np.degrees(np.arccos(cos_theta))


def extract_sequence_summary_features(
    sequence: np.ndarray,
    valid_mask: np.ndarray,
) -> np.ndarray:
    """Compute fixed 30-dim kinematic summary vector from one `(T, 21, 3)` window."""
    seq = np.asarray(sequence, dtype=np.float32)
    mask = np.asarray(valid_mask, dtype=bool)
    if seq.ndim != 3 or seq.shape[1:] != (21, 3):
        raise ValueError(f"Expected sequence shape (T, 21, 3), got {seq.shape}")
    if mask.shape != (seq.shape[0],):
        raise ValueError(f"Expected valid_mask shape ({seq.shape[0]},), got {mask.shape}")

    total_frames = max(1, seq.shape[0])
    valid_ratio = float(mask.sum()) / float(total_frames)
    valid_seq = seq[mask]

    if valid_seq.shape[0] == 0:
        out = np.zeros((len(FEATURE_NAMES),), dtype=np.float32)
        out[0] = 0.0
        return out

    idx_angles = _segment_angles_deg(valid_seq[:, 0, :], valid_seq[:, 5, :])
    mid_angles = _segment_angles_deg(valid_seq[:, 0, :], valid_seq[:, 9, :])
    ring_angles = _segment_angles_deg(valid_seq[:, 0, :], valid_seq[:, 13, :])

    idx_curl = _joint_curl_deg(valid_seq[:, 5, :], valid_seq[:, 6, :], valid_seq[:, 8, :])
    mid_curl = _joint_curl_deg(valid_seq[:, 9, :], valid_seq[:, 10, :], valid_seq[:, 12, :])

    # Inter-frame kinematic velocity over consecutive valid steps
    if valid_seq.shape[0] >= 2:
        diffs = np.diff(valid_seq[:, 9, :2], axis=0)
        speeds = np.linalg.norm(diffs, axis=1)
        speed_mean = float(np.mean(speeds))
        speed_std = float(np.std(speeds))
        speed_p95 = float(np.percentile(speeds, 95))
    else:
        speed_mean, speed_std, speed_p95 = 0.0, 0.0, 0.0

    # Thumb-to-pinky tip distance (landmark 4 to 20)
    spread = np.linalg.norm(valid_seq[:, 4, :2] - valid_seq[:, 20, :2], axis=1)
    spread_mean = float(np.mean(spread))
    spread_std = float(np.std(spread))

    x_mean = float(np.mean(valid_seq[:, 9, 0]))
    x_std = float(np.std(valid_seq[:, 9, 0]))
    y_mean = float(np.mean(valid_seq[:, 9, 1]))
    y_std = float(np.std(valid_seq[:, 9, 1]))
    z_std = float(np.std(valid_seq[:, 9, 2]))

    vec = np.array(
        [
            valid_ratio,
            *_summary_stats(idx_angles),
            *_summary_stats(mid_angles),
            *_summary_stats(ring_angles),
            float(np.mean(idx_curl)),
            float(np.std(idx_curl)),
            float(np.mean(mid_curl)),
            float(np.std(mid_curl)),
            speed_mean,
            speed_std,
            speed_p95,
            spread_mean,
            spread_std,
            x_mean,
            x_std,
            y_mean,
            y_std,
            z_std,
        ],
        dtype=np.float32,
    )
    return np.nan_to_num(vec, nan=0.0, posinf=0.0, neginf=0.0).astype(np.float32)


def extract_batch_summary_features(
    sequences: np.ndarray,
    valid_masks: np.ndarray,
) -> np.ndarray:
    """Vectorized batch wrapper returning shape `(N, 30)` float32."""
    n = sequences.shape[0]
    feats = [extract_sequence_summary_features(sequences[i], valid_masks[i]) for i in range(n)]
    return np.stack(feats, axis=0).astype(np.float32)
