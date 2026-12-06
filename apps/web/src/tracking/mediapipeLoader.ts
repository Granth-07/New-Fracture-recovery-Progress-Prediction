import { FilesetResolver, HandLandmarker, PoseLandmarker } from "@mediapipe/tasks-vision";

const LOCAL_WASM_PATH = "/mediapipe/wasm";
const LOCAL_HAND_MODEL_PATH = "/mediapipe/models/hand_landmarker.task";
const LOCAL_POSE_MODEL_PATH = "/mediapipe/models/pose_landmarker_lite.task";

const CDN_HAND_MODEL_URL =
  "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task";
const CDN_POSE_MODEL_URL =
  "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task";

export interface WristLandmarkerBundle {
  handLandmarker: HandLandmarker;
  poseLandmarker: PoseLandmarker;
  delegate: "GPU" | "CPU";
  close: () => void;
}

const resolvedAssetCache = new Map<string, string>();

async function resolveReachableAsset(localPath: string, fallbackUrl: string): Promise<string> {
  const cached = resolvedAssetCache.get(localPath);
  if (cached) {
    return cached;
  }
  try {
    const res = await fetch(localPath, { method: "HEAD" });
    if (res.ok) {
      resolvedAssetCache.set(localPath, localPath);
      return localPath;
    }
  } catch {
    // Fall through to remote official model URL if local asset is not present.
  }
  resolvedAssetCache.set(localPath, fallbackUrl);
  return fallbackUrl;
}

async function createLandmarkersWithDelegate(
  vision: Awaited<ReturnType<typeof FilesetResolver.forVisionTasks>>,
  handModelPath: string,
  poseModelPath: string,
  delegate: "GPU" | "CPU",
): Promise<WristLandmarkerBundle> {
  let handLandmarker: HandLandmarker | null = null;
  let poseLandmarker: PoseLandmarker | null = null;
  try {
    const settled = await Promise.allSettled([
      HandLandmarker.createFromOptions(vision, {
        baseOptions: {
          modelAssetPath: handModelPath,
          delegate,
        },
        runningMode: "VIDEO",
        numHands: 2,
        minHandDetectionConfidence: 0.5,
        minHandPresenceConfidence: 0.5,
        minTrackingConfidence: 0.5,
      }),
      PoseLandmarker.createFromOptions(vision, {
        baseOptions: {
          modelAssetPath: poseModelPath,
          delegate,
        },
        runningMode: "VIDEO",
        numPoses: 1,
        minPoseDetectionConfidence: 0.5,
        minPosePresenceConfidence: 0.5,
        minTrackingConfidence: 0.5,
      }),
    ]);

    if (settled[0].status === "fulfilled") {
      handLandmarker = settled[0].value;
    }
    if (settled[1].status === "fulfilled") {
      poseLandmarker = settled[1].value;
    }

    if (!handLandmarker || !poseLandmarker) {
      handLandmarker?.close();
      poseLandmarker?.close();
      const reason =
        settled[0].status === "rejected"
          ? settled[0].reason
          : settled[1].status === "rejected"
            ? settled[1].reason
            : new Error("Failed to initialize MediaPipe landmarkers");
      throw reason;
    }

    return {
      handLandmarker,
      poseLandmarker,
      delegate,
      close: () => {
        handLandmarker?.close();
        poseLandmarker?.close();
      },
    };
  } catch (err) {
    handLandmarker?.close();
    poseLandmarker?.close();
    throw err;
  }
}

export async function createWristLandmarkers(): Promise<WristLandmarkerBundle> {
  const vision = await FilesetResolver.forVisionTasks(LOCAL_WASM_PATH);
  const [handModelPath, poseModelPath] = await Promise.all([
    resolveReachableAsset(LOCAL_HAND_MODEL_PATH, CDN_HAND_MODEL_URL),
    resolveReachableAsset(LOCAL_POSE_MODEL_PATH, CDN_POSE_MODEL_URL),
  ]);

  try {
    return await createLandmarkersWithDelegate(vision, handModelPath, poseModelPath, "GPU");
  } catch {
    return createLandmarkersWithDelegate(vision, handModelPath, poseModelPath, "CPU");
  }
}
