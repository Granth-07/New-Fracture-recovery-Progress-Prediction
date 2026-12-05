import { describe, expect, it } from "vitest";

import parityFixturesJson from "../../../ml/data/fixtures/wrist_parity_fixtures.json";

import {
  computeSequenceFeatures,
  evaluateSideOnWristFrame,
  HAND_INDICES,
  POSE_INDICES,
  WristFlexExtTracker,
  type AnatomicalSide,
  type LandmarkPoint,
  type SideOnFrameResult,
} from "../src/tracking";

function makeSyntheticLandmarks(options: {
  angleDeg: number;
  side?: AnatomicalSide;
  elbowVis?: number;
  wristVis?: number;
  forearmLen?: number;
  handLen?: number;
  wristGap?: number;
  mirrorX?: boolean;
}): { poseLandmarks: LandmarkPoint[]; handLandmarksList: LandmarkPoint[][] } {
  const side = options.side ?? "right";
  const elbowIdx = side === "left" ? POSE_INDICES.LEFT_ELBOW : POSE_INDICES.RIGHT_ELBOW;
  const wristIdx = side === "left" ? POSE_INDICES.LEFT_WRIST : POSE_INDICES.RIGHT_WRIST;

  const forearmLen = options.forearmLen ?? 0.24;
  const handLen = options.handLen ?? 0.14;
  const wristGap = options.wristGap ?? 0.0;
  const rad = (options.angleDeg * Math.PI) / 180;

  const elbow = { x: 0.25, y: 0.5, visibility: options.elbowVis ?? 0.99 };
  const poseWrist = { x: 0.25 + forearmLen, y: 0.5, visibility: options.wristVis ?? 0.99 };
  const handWrist = { x: poseWrist.x + wristGap, y: poseWrist.y };
  const mcpCenter = {
    x: handWrist.x + handLen * Math.cos(rad),
    y: handWrist.y + handLen * Math.sin(rad),
  };

  const maybeMirror = (pt: LandmarkPoint): LandmarkPoint =>
    options.mirrorX ? { ...pt, x: 1 - pt.x } : pt;

  const poseLandmarks: LandmarkPoint[] = Array.from({ length: 33 }, () => ({
    x: 0,
    y: 0,
    visibility: 0,
  }));
  poseLandmarks[elbowIdx] = maybeMirror(elbow);
  poseLandmarks[wristIdx] = maybeMirror(poseWrist);

  const handLandmarks: LandmarkPoint[] = Array.from({ length: 21 }, () => ({ x: 0, y: 0 }));
  handLandmarks[HAND_INDICES.WRIST] = maybeMirror(handWrist);
  handLandmarks[HAND_INDICES.INDEX_MCP] = maybeMirror({
    x: mcpCenter.x,
    y: mcpCenter.y - 0.015,
  });
  handLandmarks[HAND_INDICES.MIDDLE_MCP] = maybeMirror(mcpCenter);
  handLandmarks[HAND_INDICES.RING_MCP] = maybeMirror({
    x: mcpCenter.x,
    y: mcpCenter.y + 0.015,
  });
  handLandmarks[HAND_INDICES.PINKY_MCP] = maybeMirror({
    x: mcpCenter.x,
    y: mcpCenter.y + 0.03,
  });

  return { poseLandmarks, handLandmarksList: [handLandmarks] };
}

function evalSyntheticAngle(
  angleDeg: number,
  opts?: { side?: AnatomicalSide; mirrorX?: boolean; inputMirrored?: boolean },
): SideOnFrameResult {
  const { poseLandmarks, handLandmarksList } = makeSyntheticLandmarks({
    angleDeg,
    side: opts?.side ?? "right",
    mirrorX: opts?.mirrorX ?? false,
  });
  return evaluateSideOnWristFrame({
    poseLandmarks,
    handLandmarksList,
    frameWidth: 640,
    frameHeight: 640, // 1:1 isotropic simplifies exact geometric checks
    affectedSide: opts?.side ?? "right",
    inputMirrored: opts?.inputMirrored ?? false,
  });
}

describe("Side-on Wrist Flexion/Extension Geometry & Tracker", () => {
  it("counts 10 clean sinusoidal cycles as exactly 10 with 0 false counts during stationary hold", () => {
    const tracker = new WristFlexExtTracker({
      calibrationFramesNeeded: 20,
    });
    tracker.startCalibration();

    let tMs = 0;
    const dtMs = 33.33;

    // 20 frames neutral hold at 5 degrees baseline
    for (let i = 0; i < 20; i += 1) {
      tracker.step(evalSyntheticAngle(5), tMs);
      tMs += dtMs;
    }
    expect(tracker.getSnapshot().state).toBe("ready_neutral");

    // 10 complete cycles of 0.5 Hz, amplitude +/- 38 degrees around 5 deg baseline
    const fps = 30;
    const totalCycleFrames = 20 * fps; // 20s @ 0.5 Hz = 10 cycles
    for (let f = 0; f < totalCycleFrames; f += 1) {
      const theta = 5 + 38 * Math.sin((2 * Math.PI * 0.5 * f) / fps);
      tracker.step(evalSyntheticAngle(theta), tMs);
      tMs += dtMs;
    }
    // Settle 15 frames back at neutral (5 deg) to finish last half-return cleanly
    for (let f = 0; f < 15; f += 1) {
      tracker.step(evalSyntheticAngle(5), tMs);
      tMs += dtMs;
    }
    expect(tracker.getSnapshot().repCount).toBe(10);

    // 3-second observed stationary hold around neutral with slight tremor (+/- 2 deg)
    for (let f = 0; f < 90; f += 1) {
      const jitter = 2 * Math.sin(f * 1.9);
      tracker.step(evalSyntheticAngle(5 + jitter), tMs);
      tMs += dtMs;
    }
    expect(tracker.getSnapshot().repCount).toBe(10);
  });

  it("supports limited small-ROM cycles within clinician-approved restrictions", () => {
    const tracker = new WristFlexExtTracker({
      calibrationFramesNeeded: 15,
      permittedRomMinDeg: -20,
      permittedRomMaxDeg: 20,
    });
    tracker.startCalibration();

    let tMs = 0;
    const dtMs = 33.33;
    for (let i = 0; i < 15; i += 1) {
      tracker.step(evalSyntheticAngle(0), tMs);
      tMs += dtMs;
    }
    const afterCal = tracker.getSnapshot();
    expect(afterCal.state).toBe("ready_neutral");
    expect(afterCal.posThresholdDeg).toBeLessThanOrEqual(20);
    expect(afterCal.negThresholdDeg).toBeLessThanOrEqual(20);

    // 5 small-ROM cycles (+/- 15 deg)
    const fps = 30;
    for (let f = 0; f < 10 * fps; f += 1) {
      const theta = 15 * Math.sin((2 * Math.PI * 0.5 * f) / fps);
      tracker.step(evalSyntheticAngle(theta), tMs);
      tMs += dtMs;
    }
    for (let f = 0; f < 10; f += 1) {
      tracker.step(evalSyntheticAngle(0), tMs);
      tMs += dtMs;
    }
    expect(tracker.getSnapshot().repCount).toBe(5);
    expect(tracker.getSnapshot().exceedsClinicianRom).toBe(false);
  });

  it("rejects noisy calibration and avoids false counts under jitter or peak stationary holds", () => {
    // 1. Unstable calibration must be rejected
    const noisyCalTracker = new WristFlexExtTracker({ calibrationFramesNeeded: 15 });
    noisyCalTracker.startCalibration();
    for (let i = 0; i < 15; i += 1) {
      const wild = i % 2 === 0 ? -12 : 12;
      noisyCalTracker.step(evalSyntheticAngle(wild), i * 33.33);
    }
    expect(noisyCalTracker.getSnapshot().state).toBe("calibration_rejected");

    // 2. Stable calibration followed by continuous +/- 3.5 deg jitter & single-half hold -> 0 reps
    const tracker = new WristFlexExtTracker({ calibrationFramesNeeded: 15 });
    tracker.startCalibration();
    let tMs = 0;
    for (let i = 0; i < 15; i += 1) {
      tracker.step(evalSyntheticAngle(0), tMs);
      tMs += 33.33;
    }
    for (let f = 0; f < 120; f += 1) {
      tracker.step(evalSyntheticAngle(3.5 * Math.sin(f * 2.1)), tMs);
      tMs += 33.33;
    }
    expect(tracker.getSnapshot().repCount).toBe(0);

    // Move to flexion peak (+28 deg) and oscillate there (+/- 3 deg) without completing cycle
    for (let f = 0; f < 60; f += 1) {
      tracker.step(evalSyntheticAngle(28 + 3 * Math.sin(f * 1.7)), tMs);
      tMs += 33.33;
    }
    expect(tracker.getSnapshot().repCount).toBe(0);
  });

  it("pauses on landmark dropout, discards interrupted half-cycles, and safely reacquires", () => {
    const tracker = new WristFlexExtTracker({
      calibrationFramesNeeded: 10,
      dropoutTriggerFrames: 3,
      reacquireValidFrames: 5,
    });
    tracker.startCalibration();
    let tMs = 0;
    const dtMs = 33.33;
    for (let i = 0; i < 10; i += 1) {
      tracker.step(evalSyntheticAngle(0), tMs);
      tMs += dtMs;
    }

    // Visit positive side (+32 deg for 5 frames), then encounter dropout (low visibility)
    for (let i = 0; i < 5; i += 1) {
      tracker.step(evalSyntheticAngle(32), tMs);
      tMs += dtMs;
    }
    expect(tracker.getSnapshot().state).toBe("flexion_half");

    const dropped = evaluateSideOnWristFrame({
      ...makeSyntheticLandmarks({ angleDeg: -30, wristVis: 0.2 }),
      frameWidth: 640,
      frameHeight: 640,
      affectedSide: "right",
    });
    expect(dropped.valid).toBe(false);
    expect(dropped.qualityIssue).toBe("low_landmark_visibility");

    for (let i = 0; i < 6; i += 1) {
      tracker.step(dropped, tMs);
      tMs += dtMs;
    }
    expect(tracker.getSnapshot().state).toBe("paused_dropout");

    // Reacquire in negative angle (-30 deg) then return to neutral: MUST NOT count interrupted rep!
    for (let i = 0; i < 6; i += 1) {
      tracker.step(evalSyntheticAngle(-30), tMs);
      tMs += dtMs;
    }
    expect(tracker.getSnapshot().state).toBe("ready_neutral");
    for (let i = 0; i < 6; i += 1) {
      tracker.step(evalSyntheticAngle(0), tMs);
      tMs += dtMs;
    }
    expect(tracker.getSnapshot().repCount).toBe(0);

    // Now perform 2 full valid cycles -> count becomes 2
    for (let f = 0; f < 120; f += 1) {
      const theta = 32 * Math.sin((2 * Math.PI * 0.5 * f) / 30);
      tracker.step(evalSyntheticAngle(theta), tMs);
      tMs += dtMs;
    }
    for (let i = 0; i < 10; i += 1) {
      tracker.step(evalSyntheticAngle(0), tMs);
      tMs += dtMs;
    }
    expect(tracker.getSnapshot().repCount).toBe(2);
  });

  it("handles mirrored input consistently and enforces side-on / wrist-pair quality gates", () => {
    const unmirrored = evalSyntheticAngle(27.5, {
      side: "left",
      mirrorX: false,
      inputMirrored: false,
    });
    const mirrored = evalSyntheticAngle(27.5, {
      side: "left",
      mirrorX: true,
      inputMirrored: true,
    });
    expect(unmirrored.valid).toBe(true);
    expect(mirrored.valid).toBe(true);
    expect(Math.abs((unmirrored.rawAngleDeg ?? 0) - (mirrored.rawAngleDeg ?? 0))).toBeLessThan(
      0.01,
    );

    // Run 4 full cycles with mirrored coordinates -> same rep count = 4
    const tracker = new WristFlexExtTracker({ calibrationFramesNeeded: 10 });
    tracker.startCalibration();
    let tMs = 0;
    for (let i = 0; i < 10; i += 1) {
      tracker.step(
        evalSyntheticAngle(0, { side: "left", mirrorX: true, inputMirrored: true }),
        tMs,
      );
      tMs += 33.33;
    }
    for (let f = 0; f < 240; f += 1) {
      const theta = 35 * Math.sin((2 * Math.PI * 0.5 * f) / 30);
      tracker.step(
        evalSyntheticAngle(theta, { side: "left", mirrorX: true, inputMirrored: true }),
        tMs,
      );
      tMs += 33.33;
    }
    for (let i = 0; i < 10; i += 1) {
      tracker.step(
        evalSyntheticAngle(0, { side: "left", mirrorX: true, inputMirrored: true }),
        tMs,
      );
      tMs += 33.33;
    }
    expect(tracker.getSnapshot().repCount).toBe(4);

    // Reject foreshortened forearm
    const foreshortened = evaluateSideOnWristFrame({
      ...makeSyntheticLandmarks({ angleDeg: 20, forearmLen: 0.03 }),
      frameWidth: 640,
      frameHeight: 640,
      affectedSide: "right",
    });
    expect(foreshortened.valid).toBe(false);
    expect(foreshortened.qualityIssue).toBe("foreshortened_view");

    // Reject mismatched opposite hand far from selected Pose wrist
    const mismatched = evaluateSideOnWristFrame({
      ...makeSyntheticLandmarks({ angleDeg: 20, wristGap: 0.35 }),
      frameWidth: 640,
      frameHeight: 640,
      affectedSide: "right",
    });
    expect(mismatched.valid).toBe(false);
    expect(mismatched.qualityIssue).toBe("hand_pose_mismatch");
  });

  it("matches Python wrist_features angle and sequence ROM calculations within 0.5 degrees on shared fixtures", () => {
    const fixtures = parityFixturesJson as {
      single_frames: Array<{
        name: string;
        affected_side: AnatomicalSide;
        frame_width: number;
        frame_height: number;
        input_mirrored: boolean;
        pose_landmarks: LandmarkPoint[];
        hand_landmarks_list: LandmarkPoint[][];
      }>;
      sequence: {
        affected_side: AnatomicalSide;
        frame_width: number;
        frame_height: number;
        neutral_baseline_deg: number;
        input_mirrored: boolean;
        frames: Array<{
          timestamp_ms: number;
          pose_landmarks: LandmarkPoint[];
          hand_landmarks_list: LandmarkPoint[][];
        }>;
      };
    };

    const pythonReferenceSingles: Record<
      string,
      { valid: boolean; qualityIssue: string | null; angle: number | null }
    > = {
      neutral_right: { valid: true, qualityIssue: null, angle: 0.0 },
      flexion_35_right_16_9: { valid: true, qualityIssue: null, angle: 21.498 },
      extension_28_left_mirrored: { valid: true, qualityIssue: null, angle: -16.6512 },
      low_visibility_drop: { valid: false, qualityIssue: "low_landmark_visibility", angle: null },
      foreshortened_view_drop: { valid: false, qualityIssue: "foreshortened_view", angle: null },
    };

    for (const item of fixtures.single_frames) {
      const tsRes = evaluateSideOnWristFrame({
        poseLandmarks: item.pose_landmarks,
        handLandmarksList: item.hand_landmarks_list,
        frameWidth: item.frame_width,
        frameHeight: item.frame_height,
        affectedSide: item.affected_side,
        inputMirrored: item.input_mirrored,
      });
      const expected = pythonReferenceSingles[item.name];
      expect(tsRes.valid).toBe(expected.valid);
      expect(tsRes.qualityIssue).toBe(expected.qualityIssue);
      if (expected.angle !== null) {
        expect(Math.abs((tsRes.rawAngleDeg ?? 0) - expected.angle)).toBeLessThan(0.5);
      }
    }

    const tsSeq = computeSequenceFeatures(
      fixtures.sequence.frames.map((f) => ({
        timestampMs: f.timestamp_ms,
        poseLandmarks: f.pose_landmarks,
        handLandmarksList: f.hand_landmarks_list,
      })),
      {
        frameWidth: fixtures.sequence.frame_width,
        frameHeight: fixtures.sequence.frame_height,
        affectedSide: fixtures.sequence.affected_side,
        neutralBaselineDeg: fixtures.sequence.neutral_baseline_deg,
        inputMirrored: fixtures.sequence.input_mirrored,
      },
    );

    expect(tsSeq.frameCount).toBe(60);
    expect(tsSeq.validFrameCount).toBe(56);
    expect(tsSeq.droppedFrameCount).toBe(4);
    expect(Math.abs((tsSeq.measuredRomMinDeg ?? 0) - -19.25)).toBeLessThan(0.5);
    expect(Math.abs((tsSeq.measuredRomMaxDeg ?? 0) - 16.0)).toBeLessThan(0.5);
    expect(Math.abs((tsSeq.measuredRomSpanDeg ?? 0) - 35.25)).toBeLessThan(0.5);
  });
});
