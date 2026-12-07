import type {
  CycleMode,
  SideOnFrameResult,
  TrackerConfig,
  TrackerInstruction,
  TrackerSnapshot,
  TrackerState,
} from "./types";
import { wrapAngle180 } from "./wristAngle";

const DEFAULT_CALIBRATION_FRAMES = 25;
const DEFAULT_MAX_CAL_STD_DEG = 4.0;
const DEFAULT_MAX_CAL_SPAN_DEG = 14.0;
const DEFAULT_EXCURSION_THRESHOLD_DEG = 10.0;
const DEFAULT_EMA_TAU_SEC = 0.07;
const DEFAULT_MIN_PEAK_DWELL_FRAMES = 2;
const DEFAULT_MIN_REP_INTERVAL_MS = 350;
const DEFAULT_DROPOUT_TRIGGER_FRAMES = 3;
const DEFAULT_REACQUIRE_VALID_FRAMES = 5;

function inferDefaultCycleMode(
  permittedMin: number | null,
  permittedMax: number | null,
): CycleMode {
  if (permittedMin !== null && permittedMin >= 0 && (permittedMax === null || permittedMax > 0)) {
    return "flexion_only";
  }
  if (permittedMax !== null && permittedMax <= 0 && (permittedMin === null || permittedMin < 0)) {
    return "extension_only";
  }
  return "bidirectional";
}

function circularMeanAndSpreadDeg(angles: readonly number[]): {
  meanDeg: number;
  stdDeg: number;
  spanDeg: number;
} {
  const anchor = angles[0];
  const unwrapped = angles.map((a) => anchor + wrapAngle180(a - anchor));
  const meanUnwrapped = unwrapped.reduce((acc, v) => acc + v, 0) / unwrapped.length;
  const variance =
    unwrapped.reduce((acc, v) => acc + (v - meanUnwrapped) * (v - meanUnwrapped), 0) /
    unwrapped.length;
  const minVal = Math.min(...unwrapped);
  const maxVal = Math.max(...unwrapped);
  return {
    meanDeg: wrapAngle180(meanUnwrapped),
    stdDeg: Math.sqrt(variance),
    spanDeg: maxVal - minVal,
  };
}

export class WristFlexExtTracker {
  private readonly cycleMode: CycleMode;
  private readonly targetReps: number | null;
  private readonly maxNeutralOffsetDeg: number;
  private readonly calibrationFramesNeeded: number;
  private readonly maxCalibrationStdDeg: number;
  private readonly maxCalibrationSpanDeg: number;
  private readonly defaultExcursionThresholdDeg: number;
  private readonly permittedRomMinDeg: number | null;
  private readonly permittedRomMaxDeg: number | null;
  private readonly emaTauSec: number;
  private readonly minPeakDwellFrames: number;
  private readonly minRepIntervalMs: number;
  private readonly dropoutTriggerFrames: number;
  private readonly reacquireValidFrames: number;

  private state: TrackerState = "idle";
  private repCount = 0;
  private compliantRepCount = 0;
  private outOfRangeRepCount = 0;
  private activeCycleExceededRom = false;
  private lastRepCompliant: boolean | null = null;
  private calibrationBuffer: number[] = [];
  private neutralBaselineDeg: number | null = null;
  private calibrationStdDeg: number | null = null;
  private posThresholdDeg: number;
  private negThresholdDeg: number;
  private neutralBandDeg: number;

  private emaAngleDeg: number | null = null;
  private lastValidTimestampMs: number | null = null;
  private lastTimestampMs: number | null = null;
  private fps = 0;

  private consecutiveInvalidFrames = 0;
  private consecutiveValidReacquire = 0;

  private posDwellFrames = 0;
  private negDwellFrames = 0;
  private neutralDwellFrames = 0;
  private visitedPos = false;
  private visitedNeg = false;
  private prevCalibratedDeg: number | null = null;
  private lastRepCommitMs = Number.NEGATIVE_INFINITY;

  private measuredMinDeg: number | null = null;
  private measuredMaxDeg: number | null = null;
  private exceedsClinicianRom = false;
  private statusMessage = "Press Start Camera or Load Recorded Video to calibrate neutral wrist.";
  private lastSnapshot: TrackerSnapshot;

  constructor(config: TrackerConfig = {}) {
    this.maxNeutralOffsetDeg = config.maxNeutralOffsetDeg ?? Number.POSITIVE_INFINITY;
    this.permittedRomMinDeg = config.permittedRomMinDeg ?? null;
    this.permittedRomMaxDeg = config.permittedRomMaxDeg ?? null;
    this.targetReps =
      typeof config.targetReps === "number" && config.targetReps > 0 ? config.targetReps : null;
    this.cycleMode =
      config.cycleMode ?? inferDefaultCycleMode(this.permittedRomMinDeg, this.permittedRomMaxDeg);
    this.calibrationFramesNeeded = config.calibrationFramesNeeded ?? DEFAULT_CALIBRATION_FRAMES;
    this.maxCalibrationStdDeg = config.maxCalibrationStdDeg ?? DEFAULT_MAX_CAL_STD_DEG;
    this.maxCalibrationSpanDeg = config.maxCalibrationSpanDeg ?? DEFAULT_MAX_CAL_SPAN_DEG;
    this.defaultExcursionThresholdDeg =
      config.defaultExcursionThresholdDeg ?? DEFAULT_EXCURSION_THRESHOLD_DEG;
    this.emaTauSec = config.emaTauSec ?? DEFAULT_EMA_TAU_SEC;
    this.minPeakDwellFrames = config.minPeakDwellFrames ?? DEFAULT_MIN_PEAK_DWELL_FRAMES;
    this.minRepIntervalMs = config.minRepIntervalMs ?? DEFAULT_MIN_REP_INTERVAL_MS;
    this.dropoutTriggerFrames = config.dropoutTriggerFrames ?? DEFAULT_DROPOUT_TRIGGER_FRAMES;
    this.reacquireValidFrames = config.reacquireValidFrames ?? DEFAULT_REACQUIRE_VALID_FRAMES;

    this.posThresholdDeg = this.defaultExcursionThresholdDeg;
    this.negThresholdDeg = this.defaultExcursionThresholdDeg;
    this.neutralBandDeg = this.defaultExcursionThresholdDeg * 0.45;

    this.lastSnapshot = this.buildSnapshot(null, null, null, null, 0, null);
  }

  startCalibration(): TrackerSnapshot {
    this.state = "calibrating";
    this.repCount = 0;
    this.compliantRepCount = 0;
    this.outOfRangeRepCount = 0;
    this.activeCycleExceededRom = false;
    this.lastRepCompliant = null;
    this.calibrationBuffer = [];
    this.neutralBaselineDeg = null;
    this.calibrationStdDeg = null;
    this.emaAngleDeg = null;
    this.lastValidTimestampMs = null;
    this.consecutiveInvalidFrames = 0;
    this.consecutiveValidReacquire = 0;
    this.resetCycleFlags();
    this.measuredMinDeg = null;
    this.measuredMaxDeg = null;
    this.exceedsClinicianRom = false;
    this.lastRepCommitMs = Number.NEGATIVE_INFINITY;
    this.statusMessage = `Hold wrist still in neutral position to calibrate (${0}/${this.calibrationFramesNeeded} frames)...`;
    this.lastSnapshot = this.buildSnapshot(null, null, null, null, 0, null);
    return this.lastSnapshot;
  }

  getSnapshot(): TrackerSnapshot {
    return this.lastSnapshot;
  }

  private resetCycleFlags(): void {
    this.posDwellFrames = 0;
    this.negDwellFrames = 0;
    this.neutralDwellFrames = 0;
    this.visitedPos = false;
    this.visitedNeg = false;
    this.activeCycleExceededRom = false;
    this.prevCalibratedDeg = null;
  }

  private formatRomBoundsText(): string {
    const minStr = this.permittedRomMinDeg !== null ? `${this.permittedRomMinDeg}°` : "open";
    const maxStr = this.permittedRomMaxDeg !== null ? `+${this.permittedRomMaxDeg}°` : "open";
    return `${minStr} to ${maxStr}`;
  }

  private formatRomWarningMessage(angleDeg: number | null): string {
    const angleLabel = angleDeg !== null ? `${angleDeg.toFixed(1)}°` : "current angle";
    return `Motion (${angleLabel}) exceeded clinician-permitted ROM (${this.formatRomBoundsText()}). Pause pushing and return slowly inside limit.`;
  }

  private resolveInstruction(
    calibratedAngleDeg: number | null,
    qualityIssue: SideOnFrameResult["qualityIssue"],
  ): TrackerInstruction {
    // Priority 1: Stop/pause conditions & clinician-permitted ROM warnings
    if (this.exceedsClinicianRom) {
      return {
        priority: "stop_pause_rom",
        severity: "danger",
        title: "Motion exceeded clinician-permitted ROM",
        detail: this.formatRomWarningMessage(calibratedAngleDeg),
      };
    }

    // Priority 2: Missing landmarks, low visibility, or unreliable tracking view
    if (this.state === "paused_dropout" || qualityIssue !== null) {
      const isReacquiring =
        this.state === "paused_dropout" &&
        this.consecutiveValidReacquire > 0 &&
        qualityIssue === null;
      return {
        priority: "tracking_quality",
        severity: isReacquiring ? "info" : "warning",
        title: isReacquiring
          ? "Reacquiring arm & hand landmarks"
          : "Tracking paused — unreliable framing or missing landmarks",
        detail: this.statusMessage,
      };
    }

    // Priority 3: Calibration & initial setup
    if (this.state === "calibration_rejected") {
      return {
        priority: "calibration_setup",
        severity: "warning",
        title: "Calibration needs attention",
        detail: this.statusMessage,
      };
    }
    if (this.state === "calibrating") {
      return {
        priority: "calibration_setup",
        severity: "info",
        title: "Calibrating neutral wrist angle",
        detail: this.statusMessage,
      };
    }
    if (this.state === "idle") {
      return {
        priority: "calibration_setup",
        severity: "neutral",
        title: "Ready for camera or replay setup",
        detail: this.statusMessage,
      };
    }

    // Priority 4 & 5: Normal exercise guidance while active; Completion once target compliant reps met cleanly
    if (
      this.targetReps !== null &&
      this.compliantRepCount >= this.targetReps &&
      this.state === "ready_neutral" &&
      !this.visitedPos &&
      !this.visitedNeg
    ) {
      return {
        priority: "completion",
        severity: "success",
        title: "Approved repetition target reached",
        detail: `Completed ${this.compliantRepCount} of ${this.targetReps} plan-compliant repetitions. Stop or pause tracking and review symptoms before saving.`,
      };
    }

    const guidanceSeverity = this.lastRepCompliant === false ? "warning" : "info";
    const guidanceTitle =
      this.state === "returning_to_neutral"
        ? "Return smoothly through neutral"
        : this.state === "flexion_half" || this.state === "extension_half"
          ? "First half reached — move within comfort limit"
          : this.lastRepCompliant === false
            ? "Previous cycle exceeded permitted ROM"
            : "Perform slow controlled repetitions within limit";

    return {
      priority: "exercise_guidance",
      severity: guidanceSeverity,
      title: guidanceTitle,
      detail: this.statusMessage,
    };
  }

  private buildSnapshot(
    rawAngleDeg: number | null,
    smoothedAngleDeg: number | null,
    calibratedAngleDeg: number | null,
    poseVisibility: number | null,
    trackingQualityScore: number,
    qualityIssue: SideOnFrameResult["qualityIssue"],
  ): TrackerSnapshot {
    return {
      state: this.state,
      repCount: this.repCount,
      compliantRepCount: this.compliantRepCount,
      outOfRangeRepCount: this.outOfRangeRepCount,
      activeCycleExceededRom: this.activeCycleExceededRom,
      lastRepCompliant: this.lastRepCompliant,
      calibrationProgress: Math.min(this.calibrationBuffer.length, this.calibrationFramesNeeded),
      calibrationTargetFrames: this.calibrationFramesNeeded,
      neutralBaselineDeg: this.neutralBaselineDeg,
      calibrationStdDeg: this.calibrationStdDeg,
      posThresholdDeg: Number(this.posThresholdDeg.toFixed(2)),
      negThresholdDeg: Number(this.negThresholdDeg.toFixed(2)),
      neutralBandDeg: Number(this.neutralBandDeg.toFixed(2)),
      cycleMode: this.cycleMode,
      rawAngleDeg,
      smoothedAngleDeg,
      calibratedAngleDeg,
      measuredMinDeg: this.measuredMinDeg,
      measuredMaxDeg: this.measuredMaxDeg,
      exceedsClinicianRom: this.exceedsClinicianRom,
      qualityIssue,
      statusMessage: this.statusMessage,
      instruction: this.resolveInstruction(calibratedAngleDeg, qualityIssue),
      poseVisibility,
      trackingQualityScore,
      fps: Number(this.fps.toFixed(1)),
    };
  }

  private finalizeCalibration(lastFrame: SideOnFrameResult): void {
    const { meanDeg, stdDeg, spanDeg } = circularMeanAndSpreadDeg(this.calibrationBuffer);
    this.calibrationStdDeg = Number(stdDeg.toFixed(2));

    if (Math.abs(meanDeg) > this.maxNeutralOffsetDeg) {
      this.state = "calibration_rejected";
      this.statusMessage =
        "Calibration rejected: wrist is not aligned with the forearm. Keep the hand straight in a side-on view, then select Recalibrate Neutral. Do not bend farther to satisfy the tracker.";
      this.lastSnapshot = this.buildSnapshot(
        lastFrame.rawAngleDeg,
        meanDeg,
        null,
        lastFrame.poseVisibility,
        lastFrame.trackingQualityScore,
        lastFrame.qualityIssue,
      );
      return;
    }

    if (stdDeg > this.maxCalibrationStdDeg || spanDeg > this.maxCalibrationSpanDeg) {
      this.state = "calibration_rejected";
      this.statusMessage = `Calibration rejected: neutral wrist unstable (std ${stdDeg.toFixed(1)}°, span ${spanDeg.toFixed(1)}°). Rest forearm steadily and retry calibration.`;
      this.lastSnapshot = this.buildSnapshot(
        lastFrame.rawAngleDeg,
        meanDeg,
        null,
        lastFrame.poseVisibility,
        lastFrame.trackingQualityScore,
        lastFrame.qualityIssue,
      );
      return;
    }

    const noiseFloor = Math.max(6.0, 3.5 * stdDeg + 3.0);

    let posThresh = Math.max(this.defaultExcursionThresholdDeg, noiseFloor);
    if (this.permittedRomMaxDeg !== null && this.permittedRomMaxDeg > 0) {
      if (this.permittedRomMaxDeg < noiseFloor) {
        this.state = "calibration_rejected";
        this.statusMessage = `Calibration rejected: clinician max ROM (${this.permittedRomMaxDeg}°) is narrower than safe tracking noise floor (${noiseFloor.toFixed(1)}°).`;
        this.lastSnapshot = this.buildSnapshot(
          lastFrame.rawAngleDeg,
          meanDeg,
          null,
          lastFrame.poseVisibility,
          lastFrame.trackingQualityScore,
          lastFrame.qualityIssue,
        );
        return;
      }
      posThresh = Math.min(posThresh, Math.max(noiseFloor, this.permittedRomMaxDeg * 0.72));
    }

    let negThresh = Math.max(this.defaultExcursionThresholdDeg, noiseFloor);
    if (this.permittedRomMinDeg !== null && this.permittedRomMinDeg < 0) {
      const absMin = Math.abs(this.permittedRomMinDeg);
      if (absMin < noiseFloor) {
        this.state = "calibration_rejected";
        this.statusMessage = `Calibration rejected: clinician min ROM (${this.permittedRomMinDeg}°) is narrower than safe tracking noise floor (${noiseFloor.toFixed(1)}°).`;
        this.lastSnapshot = this.buildSnapshot(
          lastFrame.rawAngleDeg,
          meanDeg,
          null,
          lastFrame.poseVisibility,
          lastFrame.trackingQualityScore,
          lastFrame.qualityIssue,
        );
        return;
      }
      negThresh = Math.min(negThresh, Math.max(noiseFloor, absMin * 0.72));
    }

    this.neutralBaselineDeg = Number(meanDeg.toFixed(2));
    this.posThresholdDeg = posThresh;
    this.negThresholdDeg = negThresh;
    this.neutralBandDeg = Math.max(2.5, Math.min(posThresh, negThresh) * 0.45);
    this.emaAngleDeg = meanDeg;
    this.state = "ready_neutral";
    this.resetCycleFlags();
    this.statusMessage = `Neutral calibrated at ${this.neutralBaselineDeg.toFixed(1)}° (std ${stdDeg.toFixed(1)}°). Ready for controlled wrist flexion & extension.`;
    this.lastSnapshot = this.buildSnapshot(
      lastFrame.rawAngleDeg,
      meanDeg,
      0,
      lastFrame.poseVisibility,
      lastFrame.trackingQualityScore,
      null,
    );
  }

  step(frame: SideOnFrameResult, timestampMs: number): TrackerSnapshot {
    if (this.lastTimestampMs !== null) {
      const dtMs = timestampMs - this.lastTimestampMs;
      if (dtMs > 0) {
        const instFps = 1000 / dtMs;
        this.fps = this.fps === 0 ? instFps : 0.85 * this.fps + 0.15 * instFps;
      }
    }
    this.lastTimestampMs = timestampMs;

    if (this.state === "idle" || this.state === "calibration_rejected") {
      this.lastSnapshot = this.buildSnapshot(
        frame.rawAngleDeg,
        this.emaAngleDeg,
        null,
        frame.poseVisibility,
        frame.trackingQualityScore,
        frame.qualityIssue,
      );
      return this.lastSnapshot;
    }

    // Handle calibrating state separately so noisy/missing holds are never accepted.
    if (this.state === "calibrating") {
      if (!frame.valid || frame.rawAngleDeg === null) {
        this.consecutiveInvalidFrames += 1;
        if (this.consecutiveInvalidFrames > 3) {
          this.calibrationBuffer = [];
        }
        this.statusMessage = `Calibration waiting: ${frame.qualityMessage}`;
        this.lastSnapshot = this.buildSnapshot(
          null,
          null,
          null,
          frame.poseVisibility,
          frame.trackingQualityScore,
          frame.qualityIssue,
        );
        return this.lastSnapshot;
      }

      this.consecutiveInvalidFrames = 0;
      this.calibrationBuffer.push(frame.rawAngleDeg);
      if (this.calibrationBuffer.length >= this.calibrationFramesNeeded) {
        this.finalizeCalibration(frame);
        return this.lastSnapshot;
      }

      this.statusMessage = `Hold wrist steady in neutral (${this.calibrationBuffer.length}/${this.calibrationFramesNeeded} valid frames)...`;
      this.lastSnapshot = this.buildSnapshot(
        frame.rawAngleDeg,
        frame.rawAngleDeg,
        0,
        frame.poseVisibility,
        frame.trackingQualityScore,
        null,
      );
      return this.lastSnapshot;
    }

    // Active / Dropout handling
    if (!frame.valid || frame.rawAngleDeg === null) {
      this.consecutiveInvalidFrames += 1;
      this.consecutiveValidReacquire = 0;
      this.posDwellFrames = 0;
      this.negDwellFrames = 0;
      this.neutralDwellFrames = 0;
      this.exceedsClinicianRom = false;

      if (
        this.state !== "paused_dropout" &&
        this.consecutiveInvalidFrames >= this.dropoutTriggerFrames
      ) {
        this.state = "paused_dropout";
        // Discard any half-rep interrupted by dropout; never interpolate across gaps.
        this.resetCycleFlags();
        this.statusMessage = `Tracking paused (${frame.qualityMessage}). Counting paused until landmarks reacquire.`;
      } else if (this.state !== "paused_dropout") {
        this.statusMessage = `Signal interrupted (${frame.qualityMessage}). Keep elbow, wrist, and hand inside frame.`;
      }

      this.lastSnapshot = this.buildSnapshot(
        null,
        this.emaAngleDeg,
        null,
        frame.poseVisibility,
        frame.trackingQualityScore,
        frame.qualityIssue,
      );
      return this.lastSnapshot;
    }

    this.consecutiveInvalidFrames = 0;

    if (this.state === "paused_dropout") {
      this.consecutiveValidReacquire += 1;
      this.emaAngleDeg = frame.rawAngleDeg;
      this.lastValidTimestampMs = timestampMs;
      if (this.consecutiveValidReacquire < this.reacquireValidFrames) {
        this.statusMessage = `Reacquiring landmarks safely (${this.consecutiveValidReacquire}/${this.reacquireValidFrames})...`;
        this.lastSnapshot = this.buildSnapshot(
          frame.rawAngleDeg,
          this.emaAngleDeg,
          this.neutralBaselineDeg !== null
            ? wrapAngle180(frame.rawAngleDeg - this.neutralBaselineDeg)
            : null,
          frame.poseVisibility,
          frame.trackingQualityScore,
          null,
        );
        return this.lastSnapshot;
      }
      this.state = "ready_neutral";
      this.resetCycleFlags();
      this.statusMessage = "Landmarks reacquired. Ready in neutral.";
      this.lastSnapshot = this.buildSnapshot(
        frame.rawAngleDeg,
        this.emaAngleDeg,
        this.neutralBaselineDeg !== null
          ? wrapAngle180(frame.rawAngleDeg - this.neutralBaselineDeg)
          : null,
        frame.poseVisibility,
        frame.trackingQualityScore,
        null,
      );
      return this.lastSnapshot;
    }

    // Time-aware EMA smoothing on continuous wrapped circle
    const dtMs =
      this.lastValidTimestampMs !== null
        ? Math.min(250, Math.max(5, timestampMs - this.lastValidTimestampMs))
        : 33.3;
    this.lastValidTimestampMs = timestampMs;
    const dtSec = dtMs / 1000;
    const alpha = Math.min(0.85, Math.max(0.1, 1 - Math.exp(-dtSec / this.emaTauSec)));

    if (this.emaAngleDeg === null) {
      this.emaAngleDeg = frame.rawAngleDeg;
    } else {
      const delta = wrapAngle180(frame.rawAngleDeg - this.emaAngleDeg);
      this.emaAngleDeg = wrapAngle180(this.emaAngleDeg + alpha * delta);
    }

    const calibratedAngleDeg =
      this.neutralBaselineDeg !== null
        ? wrapAngle180(this.emaAngleDeg - this.neutralBaselineDeg)
        : 0;

    this.measuredMinDeg =
      this.measuredMinDeg === null
        ? calibratedAngleDeg
        : Math.min(this.measuredMinDeg, calibratedAngleDeg);
    this.measuredMaxDeg =
      this.measuredMaxDeg === null
        ? calibratedAngleDeg
        : Math.max(this.measuredMaxDeg, calibratedAngleDeg);

    const overMax =
      this.permittedRomMaxDeg !== null && calibratedAngleDeg > this.permittedRomMaxDeg;
    const underMin =
      this.permittedRomMinDeg !== null && calibratedAngleDeg < this.permittedRomMinDeg;
    this.exceedsClinicianRom = overMax || underMin;
    if (this.exceedsClinicianRom) {
      this.activeCycleExceededRom = true;
    }

    this.updateCycleStateMachine(calibratedAngleDeg, timestampMs);

    this.lastSnapshot = this.buildSnapshot(
      frame.rawAngleDeg,
      Number(this.emaAngleDeg.toFixed(2)),
      Number(calibratedAngleDeg.toFixed(2)),
      frame.poseVisibility,
      frame.trackingQualityScore,
      null,
    );
    return this.lastSnapshot;
  }

  private updateCycleStateMachine(angleDeg: number, timestampMs: number): void {
    const inNeutral = Math.abs(angleDeg) <= this.neutralBandDeg;
    const crossedNeutralFromNeg =
      this.prevCalibratedDeg !== null &&
      this.prevCalibratedDeg < -this.neutralBandDeg &&
      angleDeg >= -this.neutralBandDeg;
    const crossedNeutralFromPos =
      this.prevCalibratedDeg !== null &&
      this.prevCalibratedDeg > this.neutralBandDeg &&
      angleDeg <= this.neutralBandDeg;

    if (angleDeg >= this.posThresholdDeg) {
      this.posDwellFrames += 1;
      this.negDwellFrames = 0;
      this.neutralDwellFrames = 0;
    } else if (angleDeg <= -this.negThresholdDeg) {
      this.negDwellFrames += 1;
      this.posDwellFrames = 0;
      this.neutralDwellFrames = 0;
    } else if (inNeutral) {
      this.neutralDwellFrames += 1;
      this.posDwellFrames = 0;
      this.negDwellFrames = 0;
    } else {
      this.posDwellFrames = 0;
      this.negDwellFrames = 0;
      this.neutralDwellFrames = 0;
    }

    const commitCompletedCycle = (cycleLabel: string): void => {
      const repCompliant = !this.activeCycleExceededRom;
      this.repCount += 1;
      if (repCompliant) {
        this.compliantRepCount += 1;
      } else {
        this.outOfRangeRepCount += 1;
      }
      this.lastRepCompliant = repCompliant;
      this.lastRepCommitMs = timestampMs;
      this.visitedPos = false;
      this.visitedNeg = false;
      this.activeCycleExceededRom = false;
      this.state = "ready_neutral";

      if (this.exceedsClinicianRom) {
        this.statusMessage = this.formatRomWarningMessage(angleDeg);
      } else if (!repCompliant) {
        this.statusMessage = `${cycleLabel} ${this.repCount} exceeded clinician-permitted ROM during movement and is flagged (not counted toward plan adherence).`;
      } else {
        this.statusMessage = `Completed ${cycleLabel.toLowerCase()} ${this.repCount} within permitted ROM.`;
      }
    };

    if (this.cycleMode === "bidirectional") {
      if (this.posDwellFrames >= this.minPeakDwellFrames && !this.visitedPos) {
        this.visitedPos = true;
        this.state = this.visitedNeg ? "returning_to_neutral" : "flexion_half";
      } else if (this.negDwellFrames >= this.minPeakDwellFrames && !this.visitedNeg) {
        this.visitedNeg = true;
        this.state = this.visitedPos ? "returning_to_neutral" : "extension_half";
      }

      const cycleReadyToCommit =
        this.visitedPos &&
        this.visitedNeg &&
        (this.neutralDwellFrames >= 1 || crossedNeutralFromNeg || crossedNeutralFromPos) &&
        timestampMs - this.lastRepCommitMs >= this.minRepIntervalMs;

      if (cycleReadyToCommit) {
        commitCompletedCycle("Cycle");
      } else if (this.exceedsClinicianRom) {
        this.statusMessage = this.formatRomWarningMessage(angleDeg);
      } else if (this.state === "returning_to_neutral") {
        this.statusMessage = "Both sides reached — return through neutral to complete rep.";
      } else if (this.visitedPos) {
        this.statusMessage =
          "First half reached (+). Move smoothly through neutral to opposite side.";
      } else if (this.visitedNeg) {
        this.statusMessage =
          "First half reached (-). Move smoothly through neutral to opposite side.";
      } else {
        this.statusMessage = "Ready in neutral. Move smoothly through wrist flexion and extension.";
      }
    } else if (this.cycleMode === "flexion_only") {
      if (this.posDwellFrames >= this.minPeakDwellFrames && !this.visitedPos) {
        this.visitedPos = true;
        this.state = "flexion_half";
      }
      const cycleReadyToCommit =
        this.visitedPos &&
        (this.neutralDwellFrames >= 1 || crossedNeutralFromPos) &&
        timestampMs - this.lastRepCommitMs >= this.minRepIntervalMs;

      if (cycleReadyToCommit) {
        commitCompletedCycle("Flexion cycle");
      } else if (this.exceedsClinicianRom) {
        this.statusMessage = this.formatRomWarningMessage(angleDeg);
      } else if (this.visitedPos) {
        this.statusMessage = "Flexion target reached — return to neutral.";
      } else {
        this.statusMessage = "Ready in neutral. Perform clinician-approved wrist flexion.";
      }
    } else {
      if (this.negDwellFrames >= this.minPeakDwellFrames && !this.visitedNeg) {
        this.visitedNeg = true;
        this.state = "extension_half";
      }
      const cycleReadyToCommit =
        this.visitedNeg &&
        (this.neutralDwellFrames >= 1 || crossedNeutralFromNeg) &&
        timestampMs - this.lastRepCommitMs >= this.minRepIntervalMs;

      if (cycleReadyToCommit) {
        commitCompletedCycle("Extension cycle");
      } else if (this.exceedsClinicianRom) {
        this.statusMessage = this.formatRomWarningMessage(angleDeg);
      } else if (this.visitedNeg) {
        this.statusMessage = "Extension target reached — return to neutral.";
      } else {
        this.statusMessage = "Ready in neutral. Perform clinician-approved wrist extension.";
      }
    }

    this.prevCalibratedDeg = angleDeg;
  }
}
