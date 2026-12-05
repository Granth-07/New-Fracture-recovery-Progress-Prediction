import math
from dataclasses import dataclass
from typing import Any

POSE_LEFT_ELBOW = 13
POSE_RIGHT_ELBOW = 14
POSE_LEFT_WRIST = 15
POSE_RIGHT_WRIST = 16

HAND_WRIST = 0
HAND_INDEX_MCP = 5
HAND_MIDDLE_MCP = 9
HAND_RING_MCP = 13
HAND_PINKY_MCP = 17

MIN_POSE_VISIBILITY = 0.5
MIN_FOREARM_NORM_LENGTH = 0.08
MIN_HAND_NORM_LENGTH = 0.04
MAX_WRIST_PAIR_DISTANCE_NORM = 0.16
DEFAULT_EMA_TAU_SEC = 0.07


def wrap_angle_180(angle_deg: float) -> float:
    wrapped = ((angle_deg + 180.0) % 360.0 + 360.0) % 360.0 - 180.0
    if wrapped == -180.0:
        return 180.0
    return wrapped


def _is_point_finite_in_bounds(pt: dict[str, Any] | None) -> bool:
    if not isinstance(pt, dict):
        return False
    x = pt.get("x")
    y = pt.get("y")
    if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
        return False
    if not (math.isfinite(x) and math.isfinite(y)):
        return False
    return -0.08 <= x <= 1.08 and -0.08 <= y <= 1.08


@dataclass(frozen=True)
class FrameAngleEval:
    valid: bool
    quality_issue: str | None
    raw_angle_deg: float | None
    tracking_quality_score: float
    pose_visibility: float | None


def evaluate_side_on_wrist_frame(
    *,
    pose_landmarks: list[dict[str, Any]] | None,
    hand_landmarks_list: list[list[dict[str, Any]]],
    frame_width: int,
    frame_height: int,
    affected_side: str,
    input_mirrored: bool = False,
) -> FrameAngleEval:
    """Compute side-on sagittal wrist angle matching TypeScript evaluateSideOnWristFrame."""
    if (
        not math.isfinite(frame_width)
        or not math.isfinite(frame_height)
        or frame_width <= 0
        or frame_height <= 0
    ):
        return FrameAngleEval(False, "invalid_frame_dimensions", None, 0.0, None)

    aspect = frame_width / frame_height
    elbow_idx = POSE_LEFT_ELBOW if affected_side == "left" else POSE_RIGHT_ELBOW
    wrist_idx = POSE_LEFT_WRIST if affected_side == "left" else POSE_RIGHT_WRIST

    if not pose_landmarks or len(pose_landmarks) <= max(elbow_idx, wrist_idx):
        return FrameAngleEval(False, "missing_pose_arm", None, 0.0, None)

    elbow = pose_landmarks[elbow_idx]
    pose_wrist = pose_landmarks[wrist_idx]
    if not _is_point_finite_in_bounds(elbow) or not _is_point_finite_in_bounds(pose_wrist):
        return FrameAngleEval(False, "missing_pose_arm", None, 0.0, None)

    elbow_vis = float(elbow["visibility"]) if elbow.get("visibility") is not None else 1.0
    wrist_vis = float(pose_wrist["visibility"]) if pose_wrist.get("visibility") is not None else 1.0
    pose_visibility = min(elbow_vis, wrist_vis)
    if pose_visibility < MIN_POSE_VISIBILITY:
        return FrameAngleEval(False, "low_landmark_visibility", None, 0.0, pose_visibility)

    elbow_iso_x = float(elbow["x"]) * aspect
    elbow_iso_y = float(elbow["y"])
    pose_wrist_iso_x = float(pose_wrist["x"]) * aspect
    pose_wrist_iso_y = float(pose_wrist["y"])

    forearm_dx = pose_wrist_iso_x - elbow_iso_x
    forearm_dy = pose_wrist_iso_y - elbow_iso_y
    forearm_len = math.hypot(forearm_dx, forearm_dy)
    if forearm_len < MIN_FOREARM_NORM_LENGTH:
        return FrameAngleEval(False, "foreshortened_view", None, 0.0, pose_visibility)

    if not hand_landmarks_list:
        return FrameAngleEval(False, "missing_hand", None, 0.0, pose_visibility)

    best_hand: list[dict[str, Any]] | None = None
    best_dist = math.inf
    for hand in hand_landmarks_list:
        if not hand or len(hand) <= HAND_PINKY_MCP:
            continue
        hw = hand[HAND_WRIST]
        if not _is_point_finite_in_bounds(hw):
            continue
        hw_iso_x = float(hw["x"]) * aspect
        hw_iso_y = float(hw["y"])
        dist = math.hypot(hw_iso_x - pose_wrist_iso_x, hw_iso_y - pose_wrist_iso_y)
        if dist < best_dist:
            best_dist = dist
            best_hand = hand

    if best_hand is None:
        return FrameAngleEval(False, "missing_hand", None, 0.0, pose_visibility)

    if best_dist > MAX_WRIST_PAIR_DISTANCE_NORM:
        return FrameAngleEval(False, "hand_pose_mismatch", None, 0.0, pose_visibility)

    hand_wrist = best_hand[HAND_WRIST]
    idx_mcp = best_hand[HAND_INDEX_MCP]
    mid_mcp = best_hand[HAND_MIDDLE_MCP]
    ring_mcp = best_hand[HAND_RING_MCP]
    if not (
        _is_point_finite_in_bounds(idx_mcp)
        and _is_point_finite_in_bounds(mid_mcp)
        and _is_point_finite_in_bounds(ring_mcp)
    ):
        return FrameAngleEval(False, "missing_hand", None, 0.0, pose_visibility)

    mcp_x = (float(idx_mcp["x"]) + float(mid_mcp["x"]) + float(ring_mcp["x"])) / 3.0
    mcp_y = (float(idx_mcp["y"]) + float(mid_mcp["y"]) + float(ring_mcp["y"])) / 3.0

    hand_dx = mcp_x * aspect - float(hand_wrist["x"]) * aspect
    hand_dy = mcp_y - float(hand_wrist["y"])
    hand_len = math.hypot(hand_dx, hand_dy)
    if hand_len < MIN_HAND_NORM_LENGTH:
        return FrameAngleEval(False, "foreshortened_view", None, 0.0, pose_visibility)

    fx = forearm_dx / forearm_len
    fy = forearm_dy / forearm_len
    hx = hand_dx / hand_len
    hy = hand_dy / hand_len

    cross = fx * hy - fy * hx
    dot = fx * hx + fy * hy
    mirror_sign = -1.0 if input_mirrored else 1.0
    raw_angle_deg = wrap_angle_180(mirror_sign * ((math.atan2(cross, dot) * 180.0) / math.pi))

    pair_score = max(0.0, 1.0 - best_dist / MAX_WRIST_PAIR_DISTANCE_NORM)
    length_score = min(1.0, forearm_len / 0.22) * 0.5 + min(1.0, hand_len / 0.12) * 0.5
    quality_score = round(0.4 * pose_visibility + 0.35 * pair_score + 0.25 * length_score, 3)

    return FrameAngleEval(True, None, raw_angle_deg, quality_score, pose_visibility)


def compute_sequence_features(
    frames: list[dict[str, Any]],
    *,
    frame_width: int,
    frame_height: int,
    affected_side: str,
    neutral_baseline_deg: float | None = None,
    input_mirrored: bool = False,
    ema_tau_sec: float = DEFAULT_EMA_TAU_SEC,
) -> dict[str, Any]:
    """Extract per-frame angles, EMA smoothed ROM, and completeness summary in Python."""
    raw_angles: list[float | None] = []
    smoothed_angles: list[float | None] = []
    quality_issues: list[str | None] = []
    quality_scores: list[float] = []

    ema_angle: float | None = None
    last_valid_ts: float | None = None
    baseline = neutral_baseline_deg if neutral_baseline_deg is not None else 0.0

    valid_count = 0
    cal_angles: list[float] = []

    for frame in frames:
        ts_ms = float(frame["timestamp_ms"])
        res = evaluate_side_on_wrist_frame(
            pose_landmarks=frame.get("pose_landmarks"),
            hand_landmarks_list=frame.get("hand_landmarks_list") or [],
            frame_width=frame_width,
            frame_height=frame_height,
            affected_side=affected_side,
            input_mirrored=input_mirrored,
        )
        raw_angles.append(res.raw_angle_deg)
        quality_issues.append(res.quality_issue)

        if not res.valid or res.raw_angle_deg is None:
            smoothed_angles.append(None)
            continue

        valid_count += 1
        quality_scores.append(res.tracking_quality_score)

        dt_ms = (
            min(250.0, max(5.0, ts_ms - last_valid_ts))
            if last_valid_ts is not None
            else 33.3
        )
        last_valid_ts = ts_ms
        alpha = min(0.85, max(0.1, 1.0 - math.exp(-(dt_ms / 1000.0) / ema_tau_sec)))

        if ema_angle is None:
            ema_angle = res.raw_angle_deg
        else:
            delta = wrap_angle_180(res.raw_angle_deg - ema_angle)
            ema_angle = wrap_angle_180(ema_angle + alpha * delta)

        calibrated = round(wrap_angle_180(ema_angle - baseline), 2)
        smoothed_angles.append(calibrated)
        cal_angles.append(calibrated)

    total = len(frames)
    completeness = round(valid_count / total, 4) if total > 0 else 0.0
    mean_quality = round(sum(quality_scores) / len(quality_scores), 4) if quality_scores else 0.0

    return {
        "feature_version": "wrist_features_v1",
        "angle_unit": "degrees",
        "frame_count": total,
        "valid_frame_count": valid_count,
        "dropped_frame_count": total - valid_count,
        "tracking_completeness_ratio": completeness,
        "mean_tracking_quality_score": mean_quality,
        "measured_rom_min_deg": min(cal_angles) if cal_angles else None,
        "measured_rom_max_deg": max(cal_angles) if cal_angles else None,
        "measured_rom_span_deg": (
            round(max(cal_angles) - min(cal_angles), 2) if cal_angles else None
        ),
        "raw_angles_deg": raw_angles,
        "calibrated_smoothed_angles_deg": smoothed_angles,
        "quality_issues": quality_issues,
    }
