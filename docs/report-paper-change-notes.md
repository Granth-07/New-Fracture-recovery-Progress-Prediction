# Reference Report & Research Paper Change Notes (Parity Update)

Original reference files (`C:\Users\LENOVO\Downloads\Batch 5 Final Report.pdf`, `C:\Users\LENOVO\Downloads\Fracture Research Paper updated final.docx`, and `C:\Users\LENOVO\Downloads\OrthoFrac-XR.zip`) are preserved unmodified. The notes below document every architectural, scientific, and empirical divergence required when updating derived project report or manuscript copies so all claims match actual code and generated outputs.

## 1. Architecture Change (Streamlit -> React / FastAPI / Worker Stack)

- **Reference document description:** Single-process Streamlit prototype.
- **Implemented repository architecture:**
  - Frontend: **React 18 + TypeScript + Vite + Tailwind CSS 3.4.17** (`apps/web`), using client-side MediaPipe Tasks Vision Hand Landmarker + Pose Landmarker for deterministic live sagittal wrist flexion/extension feedback.
  - Backend: **FastAPI + Pydantic v2 + SQLAlchemy 2 + Alembic** (`apps/api`), with Argon2id password hashing, HttpOnly cookie sessions, CSRF protection, strict patient/clinician ownership controls, and private disk storage separated from public web root.
  - Persistence & Async Workers: **SQLite + bounded local executor** (`JOB_BACKEND=local`) for single-command local development; **PostgreSQL 16 + Redis 7 + Celery worker** (`JOB_BACKEND=celery`) behind a non-root same-origin **Nginx** reverse proxy (`compose.yaml`).

## 2. Task Separation & Scientific Boundaries

- **Image vs. Movement Separation:** Still X-ray analysis uses a separate transfer-learning ONNX classifier (`resnet18`, `xray_pad224_v1`) audited against `OrthoFrac-XR`; the three temporal sequence models (`ST-GCN`, `BiLSTM`, `Transformer` plus simple feature baseline) operate solely on 21-joint normalized hand landmark sequences (`hand21_sideon_v1`) and are never applied to static radiographs.
- **No Unvalidated Localization or Healing Stages:** X-ray localization reports `localization_status="unavailable"` (reviewed box/mask annotations do not exist in `OrthoFrac-XR`); clinician annotations are recorded separately as clinician-entered. Movement tracking measures **function only** (`±5.0°` descriptive sagittal uncertainty baseline across 3+ comparable sessions) and never computes fracture union percentages, clearance, or biological healing stages.
- **Forecasting Boundary:** Future-outcome forecasting (`outcome_forecasting`) remains explicitly `"unavailable"` in health, readiness, trends, and `/models` until genuine longitudinal follow-up outcome labels are collected.

## 3. Empirical Results Governance (No Copied Literature Numbers)

- Do **not** cite Table 6.1's `91.91%` vs `90.91%` Transformer inconsistency or any borrowed literature figure as an empirical measurement of this software.
- Report/UI model metrics must come strictly from script-generated artifacts in `ml/reports/`:
  - **X-ray Dataset Audit:** Derived directly from [dataset_audit.json](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/ml/reports/dataset_audit.json) (`1,493` total images, `0` decoding failures, `44` with EXIF tags, spanning `17` skeletal bone types without patient IDs, wrist-only isolation, follow-up dates, or bounding boxes — see [dataset-audit.md](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/docs/dataset-audit.md)).
  - **X-ray Baseline Evaluation:** Derived directly from [xray_eval.json](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/ml/reports/xray_eval.json) with its documented deduplicated-image-split (non-patient-independent) limitation.
  - **Movement Sequence Models:** Derived from [movement_training_status.json](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/ml/reports/movement_training_status.json), which currently records honest `status: "blocked"` because a consented wrist movement dataset has not yet been collected (`movement_metrics.json` intentionally absent; pipeline verified end-to-end on synthetic multi-subject fixtures only).
