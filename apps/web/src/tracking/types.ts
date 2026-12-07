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

export interface JointFramingStatus {
  elbow: "visible" | "low_visibility" | "missing";
  poseWrist: "visible" | "low_visibility" | "missing";
  handLandmarks: "visible" | "missing";
  wristAlignment: "aligned" | "mismatch" | "unknown";
  forearmProfile: "side_on_ok" | "foreshortened" | "unknown";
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
  jointStatus?: JointFramingStatus;
}

export type InstructionPriority =
  "stop_pause_rom" | "tracking_quality" | "calibration_setup" | "exercise_guidance" | "completion";

export interface TrackerInstruction {
  priority: InstructionPriority;
  severity: "danger" | "warning" | "info" | "success" | "neutral";
  title: string;
  detail: string;
}

export interface TrackerConfig {
  maxNeutralOffsetDeg?: number;
  cycleMode?: CycleMode;
  targetReps?: number | null;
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
  compliantRepCount: number;
  outOfRangeRepCount: number;
  activeCycleExceededRom: boolean;
  lastRepCompliant: boolean | null;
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
  instruction: TrackerInstruction;
  poseVisibility: number | null;
  trackingQualityScore: number;
  fps: number;
}
