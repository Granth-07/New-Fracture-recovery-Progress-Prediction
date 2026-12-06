import type {
  AnatomicalSide,
  JointFramingStatus,
  LandmarkPoint,
  SideOnFrameResult,
  TrackingQualityIssue,
  WristFrameInput,
} from "./types";

export const POSE_INDICES = {
  LEFT_ELBOW: 13,
  RIGHT_ELBOW: 14,
  LEFT_WRIST: 15,
  RIGHT_WRIST: 16,
} as const;

export const HAND_INDICES = {
  WRIST: 0,
  INDEX_MCP: 5,
  MIDDLE_MCP: 9,
  RING_MCP: 13,
  PINKY_MCP: 17,
} as const;

const MIN_POSE_VISIBILITY = 0.5;
const MIN_FOREARM_NORM_LENGTH = 0.08;
const MIN_HAND_NORM_LENGTH = 0.04;
const MAX_WRIST_PAIR_DISTANCE_NORM = 0.16;

export function wrapAngle180(angleDeg: number): number {
  let wrapped = ((((angleDeg + 180) % 360) + 360) % 360) - 180;
  if (wrapped === -180) {
    wrapped = 180;
  }
  return wrapped;
}

function isPointFiniteInBounds(pt: LandmarkPoint | undefined): pt is LandmarkPoint {
  if (!pt) {
    return false;
  }
  return (
    Number.isFinite(pt.x) &&
    Number.isFinite(pt.y) &&
    pt.x >= -0.08 &&
    pt.x <= 1.08 &&
    pt.y >= -0.08 &&
    pt.y <= 1.08
  );
}

function toIsotropic(pt: LandmarkPoint, aspect: number): { x: number; y: number } {
  return { x: pt.x * aspect, y: pt.y };
}

function hypot2(dx: number, dy: number): number {
  return Math.hypot(dx, dy);
}

function selectPoseIndices(side: AnatomicalSide): { elbowIdx: number; wristIdx: number } {
  if (side === "left") {
    return { elbowIdx: POSE_INDICES.LEFT_ELBOW, wristIdx: POSE_INDICES.LEFT_WRIST };
  }
  return { elbowIdx: POSE_INDICES.RIGHT_ELBOW, wristIdx: POSE_INDICES.RIGHT_WRIST };
}

function buildDefaultJointStatus(overrides: Partial<JointFramingStatus> = {}): JointFramingStatus {
  return {
    elbow: "missing",
    poseWrist: "missing",
    handLandmarks: "missing",
    wristAlignment: "unknown",
    forearmProfile: "unknown",
    ...overrides,
  };
}

function failResult(
  qualityIssue: TrackingQualityIssue,
  qualityMessage: string,
  partial?: Partial<SideOnFrameResult>,
): SideOnFrameResult {
  return {
    valid: false,
    qualityIssue,
    qualityMessage,
    rawAngleDeg: null,
    trackingQualityScore: 0,
    poseVisibility: null,
    forearmLengthNorm: null,
    handLengthNorm: null,
    wristPairDistanceNorm: null,
    overlayPoints: null,
    jointStatus: buildDefaultJointStatus(),
    ...partial,
  };
}

/**
 * Evaluates a single frame for side-on sagittal wrist flexion/extension tracking.
 *
 * Coordinate rule: Pose and Hand worldLandmarks are never combined across models.
 * Both forearm (Pose elbow->wrist) and hand (Hand wrist->MCP centroid) unit vectors are
 * computed independently in isotropic normalized image coordinates (aspect-scaled x, y).
 */
export function evaluateSideOnWristFrame(input: WristFrameInput): SideOnFrameResult {
  const { poseLandmarks, handLandmarksList, frameWidth, frameHeight, affectedSide } = input;

  if (
    !Number.isFinite(frameWidth) ||
    !Number.isFinite(frameHeight) ||
    frameWidth <= 0 ||
    frameHeight <= 0
  ) {
    return failResult("invalid_frame_dimensions", "Video frame dimensions are not ready.");
  }

  const aspect = frameWidth / frameHeight;
  const { elbowIdx, wristIdx } = selectPoseIndices(affectedSide);

  if (!poseLandmarks || poseLandmarks.length <= Math.max(elbowIdx, wristIdx)) {
    return failResult(
      "missing_pose_arm",
      `Selected ${affectedSide} arm Pose landmarks are not visible in frame.`,
    );
  }

  const elbow = poseLandmarks[elbowIdx];
  const poseWrist = poseLandmarks[wristIdx];
  const elbowInBounds = isPointFiniteInBounds(elbow);
  const poseWristInBounds = isPointFiniteInBounds(poseWrist);
  const elbowVis = elbow?.visibility ?? 1;
  const wristVis = poseWrist?.visibility ?? 1;

  if (!elbowInBounds || !poseWristInBounds) {
    return failResult(
      "missing_pose_arm",
      `Keep your ${affectedSide} elbow and wrist inside the camera frame.`,
      {
        jointStatus: buildDefaultJointStatus({
          elbow: elbowInBounds
            ? elbowVis < MIN_POSE_VISIBILITY
              ? "low_visibility"
              : "visible"
            : "missing",
          poseWrist: poseWristInBounds
            ? wristVis < MIN_POSE_VISIBILITY
              ? "low_visibility"
              : "visible"
            : "missing",
          handLandmarks: handLandmarksList && handLandmarksList.length > 0 ? "visible" : "missing",
        }),
      },
    );
  }

  const poseVisibility = Math.min(elbowVis, wristVis);
  const elbowJointState: JointFramingStatus["elbow"] =
    elbowVis < MIN_POSE_VISIBILITY ? "low_visibility" : "visible";
  const wristJointState: JointFramingStatus["poseWrist"] =
    wristVis < MIN_POSE_VISIBILITY ? "low_visibility" : "visible";
  const hasRawHand = Boolean(
    handLandmarksList &&
    handLandmarksList.some(
      (hand) =>
        hand &&
        hand.length > HAND_INDICES.PINKY_MCP &&
        isPointFiniteInBounds(hand[HAND_INDICES.WRIST]),
    ),
  );

  if (poseVisibility < MIN_POSE_VISIBILITY) {
    return failResult(
      "low_landmark_visibility",
      `Low Pose visibility (${poseVisibility.toFixed(2)}). Improve lighting and show bare ${affectedSide} forearm side-on.`,
      {
        poseVisibility,
        jointStatus: buildDefaultJointStatus({
          elbow: elbowJointState,
          poseWrist: wristJointState,
          handLandmarks: hasRawHand ? "visible" : "missing",
        }),
      },
    );
  }

  const elbowIso = toIsotropic(elbow, aspect);
  const poseWristIso = toIsotropic(poseWrist, aspect);
  const forearmDx = poseWristIso.x - elbowIso.x;
  const forearmDy = poseWristIso.y - elbowIso.y;
  const forearmLen = hypot2(forearmDx, forearmDy);

  if (forearmLen < MIN_FOREARM_NORM_LENGTH) {
    return failResult(
      "foreshortened_view",
      "Forearm appears foreshortened. Turn side-on so the elbow-to-wrist profile crosses the camera view.",
      {
        poseVisibility,
        forearmLengthNorm: forearmLen,
        jointStatus: buildDefaultJointStatus({
          elbow: "visible",
          poseWrist: "visible",
          handLandmarks: hasRawHand ? "visible" : "missing",
          forearmProfile: "foreshortened",
        }),
      },
    );
  }

  if (!handLandmarksList || handLandmarksList.length === 0) {
    return failResult("missing_hand", `Show your ${affectedSide} hand clearly in profile.`, {
      poseVisibility,
      forearmLengthNorm: forearmLen,
      jointStatus: buildDefaultJointStatus({
        elbow: "visible",
        poseWrist: "visible",
        handLandmarks: "missing",
        forearmProfile: "side_on_ok",
      }),
    });
  }

  // Match the Hand detection closest to the selected anatomical Pose wrist.
  let bestHand: readonly LandmarkPoint[] | null = null;
  let bestDist = Number.POSITIVE_INFINITY;
  for (const hand of handLandmarksList) {
    if (!hand || hand.length <= HAND_INDICES.PINKY_MCP) {
      continue;
    }
    const hw = hand[HAND_INDICES.WRIST];
    if (!isPointFiniteInBounds(hw)) {
      continue;
    }
    const hwIso = toIsotropic(hw, aspect);
    const dist = hypot2(hwIso.x - poseWristIso.x, hwIso.y - poseWristIso.y);
    if (dist < bestDist) {
      bestDist = dist;
      bestHand = hand;
    }
  }

  if (!bestHand) {
    return failResult("missing_hand", `Hand landmarks incomplete for ${affectedSide} wrist.`, {
      poseVisibility,
      forearmLengthNorm: forearmLen,
      jointStatus: buildDefaultJointStatus({
        elbow: "visible",
        poseWrist: "visible",
        handLandmarks: "missing",
        forearmProfile: "side_on_ok",
      }),
    });
  }

  if (bestDist > MAX_WRIST_PAIR_DISTANCE_NORM) {
    return failResult(
      "hand_pose_mismatch",
      `Detected hand does not align with your ${affectedSide} Pose wrist. Ensure the affected arm is clearly framed.`,
      {
        poseVisibility,
        forearmLengthNorm: forearmLen,
        wristPairDistanceNorm: bestDist,
        jointStatus: buildDefaultJointStatus({
          elbow: "visible",
          poseWrist: "visible",
          handLandmarks: "visible",
          wristAlignment: "mismatch",
          forearmProfile: "side_on_ok",
        }),
      },
    );
  }

  const handWrist = bestHand[HAND_INDICES.WRIST];
  const idxMcp = bestHand[HAND_INDICES.INDEX_MCP];
  const midMcp = bestHand[HAND_INDICES.MIDDLE_MCP];
  const ringMcp = bestHand[HAND_INDICES.RING_MCP];
  if (
    !isPointFiniteInBounds(idxMcp) ||
    !isPointFiniteInBounds(midMcp) ||
    !isPointFiniteInBounds(ringMcp)
  ) {
    return failResult("missing_hand", "Keep knuckles/hand profile unoccluded inside frame.", {
      poseVisibility,
      forearmLengthNorm: forearmLen,
      wristPairDistanceNorm: bestDist,
      jointStatus: buildDefaultJointStatus({
        elbow: "visible",
        poseWrist: "visible",
        handLandmarks: "missing",
        wristAlignment: "aligned",
        forearmProfile: "side_on_ok",
      }),
    });
  }

  const mcpCenterNorm = {
    x: (idxMcp.x + midMcp.x + ringMcp.x) / 3,
    y: (idxMcp.y + midMcp.y + ringMcp.y) / 3,
  };
  const handWristIso = toIsotropic(handWrist, aspect);
  const mcpIso = toIsotropic(mcpCenterNorm, aspect);

  const handDx = mcpIso.x - handWristIso.x;
  const handDy = mcpIso.y - handWristIso.y;
  const handLen = hypot2(handDx, handDy);

  if (handLen < MIN_HAND_NORM_LENGTH) {
    return failResult(
      "foreshortened_view",
      "Hand profile too foreshortened for side-on sagittal angle. Keep side of hand facing the camera.",
      {
        poseVisibility,
        forearmLengthNorm: forearmLen,
        handLengthNorm: handLen,
        wristPairDistanceNorm: bestDist,
        jointStatus: buildDefaultJointStatus({
          elbow: "visible",
          poseWrist: "visible",
          handLandmarks: "visible",
          wristAlignment: "aligned",
          forearmProfile: "foreshortened",
        }),
      },
    );
  }

  const fx = forearmDx / forearmLen;
  const fy = forearmDy / forearmLen;
  const hx = handDx / handLen;
  const hy = handDy / handLen;

  const cross = fx * hy - fy * hx;
  const dot = fx * hx + fy * hy;
  const mirrorSign = input.inputMirrored ? -1 : 1;
  const rawAngleDeg = wrapAngle180(mirrorSign * ((Math.atan2(cross, dot) * 180) / Math.PI));

  const pairScore = Math.max(0, 1 - bestDist / MAX_WRIST_PAIR_DISTANCE_NORM);
  const lengthScore = Math.min(1, forearmLen / 0.22) * 0.5 + Math.min(1, handLen / 0.12) * 0.5;
  const trackingQualityScore = Number(
    (0.4 * poseVisibility + 0.35 * pairScore + 0.25 * lengthScore).toFixed(3),
  );

  return {
    valid: true,
    qualityIssue: null,
    qualityMessage: "Tracking good (side-on forearm and hand aligned).",
    rawAngleDeg,
    trackingQualityScore,
    poseVisibility,
    forearmLengthNorm: forearmLen,
    handLengthNorm: handLen,
    wristPairDistanceNorm: bestDist,
    overlayPoints: {
      elbow: { x: elbow.x, y: elbow.y },
      poseWrist: { x: poseWrist.x, y: poseWrist.y },
      handWrist: { x: handWrist.x, y: handWrist.y },
      mcpCenter: mcpCenterNorm,
    },
    jointStatus: buildDefaultJointStatus({
      elbow: "visible",
      poseWrist: "visible",
      handLandmarks: "visible",
      wristAlignment: "aligned",
      forearmProfile: "side_on_ok",
    }),
  };
}

export interface SequenceParityFrameInput {
  timestampMs: number;
  poseLandmarks: readonly LandmarkPoint[] | null;
  handLandmarksList: readonly (readonly LandmarkPoint[])[];
}

export interface SequenceFeaturesSummary {
  featureVersion: string;
  angleUnit: "degrees";
  frameCount: number;
  validFrameCount: number;
  droppedFrameCount: number;
  trackingCompletenessRatio: number;
  meanTrackingQualityScore: number;
  measuredRomMinDeg: number | null;
  measuredRomMaxDeg: number | null;
  measuredRomSpanDeg: number | null;
  rawAnglesDeg: Array<number | null>;
  calibratedSmoothedAnglesDeg: Array<number | null>;
  qualityIssues: Array<TrackingQualityIssue | null>;
}

/**
 * Matches Python `compute_sequence_features` in `apps/api/app/services/wrist_features.py`.
 */
export function computeSequenceFeatures(
  frames: readonly SequenceParityFrameInput[],
  options: {
    frameWidth: number;
    frameHeight: number;
    affectedSide: AnatomicalSide;
    neutralBaselineDeg?: number | null;
    inputMirrored?: boolean;
    emaTauSec?: number;
  },
): SequenceFeaturesSummary {
  const emaTauSec = options.emaTauSec ?? 0.07;
  const baseline = options.neutralBaselineDeg ?? 0;

  const rawAnglesDeg: Array<number | null> = [];
  const calibratedSmoothedAnglesDeg: Array<number | null> = [];
  const qualityIssues: Array<TrackingQualityIssue | null> = [];
  const qualityScores: number[] = [];
  const calAngles: number[] = [];

  let emaAngle: number | null = null;
  let lastValidTs: number | null = null;
  let validCount = 0;

  for (const frame of frames) {
    const res = evaluateSideOnWristFrame({
      poseLandmarks: frame.poseLandmarks,
      handLandmarksList: frame.handLandmarksList,
      frameWidth: options.frameWidth,
      frameHeight: options.frameHeight,
      affectedSide: options.affectedSide,
      inputMirrored: options.inputMirrored ?? false,
    });
    rawAnglesDeg.push(res.rawAngleDeg);
    qualityIssues.push(res.qualityIssue);

    if (!res.valid || res.rawAngleDeg === null) {
      calibratedSmoothedAnglesDeg.push(null);
      continue;
    }

    validCount += 1;
    qualityScores.push(res.trackingQualityScore);

    const dtMs =
      lastValidTs !== null ? Math.min(250, Math.max(5, frame.timestampMs - lastValidTs)) : 33.3;
    lastValidTs = frame.timestampMs;
    const alpha = Math.min(0.85, Math.max(0.1, 1 - Math.exp(-(dtMs / 1000) / emaTauSec)));

    if (emaAngle === null) {
      emaAngle = res.rawAngleDeg;
    } else {
      const delta = wrapAngle180(res.rawAngleDeg - emaAngle);
      emaAngle = wrapAngle180(emaAngle + alpha * delta);
    }

    const calibrated = Number(wrapAngle180(emaAngle - baseline).toFixed(2));
    calibratedSmoothedAnglesDeg.push(calibrated);
    calAngles.push(calibrated);
  }

  const total = frames.length;
  const completeness = total > 0 ? Number((validCount / total).toFixed(4)) : 0;
  const meanQuality =
    qualityScores.length > 0
      ? Number((qualityScores.reduce((a, b) => a + b, 0) / qualityScores.length).toFixed(4))
      : 0;
  const romMin = calAngles.length > 0 ? Math.min(...calAngles) : null;
  const romMax = calAngles.length > 0 ? Math.max(...calAngles) : null;

  return {
    featureVersion: "wrist_features_v1",
    angleUnit: "degrees",
    frameCount: total,
    validFrameCount: validCount,
    droppedFrameCount: total - validCount,
    trackingCompletenessRatio: completeness,
    meanTrackingQualityScore: meanQuality,
    measuredRomMinDeg: romMin,
    measuredRomMaxDeg: romMax,
    measuredRomSpanDeg:
      romMin !== null && romMax !== null ? Number((romMax - romMin).toFixed(2)) : null,
    rawAnglesDeg,
    calibratedSmoothedAnglesDeg,
    qualityIssues,
  };
}
