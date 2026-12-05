import crypto from "node:crypto";
import fs from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const webRoot = path.resolve(__dirname, "..");
const wasmSrcDir = path.join(webRoot, "node_modules", "@mediapipe", "tasks-vision", "wasm");
const wasmDestDir = path.join(webRoot, "public", "mediapipe", "wasm");
const modelsDestDir = path.join(webRoot, "public", "mediapipe", "models");

const MODELS = [
  {
    filename: "hand_landmarker.task",
    sha256: "fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1",
    url: "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task",
  },
  {
    filename: "pose_landmarker_lite.task",
    sha256: "59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a",
    url: "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task",
  },
];

async function sha256File(filePath) {
  const bytes = await fs.readFile(filePath);
  return crypto.createHash("sha256").update(bytes).digest("hex");
}

async function ensureWasmAssets() {
  await fs.mkdir(wasmDestDir, { recursive: true });
  const entries = await fs.readdir(wasmSrcDir);
  if (entries.length === 0) {
    throw new Error(`No MediaPipe WASM files found in ${wasmSrcDir}. Run npm ci first.`);
  }
  for (const name of entries) {
    const src = path.join(wasmSrcDir, name);
    const stat = await fs.stat(src);
    if (stat.isFile()) {
      await fs.copyFile(src, path.join(wasmDestDir, name));
    }
  }
  console.log(`Copied ${entries.length} MediaPipe WASM asset(s) to public/mediapipe/wasm.`);
}

async function ensureModelFiles() {
  await fs.mkdir(modelsDestDir, { recursive: true });
  for (const model of MODELS) {
    const target = path.join(modelsDestDir, model.filename);
    let valid = false;
    try {
      const existingHash = await sha256File(target);
      valid = existingHash === model.sha256;
    } catch {
      valid = false;
    }
    if (valid) {
      console.log(`Verified cached MediaPipe model ${model.filename} (sha256 ok).`);
      continue;
    }

    console.log(`Downloading MediaPipe model ${model.filename} from ${model.url} ...`);
    const response = await fetch(model.url);
    if (!response.ok) {
      throw new Error(`Failed downloading ${model.url}: HTTP ${response.status}`);
    }
    const arrayBuffer = await response.arrayBuffer();
    const bytes = Buffer.from(arrayBuffer);
    const actualHash = crypto.createHash("sha256").update(bytes).digest("hex");
    if (actualHash !== model.sha256) {
      throw new Error(
        `SHA-256 mismatch for ${model.filename}: expected ${model.sha256}, got ${actualHash}`,
      );
    }
    await fs.writeFile(target, bytes);
    console.log(`Saved and verified ${model.filename} (${bytes.length} bytes).`);
  }
}

await ensureWasmAssets();
if (!process.argv.includes("--wasm-only")) {
  await ensureModelFiles();
}
