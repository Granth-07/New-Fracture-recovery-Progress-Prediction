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
| **Physical human live webcam 10-rep acceptance** | **PENDING** | Observed 10-cycle human run + stationary hold on physical camera hardware has not yet been performed and recorded. |
| **Future outcome forecasting / healing stages** | **UNAVAILABLE (`outcome_forecasting="unavailable"`)** | Longitudinal patient follow-up labels and defined forecast horizons do not exist. |

## 3. Hardening Verification Summary

- **Backup & Restore:** Verified against an isolated disposable Compose stack (`-ProjectName fracture_backup_verify`) containing synthetic records, rejecting missing `-ConfirmDestructive`, incomplete manifests, and symlink/traversal archives pre-modification, followed by schema wipe, restoration, and `python -m app.cli verify-storage-consistency`.
- **Job Resilience:** Verified isolated subprocess ONNX timeout termination (Win32 Job Object / POSIX process-group kill returning in `0.360s` X-ray and `0.375s` movement on `0.3s` limits with verified dead child PIDs and clean subsequent jobs), claim-token/terminal-state protection against late writes, atomic claiming, concurrent duplicate-delivery protection, autonomous periodic `JobReconciler` stale/stranded recovery without API polling, and Celery broker-outage queuing, recovery re-dispatch, and bounded age expiration ([test_job_timeout_and_recovery.py](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/apps/api/tests/test_job_timeout_and_recovery.py), [test_phase10_deployment.py](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/apps/api/tests/test_phase10_deployment.py)).
- **Security & Reproducibility:** Verified `pip check`, `pip-audit -r apps/api/requirements.lock.txt` (`0` vulnerabilities on `pillow==13.0.0`, `pytest==9.2.0`), reproducible WASM/model installation via `setup-mediapipe.mjs`, `.env.compose.example` tracking with secrets excluded in `.gitignore`, and clean-checkout container build.
