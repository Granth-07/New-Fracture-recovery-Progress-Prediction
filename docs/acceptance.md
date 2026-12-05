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
| **Physical human live webcam 10-rep acceptance** | **PREPARED / PENDING PHYSICAL EXECUTION** | Local dev app and non-clinical test case/plan (`webcam.test.patient@test.local`) prepared with `?debug=1` telemetry; waiting for physical user movement run. Reference-angle accuracy vs. clinical goniometer remains a separate pending gate. |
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

## 4. Real Webcam Physical Acceptance Log (Prepared / Pending Physical Execution)

- **Prepared Environment & Test Scope:** Non-clinical local acceptance test case `Webcam Acceptance Test Case (Right Wrist)` (`case_id=636e7391-361c-48e8-a7c1-78a1798538f5`), patient `webcam.test.patient@test.local`, clinician-approved active plan `c517660a-dda3-4d82-9393-6fa038224271` (`v1`, `wrist_flexion_extension`, `1 set x 10 reps`, permitted range `[-45 deg, +45 deg]`). **Do not direct an injured person beyond clinician-approved restrictions.**
- **Reference-Angle Accuracy Gate:** Reference goniometer accuracy validation remains **PENDING / SEPARATE GATE** (software checks verify logic and parity, not anatomical goniometric accuracy).

| Check | Status | Observed Debug Values (`?debug=1`) & Notes |
| --- | --- | --- |
| Camera permission & preview | **PENDING** | Awaiting user camera start & side-on preview observation |
| Hand & forearm landmark visibility | **PENDING** | Record `visibility`, hand/elbow alignment, `quality_issue` |
| Stable neutral calibration | **PENDING** | Record neutral `raw_angle`, `smoothed_angle`, transition to `ready_neutral` |
| 10 deliberate flexion/extension reps counted as 10 | **PENDING** | Record `completed_reps`, peak `calibrated_angle` min/max, `fps` |
| No extra counts during stationary hold | **PENDING** | Hold neutral after 10 reps; verify count remains `10` |
| Counting pauses when hand leaves frame | **PENDING** | Record `state=paused_dropout` and `quality_issue` |
| Safe reacquisition without extra rep | **PENDING** | Return hand cleanly; verify count unchanged unless full cycle performed |
| Session saves & appears on Progress | **PENDING** | Record saved session ID, completeness %, and `/progress` chart appearance |
