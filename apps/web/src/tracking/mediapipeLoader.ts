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
  close: () => void;
}

async function resolveReachableAsset(localPath: string, fallbackUrl: string): Promise<string> {
  try {
    const res = await fetch(localPath, { method: "HEAD" });
    if (res.ok) {
      return localPath;
    }
  } catch {
    // Fall through to remote official model URL if local asset is not present.
  }
  return fallbackUrl;
}

export async function createWristLandmarkers(): Promise<WristLandmarkerBundle> {
  const vision = await FilesetResolver.forVisionTasks(LOCAL_WASM_PATH);
  const [handModelPath, poseModelPath] = await Promise.all([
    resolveReachableAsset(LOCAL_HAND_MODEL_PATH, CDN_HAND_MODEL_URL),
    resolveReachableAsset(LOCAL_POSE_MODEL_PATH, CDN_POSE_MODEL_URL),
  ]);

  const [handLandmarker, poseLandmarker] = await Promise.all([
    HandLandmarker.createFromOptions(vision, {
      baseOptions: {
        modelAssetPath: handModelPath,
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
      },
      runningMode: "VIDEO",
      numPoses: 1,
      minPoseDetectionConfidence: 0.5,
      minPosePresenceConfidence: 0.5,
      minTrackingConfidence: 0.5,
    }),
  ]);

  return {
    handLandmarker,
    poseLandmarker,
    close: () => {
      handLandmarker.close();
      poseLandmarker.close();
    },
  };
}
