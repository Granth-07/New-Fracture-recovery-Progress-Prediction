# X-Ray Image Model Feasibility & Pipeline Specification

**Related Audit:** [dataset-audit.md](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/docs/dataset-audit.md)  
**Training Script & Config:** [xray_baseline.py](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/ml/src/xray_baseline.py), [xray_baseline.json](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/ml/configs/xray_baseline.json)  
**Generated Eval Report & Figure:** [xray_eval.json](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/ml/reports/xray_eval.json), [xray_confusion_matrix.png](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/ml/reports/xray_confusion_matrix.png)  
**Annotation Schema & Validator:** [fracture_annotation_schema.json](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/ml/configs/fracture_annotation_schema.json), [annotations.py](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/ml/src/annotations.py)

## 1. Pipeline Separation Rule

Still X-ray analysis is a **separate image-model pipeline** with its own preprocessing, label schema, and model registry:
- **Do not** run `ST-GCN`, `BiLSTM`, or `Temporal Transformer` (the rehabilitation movement-sequence models) on still X-ray images.
- **Do not** use filenames, folder names, image IDs (`distal_1`), or file hashes as inference features.
- **Do not** train or display biological healing stages (e.g., Early/Mid/Late/Remodelling) from `post_fracture` or ROM values.

## 2. Phase 4 Exploratory Classification Baseline (`orthofrac_resnet18` v`0.1.0`)

- **Task:** `exploratory_multi_bone_fracture_category_classification` (4 classes in fixed index order: `distal_fracture`, `non_fracture`, `post_fracture`, `proximal_fracture`).
- **Preprocessing (`xray_rgb_pad_resize_224_v1`):** EXIF transpose normalization, RGB conversion, symmetric black square padding, bilinear resize to `224×224`, ImageNet mean/std normalization ([xray_preprocess.py](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/ml/src/xray_preprocess.py)).
- **Splits (`seed=42`):** Duplicate-grouped exploratory splits (`train=1,043`, `val=225`, `test=225`); `subject_independent=false`.
- **Validation-Only Calibration & Abstention:** Best checkpoint at epoch `11` (`val_macro_f1=0.6142`). Temperature scaling fit on `val` (`T=2.052511`); abstention selected on `val` (`abstain_min_max_score=0.4`, `abstain_max_normalized_entropy=0.9142`, `val_selective_accuracy=0.6766` at `0.8933` coverage).
- **Held-Out Test Evaluation (`225` images, run once after validation selection):**
  - Accuracy: `0.6667`, Macro F1: `0.6489`, Weighted F1: `0.6653`
  - Calibration/Uncertainty: ECE (10 bins) `0.092079`, Brier score `0.471107`, mean normalized entropy `0.6797`, selective accuracy `0.6911` at `0.8489` coverage.
  - Per-class F1 (`support`): `distal_fracture` `0.6957` (`48`), `non_fracture` `0.7527` (`89`), `post_fracture` `0.4902` (`51`), `proximal_fracture` `0.6571` (`37`).
- **ONNX Export & Parity:** Exported `ml/artifacts/xray_classifier/xray_classifier.onnx` (`pytorch_onnx_max_abs_diff=1.413e-05` on representative test inputs) with SHA-256 verification in `manifest.json`.

## 3. Honest Capability Boundaries & Unavailable Tasks

| Capability | Current Status | Specification & Requirements |
| --- | --- | --- |
| **Exploratory 4-class X-ray classification** | **Available as experimental research baseline** (`orthofrac_resnet18` v`0.1.0`) | Displays calibrated `0–1` model scores, uncertainty/abstention (`uncertain`), and explicit multi-bone/non-subject-split limitations. Never activates exercises or clears patients. |
| **Wrist isolation / radiographic view** | `unavailable` | OrthoFrac-XR mixes 17 skeletal bone types without view labels. |
| **Fracture localization (boxes / masks)** | `unavailable` | Zero reviewed localization annotations exist in OrthoFrac-XR. Clinicians may enter annotations via `/scans/{scan_id}`, stored strictly as `clinician_entered`. |
| **Prognosis / healing time from X-ray** | `unavailable` | Longitudinal patient-linked follow-up outcomes are absent. |
