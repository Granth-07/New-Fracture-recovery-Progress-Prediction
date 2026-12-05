# API Contract — `/api/v1`

All application endpoints are rooted at `/api/v1`. Timestamps use UTC ISO-8601 format.

## 1. Health & Readiness (`Phases 1 & 10`)

### `GET /api/v1/health`

Reports process status, runtime environment, database connectivity, and dynamic model capability availability (`xray_analysis`, `movement_analysis`, `outcome_forecasting`).

### `GET /api/v1/ready`

Checks runtime dependency readiness: database (`SELECT 1`), private storage writability, and Redis broker connectivity (`PING`) when `JOB_BACKEND=celery`. Returns `200` (`status="ready"`) or `503 Service Unavailable` (`status="not_ready"`).

## 2. Authentication & Provisioning (`Phase 2`)

Sessions use random revocable tokens stored as SHA-256 hashes server-side and delivered via `HttpOnly`, `SameSite=Lax` cookies (`Secure` when `APP_ENV=production`). State-changing authenticated endpoints (`POST`, `PUT`, `PATCH`, `DELETE`) require a matching `X-CSRF-Token` header.

- `POST /api/v1/auth/register` — Public patient registration (`role` forced to `"patient"`; extra fields rejected with `422`). Returns `201` with `user`, `csrf_token`, `expires_at`.
- `POST /api/v1/auth/login` — Email/password authentication with sliding-window failed-login throttling (`429` + `Retry-After`) and generic `401` errors.
- `POST /api/v1/auth/logout` — Revokes current session (`401` afterward) and clears cookies.
- `GET /api/v1/auth/me` — Returns current authenticated `user`, `csrf_token`, and `expires_at` (`401` when unauthenticated/expired).
- `POST /api/v1/admin/clinicians` — Administrator-only (`role="admin"`) clinician provisioning (`403` for patients/clinicians).
- `GET /api/v1/clinicians` — Administrator-only (`role="admin"`) lookup of active clinicians (`id`, `full_name` only).

## 3. Wrist Cases, Assignments & Private X-Ray Scans (`Phase 2`)

- `GET /api/v1/cases` — Lists cases owned by the patient, actively assigned to the clinician, or all cases for admin.
- `POST /api/v1/cases` — Patient-only creation of a wrist case (`affected_side` defaults to `"unknown"`, `injury_date` optional/null, `clinician_confirmed_diagnosis` / `treatment_immobilization` / `restrictions` start `null`, `assigned_clinician` starts `null`).
- `GET /api/v1/cases/{case_id}` — Case retrieval for owning patient, actively assigned clinician, or admin (`403` otherwise).
- `POST /api/v1/cases/{case_id}/assignment` — Administrator-only (`role="admin"`) assignment/reassignment of an active clinician (`403` for patients and clinicians).
- `PATCH /api/v1/cases/{case_id}/clinician-review` — Actively assigned clinician only (`403` for patients, unassigned clinicians, and admins). Confirms/corrects `affected_side`, `injury_date`, `clinician_confirmed_diagnosis`, `treatment_immobilization`, and `restrictions`.
- `POST /api/v1/cases/{case_id}/scans` — Owning patient only. Bounded multipart JPEG/PNG upload (`MAX_SCAN_UPLOAD_BYTES`, dimension bounds, Pillow verification + pixel decode). Rejects DICOM (`415`), misleading extensions (`400`), corrupt images (`400`), and oversized payloads (`413`). Stores original and EXIF-stripped PNG derivative in private storage (`PRIVATE_STORAGE_DIR`), with `analysis_status="unavailable"`.
- `GET /api/v1/scans/{scan_id}/file?variant=derivative|original` — Authenticated retrieval for owning patient or actively assigned clinician only (`401`/`403` otherwise). Served with `Cache-Control: private, no-store` and `X-Content-Type-Options: nosniff`.
- `DELETE /api/v1/scans/{scan_id}` and `DELETE /api/v1/cases/{case_id}` — Owning patient or admin permanently deletes the scan/case, dependent plans/sessions/analyses/annotations, and private storage files (`403` for clinicians or non-owning patients).

## 4. CORS Contract

- **`APP_ENV=development`**: Allows `http(s)://localhost:<port>` and `http(s)://127.0.0.1:<port>` via anchored regex `^https?://(localhost|127\.0\.0\.1)(:\d+)?$`.
- **`APP_ENV=production`**: Allows only explicit comma-separated origins in `CORS_ALLOWED_ORIGINS` (wildcard `*` is rejected at startup).

## 5. Experimental X-Ray Analysis & Clinician Annotations (`Phase 4`)

- `POST /api/v1/scans/{scan_id}/analyses` — Owning patient or actively assigned clinician triggers bounded background ONNX classification (`202 Accepted`; idempotent if already `queued`/`running`). Returns `status="unavailable"` if no verified ONNX manifest/model is present.
- `GET /api/v1/scans/{scan_id}/analyses` — Owning patient or actively assigned clinician reads analysis job history (`queued`, `running`, `completed`, `failed`, `unavailable`), `model_id`, `model_version`, `preprocessing_version`, calibrated `class_scores`, uncertainty/abstention fields, `localization_status="unavailable"`, and clinician review status.
- `PATCH /api/v1/analyses/{analysis_id}/review` — Actively assigned clinician only (`403` otherwise). Records `review_status` (`confirmed`, `corrected`, `rejected`), optional `clinician_override_label`, and `clinician_review_notes`.
- `GET /api/v1/scans/{scan_id}/annotations` — Owning patient or actively assigned clinician reads clinician-entered annotations.
- `POST /api/v1/scans/{scan_id}/annotations` — Actively assigned clinician only (`403` otherwise). Persists clinician-entered labels and optional `top_left_pixel_xy` bounding box (`annotation_source="clinician_entered"`, bounds checked against scan pixel dimensions).

## 6. Exercise Catalog & Versioned Clinician Plans (`Phase 5`)

- `GET /api/v1/exercises` — Authenticated catalog of wrist rehabilitation exercises (`name`, `anatomical_region`, `description`, `instructions`, `camera_positioning`, `tracking_support_status`, `source`, `clinical_review_status`). Initially only `wrist_flexion_extension` reports `tracking_support_status="supported"`; all other exercises report `"unavailable"`. No universal dosage or ROM limits are provided by the catalog.
- `GET /api/v1/cases/{case_id}/plans` — Owning patient, actively assigned clinician, or admin reads full version history (`version_number` descending, `status` in `draft | approved | active | paused | completed | superseded`, `supersedes_plan_id`, `approved_by_id`, `approved_at`, `activated_at`, `effective_start_date`, `effective_end_date`, `review_date`, `permitted_rom_min_deg`, `permitted_rom_max_deg`, `restrictions`, `stop_instructions`, and prescribed `exercises`).
- `POST /api/v1/cases/{case_id}/plans` — Actively assigned clinician only (`403` for patients, unassigned clinicians, and admins). Creates a new `draft` exercise plan version.
- `POST /api/v1/cases/{case_id}/plans/prepare-draft` — Owning patient or actively assigned clinician prepares an unapproved `draft` template shell (missing clinician restrictions, stop instructions, and effective dates; never activates or approves a plan, and cannot be activated by X-ray findings).
- `PATCH /api/v1/plans/{plan_id}` — Actively assigned clinician only. Edits an existing `draft` plan (`409` if already approved/active/paused/completed/superseded).
- `POST /api/v1/plans/{plan_id}/approve` — Actively assigned clinician only (`403` for patients and unassigned clinicians). Validates that `effective_start_date`, `restrictions`, `stop_instructions`, and at least one exercise are set (`422` otherwise) and moves `draft -> approved`, or optionally `active` when `{"activate_immediately": true}` is passed (superseding any prior `active`/`paused`/`approved` plan for that case).
- `POST /api/v1/plans/{plan_id}/activate` — Actively assigned clinician only. Transitions `approved -> active` (`409` from `draft`/`completed`/`superseded`) and supersedes any prior active/paused/approved plan for the case.
- `POST /api/v1/plans/{plan_id}/pause`, `/resume`, `/complete`, `/supersede` — Actively assigned clinician only. Enforces explicit plan state transitions (`active -> paused -> active`, `active|paused -> completed`, `approved|active|paused -> superseded`; invalid transitions return `409`).
- `GET /api/v1/cases/{case_id}/today-exercises?as_of_date=YYYY-MM-DD` — Owning patient, actively assigned clinician, or admin retrieves today's plan availability (`active`, `paused`, `expired`, `scheduled`, `awaiting_approval`, `awaiting_activation`, or `no_active_plan`). Prescribed `exercises` are returned only when `availability="active"`.
- `GET /api/v1/today-exercises?as_of_date=YYYY-MM-DD` — Signed-in patient retrieves today's plan status across all owned wrist cases.

## 7. Exercise Sessions, Sequence Analysis, Functional Trends & Review Flags (`Phase 7`)

- `POST /api/v1/sessions` — Owning patient only (`403` for other patients or clinicians). Validates case ownership, `active` plan status and effective dates, `plan_version_number`, prescribed `plan_exercise_id` with `tracking_support_status="supported"`, and matching `affected_side` (`409` on inactive/stale plans, `422` on mismatched side or unsupported exercise). Supports optional `idempotency_key`.
- `GET /api/v1/cases/{case_id}/sessions`, `GET /api/v1/sessions/{session_id}` — Owning patient, actively assigned clinician, or admin reads persisted sessions, rep events, adherence, ROM, pain, tracking completeness, analysis provenance, and review flags.
- `POST /api/v1/sessions/{session_id}/sequence` — Owning patient only. Bounded landmark JSON upload (`<= 8 MB`, `<= 7200` frames; raw video is never retained). Validates strictly increasing `timestamps_ms`, Pose (`33`) and Hand (`21`, max 2 hands) landmark dimensions, `angle_unit="degrees"`, `coordinate_convention="isotropic_normalized_image_xy"`, and `capture_protocol="side_on_sagittal_v1"`. Persists JSON safely under `PRIVATE_STORAGE_DIR/sessions/` with SHA-256 verification and runs Python `wrist_features.py`.
- `POST /api/v1/sessions/{session_id}/complete` — Owning patient only (**idempotent**). Records `completed_reps`, `adherence_ratio`, measured ROM (`min`, `max`, `span`), `patient_pain_score` (`0..10`), optional pain/stop notes, deduplicated `rep_events`, comparability status (`live_webcam` + compatible protocol + `completeness >= plan.flag_completeness_min`), and policy-driven clinician flags.
- `POST /api/v1/sessions/{session_id}/analyze` — Owning patient or assigned clinician (**idempotent**, optional `?idempotency_key=...`). Verifies sequence SHA-256, recomputes Python `wrist_features_v1` metrics, updates policy flags without duplication, and triggers/reuses a bounded `MovementInferenceJob`.
- `POST /api/v1/sessions/{session_id}/inference` (`202 Accepted`) — Owning patient or assigned clinician (**idempotent** via optional `idempotency_key` in JSON body). Enqueues a bounded (`max_workers=1`, queue limit `16`, timeout `15.0s`) ONNX inference job across the validated movement models when `registry.json` (`movement_registry_v1`, `hand21_sideon_v1`) passes integrity checks; otherwise persists an honest `unavailable` or `failed` job record (`POST` never returns fabricated predictions).
- `GET /api/v1/sessions/{session_id}/inference` — Lists persisted `MovementInferenceJobResponse` records with per-model `MovementModelPredictionResponse` rows (`task_name`, `model_name`, `model_version`, `preprocessing_version`, `onnx_sha256`, `predicted_label`, `class_scores`, `max_score`, `latency_ms`, `limitations`).
- `GET /api/v1/cases/{case_id}/trend?exercise_id=...&affected_side=...` — Returns strictly compatible sessions, 3-session functional baseline (`insufficient_baseline_data` before 3 valid live sessions), raw functional changes with `±5.0°` uncertainty rule, separately listed `excluded_sessions`, non-healing notice, and `outcome_forecasting_status="unavailable"`.
- `GET /api/v1/cases/{case_id}/flags` and `PATCH /api/v1/flags/{flag_id}` — Reads quantitative policy flags (`high_pain_reported`, `rom_exceeded_clinician_limit`, `low_tracking_completeness`, `significant_rom_drop`). Assigned clinicians may acknowledge/resolve flags with notes; resolving a flag never modifies an exercise plan.
- `DELETE /api/v1/sessions/{session_id}` — Owning patient or admin permanently deletes the session, dependent reps/flags/inference jobs, and stored landmark JSON file inside `PRIVATE_STORAGE_DIR` (`403` for clinicians or non-owning patients).

## 8. Research Model Serving & Comparison (`Phase 9`)

- `GET /api/v1/models/comparison` — Authenticated read of `ModelsComparisonResponse` built strictly from generated evaluation reports (`ml/reports/movement_metrics.json`, `ml/reports/movement_training_status.json`, `ml/reports/xray_eval.json`), live ONNX registry validation (`movement_serving_status`), and aggregated observed DB prediction counts and latencies (`observed_prediction_count`, `observed_mean_latency_ms`).
  - When generated metrics or validated ONNX artifacts are absent or fail schema/SHA-256 checks, `movement_pipeline_status` (`blocked` / `unavailable`) and `movement_serving_status` (`unavailable`) report exact blockers and undefined metrics remain `null` (displayed as `unavailable`, never `0`).
  - `outcome_forecasting.status` remains `"unavailable"` until genuine longitudinal follow-up labels exist.
  - `separation_notice` enforces clean UI/API separation between rule-based measured movement, research ONNX predictions, clinician judgments, and future-outcome forecasts.

## 9. Deployment Tooling (`Phase 10`)

- Production Dockerfiles ([api.Dockerfile](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/infra/docker/api.Dockerfile), [web.Dockerfile](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/infra/docker/web.Dockerfile)), non-root same-origin Nginx reverse proxy ([default.conf](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/infra/nginx/default.conf)), Celery + Redis background workers, PostgreSQL 16 migrations, backup/restore scripts, and GitHub Actions CI ([ci.yml](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/.github/workflows/ci.yml)).
