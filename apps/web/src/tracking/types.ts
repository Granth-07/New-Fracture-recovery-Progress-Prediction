export type AnatomicalSide = "left" | "right";

export type CycleMode = "bidirectional" | "flexion_only" | "extension_only";

export type TrackingQualityIssue =
  | "missing_pose_arm"
  | "low_landmark_visibility"
  | "missing_hand"
  | "hand_pose_mismatch"
  | "foreshortened_view"
  | "invalid_frame_dimensions";

export type TrackerState =
  | "idle"
  | "calibrating"
  | "calibration_rejected"
  | "ready_neutral"
  | "flexion_half"
  | "extension_half"
  | "returning_to_neutral"
  | "paused_dropout";

export interface LandmarkPoint {
  x: number;
  y: number;
  z?: number;
  visibility?: number;
  presence?: number;
}

export interface WristFrameInput {
  poseLandmarks: readonly LandmarkPoint[] | null;
  handLandmarksList: readonly (readonly LandmarkPoint[])[];
  frameWidth: number;
  frameHeight: number;
  affectedSide: AnatomicalSide;
  /**
   * True only when the underlying image/pixel buffer itself is horizontally mirrored
   * before landmark extraction. CSS preview mirroring does NOT set this to true.
   */
  inputMirrored?: boolean;
}

export interface WristOverlayPoints {
  elbow: { x: number; y: number };
  poseWrist: { x: number; y: number };
  handWrist: { x: number; y: number };
  mcpCenter: { x: number; y: number };
}

export interface SideOnFrameResult {
  valid: boolean;
  qualityIssue: TrackingQualityIssue | null;
  qualityMessage: string;
  rawAngleDeg: number | null;
  trackingQualityScore: number;
  poseVisibility: number | null;
  forearmLengthNorm: number | null;
  handLengthNorm: number | null;
  wristPairDistanceNorm: number | null;
  overlayPoints: WristOverlayPoints | null;
}

export interface TrackerConfig {
  cycleMode?: CycleMode;
  calibrationFramesNeeded?: number;
  maxCalibrationStdDeg?: number;
  maxCalibrationSpanDeg?: number;
  defaultExcursionThresholdDeg?: number;
  permittedRomMinDeg?: number | null;
  permittedRomMaxDeg?: number | null;
  emaTauSec?: number;
  minPeakDwellFrames?: number;
  minRepIntervalMs?: number;
  dropoutTriggerFrames?: number;
  reacquireValidFrames?: number;
}

export interface TrackerSnapshot {
  state: TrackerState;
  repCount: number;
  calibrationProgress: number;
  calibrationTargetFrames: number;
  neutralBaselineDeg: number | null;
  calibrationStdDeg: number | null;
  posThresholdDeg: number;
  negThresholdDeg: number;
  neutralBandDeg: number;
  cycleMode: CycleMode;
  rawAngleDeg: number | null;
  smoothedAngleDeg: number | null;
  calibratedAngleDeg: number | null;
  measuredMinDeg: number | null;
  measuredMaxDeg: number | null;
  exceedsClinicianRom: boolean;
  qualityIssue: TrackingQualityIssue | null;
  statusMessage: string;
  poseVisibility: number | null;
  trackingQualityScore: number;
  fps: number;
}
