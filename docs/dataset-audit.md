# OrthoFrac-XR Dataset Audit

**Audit Script:** [audit_xray.py](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/ml/src/audit_xray.py)  
**Generated Report:** [dataset_audit.json](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/ml/reports/dataset_audit.json)  
**Source Archive:** `C:\Users\LENOVO\Downloads\OrthoFrac-XR.zip` (extracted read-only into gitignored `ml/data/raw/orthofrac_xr/`; original archive unmodified)

## 1. Supporting Documents & Permitted Use

Seven PDFs inside `Supporting Documents/` were inspected:

1. **Consent Form (`Consent Form.pdf`):** Study titled *"OrthoFrac-XR: A Clinically Validated Multimodal X-ray Dataset for Bone Fracture Detection and Analysis"* (Department of CSE, Daffodil International University, Dhaka, Bangladesh; IRB REC-FSIT-2025/No: 12639).
2. **Institutional Review Board Approval (`IRB_REC-FSIT-2025_No_12639.pdf`):** Approved March 15, 2025; confirms full anonymization (no names, hospital IDs, or registration numbers).
3. **Medical Validation & Data Release Approval (`Data Validation Certificate.pdf`, Dhaka Medical College, dated 25 November 2025):** Signed by Dr. Md. Rafiqul Islam Khan. Summarizes ~8,000 reviewed images filtered to **1,493 validated images representing approximately 1,300 individual patients** across 4 classes (`distal_fracture` 314, `non_fracture` 576, `post_fracture` 349, `proximal_fracture` 254). States: *"The dataset is used strictly for research and educational purposes"* with no attempt to re-identify patients and proper citation.
4. **Four Hospital Data Use Agreements (`DUA/`):**
   - `ASSTAR Hospiatl -DUA.pdf` (Ref `ASH/2026/212`)
   - `Health and Hope - DUA.pdf` (Ref `HHH/DUA/332`)
   - `IBN SINA HOSPITAL  - DUA.pdf` (Ref `ISH/DUA/2026/704`)
   - `MUHC -DUA.pdf` (Ref `MUHC-DUA-57`)
   - All four DUAs authorize open release under **CC BY 4.0** with attribution, strict prohibition on re-identification, prohibition on direct contact with contributing hospitals/staff without authorization, and prohibition on misleading data manipulation.

**Project Data-Use Constraint:** Following the stricter `Data Validation Certificate.pdf` clause alongside the CC BY 4.0 DUAs, this repository uses OrthoFrac-XR **strictly for research and educational evaluation**, with attribution, no redistribution of raw patient files in git, and no clinical deployment claims.

## 2. Image & Metadata Inventory

- **Total images:** `1,493` (`1,472` `.jpg`, `21` `.jpeg`), **0 decoding failures** via Pillow `verify()` + `load()`.
- **Image dimensions & modes:** All `1,493` decoded as `RGB`; widths `100–4,232 px` (median `1,578 px`), heights `100–7,873 px` (median `2,157 px`). `44` images contain EXIF tags (strip during preprocessing).
- **Metadata (`Bone_metadata.csv`):** `1,493` rows with 10 columns:
  `id`, `age`, `gender`, `bone_type`, `left_right`, `bone_width`, `fracture_gap`, `gap_visibility`, `fracture_type`, `primary_observation`.
- **Image-to-metadata matching:** `1,493 / 1,493` (`100%`) 1-to-1 match between image filename stem and CSV `id`; `0` folder-vs-CSV `fracture_type` mismatches (`distal_fracture` -> `distal`, `proximal_fracture` -> `proximal`, `non_fracture` -> `non_fracture`, `post_fracture` -> `post_fracture`).
- **Missing / ambiguous metadata values:**
  - `primary_observation`: `1` missing value (`distal_fracture`).
  - `age`: `2` non-numeric top-coded values (`"90+"`, rows `distal_229` and `proximal_49`); numeric range `1–86` (median `11`).
  - `bone_width` (`3.12–152.33`) and `fracture_gap` (`0.0–133.52`): **units and pixel-to-mm calibration are not specified**.
  - Observed spelling inconsistencies: `bone_type="hip join"` (`90`), `primary_observation="end of tabia"` (`2`).

## 3. Class & Skeletal Bone-Type Distribution

- **Folder classes (`1,493`):** `non_fracture` (`576`), `post_fracture` (`349`), `distal_fracture` (`314`), `proximal_fracture` (`254`).
- **Bone types (`17` categories across the whole body):** `elbow` (`337`), `femur` (`262`), `tibia` (`237`), `ulna` (`120`), `radius` (`114`), `humerus` (`104`), `hip join` (`90`), `knee` (`86`), `carpal` (`54`), `shoulder` (`45`), `fibula` (`18`), `metacarpal` (`15`), `calcaneus` (`5`), `foot` (`2`), `finger` (`2`), `tarsal` (`1`), `metatarsal` (`1`).

## 4. Duplicates & Conflicting Labels

- **Exact SHA-256 byte duplicates:** `2` pairs (`4` images):
  - `distal_120` & `distal_170` (`distal_fracture`, `elbow`) — **conflicting `left_right`** (`left` vs `right`).
  - `post_fracture_161` & `post_fracture_221` (`post_fracture`, `elbow`) — **conflicting `left_right`** (`left` vs `right`).
- **Verified near-duplicates (dHash match + 32×32 grayscale mean L1 ≤ 2.0):** `27` pairs (`54` images), including:
  - `10` pairs with **conflicting folder labels** (e.g., `distal_194` vs `post_fracture_209`, `distal_169` vs `post_fracture_162`, `distal_168` vs `proximal_28`, `non_fracture_518` vs `post_fracture_225`).
  - `3` pairs with **conflicting `bone_type`** (e.g., `distal_115` `fibula` vs `post_fracture_214` `tibia`, `distal_168` `humerus` vs `proximal_28` `ulna`).
  - `5` pairs with **conflicting `left_right`**.

## 5. Patient Identifiers, Dates, Localization & Wrist Isolation

- **Patient identifiers:** **Absent.** `Bone_metadata.csv` has only image `id`, while `Data Validation Certificate.pdf` states the `1,493` images represent **approximately 1,300 individual patients**. Roughly ~193 images belong to multi-image patients that cannot be linked. **Subject-independent evaluation cannot be established.**
- **Dates / longitudinal follow-up:** **Absent.** `post_fracture` rows record cross-sectional observations (`callus present`: 277, `mal union`: 52, `poor alignment`: 20) with no patient linkage or follow-up dates; `"post_fracture"` **does not** represent a biological healing stage.
- **Bounding boxes / segmentation masks:** **Absent.**
- **Radiographic view labels (PA / AP / lateral / oblique):** **Absent.**
- **Can wrist images be reliably isolated?** **No.**
  - Only `54` images are labeled `carpal` (`distal_fracture` 13, `non_fracture` 40, `post_fracture` 1).
  - `radius` (`114`) mixes distal (`45`), proximal (`23`), and region-unspecified `non_fracture`/`post_fracture` (`46`) images.
  - `ulna` (`120`) mixes distal (`31`), proximal (`39`), and region-unspecified (`50`) images.
  - `elbow` (`337`) includes distal humerus / proximal forearm views.

## 6. Exploratory Split Manifests

Generated [orthofrac_xr_exploratory_splits.json](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/ml/data/splits/orthofrac_xr_exploratory_splits.json) and `.csv` using `audit_xray.py` (`seed=42`, `70/15/15` across `1,464` duplicate-grouped clusters: `train=1,043`, `val=225`, `test=225`). All exact and verified near-duplicates are kept within the same split, and `subject_independent` is explicitly flagged `false`.

## 7. Task Support Summary & Additional Data Required

| Task | Status in OrthoFrac-XR | Blocking Gaps |
| --- | --- | --- |
| **Anatomical region** | **Partially supported (coarse `bone_type` only; NOT wrist-only)** | Radius/ulna lack distal-vs-proximal labels on `non_fracture`/`post_fracture` rows (`96` ambiguous rows); `carpal` has only `54` images. |
| **Image view (PA/AP/lateral)** | **Unavailable** | No radiographic view metadata exists anywhere in CSV or filenames. |
| **Fracture classification** | **Exploratory only (multi-body-region, non-subject-split)** | No patient IDs (~1,300 patients / 1,493 images), cross-class near-duplicate conflicts (`10` pairs), and mixed skeletal anatomy. |
| **Fracture localization** | **Unavailable** | Zero bounding boxes or segmentation masks exist; folder names (`distal_fracture`/`proximal_fracture`) are coarse image labels, not spatial localization. |

### Exact Additional Data Needed Before Wrist Clinical X-Ray Models Are Feasible
1. **Patient-linked wrist-only X-rays** with anonymized `patient_id` and `study_id` across all views/visits so subject-level splits prevent patient leakage.
2. **Explicit anatomical region and view labels** (distal radius/ulna/carpal wrist vs elbow/forearm; PA, lateral, oblique).
3. **Clinician-reviewed localization annotations** (pixel bounding boxes or masks validated using [annotations.py](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/ml/src/annotations.py) and [fracture_annotation_schema.json](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/ml/configs/fracture_annotation_schema.json)) before any fracture detector/segmenter is trained.
4. **Longitudinal follow-up dates and outcomes** if any temporal recovery or union-related research is ever attempted.
