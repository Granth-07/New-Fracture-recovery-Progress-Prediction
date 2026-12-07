# Wrist localization dataset audit

Audit date: 2026-12-07. No model was trained or integrated during this audit.

## Source and reproducibility

- Repository: https://github.com/djoshi712/Wrist-Fracture-Images
- Pinned revision: `92c24f66b21b6fee746e17a9e5191e1af1abf972`.
- Paper: Joshi, Singh and Joshi, *Deep learning-based localization and segmentation of wrist fractures on X-ray radiographs*, 2022. https://doi.org/10.1007/s00521-022-07510-z
- Local ignored download: `ml/data/raw/joshi_wrist/`.
- Machine-readable report: `ml/reports/joshi_wrist_audit.json`.
- Re-run from repository root: `.\.venv\Scripts\python.exe -m ml.src.audit_wrist_repository`.
- Script downloads a pinned archive, checks extraction paths, excludes Thumbs.db, decodes manifest images, validates bounding-box references/bounds and compares image signatures. It never executes downloaded code. Archive SHA-256 is recorded in the report.

## Actual contents

| Split | JPEG files | Images in COCO manifest | Boxes | Manifest images without boxes |
| --- | ---: | ---: | ---: | ---: |
| train | 90 | 63 | 71 | 31 |
| valid | 18 | 18 | 15 | 9 |
| test | 9 | 9 | 7 | 5 |
| total | 117 | 90 | 93 | 45 |

All 90 manifest images decoded as 416 x 416. No dimension mismatch, invalid bounding-box bounds or unknown category reference was detected. Image/annotation IDs were also checked for uniqueness within each manifest. The 27 extra training JPEGs are not represented in the supplied train manifest; they must not silently acquire empty labels.

| Annotation category | Train boxes | Validation boxes | Test boxes |
| --- | ---: | ---: | ---: |
| Radius | 49 | 11 | 6 |
| Ulna | 20 | 3 | 1 |
| Scaphoid | 2 | 1 | 0 |

Category 0 is an export parent label (`xrayconverttojson_coco`), not an observed annotated class. Annotation format is COCO `[x,y,width,height]`, despite the README describing the original annotation tool as LabelMe. Every supplied segmentation list is empty. This export supports investigating bounding-box detection, not training supervised segmentation masks as-is.

The paper's description of a larger study dataset must not be substituted for the actual GitHub file count. Annotation category names identify anatomical bones, not fracture/non-fracture classes or healing stages. The README describes fracture boxes, but the semantics of individual boxes still need expert review before being used as localization ground truth.

## Data quality and leakage

- 45 manifest images have no annotations. They may be negatives or incompletely annotated images: this audit cannot distinguish those possibilities. Do not assume 'no box' means 'no fracture'.
- Patient/study independence is unverified. The export has no explicit patient grouping audited here. An image-level train/test split is not evidence of patient independence.
- Among the 90 manifest images, 15 cross-split perceptual-similarity candidates were flagged. None had identical bytes/pixels. They are review candidates, not confirmed duplicates.
- Compared those 90 manifest images against all 1,493 local OrthoFrac-XR images. No exact byte/pixel matches were found; 139 low-distance dHash candidate pairs were flagged. Similar anatomy can produce false positives. Crops, rotations or different views can escape this screen.
- Duplicate scan uses SHA-256, decoded grayscale pixel hashes, 64-bit dHash distance <=4, and matching pre-Roboflow export stems. It does not prove absence of overlap. Unlisted training images are inventoried but not included in this signature comparison.
- Nine test images and no test Scaphoid boxes are insufficient for a credible claim about all three categories. Do not conceal unsupported per-class evaluation behind a single overall metric.
- Automated decoding is not a manual privacy/de-identification or annotation-accuracy review.

## Usage terms

The README invites research use with paper citation, but no explicit repository LICENSE was found, GitHub license metadata was empty, and all three COCO manifests identify license 1 as `Unknown` with an empty URL. This is not a broad redistribution grant. Clarify the intended research/training and redistribution permissions with the authors before publishing images or derived datasets. This audit keeps the download under ignored raw storage; no images are added to Git or exposed through the app.

## Decision

**Useful candidate for an exploratory wrist-localization experiment, but not ready for trustworthy training/evaluation without resolving the label and split issues.** It is not a substitute for the movement-sequence dataset needed by ST-GCN/BiLSTM/Transformer, nor for longitudinal outcome labels.

Before training:

1. Resolve research-use/redistribution terms and cite the source.
2. Ask whether the 45 empty images are confirmed negatives and obtain corrected annotations for the 27 unlisted JPEGs (or explicitly exclude those files).
3. Review box semantics and anatomical labels; inspect the perceptual-overlap candidates. Establish patient/study grouping if the source can supply it.
4. Define a supported detection task and evaluation protocol. Avoid reporting Scaphoid performance from a test split containing no positive examples.
5. Keep this dataset separate from OrthoFrac-XR until overlap, labels and split rules are settled. Do not merge it into the existing classifier silently.
6. Train an actual detector with a reproducible config; save losses, checkpoint metadata and held-out precision/recall/AP. Do not copy the paper's performance numbers into this project's results.
7. Only after evaluation, export a compatible artifact and integrate experimental boxes into the X-ray results page with clear provenance and limitations.

No model checkpoint, training curve, new accuracy claim or clinical validation was generated by this audit. Current patient data, app behavior and existing model availability are unchanged.
