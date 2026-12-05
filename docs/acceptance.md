# Acceptance Tracking & Scientific Boundary Matrix

> **Prototype Disclaimer:** Software infrastructure across Phases 1–10 is implemented and hardened, while **clinical validation, wrist-specific X-ray validation, AI localization, real movement-model training, physical webcam human acceptance, and outcome forecasting remain explicitly unmet or blocked** as detailed below.

## 1. Software & Infrastructure Phase Status

| Phase | Implemented Engineering Scope | Engineering Gate | Unmet Scientific / Hardware / Operational Gate |
| --- | --- | --- | --- |
| **1. Foundation** | React/Vite/Tailwind 3.4.17, FastAPI, SQLite local dev, CORS/health | **PASS** | — |
| **2. Auth, Cases & Private Scans** | Argon2id, HttpOnly/CSRF cookies, clinician provisioning, private storage, deletion | **PASS** | — |
| **3. Dataset Audit** | Reproducible audit of `OrthoFrac-XR` (`1,493` images, `0` decode failures) | **PASS (Audit Complete)** | Dataset lacks patient IDs, wrist-only labels, views, follow-up dates, boxes |
| **4. X-Ray Baseline & Review** | Exploratory ResNet18 ONNX baseline, clinician review & manual annotation UI | **PASS (Software & UI)** | **Wrist-specific X-ray validation unmet** (`wrist_isolated=false`, `subject_independent=false`); **AI localization `unavailable`** |
| **5. Catalog & Versioned Plans** | Clinician-only approval/activation lifecycle (`draft -> approved -> active -> ...`) | **PASS** | Universal dosing/ROM limits intentionally omitted; clinician-supplied |
| **6. Browser Wrist Tracking** | Deterministic side-on calibration, EMA, hysteresis, dropout pause, replay, reproducible `setup:mediapipe` | **PASS (Synthetic & UI)** | **Physical live 10-rep human webcam acceptance test PENDING**; goniometer accuracy unvalidated |
| **7. Sessions & Progress Trends** | Bounded landmark uploads, TS/Python parity (`<0.5°`), 3-session baseline, review flags, authorized deletion | **PASS** | Functional ROM only (never bone union); `outcome_forecasting` **`unavailable`** |
| **8. Movement Research Models** | Protocol, extraction, subject-level splits, feature baseline, ST-GCN, BiLSTM, Transformer + ONNX export | **PASS (Synthetic Pipeline)** | **Real movement training BLOCKED** (no consented movement dataset `ml/data/raw/movement/manifest.csv`) |
| **9. Model Serving & Comparison** | Atomic claim, bounded timeout/lease recovery, `/models/comparison`, 4-layer honest UI | **PASS (Serving Infra)** | Live movement model weights **`unavailable`** until Phase 8 unblocks; forecasts **`unavailable`** |
| **10. Deployment & Hardening** | Pinned-digest Dockerfiles/Compose, non-root Nginx/API/worker, Celery+Redis, `backup.ps1`/`restore.ps1 -ConfirmDestructive` + `verify-storage-consistency`, `pip-audit`, local Git & clean-checkout build | **PASS (Local & Disposable Compose)** | Remote GitHub Actions runner execution and live `https://` mobile TLS validation pending repo push / host domain |

## 2. Explicit Status of Blocked / Unavailable Research Capabilities

| Capability | Current Repository Status | Reason & Requirement to Unblock |
| --- | --- | --- |
| **Movement sequence research models** (`ST-GCN`, `BiLSTM`, `Transformer`, feature baseline) | **BLOCKED (`movement_pipeline_status="blocked"`, `movement_serving_status="unavailable"`)** | Consented multi-subject wrist movement recordings (`ml/data/raw/movement/manifest.csv`) do not exist yet; X-ray data cannot train sequence models. |
| **Wrist-specific X-ray clinical validation** | **NOT ESTABLISHED (`wrist_isolated=false`, `subject_independent=false`)** | `OrthoFrac-XR` mixes 17 skeletal bone types without patient-level IDs or radiographic projection labels. Requires wrist-specific, patient-grouped external data. |
| **AI fracture localization (boxes / segmentation)** | **UNAVAILABLE (`localization_status="unavailable"`)** | Zero reviewed localization boxes/masks exist in `OrthoFrac-XR`. Only `clinician_entered` annotations are supported. |
| **Physical human live webcam 10-rep acceptance** | **PARTIAL / INCOMPLETE (NOT PASSED)** | Live `http://127.0.0.1:5173/exercises?debug=1` session observed (`v2` non-clinical test plan `4182e970-3652-4760-b1fb-2f3cc1a83152`): camera preview, calibration, `1 / 10` rep, ROM span (`-43.5 deg` to `32.0 deg`), and `paused_dropout` (`missing_pose_arm`) / `Reacquiring landmarks safely (1/5)...` verified live; **10/10 reps, stationary hold, `Save Completed Session`, and `/progress` persistence remain UNVERIFIED** (`0` DB sessions). Reference-angle accuracy vs. clinical goniometer remains a separate pending gate. |
| **Future outcome forecasting / healing stages** | **UNAVAILABLE (`outcome_forecasting="unavailable"`)** | Longitudinal patient follow-up labels and defined forecast horizons do not exist. |

## 3. Hardening Verification Summary

- **Backup & Restore:** Verified against an isolated disposable Compose stack (`-ProjectName fracture_backup_verify`) containing synthetic records, rejecting missing `-ConfirmDestructive`, incomplete manifests, and symlink/traversal archives pre-modification, followed by schema wipe, restoration, and `python -m app.cli verify-storage-consistency`.
- **Job Resilience:** Verified isolated subprocess ONNX timeout termination (Win32 Job Object / POSIX process-group kill returning in `0.360s` X-ray and `0.375s` movement on `0.3s` limits with verified dead child PIDs and clean subsequent jobs), claim-token/terminal-state protection against late writes, atomic claiming, concurrent duplicate-delivery protection, autonomous periodic `JobReconciler` stale/stranded recovery without API polling, and Celery broker-outage queuing, recovery re-dispatch, and bounded age expiration ([test_job_timeout_and_recovery.py](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/apps/api/tests/test_job_timeout_and_recovery.py), [test_phase10_deployment.py](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/apps/api/tests/test_phase10_deployment.py)).
- **Linux Docker Verification (`fracture_linux_job_verify`, disposable Compose stack):**
  - Isolated Linux timeout terminated subprocess tree (`pids=[51, 52]`) in `1.113s` on `0.4s` limit with zero surviving `/proc` processes (`alive=[]`, `ps_survivors=[]`) and `err=X-ray inference timed out after 0.4 seconds.`.
  - Subsequent queued real X-ray job (`ec0f850d-64e6-4943-b31e-e2bf2d5c2f95`) completed (`status=completed`, `label=uncertain`, `attempts=1`) through Nginx/API/Redis/Linux Celery worker.
  - Killed Linux Celery `worker` with `SIGKILL` during active `running` job (`crash-test-job-001`, `attempt_count=1`); after `docker compose up -d worker`, `JobReconciler` recovered and completed it autonomously with zero HTTP polling (`status=completed`, `attempts=2`).
  - Stopped `redis`; submitted job stayed `queued|Background broker unavailable: Error -2 connecting to redis:6379. Name or service not known.`; after `redis` restart and zero API polling, `JobReconciler` autonomously re-dispatched and completed (`b499750d-f6a1-4afe-91db-8f9fc5c04e85`, `status=completed`, `attempts=1`).
  - Verified concurrent duplicate delivery (`dup=(status=completed,attempts=1)`) and late-result protection (`stolen=(status=running,tok=newer-linux-claim)`, `term=(status=failed)`), followed by clean `down -v --remove-orphans`.
- **Security & Reproducibility:** Verified `pip check`, `pip-audit -r apps/api/requirements.lock.txt` (`0` vulnerabilities on `pillow==13.0.0`, `pytest==9.2.0`), reproducible WASM/model installation via `setup-mediapipe.mjs`, `.env.compose.example` tracking with secrets excluded in `.gitignore`, and clean-checkout container build.

## 4. Real Webcam Physical Acceptance Log (Partial Observation — Not Yet Passed)

- **Prepared Environment & Test Scope (Non-Clinical Test Plan Only):** Local acceptance test case `Webcam Acceptance Test Case (Right Wrist)` (`case_id=636e7391-361c-48e8-a7c1-78a1798538f5`), patient `webcam.test.patient@test.local`, clinician-approved active plan `4182e970-3652-4760-b1fb-2f3cc1a83152` (`v2`, `effective_start_date=2026-12-04` to `2027-01-04`, `wrist_flexion_extension`, `1 set x 10 reps`, permitted range `[-45 deg, +45 deg]`, superseding `v1` which had local-IST vs UTC date mismatch). **Not a clinical prescription; do not direct an injured person beyond clinician-approved restrictions.**
- **Reference-Angle Accuracy Gate:** Reference goniometer accuracy validation remains **PENDING / SEPARATE GATE** (software checks verify logic and parity, not anatomical goniometric accuracy).

### Evidence Breakdown (`http://127.0.0.1:5173/exercises?debug=1`, `VITE_API_BASE_URL=http://127.0.0.1:8000`, `apps/api/fracture_rehab.db`)

- **Agent-Observed Behavior:**
  - Verified no competing local listeners or Docker containers (`8000`/`5173`/`8080`/`18089`); verified single SQLite DB at `apps/api/fracture_rehab.db` and `POST /api/v1/auth/login -> 200`, `GET /api/v1/today-exercises -> 200`, `GET /api/v1/exercises -> 200`.
  - Verified live MediaPipe WASM/model loading (`GET /mediapipe/wasm/vision_wasm_internal.{js,wasm} -> 200`, `GET /mediapipe/models/{hand_landmarker,pose_landmarker_lite}.task -> 200`; preflight `HEAD` probes logged `200`/`net::ERR_ABORTED` before `GET -> 200` fallback succeeded; console logged only `"INFO: Created TensorFlow Lite XNNPACK delegate for CPU."`, zero JS/API errors).
  - Observed live webcam preview (`756x425.25` video, `1280x720` canvas), neutral calibration completion (`calibrating` -> active tracking), measured ROM span `-43.5 deg to 32.0 deg`, `Completed Reps: 1 / 10`, `smoothed_angle` updates (`-0.69 deg`, `-26.22 deg`, `-12.64 deg`), `fps` `1.0`–`10.7`, `paused_dropout` (`missing_pose_arm` when elbow sat below frame edge), `Reacquiring landmarks safely (1/5)...`, and capture buffer hitting `7200` frames during idle wait.
- **User-Reported Behavior:** No specific `?debug=1` measurements or completion observations reported by the user in chat.
- **Persisted Session Results:** `0` rows in `exercise_sessions` (`apps/api/fracture_rehab.db`); `0` `POST /api/v1/sessions` calls in `work/logs/api-dev.stdout.log`.
- **Unverified Checks:** Full `10 / 10` deliberate repetitions, 5-second post-rep-10 stationary hold, full reacquisition test after 10 reps, `Save Completed Session` API request/response, persisted `exercise_sessions` DB row, and `/progress` display.

| Check | Status | Observed Evidence & Notes |
| --- | --- | --- |
| Camera permission & preview | **OBSERVED (PASS)** | Live mirrored `<video>` stream active with `Start Webcam` disabled / `Stop Tracking` enabled; zero JS/API errors |
| Hand & forearm landmark visibility | **PARTIAL (`missing_pose_arm` frequent)** | Landmarks acquired intermittently (`1` rep + `-43.5 deg to 32.0 deg` span), but seated close-up framing left elbow below bottom edge (`missing_pose_arm`) |
| Stable neutral calibration | **OBSERVED** | Transitioned past `calibrating` (`0/25`) into active rep/ROM tracking |
| 10 deliberate flexion/extension reps counted as 10 | **UNVERIFIED (`1 / 10` only)** | Stopped at `1 / 10` (`Captured frames: 7200`); reps 2–10 not performed before session ended |
| No extra counts during stationary hold | **UNVERIFIED** | 5-second stationary hold after 10 reps not executed |
| Counting pauses when hand leaves frame | **OBSERVED** | Entered `state=paused_dropout` (`Counting paused until landmarks reacquire.`) with zero false counts |
| Safe reacquisition without extra rep | **PARTIAL** | Observed `Reacquiring landmarks safely (1/5)...` without incrementing count; full post-dropout cycle unverified |
| Session saves & appears on Progress | **UNVERIFIED** | `Save Completed Session` not triggered; `0` DB rows in `exercise_sessions`; `/progress` not tested for saved run |
