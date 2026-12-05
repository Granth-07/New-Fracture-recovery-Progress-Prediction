# Wrist Rehabilitation Movement Data Collection & Annotation Protocol (`Phase 8`)

## 1. Purpose & Dataset Separation

- Static X-ray images (such as `OrthoFrac-XR`) **cannot** train or evaluate movement sequence models (`ST-GCN`, `BiLSTM`, `Temporal Transformer`).
- Raw video files are stored privately during extraction only with explicit video-retention consent; by default, only de-identified landmark tensors, valid-frame masks, and non-identifying capture metadata are retained for training.
- **Strict Cohort Separation:** Recordings from healthy volunteers simulating limited range of motion (`cohort_type = "healthy_volunteer_simulated_limitation"`) MUST remain tagged separately and **must never be pooled into or presented as clinical wrist-fracture recovery evidence** (`cohort_type = "patient_wrist_fracture"`).

## 2. Required Recording Manifest Schema

Every movement recording entry in `manifest.csv` (stored inside gitignored `ml/data/raw/movement/`) requires these columns:

| Field | Format / Allowed Values | Purpose & Governance |
| --- | --- | --- |
| `session_id` | Unique opaque identifier (`sess_...`) | Recording primary key |
| `subject_id` | Pseudonymous participant ID (`subj_...`) | Mandatory grouping key for subject-level / LOSO splits; never contains patient name, email, or MRN |
| `cohort_type` | `patient_wrist_fracture` \| `healthy_volunteer_simulated_limitation` | Prevents presenting simulated healthy limits as clinical patient recovery |
| `consent_verified` | `true` \| `false` | Recordings without `consent_verified=true`, `consent_id`, and `consent_timestamp_utc` are rejected before training |
| `consent_id` | Opaque consent record ID | Traceable IRB / study consent reference |
| `consent_timestamp_utc` | ISO-8601 UTC (`YYYY-MM-DDTHH:MM:SSZ`) | Auditable consent timing prior to recording |
| `raw_video_retention_consented` | `true` \| `false` | Governs whether source video may be retained post-extraction (default `false` -> discard video after landmark audit) |
| `exercise_label` | Catalog slug (`wrist_flexion_extension`, `wrist_radial_ulnar_deviation`, `wrist_pronation_supination`, `finger_tendon_glide`) | Supervised label for **Task 1: Exercise Recognition** |
| `quality_label` | `adequate_form` \| `restricted_rom_observed` \| `compensatory_movement` \| `uninterpretable_capture` | Reviewer-assigned label for **Task 2: Movement Quality Classification** |
| `affected_side` | `left` \| `right` | Anatomical limb recorded (confirmed manually; never inferred from screen mirroring) |
| `captured_at_utc` | ISO-8601 UTC (`YYYY-MM-DDTHH:MM:SSZ`) | Chronological ordering and leakage checks |
| `camera_fps` | Positive float (e.g. `30.0`) | Resampling / temporal window spacing |
| `frame_width_px`, `frame_height_px` | Integers (`>= 64`) | Aspect-ratio isotropic scaling `(aspect * x, y)` |
| `camera_view` | `side_on_sagittal` \| `frontal_overhead` | Protocol compatibility filter |
| `camera_distance_cm` | Numeric | Setup reproducibility |
| `input_mirrored` | `true` \| `false` | Explicit horizontal flip status of recorded pixels |
| `missing_frame_ratio` | Float in `[0.0, 1.0]` | Automated dropout rate from `valid_mask` |
| `reviewer_id` | Credentialed clinician/rater ID | Traceable quality-label provenance |
| `reviewed_at_utc` | ISO-8601 UTC | Annotation timestamp |
| `rubric_version` | Version string (e.g. `wrist_quality_rubric_v1`) | Quality definition version |
| `landmark_or_video_path` | Relative path inside `ml/data/` | Source video (for `extract.py`) or extracted `.npz` landmark tensor |

## 3. Initial Tasks vs Forbidden Labels

- **Task 1 — Exercise Recognition (`exercise_label`):** Classifying which wrist rehabilitation exercise was performed from the 21-joint hand landmark sequence + valid mask.
- **Task 2 — Reviewer-Labeled Movement Quality (`quality_label`):** Classifying clinician-rubric movement execution (`adequate_form`, `restricted_rom_observed`, `compensatory_movement`, `uninterpretable_capture`).
- **Forbidden Labels (`AGENTS.md` Boundary):** Heuristic ROM bands must **never** be mapped onto biological bone-healing stages (`Early`, `Mid`, `Late`, `Remodelling`). Improved movement metrics reflect functional execution only, never fracture union.

## 4. Missing Data, Tensor Shape & Leakage Rules

1. **Tensor Layout:** Extracted landmarks are saved as `(T, 21, 3)` float32 tensors paired with a `(T,)` boolean `valid_mask` and `(T,)` `timestamps_ms`.
2. **Preprocessing Version (`hand21_sideon_v1`):** Zeroed padded/dropout frames stay masked via `valid_mask=False`; models never treat missing-landmark zeros as genuine hand poses.
3. **Training-Only Normalization:** Channel mean/scale normalization parameters in `SequencePreprocessor` are fit strictly on training-fold valid frames and applied unchanged to validation and test splits.
4. **Subject-Level Splitting:** All sessions and sliding windows from one `subject_id` remain in the exact same fold/split (`StratifiedGroupKFold` / leave-one-subject-out). No windowing across session boundaries or subject splitting across train/val/test is permitted.

## 5. Future Functional-Outcome Forecasting Requirements

Future functional-outcome forecasting is a **separate longitudinal task** requiring:
- An explicitly defined clinical or functional outcome target (e.g., clinician-assessed ROM milestone or validated patient-reported score) unavailable at prediction time;
- An explicit prediction horizon `horizon_days > 0` (`target_captured_at_utc >= session_captured_at_utc + horizon_days`);
- Longitudinal follow-up patient sessions (`cohort_type = "patient_wrist_fracture"`) with genuine post-horizon labels;
- Strict prevention of future-session leakage (features use only sessions `<= t_0`) and comparison against a persistence baseline.

**Until these longitudinal labels and cohort volumes exist, `outcome_forecasting_status` MUST remain `"unavailable"`.**
