# Acceptance Tracking & Scientific Boundary Matrix

> **Prototype Disclaimer:** Software infrastructure across Phases 1–10 is implemented and hardened, while **clinical validation, wrist-specific X-ray validation, AI localization, real movement-model training, physical webcam human acceptance, and outcome forecasting remain explicitly unmet or blocked** as detailed below.

## 1. Software & Infrastructure Phase Status

| Phase | Implemented Engineering Scope | Engineering Gate | Unmet Scientific / Hardware / Operational Gate |
| --- | --- | --- | --- |
| **1. Foundation** | React/Vite/Tailwind 3.4.17, FastAPI, SQLite local dev, CORS/health | **PASS** | — |
| **2. Auth, Cases & Private Scans** | Argon2id, HttpOnly/CSRF cookies, clinician provisioning, private storage, deletion | **PASS** | — |
| **3. Dataset Audit** | Reproducible audit of `OrthoFrac-XR` (`1,493` images, `0` decode failures) | **PASS (Audit Complete)** | Dataset lacks patient IDs, wrist-only labels, views, follow-up dates, boxes |
| **4. X-Ray Baseline & Review** | Exploratory ResNet18 ONNX baseline, clinician review & manual annotation UI | **PASS (Software & UI)** | **Wrist-specific X-ray validation unmet** (`wrist_isolated=false`, `subject_independent=false`); **AI localization `unavailable`** |
| **5. Catalog & Patient-First Prescriptions / Plans** | Prescription upload (`.pdf`/`.jpg`/`.png`/`.txt` private storage, `pypdf` local extraction with source references), manual entry, editable review, deterministic catalog mapping (`wrist_catalog_map_v1`), `needs_clarification` / `ready_from_prescription` states, plus preserved legacy clinician-approved lifecycle | **PASS** | Universal dosing/ROM limits intentionally omitted; unknown ROM bounds remain `unknown` (`unverified` rep status); patient-reported instructions never masquerade as clinician verification |
| **6. Browser Wrist Tracking** | Deterministic side-on calibration, EMA, hysteresis, dropout pause, priority instructions, manual pause, out-of-range cycle latching, replay, reproducible `setup:mediapipe` | **PASS (Synthetic & UI)** | **Physical live 10-rep human webcam acceptance test PENDING**; goniometer accuracy unvalidated |
| **7. Sessions & Progress Trends** | Bounded landmark uploads, TS/Python parity (`<0.5°`), server-enforced 3-state rep compliance (`verified_within_rom` / `verified_outside_rom` / `unverified`) with unique event validation and honest adherence, 3-session baseline, review flags, authorized deletion | **PASS** | Functional ROM only (never bone union); `outcome_forecasting` **`unavailable`** |
| **8. Movement Research Models** | Protocol, extraction, subject-level splits, feature baseline, ST-GCN, BiLSTM, Transformer + ONNX export | **PASS (Synthetic Pipeline)** | **Real movement training BLOCKED** (no consented movement dataset `ml/data/raw/movement/manifest.csv`) |
| **9. Model Serving & Comparison** | Atomic claim, bounded timeout/lease recovery, `/models/comparison`, 4-layer honest UI | **PASS (Serving Infra)** | Live movement model weights **`unavailable`** until Phase 8 unblocks; forecasts **`unavailable`** |
| **10. Deployment & Hardening** | Pinned-digest Dockerfiles/Compose, non-root Nginx/API/worker, Celery+Redis, `backup.ps1`/`restore.ps1 -ConfirmDestructive` + `verify-storage-consistency`, `pip-audit`, local Git & clean-checkout build | **PASS (Local & Disposable Compose)** | Remote GitHub Actions runner execution and live `https://` mobile TLS validation pending repo push / host domain |

## 2. Explicit Status of Blocked / Unavailable Research Capabilities

| Capability | Current Repository Status | Reason & Requirement to Unblock |
| --- | --- | --- |
| **Movement sequence research models** (`ST-GCN`, `BiLSTM`, `Transformer`, feature baseline) | **BLOCKED (`movement_pipeline_status="blocked"`, `movement_serving_status="unavailable"`)** | Consented multi-subject wrist movement recordings (`ml/data/raw/movement/manifest.csv`) do not exist yet; X-ray data cannot train sequence models. |
| **Wrist-specific X-ray clinical validation** | **NOT ESTABLISHED (`wrist_isolated=false`, `subject_independent=false`)** | `OrthoFrac-XR` mixes 17 skeletal bone types without patient-level IDs or radiographic projection labels. Requires wrist-specific, patient-grouped external data. |
| **AI fracture localization (boxes / segmentation)** | **UNAVAILABLE (`localization_status="unavailable"`)** | Zero reviewed localization boxes/masks exist in `OrthoFrac-XR`. Only `clinician_entered` annotations are supported. |
| **Physical human live webcam 10-rep acceptance** | **PENDING FRESH PHYSICAL RUN (BLOCKERS FIXED)** | Workflow blockers resolved & verified synthetically: explicit `Asia/Kolkata` timezone + non-backdated test plan `v3` (`e0fded0b-a756-47b7-bbd6-11bc2cd5c6d0`, `effective_start_date=2026-12-06`), separated `setup_calibrating` vs active `recording` lifecycle with `paused_limit_reached` incomplete-save/restart guard, MediaPipe GPU-first/CPU-fallback `640x480` scheduling + profiler, and per-joint framing checklist + side-on SVG guide. Fresh physical `10/10` reps, stationary hold, `Save Completed Session`, and `/progress` persistence remain **UNVERIFIED / PENDING** (`0` physical DB sessions). Reference-angle accuracy vs. clinical goniometer remains a separate pending gate. |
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

- **Prepared Environment & Test Scope (Non-Clinical Test Plan Only):** Local acceptance test case `Webcam Acceptance Test Case (Right Wrist)` (`case_id=636e7391-361c-48e8-a7c1-78a1798538f5`), patient `webcam.test.patient@test.local` (`timezone=Asia/Kolkata`), clinician-approved active plan `e0fded0b-a756-47b7-bbd6-11bc2cd5c6d0` (`v3`, `schedule_timezone=Asia/Kolkata`, non-backdated `effective_start_date=2026-12-06` to `2027-01-06`, `wrist_flexion_extension`, `1 set x 10 reps`, permitted range `[-45 deg, +45 deg]`, superseding `v2`). **Not a clinical prescription; do not direct an injured person beyond clinician-approved restrictions.**
- **Synthetic Save & Workflow Verification (Separate from Physical Acceptance):** Verified in Vitest (`tests/App.test.tsx`, `20/20` passing) and isolated temporary SQLite FastAPI `TestClient` (`POST /sessions` -> `POST /sequence` -> `POST /complete` with `stopped_early=True`, `frame_count=30`, `valid_frame_count=25`, `dropped_frame_count=5` -> `POST /analyze` -> `GET /trend`). These synthetic checks never modify the physical acceptance case.
- **Reference-Angle Accuracy Gate:** Reference goniometer accuracy validation remains **PENDING / SEPARATE GATE** (software checks verify logic and parity, not anatomical goniometric accuracy).

### Evidence Breakdown (`http://127.0.0.1:5173/exercises?debug=1`, `VITE_API_BASE_URL=http://127.0.0.1:8000`, `apps/api/fracture_rehab.db`)

- **Agent-Observed Behavior:**
  - Verified no competing local listeners or Docker containers (`8000`/`5173`/`8080`/`18089`); verified single SQLite DB at `apps/api/fracture_rehab.db` and `POST /api/v1/auth/login -> 200`, `GET /api/v1/today-exercises -> 200`, `GET /api/v1/exercises -> 200`.
  - Verified live MediaPipe WASM/model loading (`GET /mediapipe/wasm/vision_wasm_internal.{js,wasm} -> 200`, `GET /mediapipe/models/{hand_landmarker,pose_landmarker_lite}.task -> 200`, `delegate: GPU`, zero JS console errors).
  - Observed live plan-attached `v3` (`Asia/Kolkata`, `2026-12-06`) webcam tracking (`camera_fps`/`processing_fps` up to `17`, `dropped_stale_frames: 0`), full green side-on landmark overlay lock (`Elbow/Wrist/Hand Visible`, `Aligned`, `Side-on OK`), calibration rejection safeguard (`std 12.7 deg, span 45.3 deg` while adjusting), `Completed Reps: 13 / 10`, `Measured ROM Span: -63.6 deg to 75.6 deg`, `paused_dropout` (`missing_pose_arm`) stability across `5s` holds with zero false rep counts, and `paused_limit_reached` at `7200 / 7200` frames with `Save as Incomplete Session` and `Restart Recording`. Initial save hit HTTP `422` (`Input should be less than or equal to 1.25`) due to extrapolated off-frame lower-body Pose keypoints; fixed in [session.py](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/apps/api/app/schemas/session.py) (`[-10.0, 10.0]` schema bounds + unit test) and moved the visual placement guide and live joint indicators beside `<video>` ([WristTrackerPanel.tsx](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/apps/web/src/features/exercises/WristTrackerPanel.tsx)). Because Vite HMR reload cleared the prior browser buffer during the backend fix, the session remains unsaved (`0` DB rows in `exercise_sessions`).
- **User-Reported Behavior:** Requested side-by-side placement visual guide + live visible/missing joint indicators before continuing with positioning/calibration.
- **Persisted Session Results:** `0` rows in `exercise_sessions` (`apps/api/fracture_rehab.db`; orphaned `in_progress` row `51a7c216-7a47-4f8e-b246-d9bee2903db6` cleaned up).
- **Unverified Checks:** Fresh isolated `10 / 10` deliberate repetitions matching physical count, 5-second post-rep-10 **in-frame** stationary hold, full reacquisition test after 10 reps, `Save Completed Session` HTTP `200`/`201` on a real webcam sequence, persisted `exercise_sessions` DB row, and `/progress` display for a saved physical run.

| Check | Status | Observed Evidence & Notes |
| --- | --- | --- |
| Camera permission & preview | **OBSERVED (PASS)** | Live mirrored `<video>` stream active at `640x480`, `delegate: GPU`, `camera_fps`/`processing_fps` up to `17`, zero JS console errors |
| Hand & forearm landmark visibility | **OBSERVED (CONDITIONAL ON FRAMING)** | All 5 indicators green (`Visible`/`Aligned`/`Side-on OK`) with live overlay when elbow+hand framed side-on; `Missing` when arms rest below laptop frame (`final_step_10.png`) |
| Stable neutral calibration | **OBSERVED** | `calibration_rejected` properly blocked unstable `std 12.7 deg` pose; steady side-on hold calibrated cleanly into `active session recording` |
| 10 deliberate flexion/extension reps counted as 10 | **PARTIAL / UNVERIFIED** | Observed `13 / 10` across paused bouts (`-63.6 deg to 75.6 deg`); fresh uninterrupted `10 / 10` exact physical verification remains pending |
| No extra counts during stationary hold | **PARTIAL (`paused_dropout` verified)** | Zero false counts across `5s` `paused_dropout` holds (`13/10`, `5/10`); dedicated 5-second **in-frame** post-rep-10 stationary hold remains pending |
| Counting pauses when hand leaves frame | **OBSERVED (PASS)** | Entered `state=paused_dropout` cleanly without dropping or overwriting earlier reps, pausing cleanly at `7200 / 7200` (`paused_limit_reached`) |
| Safe reacquisition without extra rep | **PARTIAL** | Observed `Reacquiring landmarks safely (1/5..2/5)...`; dedicated post-10-rep dropout->reacquire check remains pending |
| Session saves & appears on Progress | **PENDING (READY AFTER FIX)** | Real 7,200-frame save caught HTTP `422` (`<=1.25` Pose bound); schema fix (`[-10, 10]`) verified via pytest (`test_sequence_upload_accepts_extrapolated_off_frame_pose_landmarks`), `0` physical rows persisted yet |


## 2026-12-07 — Exercise approval guidance

Patient exercise pages now explain who approves a plan, show assigned clinician information from the authorized cases endpoint, distinguish missing assignment from loading/unavailable assignment, and link to case details. Human-readable availability labels replace raw status codes. A manual refresh and 30-second foreground refresh update assignment/plan status after clinician actions. The clinician review header explains Approve versus Approve & Activate. No notification delivery is claimed or implemented.

Approval workflow: administrator provisions/assigns a clinician via Clinician Review; assigned clinician completes and saves the case plan and chooses Approve & Activate when appropriate; patient returns to Exercises and refreshes status. Future-dated/paused/expired plans remain gated. An earlier test case approval does not approve another patient's case.

No database, prescription, role, approval, or session authorization changes. No patient case was approved by the coding agent. Physical webcam and clinical validation gates remain unchanged.

Validation: 27 frontend tests passed (including 3 new approval-guidance tests); original paused-state assertion updated for readable label. Typecheck passed. Live clinician-to-patient browser walkthrough was not performed in this change.
`nFinal checks: production build and changed-file formatting passed; ESLint 0 errors (one existing warning). Live approval walkthrough remains unverified.

## 2026-12-07 — Prescription Workflow Review & Hardening Verification

- **Demo Workspace Isolation & Expiry (`PASS`):** `pytest` (`test_demo_sessions_are_isolated_and_expire`) and live two-session Chromium verification confirmed per-session `demo.<uuid>@demo.local` isolation, cross-visitor `403` isolation, demo privacy notices against uploading personal medical documents, `401` expiry enforcement, and automatic file/DB cleanup.
- **Clearance Extraction Polarity (`PASS`):** `pytest` (`test_clearance_extraction_negated_conditional_conflicts_and_mentions`) verified negated, conditional, historical, cross-page multi-PDF conflicts, date-only/exercise-name non-clearance, and non-prescriptive mention exclusion (`source_references[].polarity`). Regex extraction does not establish clinical safety; uncertain extractions remain `needs_clarification`.
- **Plan Replacement & Append-Only Provenance (`PASS`):** `pytest` (`test_plan_replacement_safety_and_append_only_provenance`), Vitest (`28/28`), and live Chromium browser review confirmed preservation of usable/paused plans across unclear updates, auto-pausing on movement prohibition (`paused_due_to_contraindication=True`), explicit replacement confirmation UI, and immutable `original_extracted_fields` + `prescription_revisions` (`40/40` backend pytest passed). Physical webcam 10-rep acceptance and clinical goniometer accuracy remain **PENDING**.

## 2026-12-07: Sample ROM graph and visible startup

Added SampleRomChart to Progress with three explicitly synthetic right-wrist flexion/extension sessions (18/16, 22/19, 25/23 degrees). Automatically expanded for demo accounts; opt-in otherwise. Data is UI-only and excluded from measured history, baseline, adherence and model evaluation; no database records were altered. Existing empty real-trend states remain truthful. Added start-backend.ps1, start-frontend.ps1 and server-status.ps1 for foreground logs and process visibility. README documents separate-terminal startup with SQLite.

Verification: npm test: 30 passed; npm run build: passed (existing dependency annotation and chunk-size warnings); npm run lint: zero errors, existing AuthContext warning; npm run format:check: passed. PowerShell Parser.ParseFile found no syntax errors in all three scripts. Port checks found neither 8000 nor 5173 listening. Servers were not launched in this change; live browser rendering and startup remain unverified. Existing physical webcam and reference goniometer gates remain pending.

## 2026-12-07: Integrated presentation demo (supersedes separate sample graph)

Removed SampleRomChart and its standalone tests. Progress now offers Show presentation demo / Show my recorded data. Demo mode fills the existing ROM/Pain graph, Completed & Recorded Sessions table (3), and Clinician Review Flags (1), using explicitly labeled UI-only fixtures from demoProgress.ts. Example ROM spans: 34, 41, 48 degrees; pain: 4, 3, 2. No real capture evidence or clinician review is asserted. Baseline calculations remain for real data only; synthetic inference and flag-review actions are disabled. Switching back restores API records. No database modifications.

Verification: full frontend tests 28 passed, including integration checks for demo graph table values, session count, flag, disabled evidence/inference and return to real records. Production build passed with dependency annotation/chunk-size warnings. Live browser visual verification remains pending; physical webcam and reference-angle validation remain pending. README updated with demo usage.
