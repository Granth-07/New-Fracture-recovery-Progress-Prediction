# Product Specification — Wrist Fracture Rehabilitation Research Platform

## 1. Purpose and Scope

This application is a research prototype supporting **wrist fracture functional rehabilitation** for patients and their assigned clinicians (Academic Project BCD705; SIH 2026, PS 26200).

- **Anatomical scope:** Wrist only.
- **Clinical status:** Research prototype; clinical validation is not established.
- **Architecture change from earlier report:** The earlier academic report described a Streamlit interface; this implementation uses React + TypeScript + Vite (`apps/web`) communicating with a FastAPI + SQLAlchemy 2 backend (`apps/api`).

## 2. Revised Patient-First Workflow

1. Patient registers and signs in (or starts the isolated non-clinical sample demo account).
2. Patient creates a wrist case and uploads a doctor-provided X-ray (JPEG/PNG).
3. Experimental X-ray analysis produces supported findings or an explicit `unavailable` / uncertain state, used alongside non-prescriptive educational wrist information only (never as exercise clearance).
4. Patient uploads their doctor-provided rehabilitation prescription/instructions (PDF, JPEG, PNG, or TXT stored privately) or transcribes instructions manually.
5. Editable extraction review highlights source references (`page`, snippet) and missing, ambiguous, conditional, or conflicting items.
6. Deterministic versioned mapping (`wrist_catalog_map_v1`) prepares an organized schedule (`ready_from_prescription` -> *"Prepared from the instructions you provided"*) when required instructions and clearance pass validation, or blocks execution under `needs_clarification` (*"What is missing?"*). Existing historical clinician-approved plans and reviewer records remain preserved.
7. Patient opens **Your exercise plan** and performs permitted, tracking-supported exercises via browser webcam MediaPipe tracking. Unknown prescription ROM limits remain `Unknown` rather than assuming safety.
8. The system persists measured movement, rep compliance (`verified_within_rom`, `verified_outside_rom`, `unverified`), adherence, tracking quality, and patient-reported symptoms (marking demo sessions distinctly).
9. Patient reviews comparable functional changes over time under Progress history.
10. Research model comparison displays script-generated evaluation metrics for ST-GCN, BiLSTM, Temporal Transformer, and a simple feature baseline (Phase 8–9). Account administration stays isolated under `admin`; the clinician portal is removed from primary navigation.

## 3. Non-Negotiable Clinical & Scientific Boundaries

- **Function vs. Union:** Webcam kinematics measure functional range of motion and repetition quality, never bone healing or fracture union. Never display "fracture healed", healing percentage, or time-to-union.
- **Localization vs. Classification:** X-ray classification does not establish exact fracture location. Saliency/Grad-CAM maps are not localization; exact localization requires clinician-reviewed bounding boxes/masks and a validated detector.
- **Separation of Information Sources:** Keep (A) experimental X-ray analysis + educational context, (B) doctor's instructions (`patient_reported` unless clinician-verified, never reusing `approved_by_id`), and (C) app schedule organization cleanly distinct. An X-ray report alone is never treated as rehabilitation exercise clearance.
- **Honest Unavailability:** Missing models, missing ROM limits, unimplemented pipelines, or missing longitudinal outcome labels must return and display `unavailable` or `unknown`.
- **Separated Pipelines:** Image analysis uses a dedicated image-model pipeline; movement sequence analysis uses ST-GCN, BiLSTM, Temporal Transformer, and baseline models on landmark sequences.

## 4. Application Navigation Surfaces

- Clean light-themed navigation across **Dashboard**, **X-rays & Prescriptions**, **Exercises**, and **Progress** (primary care pathway), plus **Research** and **Diagnostics** (and **Admin** for administrator account management only).
- Live API health & readiness telemetry separated to `/diagnostics` with clear error separation for patient UI.
- Honest empty, `needs_clarification`, and `unavailable` states with zero fabricated prescriptions or metrics.

## 5. Phase 2 Implemented Surfaces (Auth, Persistence & Private Uploads)

- Patient self-registration (`role="patient"` enforced server-side) and cookie/CSRF session authentication (`Argon2id` + SHA-256 session token hashes).
- Administrator-controlled clinician provisioning (`app.cli` and `POST /api/v1/admin/clinicians`) and administrator case-to-clinician assignment (`POST /api/v1/cases/{id}/assignment`).
- Patient wrist cases preserving unknown `affected_side`, `injury_date`, diagnosis, immobilization, and restrictions until confirmed by an actively assigned clinician.
- Private JPEG/PNG X-ray upload validation (Pillow verify + pixel decode, DICOM rejection, byte/dimension limits, EXIF-stripped PNG derivatives, authenticated `private, no-store` retrieval, `analysis_status="unavailable"`).
