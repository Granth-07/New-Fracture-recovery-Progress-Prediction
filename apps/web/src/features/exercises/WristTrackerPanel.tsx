import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import {
  analyzeExerciseSession,
  completeExerciseSession,
  createExerciseSession,
  formatPatientErrorMessage,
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
  type JointFramingStatus,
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
  maxSequenceFrames?: number;
  onClose?: () => void;
}

type SourceMode = "idle" | "webcam" | "video_replay";
type RecordingStatus =
  "idle" | "setup_calibrating" | "recording" | "paused_manual" | "paused_limit_reached";

interface PrioritizedInstruction {
  priority:
    | "stop_pause_rom"
    | "tracking_quality"
    | "calibration_setup"
    | "exercise_guidance"
    | "completion";
  severity: "danger" | "warning" | "info" | "success" | "neutral";
  title: string;
  detail: string;
}

function InstructionStatusIcon({ severity }: { severity: PrioritizedInstruction["severity"] }) {
  if (severity === "danger") {
    return (
      <svg
        className="h-5 w-5 shrink-0 text-rose-700"
        viewBox="0 0 20 20"
        fill="currentColor"
        aria-hidden="true"
      >
        <path
          fillRule="evenodd"
          d="M10 18a8 8 0 1 0 0-16 8 8 0 0 0 0 16ZM8.28 7.22a.75.75 0 0 0-1.06 1.06L8.94 10l-1.72 1.72a.75.75 0 1 0 1.06 1.06L10 11.06l1.72 1.72a.75.75 0 1 0 1.06-1.06L11.06 10l1.72-1.72a.75.75 0 0 0-1.06-1.06L10 8.94 8.28 7.22Z"
          clipRule="evenodd"
        />
      </svg>
    );
  }
  if (severity === "warning") {
    return (
      <svg
        className="h-5 w-5 shrink-0 text-amber-700"
        viewBox="0 0 20 20"
        fill="currentColor"
        aria-hidden="true"
      >
        <path
          fillRule="evenodd"
          d="M8.485 2.495c.673-1.167 2.357-1.167 3.03 0l6.28 10.875c.673 1.167-.17 2.625-1.516 2.625H3.72c-1.347 0-2.189-1.458-1.515-2.625L8.485 2.495ZM10 6a.75.75 0 0 1 .75.75v3.5a.75.75 0 0 1-1.5 0v-3.5A.75.75 0 0 1 10 6Zm0 9a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z"
          clipRule="evenodd"
        />
      </svg>
    );
  }
  if (severity === "success") {
    return (
      <svg
        className="h-5 w-5 shrink-0 text-emerald-700"
        viewBox="0 0 20 20"
        fill="currentColor"
        aria-hidden="true"
      >
        <path
          fillRule="evenodd"
          d="M10 18a8 8 0 1 0 0-16 8 8 0 0 0 0 16Zm3.857-9.809a.75.75 0 0 0-1.214-.882l-3.483 4.79-1.88-1.88a.75.75 0 1 0-1.06 1.061l2.5 2.5a.75.75 0 0 0 1.137-.089l4-5.5Z"
          clipRule="evenodd"
        />
      </svg>
    );
  }
  return (
    <svg
      className="h-5 w-5 shrink-0 text-teal-700"
      viewBox="0 0 20 20"
      fill="currentColor"
      aria-hidden="true"
    >
      <path
        fillRule="evenodd"
        d="M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0Zm-7-4a1 1 0 1 1-2 0 1 1 0 0 1 2 0ZM9 9a.75.75 0 0 0 0 1.5h.253a.25.25 0 0 1 .244.304l-.459 2.066A1.75 1.75 0 0 0 10.747 15H11a.75.75 0 0 0 0-1.5h-.253a.25.25 0 0 1-.244-.304l.459-2.066A1.75 1.75 0 0 0 9.253 9H9Z"
        clipRule="evenodd"
      />
    </svg>
  );
}

function JointBadgeIcon({ kind }: { kind: "ok" | "warn" | "error" | "pending" }) {
  if (kind === "ok") {
    return (
      <svg
        className="h-3.5 w-3.5 shrink-0"
        viewBox="0 0 20 20"
        fill="currentColor"
        aria-hidden="true"
      >
        <path
          fillRule="evenodd"
          d="M16.704 4.153a.75.75 0 0 1 .143 1.052l-8 10.5a.75.75 0 0 1-1.127.075l-4.5-4.5a.75.75 0 0 1 1.06-1.06l3.894 3.893 7.48-9.817a.75.75 0 0 1 1.05-.143Z"
          clipRule="evenodd"
        />
      </svg>
    );
  }
  if (kind === "warn") {
    return (
      <svg
        className="h-3.5 w-3.5 shrink-0"
        viewBox="0 0 20 20"
        fill="currentColor"
        aria-hidden="true"
      >
        <path
          fillRule="evenodd"
          d="M8.485 2.495c.673-1.167 2.357-1.167 3.03 0l6.28 10.875c.673 1.167-.17 2.625-1.516 2.625H3.72c-1.347 0-2.189-1.458-1.515-2.625L8.485 2.495ZM10 6a.75.75 0 0 1 .75.75v3.5a.75.75 0 0 1-1.5 0v-3.5A.75.75 0 0 1 10 6Zm0 9a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z"
          clipRule="evenodd"
        />
      </svg>
    );
  }
  if (kind === "error") {
    return (
      <svg
        className="h-3.5 w-3.5 shrink-0"
        viewBox="0 0 20 20"
        fill="currentColor"
        aria-hidden="true"
      >
        <path
          fillRule="evenodd"
          d="M10 18a8 8 0 1 0 0-16 8 8 0 0 0 0 16ZM8.28 7.22a.75.75 0 0 0-1.06 1.06L8.94 10l-1.72 1.72a.75.75 0 1 0 1.06 1.06L10 11.06l1.72 1.72a.75.75 0 1 0 1.06-1.06L11.06 10l1.72-1.72a.75.75 0 0 0-1.06-1.06L10 8.94 8.28 7.22Z"
          clipRule="evenodd"
        />
      </svg>
    );
  }
  return (
    <svg
      className="h-3.5 w-3.5 shrink-0"
      viewBox="0 0 20 20"
      fill="currentColor"
      aria-hidden="true"
    >
      <path
        fillRule="evenodd"
        d="M10 18a8 8 0 1 0 0-16 8 8 0 0 0 0 16Zm.75-13a.75.75 0 0 0-1.5 0v5c0 .414.336.75.75.75h4a.75.75 0 0 0 0-1.5h-3.25V5Z"
        clipRule="evenodd"
      />
    </svg>
  );
}

interface PerfTelemetry {
  delegate: "GPU" | "CPU" | "unloaded";
  cameraFps: number;
  processingFps: number;
  handDetectMs: number | null;
  poseDetectMs: number | null;
  renderMs: number | null;
  droppedStaleFrames: number;
}

const DEFAULT_MAX_SEQUENCE_FRAMES = 7200;

function pushTimestampComputeFps(windowArr: number[], nowMs: number, maxSamples = 20): number {
  windowArr.push(nowMs);
  while (windowArr.length > maxSamples) {
    windowArr.shift();
  }
  if (windowArr.length < 2) {
    return 0;
  }
  const elapsedMs = windowArr[windowArr.length - 1] - windowArr[0];
  if (elapsedMs <= 0) {
    return 0;
  }
  return Math.round(((windowArr.length - 1) * 1000) / elapsedMs);
}

function jointStatusBadge(
  label: string,
  state:
    | "visible"
    | "aligned"
    | "side_on_ok"
    | "low_visibility"
    | "mismatch"
    | "foreshortened"
    | "missing"
    | "unknown",
): {
  label: string;
  text: string;
  className: string;
  iconKind: "ok" | "warn" | "error" | "pending";
} {
  if (state === "visible" || state === "aligned" || state === "side_on_ok") {
    return {
      label,
      text: state === "aligned" ? "Aligned" : state === "side_on_ok" ? "Side-on OK" : "Visible",
      className: "border-emerald-200 bg-emerald-50 text-emerald-900",
      iconKind: "ok",
    };
  }
  if (state === "low_visibility" || state === "mismatch" || state === "foreshortened") {
    return {
      label,
      text:
        state === "low_visibility"
          ? "Low visibility"
          : state === "mismatch"
            ? "Hand/Wrist mismatch"
            : "Foreshortened",
      className: "border-amber-200 bg-amber-50 text-amber-900",
      iconKind: "warn",
    };
  }
  if (state === "missing") {
    return {
      label,
      text: "Missing",
      className: "border-rose-200 bg-rose-50 text-rose-900",
      iconKind: "error",
    };
  }
  return {
    label,
    text: "Pending",
    className: "border-slate-200 bg-slate-50 text-slate-600",
    iconKind: "pending",
  };
}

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
      return "border-teal-300 bg-teal-50 text-teal-900";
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
  maxSequenceFrames = DEFAULT_MAX_SEQUENCE_FRAMES,
  onClose,
}: WristTrackerPanelProps) {
  const sequenceFrameLimit = Math.max(10, maxSequenceFrames);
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
  const [recordingStatus, setRecordingStatus] = useState<RecordingStatus>("idle");
  const [capturedFrameCount, setCapturedFrameCount] = useState(0);
  const [jointStatus, setJointStatus] = useState<JointFramingStatus | null>(null);
  const [perfTelemetry, setPerfTelemetry] = useState<PerfTelemetry>({
    delegate: "unloaded",
    cameraFps: 0,
    processingFps: 0,
    handDetectMs: null,
    poseDetectMs: null,
    renderMs: null,
    droppedStaleFrames: 0,
  });
  const [modelStatus, setModelStatus] = useState<"idle" | "loading" | "ready" | "error">("idle");
  const [sourceError, setSourceError] = useState<string | null>(null);
  const [replayFileName, setReplayFileName] = useState<string | null>(null);
  const [painScore, setPainScore] = useState(0);
  const [painNotes, setPainNotes] = useState("");
  const [stoppedEarly, setStoppedEarly] = useState(false);
  const [targetReached, setTargetReached] = useState(false);
  const [savedSession, setSavedSession] = useState<ExerciseSessionRecord | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);

  const trackerRef = useRef<WristFlexExtTracker>(
    new WristFlexExtTracker({
      permittedRomMinDeg,
      permittedRomMaxDeg,
      cycleMode,
      targetReps: targetTotalReps,
      maxNeutralOffsetDeg: 20,
      defaultExcursionThresholdDeg: 6,
    }),
  );
  const [snapshot, setSnapshot] = useState<TrackerSnapshot>(() => trackerRef.current.getSnapshot());

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const replayUrlRef = useRef<string | null>(null);
  const landmarkersRef = useRef<WristLandmarkerBundle | null>(null);
  const rafIdRef = useRef<number | null>(null);
  const rvfcIdRef = useRef<number | null>(null);
  const isRunningRef = useRef(false);
  const inFlightRef = useRef(false);
  const lastSourceKindRef = useRef<"webcam" | "video_replay">("webcam");
  const recordingStatusRef = useRef<RecordingStatus>("idle");
  const cameraFrameTimesRef = useRef<number[]>([]);
  const processingFrameTimesRef = useRef<number[]>([]);
  const cameraFrameSeqRef = useRef<number>(0);
  const lastProcessedCameraSeqRef = useRef<number>(-1);
  const perfRef = useRef<PerfTelemetry>({
    delegate: "unloaded",
    cameraFps: 0,
    processingFps: 0,
    handDetectMs: null,
    poseDetectMs: null,
    renderMs: null,
    droppedStaleFrames: 0,
  });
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
    setTargetReached(false);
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
    setCapturedFrameCount(0);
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
      targetReps: targetTotalReps,
      maxNeutralOffsetDeg: 20,
      defaultExcursionThresholdDeg: 6,
    });
    trackerRef.current = next;
    setSnapshot(next.getSnapshot());
  }, [permittedRomMinDeg, permittedRomMaxDeg, cycleMode, targetTotalReps]);

  useEffect(() => {
    rebuildTracker();
  }, [rebuildTracker]);

  const releaseMediaAndLoop = useCallback(() => {
    isRunningRef.current = false;
    inFlightRef.current = false;
    if (rafIdRef.current !== null) {
      cancelAnimationFrame(rafIdRef.current);
      rafIdRef.current = null;
    }
    const videoEl = videoRef.current;
    if (
      videoEl &&
      rvfcIdRef.current !== null &&
      "cancelVideoFrameCallback" in videoEl &&
      typeof videoEl.cancelVideoFrameCallback === "function"
    ) {
      try {
        videoEl.cancelVideoFrameCallback(rvfcIdRef.current);
      } catch {
        // Ignore stubbed environments
      }
      rvfcIdRef.current = null;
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
    cameraFrameSeqRef.current = 0;
    lastProcessedCameraSeqRef.current = -1;
    cameraFrameTimesRef.current = [];
    processingFrameTimesRef.current = [];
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
      perfRef.current = {
        ...perfRef.current,
        delegate: landmarkersRef.current.delegate,
      };
      return landmarkersRef.current;
    }
    setModelStatus("loading");
    try {
      const bundle = await createWristLandmarkers();
      landmarkersRef.current = bundle;
      perfRef.current = {
        ...perfRef.current,
        delegate: bundle.delegate,
      };
      setPerfTelemetry({ ...perfRef.current });
      setModelStatus("ready");
      return bundle;
    } catch (err) {
      setModelStatus("error");
      const detail = err instanceof Error ? err.message : "Failed to initialize MediaPipe models.";
      throw new Error(`Unable to load MediaPipe Hand & Pose Landmarkers (${detail}).`);
    }
  }, []);

  const syncUiIfNeeded = useCallback(
    (
      next: TrackerSnapshot,
      prev: TrackerSnapshot,
      nowMs: number,
      nextJointStatus: JointFramingStatus | null,
      frameCount: number,
    ) => {
      const discreteChange =
        next.state !== prev.state ||
        next.repCount !== prev.repCount ||
        next.compliantRepCount !== prev.compliantRepCount ||
        next.outOfRangeRepCount !== prev.outOfRangeRepCount ||
        next.qualityIssue !== prev.qualityIssue ||
        next.exceedsClinicianRom !== prev.exceedsClinicianRom ||
        next.instruction.priority !== prev.instruction.priority ||
        next.instruction.title !== prev.instruction.title ||
        next.state === "calibrating";
      if (discreteChange || nowMs - lastUiSyncRef.current >= 120) {
        lastUiSyncRef.current = nowMs;
        setSnapshot(next);
        setJointStatus(nextJointStatus);
        setCapturedFrameCount(frameCount);
        setPerfTelemetry({ ...perfRef.current });
      }
    },
    [],
  );

  const runTrackingLoop = useCallback(() => {
    const video = videoRef.current;
    const hasRvfc = Boolean(
      video &&
      "requestVideoFrameCallback" in video &&
      typeof video.requestVideoFrameCallback === "function",
    );

    if (video && hasRvfc && typeof video.requestVideoFrameCallback === "function") {
      const onVideoFrame = (nowMs: number) => {
        if (!isRunningRef.current) {
          return;
        }
        cameraFrameSeqRef.current += 1;
        const camFps = pushTimestampComputeFps(cameraFrameTimesRef.current, nowMs, 30);
        if (inFlightRef.current) {
          perfRef.current.droppedStaleFrames += 1;
        }
        perfRef.current.cameraFps = camFps;
        rvfcIdRef.current = video.requestVideoFrameCallback(onVideoFrame);
      };
      rvfcIdRef.current = video.requestVideoFrameCallback(onVideoFrame);
    }

    const stepFrame = () => {
      if (!isRunningRef.current) {
        return;
      }
      const activeVideo = videoRef.current;
      const canvas = canvasRef.current;
      const bundle = landmarkersRef.current;
      const side = selectedSideRef.current;

      const hasNewFrame =
        activeVideo &&
        !activeVideo.paused &&
        !activeVideo.ended &&
        activeVideo.readyState >= 2 &&
        activeVideo.videoWidth > 0 &&
        activeVideo.videoHeight > 0 &&
        (hasRvfc
          ? cameraFrameSeqRef.current > lastProcessedCameraSeqRef.current ||
            activeVideo.currentTime !== lastVideoTimeRef.current
          : activeVideo.currentTime !== lastVideoTimeRef.current);

      if (
        activeVideo &&
        bundle &&
        (side === "left" || side === "right") &&
        hasNewFrame &&
        !inFlightRef.current
      ) {
        inFlightRef.current = true;
        try {
          if (hasRvfc) {
            const missed = Math.max(
              0,
              cameraFrameSeqRef.current - lastProcessedCameraSeqRef.current - 1,
            );
            if (missed > 0) {
              perfRef.current.droppedStaleFrames += missed;
            }
            lastProcessedCameraSeqRef.current = cameraFrameSeqRef.current;
          }
          lastVideoTimeRef.current = activeVideo.currentTime;

          const nowMs = performance.now();
          if (!hasRvfc) {
            perfRef.current.cameraFps = pushTimestampComputeFps(
              cameraFrameTimesRef.current,
              nowMs,
              20,
            );
          }

          const mpTs = Math.max(lastMpTimestampRef.current + 1, Math.round(nowMs));
          lastMpTimestampRef.current = mpTs;

          const tHand0 = performance.now();
          const handResult = bundle.handLandmarker.detectForVideo(activeVideo, mpTs);
          const handDetectMs = Number((performance.now() - tHand0).toFixed(2));

          const tPose0 = performance.now();
          const poseResult = bundle.poseLandmarker.detectForVideo(activeVideo, mpTs);
          const poseDetectMs = Number((performance.now() - tPose0).toFixed(2));

          const frameEval = evaluateSideOnWristFrame({
            poseLandmarks: poseResult.landmarks?.[0] ?? null,
            handLandmarksList: handResult.landmarks ?? [],
            frameWidth: activeVideo.videoWidth,
            frameHeight: activeVideo.videoHeight,
            affectedSide: side,
            inputMirrored: inputMirroredRef.current,
          });

          const prevSnap = trackerRef.current.getSnapshot();
          const nextSnap = trackerRef.current.step(frameEval, nowMs);

          // Separate positioning/calibration from active exercise recording.
          // Active timeline begins at t=0ms on transition out of calibration.
          if (
            recordingStatusRef.current === "setup_calibrating" &&
            nextSnap.state !== "calibrating" &&
            nextSnap.state !== "calibration_rejected" &&
            nextSnap.state !== "idle"
          ) {
            recordingStatusRef.current = "recording";
            setRecordingStatus("recording");
            recordedSequenceRef.current.startNowMs = nowMs;
            activeRepStartMsRef.current = 0;
            activeRepMinDegRef.current = null;
            activeRepMaxDegRef.current = null;
            repEventsRef.current = [];
          }

          const seq = recordedSequenceRef.current;
          let limitReached = false;

          if (recordingStatusRef.current === "recording") {
            if (seq.startNowMs === null) {
              seq.startNowMs = nowMs;
            }
            const relMs = Math.max(
              seq.timestampsMs.length > 0 ? seq.timestampsMs[seq.timestampsMs.length - 1] + 1 : 0,
              Math.round(nowMs - seq.startNowMs),
            );
            seq.frameWidthPx = activeVideo.videoWidth;
            seq.frameHeightPx = activeVideo.videoHeight;
            // Preserve BOTH valid frames and active dropout frames for honest tracking completeness.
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
              const hasPeakEvidence =
                activeRepMaxDegRef.current !== null && activeRepMinDegRef.current !== null;
              const peakOver =
                permittedRomMaxDeg !== null &&
                activeRepMaxDegRef.current !== null &&
                activeRepMaxDegRef.current > permittedRomMaxDeg;
              const peakUnder =
                permittedRomMinDeg !== null &&
                activeRepMinDegRef.current !== null &&
                activeRepMinDegRef.current < permittedRomMinDeg;
              const hasKnownBounds = permittedRomMinDeg !== null && permittedRomMaxDeg !== null;
              const repWithinPlan =
                hasKnownBounds &&
                hasPeakEvidence &&
                nextSnap.lastRepCompliant === true &&
                !peakOver &&
                !peakUnder;

              repEventsRef.current.push({
                rep_index: nextSnap.repCount,
                started_ms: activeRepStartMsRef.current,
                ended_ms: relMs,
                peak_flexion_deg: activeRepMaxDegRef.current,
                peak_extension_deg: activeRepMinDegRef.current,
                within_clinician_rom: repWithinPlan,
              });
              activeRepStartMsRef.current = relMs;
              activeRepMinDegRef.current = null;
              activeRepMaxDegRef.current = null;
            }

            if (seq.timestampsMs.length >= sequenceFrameLimit) {
              limitReached = true;
            }
          }

          const tRender0 = performance.now();
          if (canvas) {
            drawOverlay(
              canvas,
              activeVideo,
              frameEval.overlayPoints,
              frameEval.valid,
              nextSnap.calibratedAngleDeg,
            );
          }
          const renderMs = Number((performance.now() - tRender0).toFixed(2));
          const doneNowMs = performance.now();
          const processingFps = pushTimestampComputeFps(
            processingFrameTimesRef.current,
            doneNowMs,
            15,
          );
          perfRef.current = {
            ...perfRef.current,
            delegate: bundle.delegate,
            processingFps,
            handDetectMs,
            poseDetectMs,
            renderMs,
          };

          if (
            nextSnap.instruction.priority === "completion" &&
            permittedRomMinDeg !== null &&
            permittedRomMaxDeg !== null
          ) {
            recordingStatusRef.current = "paused_manual";
            setRecordingStatus("paused_manual");
            setTargetReached(true);
            setSnapshot(nextSnap);
            setJointStatus(frameEval.jointStatus ?? null);
            setCapturedFrameCount(seq.timestampsMs.length);
            releaseMediaAndLoop();
            return;
          }

          if (limitReached) {
            recordingStatusRef.current = "paused_limit_reached";
            setRecordingStatus("paused_limit_reached");
            setStoppedEarly(true);
            setSnapshot(nextSnap);
            setJointStatus(frameEval.jointStatus ?? null);
            setCapturedFrameCount(seq.timestampsMs.length);
            setPerfTelemetry({ ...perfRef.current });
            releaseMediaAndLoop();
            return;
          }

          syncUiIfNeeded(
            nextSnap,
            prevSnap,
            doneNowMs,
            frameEval.jointStatus ?? null,
            seq.timestampsMs.length,
          );
        } finally {
          inFlightRef.current = false;
        }
      }

      if (isRunningRef.current) {
        rafIdRef.current = requestAnimationFrame(stepFrame);
      }
    };

    rafIdRef.current = requestAnimationFrame(stepFrame);
  }, [
    permittedRomMaxDeg,
    permittedRomMinDeg,
    releaseMediaAndLoop,
    sequenceFrameLimit,
    syncUiIfNeeded,
  ]);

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
    lastSourceKindRef.current = "webcam";

    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      setSourceError("Browser camera access (navigator.mediaDevices.getUserMedia) is unavailable.");
      return;
    }

    try {
      await ensureLandmarkers();
      const stream = await navigator.mediaDevices.getUserMedia({
        video: {
          facingMode: "user",
          width: { ideal: 640 },
          height: { ideal: 480 },
          frameRate: { ideal: 30, max: 30 },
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
      setStoppedEarly(false);
      setJointStatus(null);
      rebuildTracker();
      const calSnap = trackerRef.current.startCalibration();
      recordingStatusRef.current = "setup_calibrating";
      setRecordingStatus("setup_calibrating");
      setSnapshot(calSnap);
      setSourceMode("webcam");
      isRunningRef.current = true;
      runTrackingLoop();
    } catch (err) {
      releaseMediaAndLoop();
      recordingStatusRef.current = "idle";
      setRecordingStatus("idle");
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
    lastSourceKindRef.current = "video_replay";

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
      setStoppedEarly(false);
      setJointStatus(null);
      rebuildTracker();
      const calSnap = trackerRef.current.startCalibration();
      recordingStatusRef.current = "setup_calibrating";
      setRecordingStatus("setup_calibrating");
      setSnapshot(calSnap);
      setSourceMode("video_replay");
      isRunningRef.current = true;
      runTrackingLoop();
    } catch (err) {
      releaseMediaAndLoop();
      recordingStatusRef.current = "idle";
      setRecordingStatus("idle");
      const detail = err instanceof Error ? err.message : "Unable to load recorded video file.";
      setSourceError(detail);
    }
  };

  const handleRecalibrate = () => {
    resetRecordedBuffers();
    setStoppedEarly(false);
    setJointStatus(null);
    rebuildTracker();
    const snap = trackerRef.current.startCalibration();
    recordingStatusRef.current = "setup_calibrating";
    setRecordingStatus("setup_calibrating");
    setSnapshot(snap);
  };

  const handleRestartRecording = () => {
    resetRecordedBuffers();
    setStoppedEarly(false);
    setSaveError(null);
    setJointStatus(null);
    rebuildTracker();
    if (lastSourceKindRef.current === "webcam") {
      void handleStartWebcam();
      return;
    }
    recordingStatusRef.current = "idle";
    setRecordingStatus("idle");
  };

  const saveSessionMutation = useMutation({
    mutationFn: async (forceIncomplete: boolean) => {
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
      const inputSource =
        lastSourceKindRef.current === "video_replay" ? "recorded_replay" : "live_webcam";
      const isStoppedEarly =
        forceIncomplete ||
        stoppedEarly ||
        recordingStatusRef.current === "paused_limit_reached" ||
        recordingStatusRef.current === "paused_manual";

      if (seq.timestampsMs.length === 0 && !isStoppedEarly) {
        throw new Error(
          "No landmark frames recorded yet. Complete setup calibration or mark 'Stopped early' to log a pain/stop check-in.",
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
        stopped_early: isStoppedEarly,
        stop_reason: isStoppedEarly
          ? painNotes.trim() ||
            (recordingStatusRef.current === "paused_limit_reached"
              ? `Recording buffer limit (${sequenceFrameLimit} frames) reached; saved incomplete session`
              : recordingStatusRef.current === "paused_manual"
                ? "Patient paused tracking early; saved incomplete session"
                : "Patient stopped session early")
          : null,
        rep_events: repEventsRef.current,
      });

      return analyzeExerciseSession(created.id);
    },
    onSuccess: (completed) => {
      setSaveError(null);
      setSavedSession(completed);
      releaseMediaAndLoop();
      recordingStatusRef.current = "idle";
      setRecordingStatus("idle");
      void queryClient.invalidateQueries({ queryKey: ["case-trend", completed.case_id] });
      void queryClient.invalidateQueries({ queryKey: ["case-sessions", completed.case_id] });
      void queryClient.invalidateQueries({ queryKey: ["case-flags", completed.case_id] });
      void queryClient.invalidateQueries({ queryKey: ["today-exercises"] });
    },
    onError: (err) => {
      setSaveError(formatPatientErrorMessage(err, "Failed to save exercise session."));
    },
  });

  const handlePauseTracking = () => {
    if (sourceMode === "idle") {
      return;
    }
    releaseMediaAndLoop();
    const hasCapturedFrames = recordedSequenceRef.current.timestampsMs.length > 0;
    recordingStatusRef.current = "paused_manual";
    setRecordingStatus("paused_manual");
    if (hasCapturedFrames) {
      setStoppedEarly(true);
    }
  };

  const handleStop = () => {
    releaseMediaAndLoop();
    resetRecordedBuffers();
    recordingStatusRef.current = "idle";
    setRecordingStatus("idle");
    setJointStatus(null);
    rebuildTracker();
  };

  const prioritizedInstruction: PrioritizedInstruction = (() => {
    if (targetReached) {
      return {
        priority: "completion",
        severity: "success",
        title: "Exercise target complete",
        detail:
          "Tracking paused at your repetition target. Review symptoms and save the session below.",
      };
    }
    if (recordingStatus === "paused_limit_reached") {
      return {
        priority: "stop_pause_rom",
        severity: "warning",
        title: "Tracking paused — buffer limit reached",
        detail: `Captured ${capturedFrameCount}/${sequenceFrameLimit} active frames. Save this incomplete session or restart recording.`,
      };
    }
    if (recordingStatus === "paused_manual") {
      return {
        priority: "stop_pause_rom",
        severity: "warning",
        title: "Tracking paused",
        detail:
          capturedFrameCount > 0
            ? `Preserved ${capturedFrameCount} captured frames (${snapshot.repCount} detected cycles; ${snapshot.compliantRepCount} within plan). Save as an incomplete session or discard and restart.`
            : "Camera paused before active frames were captured. Start webcam or restart recording when ready.",
      };
    }
    return snapshot.instruction;
  })();

  const instructionCardStyle = (severity: PrioritizedInstruction["severity"]): string => {
    switch (severity) {
      case "danger":
        return "border-rose-300 bg-rose-50 text-rose-950";
      case "warning":
        return "border-amber-300 bg-amber-50 text-amber-950";
      case "success":
        return "border-emerald-300 bg-emerald-50 text-emerald-950";
      case "info":
        return "border-teal-300 bg-teal-50/70 text-teal-950";
      default:
        return "border-slate-200 bg-slate-50 text-slate-900";
    }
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
      className="space-y-4 rounded-lg border border-slate-200 bg-white p-5 shadow-sm"
    >
      {targetReached && (
        <div
          role="status"
          aria-live="polite"
          className="rounded-xl border-2 border-teal-600 bg-teal-50 p-5 text-teal-950"
        >
          <h3 className="text-xl font-semibold">
            Exercise target complete: {snapshot.compliantRepCount}/{targetTotalReps}
          </h3>
          <p className="mt-2">
            Tracking paused. Review your pain score and select Complete &amp; Save Session below.
            Your session has not been saved yet.
          </p>
        </div>
      )}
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
                ? "border-teal-600 bg-teal-50 text-teal-900"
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
            className="rounded-lg bg-teal-700 px-3 py-2 text-xs font-semibold text-white hover:bg-teal-800 disabled:opacity-50"
          >
            {modelStatus === "loading" ? "Loading Models..." : "Start Webcam"}
          </button>
          <button
            type="button"
            onClick={handlePauseTracking}
            disabled={sourceMode === "idle"}
            className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs font-semibold text-amber-900 hover:bg-amber-100 disabled:opacity-50"
          >
            Pause Tracking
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

      {/* Video + Canvas Viewport Side-by-Side with Visual Placement Guide & Live Joint Status */}
      <div className="grid items-start gap-4 md:grid-cols-12">
        <div className="space-y-3 md:col-span-7">
          <div className="relative overflow-hidden rounded-xl border border-slate-300 bg-slate-950">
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
            {sourceMode === "idle" &&
              recordingStatus !== "paused_limit_reached" &&
              recordingStatus !== "paused_manual" && (
                <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center p-4 text-center text-xs text-slate-200">
                  <p className="font-semibold">Side-On Camera Setup Required</p>
                  <p className="mt-1 max-w-md text-slate-300">
                    Place your elbow, forearm, wrist, and knuckles across the frame in side-on
                    profile. Check the framing guide beside this preview before calibrating.
                  </p>
                </div>
              )}
          </div>

          <div
            data-testid="tracker-priority-instruction"
            role={prioritizedInstruction.severity === "danger" ? "alert" : "status"}
            aria-live={prioritizedInstruction.severity === "danger" ? "assertive" : "polite"}
            className={`rounded-lg border p-3.5 ${instructionCardStyle(prioritizedInstruction.severity)}`}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <InstructionStatusIcon severity={prioritizedInstruction.severity} />
                <span className="text-sm font-semibold">{prioritizedInstruction.title}</span>
              </div>
              <div className="flex items-center gap-1.5">
                <span className="rounded bg-white/80 px-2 py-0.5 font-mono text-[11px] font-medium text-slate-700">
                  {recordingStatus === "setup_calibrating"
                    ? `calibrating (${snapshot.calibrationProgress}/${snapshot.calibrationTargetFrames})`
                    : recordingStatus === "recording"
                      ? "recording"
                      : recordingStatus === "paused_manual"
                        ? "paused"
                        : recordingStatus === "paused_limit_reached"
                          ? "paused (limit)"
                          : "idle"}
                </span>
                <span
                  className={`rounded-full border px-2 py-0.5 font-mono text-[11px] font-semibold ${stateBadgeStyle(snapshot.state)}`}
                >
                  {snapshot.state}
                </span>
              </div>
            </div>
            <p className="mt-1.5 pl-7 text-xs leading-relaxed">{prioritizedInstruction.detail}</p>
          </div>
        </div>

        {/* Visual Placement Guide & Live Joint Indicators Beside Preview */}
        <div className="space-y-3 md:col-span-5">
          <div
            data-testid="framing-guidance-panel"
            className="space-y-3 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs"
          >
            <div>
              <h4 className="font-semibold text-slate-900">
                Required Elbow–Forearm–Wrist–Hand Placement
              </h4>
              <p className="mt-0.5 text-[11px] text-slate-600">
                Keep all 4 segments inside the box sideways to the camera; all 5 indicators must be
                green to calibrate.
              </p>
              <svg
                viewBox="0 0 260 112"
                role="img"
                aria-label="Visual placement guide showing elbow, forearm, wrist, and hand side-on inside the camera box"
                className="mt-2 w-full rounded border border-slate-300 bg-slate-950"
              >
                <rect
                  x="8"
                  y="8"
                  width="244"
                  height="96"
                  rx="6"
                  fill="none"
                  stroke="#334155"
                  strokeDasharray="4 3"
                />
                <text x="16" y="22" fill="#94a3b8" fontSize="9">
                  Keep entire arm inside camera box (side-on, ~45-90 cm)
                </text>
                {/* Forearm: Elbow -> Pose Wrist */}
                <line
                  x1="44"
                  y1="62"
                  x2="152"
                  y2="62"
                  stroke="#38bdf8"
                  strokeWidth="7"
                  strokeLinecap="round"
                />
                {/* Hand: Hand Wrist -> Knuckles */}
                <line
                  x1="152"
                  y1="62"
                  x2="216"
                  y2="46"
                  stroke="#34d399"
                  strokeWidth="7"
                  strokeLinecap="round"
                />
                <circle cx="44" cy="62" r="7" fill="#0284c7" />
                <circle cx="152" cy="62" r="7" fill="#10b981" />
                <circle cx="216" cy="46" r="7" fill="#059669" />
                <text x="28" y="84" fill="#bae6fd" fontSize="9.5" fontWeight="600">
                  Elbow
                </text>
                <text x="82" y="52" fill="#7dd3fc" fontSize="8.5">
                  Forearm horizontal
                </text>
                <text x="138" y="84" fill="#a7f3d0" fontSize="9.5" fontWeight="600">
                  Wrist
                </text>
                <text
                  x="242"
                  y="84"
                  textAnchor="end"
                  fill="#6ee7b7"
                  fontSize="9.5"
                  fontWeight="600"
                >
                  Hand/Knuckles
                </text>
              </svg>
            </div>

            <div>
              <h5 className="font-semibold text-slate-900">
                Live Joint Visibility &amp; Alignment
              </h5>
              <ul className="mt-1.5 space-y-1">
                {[
                  jointStatusBadge("Elbow (Pose)", jointStatus?.elbow ?? "unknown"),
                  jointStatusBadge("Wrist (Pose)", jointStatus?.poseWrist ?? "unknown"),
                  jointStatusBadge("Hand & Knuckles", jointStatus?.handLandmarks ?? "unknown"),
                  jointStatusBadge("Wrist Alignment", jointStatus?.wristAlignment ?? "unknown"),
                  jointStatusBadge("Forearm Profile", jointStatus?.forearmProfile ?? "unknown"),
                ].map((item) => (
                  <li
                    key={item.label}
                    className={`flex items-center justify-between gap-2 rounded border px-2.5 py-1.5 ${item.className}`}
                  >
                    <span className="inline-flex items-center gap-1.5 font-medium">
                      <JointBadgeIcon kind={item.iconKind} />
                      {item.label}
                    </span>
                    <span className="font-mono text-[11px] font-semibold">{item.text}</span>
                  </li>
                ))}
              </ul>
            </div>
          </div>

          {(recordingStatus === "recording" ||
            recordingStatus === "paused_manual" ||
            recordingStatus === "paused_limit_reached") && (
            <>
              <div className="grid grid-cols-2 gap-2.5">
                <div className="rounded-lg border border-slate-200 bg-white p-3">
                  <p className="text-xs font-medium text-slate-600">
                    {permittedRomMinDeg === null && permittedRomMaxDeg === null
                      ? "Detected Cycles (ROM Limits Unknown)"
                      : "Plan-Compliant Reps"}
                  </p>
                  <p
                    data-testid="compliant-rep-count"
                    className="mt-1 font-mono text-2xl font-bold text-slate-900"
                  >
                    {permittedRomMinDeg === null && permittedRomMaxDeg === null
                      ? snapshot.repCount
                      : snapshot.compliantRepCount}
                    {targetTotalReps !== null && (
                      <span className="text-sm font-normal text-slate-500">
                        {" "}
                        / {targetTotalReps}
                      </span>
                    )}
                  </p>
                  <p
                    className="mt-1 text-[11px] text-slate-600"
                    data-testid="total-detected-cycles"
                  >
                    Total detected cycles:{" "}
                    <span className="font-mono font-semibold">{snapshot.repCount}</span>
                    {permittedRomMinDeg === null && permittedRomMaxDeg === null && (
                      <span className="ml-1.5 inline-flex items-center rounded bg-amber-100 px-1.5 py-0.5 font-semibold text-amber-900">
                        unverified (ROM bounds not recorded)
                      </span>
                    )}
                    {snapshot.outOfRangeRepCount > 0 && (
                      <span className="ml-1.5 inline-flex items-center gap-1 rounded bg-rose-100 px-1.5 py-0.5 font-semibold text-rose-900">
                        {snapshot.outOfRangeRepCount} out of range
                      </span>
                    )}
                  </p>
                </div>
                <div
                  className={`rounded-lg border p-3 ${
                    snapshot.exceedsClinicianRom
                      ? "border-rose-300 bg-rose-50"
                      : "border-slate-200 bg-white"
                  }`}
                >
                  <p className="text-xs font-medium text-slate-600">Calibrated Angle</p>
                  <p
                    className={`mt-1 font-mono text-2xl font-bold ${
                      snapshot.exceedsClinicianRom ? "text-rose-900" : "text-slate-900"
                    }`}
                  >
                    {snapshot.calibratedAngleDeg !== null
                      ? `${snapshot.calibratedAngleDeg.toFixed(1)}°`
                      : "--"}
                  </p>
                  <p className="mt-1 text-[11px] text-slate-600">
                    Allowed:{" "}
                    {permittedRomMinDeg !== null || permittedRomMaxDeg !== null
                      ? `${permittedRomMinDeg ?? "unknown"}° to ${permittedRomMaxDeg ?? "unknown"}°`
                      : "Unknown (not specified in prescription)"}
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
                  <span className="font-semibold text-slate-900">Cycle Thresholds:</span> +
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
            </>
          )}
        </div>
      </div>

      {debugMode && (
        <div
          data-testid="tracker-debug-panel"
          className="rounded-lg border border-teal-300 bg-teal-50 p-3 font-mono text-xs text-teal-950"
        >
          <p className="font-semibold">Debug Telemetry (?debug=1)</p>
          <ul className="mt-1.5 grid grid-cols-2 gap-x-4 gap-y-0.5 sm:grid-cols-4">
            <li>raw_angle: {snapshot.rawAngleDeg ?? "null"}°</li>
            <li>smoothed_angle: {snapshot.smoothedAngleDeg ?? "null"}°</li>
            <li>calibrated_angle: {snapshot.calibratedAngleDeg ?? "null"}°</li>
            <li>state: {snapshot.state}</li>
            <li>recording_status: {recordingStatus}</li>
            <li>
              captured_frames: {capturedFrameCount}/{sequenceFrameLimit}
            </li>
            <li>
              visibility:{" "}
              {snapshot.poseVisibility !== null ? snapshot.poseVisibility.toFixed(2) : "null"}
            </li>
            <li>fps: {snapshot.fps}</li>
            <li>camera_fps: {perfTelemetry.cameraFps}</li>
            <li>processing_fps: {perfTelemetry.processingFps}</li>
            <li>delegate: {perfTelemetry.delegate}</li>
            <li>hand_detect_ms: {perfTelemetry.handDetectMs ?? "null"}</li>
            <li>pose_detect_ms: {perfTelemetry.poseDetectMs ?? "null"}</li>
            <li>render_ms: {perfTelemetry.renderMs ?? "null"}</li>
            <li>dropped_stale_frames: {perfTelemetry.droppedStaleFrames}</li>
            <li>quality_issue: {snapshot.qualityIssue ?? "none"}</li>
          </ul>
        </div>
      )}

      {(recordingStatus === "paused_limit_reached" || recordingStatus === "paused_manual") && (
        <div
          role="alert"
          data-testid={
            recordingStatus === "paused_limit_reached"
              ? "buffer-limit-banner"
              : "manual-pause-banner"
          }
          className="space-y-2 rounded-lg border border-amber-400 bg-amber-50 p-4 text-xs text-amber-950"
        >
          <p className="font-semibold">
            {recordingStatus === "paused_limit_reached"
              ? `Recording paused at maximum sequence buffer limit (${capturedFrameCount} / ${sequenceFrameLimit} active frames).`
              : `Tracking paused (${capturedFrameCount} captured frames · ${snapshot.repCount} detected cycles · ${snapshot.compliantRepCount} within plan).`}
          </p>
          <p>
            Tracking has stopped cleanly so recorded landmarks and repetition flags are preserved.
            Save the {snapshot.repCount} detected cycle(s) as an incomplete session or restart a
            fresh recording.
          </p>
          <div className="flex flex-wrap gap-2">
            {caseId && planId && planExerciseId && !isNonClinicalHarness && (
              <button
                type="button"
                disabled={saveSessionMutation.isPending}
                onClick={() => saveSessionMutation.mutate(true)}
                className="rounded-lg bg-amber-800 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-900 disabled:opacity-50"
              >
                {saveSessionMutation.isPending
                  ? "Saving Incomplete Session..."
                  : "Save as Incomplete Session"}
              </button>
            )}
            <button
              type="button"
              onClick={handleRestartRecording}
              className="rounded-lg border border-amber-700 bg-white px-3 py-1.5 text-xs font-semibold text-amber-950 hover:bg-amber-100"
            >
              Restart Recording
            </button>
          </div>
        </div>
      )}

      {caseId && planId && planExerciseId && !isNonClinicalHarness && (
        <div className="space-y-3 rounded-lg border border-slate-200 bg-slate-50 p-4 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h4 className="text-sm font-semibold text-slate-900">
              Complete &amp; Save Session (Landmarks Only — No Raw Video Saved)
            </h4>
            <span className="text-slate-600">
              Captured frames: {capturedFrameCount} / {sequenceFrameLimit}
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
              onClick={() => saveSessionMutation.mutate(false)}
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
              Session saved ({savedSession.compliant_reps ?? savedSession.completed_reps}/
              {savedSession.prescribed_reps} reps within plan · {savedSession.completed_reps} total
              detected
              {(savedSession.out_of_range_reps ?? 0) > 0 &&
                ` · ${savedSession.out_of_range_reps} out of range`}
              {(savedSession.unverified_reps ?? 0) > 0 &&
                ` · ${savedSession.unverified_reps} unverified`}{" "}
              · {Math.round((savedSession.tracking_completeness_ratio ?? 0) * 100)}% completeness ·
              flags raised: {savedSession.flags.length}).{" "}
              <Link to="/progress" className="font-semibold text-teal-800 underline">
                Open Functional Progress Dashboard
              </Link>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
