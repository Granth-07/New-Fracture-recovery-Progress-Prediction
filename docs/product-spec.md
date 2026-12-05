# Product Specification — Wrist Fracture Rehabilitation Research Platform

## 1. Purpose and Scope

This application is a research prototype supporting **wrist fracture functional rehabilitation** for patients and their assigned clinicians (Academic Project BCD705; SIH 2026, PS 26200).

- **Anatomical scope:** Wrist only.
- **Clinical status:** Research prototype; clinical validation is not established.
- **Architecture change from earlier report:** The earlier academic report described a Streamlit interface; this implementation uses React + TypeScript + Vite (`apps/web`) communicating with a FastAPI + SQLAlchemy 2 backend (`apps/api`).

## 2. Intended Patient & Clinician Workflow

1. Patient registers and signs in (Phase 2).
2. Patient creates a wrist case and uploads a doctor-provided X-ray, optionally with a report (Phase 2).
3. Experimental X-ray analysis produces supported findings or an explicit `unavailable` / uncertain state (Phase 4).
4. An assigned authenticated clinician confirms or corrects diagnosis, anatomical side, fracture location, and movement restrictions (Phase 4–5).
5. The clinician approves a versioned exercise plan (Phase 5).
6. Patient views today's approved exercises and performs them with browser webcam guidance via MediaPipe Hand Landmarker + forearm reference (Phase 6).
7. The system persists measured wrist movement, adherence, tracking quality, and patient-reported symptoms (Phase 7).
8. Patient and clinician review comparable functional changes over time (Phase 7).
9. Clinician reviews flags and updates/supersedes the plan when appropriate (Phase 5–7).
10. Research model comparison displays script-generated evaluation metrics for ST-GCN, BiLSTM, Temporal Transformer, and a simple feature baseline (Phase 8–9).

## 3. Non-Negotiable Clinical & Scientific Boundaries

- **Function vs. Union:** Webcam kinematics measure functional range of motion and repetition quality, never bone healing or fracture union. Never display "fracture healed", healing percentage, or time-to-union.
- **Localization vs. Classification:** X-ray classification does not establish exact fracture location. Saliency/Grad-CAM maps are not localization; exact localization requires clinician-reviewed bounding boxes/masks and a validated detector.
- **Clinician Authority:** X-ray outputs cannot activate exercises. Plan activation, dosage, ROM limits, and progression require an authenticated assigned clinician.
- **Honest Unavailability:** Missing models, unimplemented pipelines, or missing longitudinal outcome labels must return and display `unavailable`.
- **Separated Pipelines:** Image analysis uses a dedicated image-model pipeline; movement sequence analysis uses ST-GCN, BiLSTM, Temporal Transformer, and baseline models on landmark sequences.

## 4. Phase 1 Foundation Surfaces

- Responsive navigation across **Dashboard**, **X-rays**, **Exercises**, **Progress**, and **Clinician Review**.
- Live API health panel reading `GET /api/v1/health` with explicit HTTP status and network error reporting.
- Honest empty and `unavailable` states across all unimplemented screens with zero fabricated data.

## 5. Phase 2 Implemented Surfaces (Auth, Persistence & Private Uploads)

- Patient self-registration (`role="patient"` enforced server-side) and cookie/CSRF session authentication (`Argon2id` + SHA-256 session token hashes).
- Administrator-controlled clinician provisioning (`app.cli` and `POST /api/v1/admin/clinicians`) and administrator case-to-clinician assignment (`POST /api/v1/cases/{id}/assignment`).
- Patient wrist cases preserving unknown `affected_side`, `injury_date`, diagnosis, immobilization, and restrictions until confirmed by an actively assigned clinician.
- Private JPEG/PNG X-ray upload validation (Pillow verify + pixel decode, DICOM rejection, byte/dimension limits, EXIF-stripped PNG derivatives, authenticated `private, no-store` retrieval, `analysis_status="unavailable"`).
