import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import {
  analyzeExerciseSession,
  completeExerciseSession,
  createExerciseSession,
  uploadSessionSequence,
  type ExerciseSessionRecord,
  type SequenceLandmarkPointPayload,
} from "../../lib/api";
import {
  createWristLandmarkers,
  evaluateSideOnWristFrame,
  WristFlexExtTracker,
  type AnatomicalSide,
  type CycleMode,
  type TrackerSnapshot,
  type WristLandmarkerBundle,
  type WristOverlayPoints,
} from "../../tracking";

export interface WristTrackerPanelProps {
  caseId?: string;
  planId?: string;
  planVersionNumber?: number;
  planExerciseId?: string;
  exerciseId?: string;
  caseTitle: string;
  initialAffectedSide: "left" | "right" | "unknown";
  targetTotalReps?: number | null;
  targetRomDeg?: number | null;
  permittedRomMinDeg?: number | null;
  permittedRomMaxDeg?: number | null;
  restrictions?: string | null;
  stopInstructions?: string | null;
  isNonClinicalHarness?: boolean;
  onClose?: () => void;
}

type SourceMode = "idle" | "webcam" | "video_replay";

function stateBadgeStyle(state: TrackerSnapshot["state"]): string {
  switch (state) {
    case "ready_neutral":
    case "flexion_half":
    case "extension_half":
    case "returning_to_neutral":
      return "border-emerald-300 bg-emerald-50 text-emerald-900";
    case "paused_dropout":
    case "calibration_rejected":
      return "border-rose-300 bg-rose-50 text-rose-900";
    case "calibrating":
      return "border-sky-300 bg-sky-50 text-sky-900";
    default:
      return "border-slate-300 bg-slate-100 text-slate-800";
  }
}

function drawOverlay(
  canvas: HTMLCanvasElement,
  video: HTMLVideoElement,
  overlay: WristOverlayPoints | null,
  valid: boolean,
  calibratedDeg: number | null,
): void {
  const width = video.videoWidth || 640;
  const height = video.videoHeight || 480;
  if (canvas.width !== width || canvas.height !== height) {
    canvas.width = width;
    canvas.height = height;
  }
  const ctx = canvas.getContext("2d");
  if (!ctx) {
    return;
  }
  ctx.clearRect(0, 0, width, height);
  if (!overlay) {
    return;
  }

  const px = (pt: { x: number; y: number }) => ({ x: pt.x * width, y: pt.y * height });
  const elbow = px(overlay.elbow);
  const poseWrist = px(overlay.poseWrist);
  const handWrist = px(overlay.handWrist);
  const mcpCenter = px(overlay.mcpCenter);

  // Forearm segment (Pose model)
  ctx.lineWidth = 4;
  ctx.strokeStyle = valid ? "#0284c7" : "#e11d48";
  ctx.beginPath();
  ctx.moveTo(elbow.x, elbow.y);
  ctx.lineTo(poseWrist.x, poseWrist.y);
  ctx.stroke();

  // Hand metacarpal segment (Hand model)
  ctx.strokeStyle = valid ? "#059669" : "#e11d48";
  ctx.beginPath();
  ctx.moveTo(handWrist.x, handWrist.y);
  ctx.lineTo(mcpCenter.x, mcpCenter.y);
  ctx.stroke();

  // Landmark markers
  for (const [pt, color] of [
    [elbow, "#0369a1"],
    [poseWrist, "#0284c7"],
    [handWrist, "#10b981"],
    [mcpCenter, "#047857"],
  ] as const) {
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.arc(pt.x, pt.y, 6, 0, Math.PI * 2);
    ctx.fill();
  }

  if (calibratedDeg !== null) {
    ctx.fillStyle = "rgba(15, 23, 42, 0.78)";
    ctx.fillRect(12, 12, 168, 32);
    ctx.fillStyle = "#ffffff";
    ctx.font = "600 14px ui-monospace, SFMono-Regular, Menlo, monospace";
    ctx.fillText(`Rel Angle: ${calibratedDeg.toFixed(1)} deg`, 20, 33);
  }
}

export function WristTrackerPanel({
  caseId,
  planId,
  planVersionNumber,
  planExerciseId,
  exerciseId,
  caseTitle,
  initialAffectedSide,
  targetTotalReps = null,
  targetRomDeg = null,
  permittedRomMinDeg = null,
  permittedRomMaxDeg = null,
  restrictions = null,
  stopInstructions = null,
  isNonClinicalHarness = false,
  onClose,
}: WristTrackerPanelProps) {
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const debugMode = searchParams.get("debug") === "1";

  const [selectedSide, setSelectedSide] = useState<AnatomicalSide | "">(
    initialAffectedSide === "left" || initialAffectedSide === "right" ? initialAffectedSide : "",
  );
  const [previewMirrored, setPreviewMirrored] = useState(true);
  const [inputMirrored, setInputMirrored] = useState(false);
  const [cycleMode, setCycleMode] = useState<CycleMode>("bidirectional");
  const [sourceMode, setSourceMode] = useState<SourceMode>("idle");
  const [modelStatus, setModelStatus] = useState<"idle" | "loading" | "ready" | "error">("idle");
  const [sourceError, setSourceError] = useState<string | null>(null);
  const [replayFileName, setReplayFileName] = useState<string | null>(null);
  const [painScore, setPainScore] = useState(0);
  const [painNotes, setPainNotes] = useState("");
  const [stoppedEarly, setStoppedEarly] = useState(false);
  const [savedSession, setSavedSession] = useState<ExerciseSessionRecord | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);

  const trackerRef = useRef<WristFlexExtTracker>(
    new WristFlexExtTracker({
      permittedRomMinDeg,
      permittedRomMaxDeg,
      cycleMode,
    }),
  );
  const [snapshot, setSnapshot] = useState<TrackerSnapshot>(() => trackerRef.current.getSnapshot());

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const replayUrlRef = useRef<string | null>(null);
  const landmarkersRef = useRef<WristLandmarkerBundle | null>(null);
  const rafIdRef = useRef<number | null>(null);
  const isRunningRef = useRef(false);
  const lastVideoTimeRef = useRef<number>(-1);
  const lastMpTimestampRef = useRef<number>(0);
  const lastUiSyncRef = useRef<number>(0);
  const selectedSideRef = useRef<AnatomicalSide | "">(selectedSide);
  const inputMirroredRef = useRef<boolean>(inputMirrored);
  const recordedSequenceRef = useRef<{
    frameWidthPx: number;
    frameHeightPx: number;
    startNowMs: number | null;
    timestampsMs: number[];
    validMask: boolean[];
    poseLandmarks: Array<SequenceLandmarkPointPayload[] | null>;
    handLandmarksList: Array<SequenceLandmarkPointPayload[][]>;
  }>({
    frameWidthPx: 640,
    frameHeightPx: 480,
    startNowMs: null,
    timestampsMs: [],
    validMask: [],
    poseLandmarks: [],
    handLandmarksList: [],
  });
  const repEventsRef = useRef<
    Array<{
      rep_index: number;
      started_ms: number;
      ended_ms: number;
      peak_flexion_deg: number | null;
      peak_extension_deg: number | null;
      within_clinician_rom: boolean;
    }>
  >([]);
  const activeRepStartMsRef = useRef<number>(0);
  const activeRepMinDegRef = useRef<number | null>(null);
  const activeRepMaxDegRef = useRef<number | null>(null);
  const sessionIdempotencyKeyRef = useRef<string>(
    typeof crypto !== "undefined" && "randomUUID" in crypto
      ? crypto.randomUUID()
      : `sess-${Date.now()}`,
  );

  const resetRecordedBuffers = useCallback(() => {
    recordedSequenceRef.current = {
      frameWidthPx: 640,
      frameHeightPx: 480,
      startNowMs: null,
      timestampsMs: [],
      validMask: [],
      poseLandmarks: [],
      handLandmarksList: [],
    };
    repEventsRef.current = [];
    activeRepStartMsRef.current = 0;
    activeRepMinDegRef.current = null;
    activeRepMaxDegRef.current = null;
    sessionIdempotencyKeyRef.current =
      typeof crypto !== "undefined" && "randomUUID" in crypto
        ? crypto.randomUUID()
        : `sess-${Date.now()}-${Math.random().toString(16).slice(2, 8)}`;
  }, []);

  useEffect(() => {
    selectedSideRef.current = selectedSide;
  }, [selectedSide]);

  useEffect(() => {
    inputMirroredRef.current = inputMirrored;
  }, [inputMirrored]);

  const rebuildTracker = useCallback(() => {
    const next = new WristFlexExtTracker({
      permittedRomMinDeg,
      permittedRomMaxDeg,
      cycleMode,
    });
    trackerRef.current = next;
    setSnapshot(next.getSnapshot());
  }, [permittedRomMinDeg, permittedRomMaxDeg, cycleMode]);

  useEffect(() => {
    rebuildTracker();
  }, [rebuildTracker]);

  const releaseMediaAndLoop = useCallback(() => {
    isRunningRef.current = false;
    if (rafIdRef.current !== null) {
      cancelAnimationFrame(rafIdRef.current);
      rafIdRef.current = null;
    }
    if (streamRef.current) {
      for (const track of streamRef.current.getTracks()) {
        track.stop();
      }
      streamRef.current = null;
    }
    if (replayUrlRef.current) {
      URL.revokeObjectURL(replayUrlRef.current);
      replayUrlRef.current = null;
    }
    const video = videoRef.current;
    if (video) {
      try {
        video.pause();
      } catch {
        // Ignore stubbed environments without full HTMLMediaElement implementation
      }
      video.srcObject = null;
      video.removeAttribute("src");
      try {
        video.load();
      } catch {
        // Ignore stubbed environments without full HTMLMediaElement implementation
      }
    }
    const canvas = canvasRef.current;
    if (canvas) {
      const ctx = canvas.getContext("2d");
      ctx?.clearRect(0, 0, canvas.width, canvas.height);
    }
    lastVideoTimeRef.current = -1;
    setSourceMode("idle");
  }, []);

  // Release camera tracks, replay object URLs, RAF loop, and MediaPipe WASM models on unmount.
  useEffect(() => {
    return () => {
      releaseMediaAndLoop();
      if (landmarkersRef.current) {
        landmarkersRef.current.close();
        landmarkersRef.current = null;
      }
    };
  }, [releaseMediaAndLoop]);

  const ensureLandmarkers = useCallback(async (): Promise<WristLandmarkerBundle> => {
    if (landmarkersRef.current) {
      return landmarkersRef.current;
    }
    setModelStatus("loading");
    try {
      const bundle = await createWristLandmarkers();
      landmarkersRef.current = bundle;
      setModelStatus("ready");
      return bundle;
    } catch (err) {
      setModelStatus("error");
      const detail = err instanceof Error ? err.message : "Failed to initialize MediaPipe models.";
      throw new Error(`Unable to load MediaPipe Hand & Pose Landmarkers (${detail}).`);
    }
  }, []);

  const syncUiIfNeeded = useCallback(
    (next: TrackerSnapshot, prev: TrackerSnapshot, nowMs: number) => {
      const discreteChange =
        next.state !== prev.state ||
        next.repCount !== prev.repCount ||
        next.qualityIssue !== prev.qualityIssue ||
        next.exceedsClinicianRom !== prev.exceedsClinicianRom ||
        next.state === "calibrating";
      if (discreteChange || nowMs - lastUiSyncRef.current >= 120) {
        lastUiSyncRef.current = nowMs;
        setSnapshot(next);
      }
    },
    [],
  );

  const runTrackingLoop = useCallback(() => {
    const stepFrame = () => {
      if (!isRunningRef.current) {
        return;
      }
      const video = videoRef.current;
      const canvas = canvasRef.current;
      const bundle = landmarkersRef.current;
      const side = selectedSideRef.current;

      if (
        video &&
        bundle &&
        (side === "left" || side === "right") &&
        video.readyState >= 2 &&
        video.videoWidth > 0 &&
        video.videoHeight > 0
      ) {
        const videoTime = video.currentTime;
        if (videoTime !== lastVideoTimeRef.current && !video.paused && !video.ended) {
          lastVideoTimeRef.current = videoTime;
          const nowMs = performance.now();
          const mpTs = Math.max(lastMpTimestampRef.current + 1, Math.round(nowMs));
          lastMpTimestampRef.current = mpTs;

          const handResult = bundle.handLandmarker.detectForVideo(video, mpTs);
          const poseResult = bundle.poseLandmarker.detectForVideo(video, mpTs);

          const frameEval = evaluateSideOnWristFrame({
            poseLandmarks: poseResult.landmarks?.[0] ?? null,
            handLandmarksList: handResult.landmarks ?? [],
            frameWidth: video.videoWidth,
            frameHeight: video.videoHeight,
            affectedSide: side,
            inputMirrored: inputMirroredRef.current,
          });

          const prevSnap = trackerRef.current.getSnapshot();
          const nextSnap = trackerRef.current.step(frameEval, nowMs);

          // Record bounded landmarks & rep events strictly in refs (never per-frame React state).
          const seq = recordedSequenceRef.current;
          if (seq.timestampsMs.length < 7200) {
            if (seq.startNowMs === null) {
              seq.startNowMs = nowMs;
            }
            const relMs = Math.max(
              seq.timestampsMs.length > 0 ? seq.timestampsMs[seq.timestampsMs.length - 1] + 1 : 0,
              Math.round(nowMs - seq.startNowMs),
            );
            seq.frameWidthPx = video.videoWidth;
            seq.frameHeightPx = video.videoHeight;
            seq.timestampsMs.push(relMs);
            seq.validMask.push(frameEval.valid);
            const poseSample = poseResult.landmarks?.[0];
            seq.poseLandmarks.push(
              poseSample
                ? poseSample.map((pt) => ({
                    x: Number(pt.x.toFixed(5)),
                    y: Number(pt.y.toFixed(5)),
                    z: pt.z !== undefined ? Number(pt.z.toFixed(5)) : undefined,
                    visibility:
                      pt.visibility !== undefined ? Number(pt.visibility.toFixed(3)) : undefined,
                  }))
                : null,
            );
            seq.handLandmarksList.push(
              (handResult.landmarks ?? []).slice(0, 2).map((hand) =>
                hand.map((pt) => ({
                  x: Number(pt.x.toFixed(5)),
                  y: Number(pt.y.toFixed(5)),
                  z: pt.z !== undefined ? Number(pt.z.toFixed(5)) : undefined,
                })),
              ),
            );

            if (nextSnap.calibratedAngleDeg !== null) {
              activeRepMinDegRef.current =
                activeRepMinDegRef.current === null
                  ? nextSnap.calibratedAngleDeg
                  : Math.min(activeRepMinDegRef.current, nextSnap.calibratedAngleDeg);
              activeRepMaxDegRef.current =
                activeRepMaxDegRef.current === null
                  ? nextSnap.calibratedAngleDeg
                  : Math.max(activeRepMaxDegRef.current, nextSnap.calibratedAngleDeg);
            }
            if (nextSnap.repCount > prevSnap.repCount) {
              repEventsRef.current.push({
                rep_index: nextSnap.repCount,
                started_ms: activeRepStartMsRef.current,
                ended_ms: relMs,
                peak_flexion_deg: activeRepMaxDegRef.current,
                peak_extension_deg: activeRepMinDegRef.current,
                within_clinician_rom: !nextSnap.exceedsClinicianRom,
              });
              activeRepStartMsRef.current = relMs;
              activeRepMinDegRef.current = null;
              activeRepMaxDegRef.current = null;
            }
          }

          if (canvas) {
            drawOverlay(
              canvas,
              video,
              frameEval.overlayPoints,
              frameEval.valid,
              nextSnap.calibratedAngleDeg,
            );
          }
          syncUiIfNeeded(nextSnap, prevSnap, nowMs);
        }
      }

      if (isRunningRef.current) {
        rafIdRef.current = requestAnimationFrame(stepFrame);
      }
    };

    rafIdRef.current = requestAnimationFrame(stepFrame);
  }, [syncUiIfNeeded]);

  const handleStartWebcam = async () => {
    if (selectedSide !== "left" && selectedSide !== "right") {
      setSourceError(
        "Select the anatomical side (Left or Right) before starting tracking. Side is never guessed from screen orientation.",
      );
      return;
    }
    setSourceError(null);
    releaseMediaAndLoop();
    setReplayFileName(null);

    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      setSourceError("Browser camera access (navigator.mediaDevices.getUserMedia) is unavailable.");
      return;
    }

    try {
      await ensureLandmarkers();
      const stream = await navigator.mediaDevices.getUserMedia({
        video: {
          facingMode: "user",
          width: { ideal: 1280 },
          height: { ideal: 720 },
        },
        audio: false,
      });
      streamRef.current = stream;

      const video = videoRef.current;
      if (!video) {
        for (const track of stream.getTracks()) {
          track.stop();
        }
        streamRef.current = null;
        setSourceError("Video preview element is unavailable.");
        return;
      }

      video.srcObject = stream;
      await video.play();
      resetRecordedBuffers();
      setSavedSession(null);
      const calSnap = trackerRef.current.startCalibration();
      setSnapshot(calSnap);
      setSourceMode("webcam");
      isRunningRef.current = true;
      runTrackingLoop();
    } catch (err) {
      releaseMediaAndLoop();
      const detail =
        err instanceof Error ? err.message : "Camera permission denied or unavailable.";
      setSourceError(detail);
    }
  };

  const handleSelectReplayVideo = async (file: File | undefined) => {
    if (!file) {
      return;
    }
    if (selectedSide !== "left" && selectedSide !== "right") {
      setSourceError("Select the anatomical side (Left or Right) before replaying a video.");
      return;
    }
    setSourceError(null);
    releaseMediaAndLoop();

    try {
      await ensureLandmarkers();
      const objectUrl = URL.createObjectURL(file);
      replayUrlRef.current = objectUrl;
      setReplayFileName(file.name);

      const video = videoRef.current;
      if (!video) {
        URL.revokeObjectURL(objectUrl);
        replayUrlRef.current = null;
        setSourceError("Video preview element is unavailable.");
        return;
      }

      video.srcObject = null;
      video.src = objectUrl;
      video.loop = false;
      await video.play();
      resetRecordedBuffers();
      setSavedSession(null);
      const calSnap = trackerRef.current.startCalibration();
      setSnapshot(calSnap);
      setSourceMode("video_replay");
      isRunningRef.current = true;
      runTrackingLoop();
    } catch (err) {
      releaseMediaAndLoop();
      const detail = err instanceof Error ? err.message : "Unable to load recorded video file.";
      setSourceError(detail);
    }
  };

  const handleRecalibrate = () => {
    resetRecordedBuffers();
    const snap = trackerRef.current.startCalibration();
    setSnapshot(snap);
  };

  const saveSessionMutation = useMutation({
    mutationFn: async () => {
      if (
        !caseId ||
        !planId ||
        !planExerciseId ||
        (selectedSide !== "left" && selectedSide !== "right")
      ) {
        throw new Error("Missing active clinician plan metadata or anatomical side.");
      }
      const seq = recordedSequenceRef.current;
      const snap = trackerRef.current.getSnapshot();
      const inputSource = sourceMode === "video_replay" ? "recorded_replay" : "live_webcam";

      if (seq.timestampsMs.length === 0 && !stoppedEarly) {
        throw new Error(
          "No landmark frames recorded yet. Run tracking first or mark 'Stopped early' to log a pain/stop check-in.",
        );
      }

      const created = await createExerciseSession({
        case_id: caseId,
        plan_id: planId,
        plan_version_number: planVersionNumber,
        plan_exercise_id: planExerciseId,
        exercise_id: exerciseId,
        affected_side: selectedSide,
        capture_protocol: "side_on_sagittal_v1",
        input_source: inputSource,
        idempotency_key: sessionIdempotencyKeyRef.current,
      });

      if (seq.timestampsMs.length > 0) {
        await uploadSessionSequence(created.id, {
          capture_protocol: "side_on_sagittal_v1",
          preprocessing_version: "wrist_sagittal_iso_v1",
          angle_unit: "degrees",
          coordinate_convention: "isotropic_normalized_image_xy",
          frame_width_px: seq.frameWidthPx,
          frame_height_px: seq.frameHeightPx,
          input_mirrored: inputMirroredRef.current,
          neutral_baseline_deg: snap.neutralBaselineDeg,
          timestamps_ms: seq.timestampsMs,
          valid_mask: seq.validMask,
          pose_landmarks: seq.poseLandmarks,
          hand_landmarks_list: seq.handLandmarksList,
        });
      }

      await completeExerciseSession(created.id, {
        completed_reps: snap.repCount,
        measured_rom_min_deg: snap.measuredMinDeg,
        measured_rom_max_deg: snap.measuredMaxDeg,
        calibration_neutral_deg: snap.neutralBaselineDeg,
        calibration_std_deg: snap.calibrationStdDeg,
        patient_pain_score: painScore,
        patient_pain_notes: painNotes.trim() || null,
        stopped_early: stoppedEarly,
        stop_reason: stoppedEarly ? painNotes.trim() || "Patient stopped session early" : null,
        rep_events: repEventsRef.current,
      });

      return analyzeExerciseSession(created.id);
    },
    onSuccess: (completed) => {
      setSaveError(null);
      setSavedSession(completed);
      releaseMediaAndLoop();
      void queryClient.invalidateQueries({ queryKey: ["case-trend", completed.case_id] });
      void queryClient.invalidateQueries({ queryKey: ["case-sessions", completed.case_id] });
      void queryClient.invalidateQueries({ queryKey: ["case-flags", completed.case_id] });
      void queryClient.invalidateQueries({ queryKey: ["today-exercises"] });
    },
    onError: (err) => {
      setSaveError(err instanceof Error ? err.message : "Failed to save exercise session.");
    },
  });

  const handleStop = () => {
    releaseMediaAndLoop();
    rebuildTracker();
  };

  const toggleDebugQuery = () => {
    const next = new URLSearchParams(searchParams);
    if (debugMode) {
      next.delete("debug");
    } else {
      next.set("debug", "1");
    }
    setSearchParams(next, { replace: true });
  };

  return (
    <section
      aria-label="Wrist Flexion and Extension Tracking Workspace"
      className="space-y-4 rounded-xl border border-sky-200 bg-white p-5 shadow-sm"
    >
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 pb-3">
        <div>
          <h3 className="text-base font-semibold text-slate-900">
            Side-On Wrist Flexion / Extension Tracker — {caseTitle}
          </h3>
          <p className="mt-0.5 text-xs text-slate-600">
            Uses MediaPipe Hand Landmarker + Pose elbow/forearm reference in isotropic 2D sagittal
            image space (world coordinates across models are never combined). Measures functional
            ROM only, never bone union.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={toggleDebugQuery}
            className={`rounded-lg border px-2.5 py-1 text-xs font-medium ${
              debugMode
                ? "border-sky-600 bg-sky-50 text-sky-900"
                : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
            }`}
          >
            {debugMode ? "Debug (?debug=1): ON" : "Enable Debug (?debug=1)"}
          </button>
          {onClose && (
            <button
              type="button"
              onClick={() => {
                handleStop();
                onClose();
              }}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              Close Tracker
            </button>
          )}
        </div>
      </div>

      {isNonClinicalHarness && (
        <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs text-amber-950">
          <strong>Debug / Verification Mode (`?debug=1`):</strong> Standalone camera &amp;
          recorded-video verification harness. Not tied to an active clinician prescription; patient
          sessions remain gated by clinician plan approval.
        </div>
      )}

      {sourceMode === "video_replay" && (
        <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs text-amber-950">
          <strong>Recorded Video Replay ({replayFileName ?? "file"}):</strong> Labeled verification
          replay input, not live patient session evidence.
        </div>
      )}

      {/* Clinician Stop Instructions & Restrictions */}
      {(stopInstructions || restrictions || targetTotalReps !== null || targetRomDeg !== null) && (
        <div className="grid gap-3 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs sm:grid-cols-3">
          <div>
            <span className="font-semibold text-slate-900">Approved Target:</span>{" "}
            {targetTotalReps !== null ? `${targetTotalReps} total reps` : "Clinician-directed"}
            {targetRomDeg !== null && ` · Target ROM ${targetRomDeg}°`}
          </div>
          <div>
            <span className="font-semibold text-slate-900">Permitted ROM Bounds:</span>{" "}
            {permittedRomMinDeg !== null || permittedRomMaxDeg !== null
              ? `${permittedRomMinDeg ?? "open"}° to ${permittedRomMaxDeg ?? "open"}°`
              : "Per clinician restrictions"}
          </div>
          <div>
            <span className="font-semibold text-slate-900">Restrictions:</span>{" "}
            {restrictions ?? "Follow clinician instructions"}
          </div>
          {stopInstructions && (
            <div className="rounded border border-rose-200 bg-rose-50 p-2 text-rose-900 sm:col-span-3">
              <strong>Stop Instructions:</strong> {stopInstructions}
            </div>
          )}
        </div>
      )}

      {/* Controls Row */}
      <div className="grid gap-3 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs sm:grid-cols-2 lg:grid-cols-4">
        <div>
          <label htmlFor="tracker-side" className="block font-medium text-slate-700">
            Anatomical Side (Required)
          </label>
          <select
            id="tracker-side"
            value={selectedSide}
            disabled={sourceMode !== "idle"}
            onChange={(e) => setSelectedSide(e.target.value as AnatomicalSide | "")}
            className="mt-1 w-full rounded border border-slate-300 bg-white px-2.5 py-1.5 text-sm disabled:bg-slate-100"
          >
            <option value="">-- Select anatomical side --</option>
            <option value="left">Left Wrist</option>
            <option value="right">Right Wrist</option>
          </select>
          {initialAffectedSide === "unknown" && !selectedSide && (
            <p className="mt-1 text-amber-800">
              Case side is unknown — confirm Left or Right manually (never inferred from mirror).
            </p>
          )}
        </div>

        <div>
          <label htmlFor="tracker-cycle-mode" className="block font-medium text-slate-700">
            Cycle Mode
          </label>
          <select
            id="tracker-cycle-mode"
            value={cycleMode}
            disabled={sourceMode !== "idle"}
            onChange={(e) => setCycleMode(e.target.value as CycleMode)}
            className="mt-1 w-full rounded border border-slate-300 bg-white px-2.5 py-1.5 text-sm disabled:bg-slate-100"
          >
            <option value="bidirectional">Full Cycle (Flexion + Extension)</option>
            <option value="flexion_only">Single Direction (+ Positive)</option>
            <option value="extension_only">Single Direction (- Negative)</option>
          </select>
        </div>

        <div className="flex flex-col justify-center gap-1.5">
          <label className="inline-flex items-center gap-2 font-medium text-slate-700">
            <input
              type="checkbox"
              checked={previewMirrored}
              onChange={(e) => setPreviewMirrored(e.target.checked)}
            />
            Mirror Preview (visual only; keeps anatomical side)
          </label>
          <label className="inline-flex items-center gap-2 font-medium text-slate-700">
            <input
              type="checkbox"
              checked={inputMirrored}
              onChange={(e) => setInputMirrored(e.target.checked)}
            />
            Raw video feed is pre-mirrored
          </label>
        </div>

        <div className="flex flex-wrap items-end gap-2">
          <button
            type="button"
            onClick={() => void handleStartWebcam()}
            disabled={sourceMode === "webcam" || modelStatus === "loading"}
            className="rounded-lg bg-sky-700 px-3 py-2 text-xs font-semibold text-white hover:bg-sky-800 disabled:opacity-50"
          >
            {modelStatus === "loading" ? "Loading Models..." : "Start Webcam"}
          </button>
          <button
            type="button"
            onClick={handleRecalibrate}
            disabled={sourceMode === "idle"}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-100 disabled:opacity-50"
          >
            Recalibrate Neutral
          </button>
          <button
            type="button"
            onClick={handleStop}
            className="rounded-lg border border-rose-300 bg-rose-50 px-3 py-2 text-xs font-semibold text-rose-900 hover:bg-rose-100"
          >
            Stop Tracking
          </button>
        </div>
      </div>

      {/* Recorded Video Replay Upload */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs">
        <label htmlFor="recorded-replay-input" className="font-medium text-slate-700">
          Recorded Video Replay (MP4 / WebM test clip):
        </label>
        <input
          id="recorded-replay-input"
          type="file"
          accept="video/mp4,video/webm,video/quicktime,video/*"
          onChange={(e) => void handleSelectReplayVideo(e.target.files?.[0])}
          className="text-xs text-slate-700"
        />
      </div>

      {sourceError && (
        <div
          role="alert"
          className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-900"
        >
          {sourceError}
        </div>
      )}

      {/* Video + Canvas Viewport & Live Functional Metrics */}
      <div className="grid gap-4 lg:grid-cols-3">
        <div className="relative overflow-hidden rounded-xl border border-slate-300 bg-slate-950 lg:col-span-2">
          <div
            className={`relative aspect-video w-full ${previewMirrored ? "-scale-x-100" : ""}`}
            data-testid="tracker-viewport"
          >
            <video
              ref={videoRef}
              playsInline
              muted
              controls={sourceMode === "video_replay"}
              className="h-full w-full object-contain"
            />
            <canvas
              ref={canvasRef}
              className="pointer-events-none absolute inset-0 h-full w-full object-contain"
            />
          </div>
          {sourceMode === "idle" && (
            <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center p-4 text-center text-xs text-slate-200">
              <p className="font-semibold">Side-On Camera Setup Required</p>
              <p className="mt-1 max-w-md text-slate-300">
                Position camera 45–90 cm to the side of your forearm so elbow, wrist, and knuckles
                appear in profile. Out-of-plane front views are automatically rejected.
              </p>
            </div>
          )}
        </div>

        {/* Live Telemetry Cards */}
        <div className="space-y-3">
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-medium text-slate-600">Tracker State</span>
              <span
                className={`rounded-full border px-2 py-0.5 font-mono text-xs font-semibold ${stateBadgeStyle(snapshot.state)}`}
              >
                {snapshot.state}
              </span>
            </div>
            <p className="mt-2 text-xs text-slate-700">{snapshot.statusMessage}</p>
            {snapshot.state === "calibrating" && (
              <p className="mt-1 font-mono text-xs text-sky-800">
                Calibration: {snapshot.calibrationProgress}/{snapshot.calibrationTargetFrames}{" "}
                frames
              </p>
            )}
          </div>

          <div className="grid grid-cols-2 gap-2">
            <div className="rounded-lg border border-slate-200 bg-white p-3">
              <p className="text-xs text-slate-500">Completed Reps</p>
              <p className="mt-1 font-mono text-2xl font-bold text-slate-900">
                {snapshot.repCount}
                {targetTotalReps !== null && (
                  <span className="text-sm font-normal text-slate-500"> / {targetTotalReps}</span>
                )}
              </p>
            </div>
            <div className="rounded-lg border border-slate-200 bg-white p-3">
              <p className="text-xs text-slate-500">Calibrated Angle</p>
              <p className="mt-1 font-mono text-2xl font-bold text-slate-900">
                {snapshot.calibratedAngleDeg !== null
                  ? `${snapshot.calibratedAngleDeg.toFixed(1)}°`
                  : "--"}
              </p>
            </div>
          </div>

          <div className="rounded-lg border border-slate-200 bg-white p-3 text-xs text-slate-700">
            <p>
              <span className="font-semibold text-slate-900">Measured ROM Span:</span>{" "}
              {snapshot.measuredMinDeg !== null && snapshot.measuredMaxDeg !== null
                ? `${snapshot.measuredMinDeg.toFixed(1)}° to ${snapshot.measuredMaxDeg.toFixed(1)}°`
                : "No valid active frames yet"}
            </p>
            <p className="mt-1">
              <span className="font-semibold text-slate-900">Thresholds:</span> +
              {snapshot.posThresholdDeg}° / -{snapshot.negThresholdDeg}° (neutral ±
              {snapshot.neutralBandDeg}°)
            </p>
            <p className="mt-1">
              <span className="font-semibold text-slate-900">Tracking Quality:</span>{" "}
              {snapshot.qualityIssue
                ? `Degraded (${snapshot.qualityIssue})`
                : `${Math.round(snapshot.trackingQualityScore * 100)}%`}
            </p>
          </div>

          {debugMode && (
            <div
              data-testid="tracker-debug-panel"
              className="rounded-lg border border-sky-300 bg-sky-50 p-3 font-mono text-xs text-sky-950"
            >
              <p className="font-semibold">Debug Telemetry (?debug=1)</p>
              <ul className="mt-1 space-y-0.5">
                <li>raw_angle: {snapshot.rawAngleDeg ?? "null"}°</li>
                <li>smoothed_angle: {snapshot.smoothedAngleDeg ?? "null"}°</li>
                <li>calibrated_angle: {snapshot.calibratedAngleDeg ?? "null"}°</li>
                <li>state: {snapshot.state}</li>
                <li>
                  visibility:{" "}
                  {snapshot.poseVisibility !== null ? snapshot.poseVisibility.toFixed(2) : "null"}
                </li>
                <li>fps: {snapshot.fps}</li>
                <li>quality_issue: {snapshot.qualityIssue ?? "none"}</li>
              </ul>
            </div>
          )}
        </div>
      </div>

      {caseId && planId && planExerciseId && !isNonClinicalHarness && (
        <div className="space-y-3 rounded-lg border border-slate-200 bg-slate-50 p-4 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h4 className="text-sm font-semibold text-slate-900">
              Complete &amp; Save Session (Landmarks Only — No Raw Video Saved)
            </h4>
            <span className="text-slate-600">
              Captured frames: {recordedSequenceRef.current.timestampsMs.length}
            </span>
          </div>

          <div className="grid gap-3 sm:grid-cols-3">
            <div>
              <label htmlFor="session-pain-score" className="block font-medium text-slate-700">
                Patient-Reported Pain (0 = none, 10 = severe)
              </label>
              <input
                id="session-pain-score"
                type="number"
                min={0}
                max={10}
                value={painScore}
                onChange={(e) =>
                  setPainScore(Math.max(0, Math.min(10, Number(e.target.value) || 0)))
                }
                className="mt-1 w-full rounded border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
              />
            </div>

            <div className="sm:col-span-2">
              <label htmlFor="session-pain-notes" className="block font-medium text-slate-700">
                Symptom / Stop Notes (optional)
              </label>
              <input
                id="session-pain-notes"
                type="text"
                value={painNotes}
                onChange={(e) => setPainNotes(e.target.value)}
                placeholder="e.g., Mild stiffness at end range; stopped if sore"
                className="mt-1 w-full rounded border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3">
            <label className="inline-flex items-center gap-2 font-medium text-slate-700">
              <input
                type="checkbox"
                checked={stoppedEarly}
                onChange={(e) => setStoppedEarly(e.target.checked)}
              />
              Session stopped early due to pain or clinician stop instruction
            </label>

            <button
              type="button"
              disabled={saveSessionMutation.isPending}
              onClick={() => saveSessionMutation.mutate()}
              className="rounded-lg bg-emerald-700 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-800 disabled:opacity-50"
            >
              {saveSessionMutation.isPending ? "Saving Session..." : "Save Completed Session"}
            </button>
          </div>

          {saveError && (
            <p role="alert" className="rounded bg-rose-50 p-2 text-rose-800">
              {saveError}
            </p>
          )}
          {savedSession && (
            <div className="rounded border border-emerald-200 bg-emerald-50 p-3 text-emerald-950">
              Session saved ({savedSession.completed_reps}/{savedSession.prescribed_reps} reps ·{" "}
              {Math.round((savedSession.tracking_completeness_ratio ?? 0) * 100)}% completeness ·
              flags raised: {savedSession.flags.length}).{" "}
              <Link to="/progress" className="font-semibold text-sky-800 underline">
                Open Functional Progress Dashboard
              </Link>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
