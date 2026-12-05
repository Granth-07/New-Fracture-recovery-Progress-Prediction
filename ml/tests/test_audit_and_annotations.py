import csv
from pathlib import Path

import pytest
from PIL import Image

from ml.src.annotations import AnnotationValidationError, validate_annotation_bundle
from ml.src.audit_xray import build_exploratory_splits, run_audit


def _write_synthetic_dataset(root: Path) -> Path:
    ortho = root / "OrthoFrac-XR"
    for folder in ("distal_fracture", "non_fracture", "post_fracture", "proximal_fracture"):
        (ortho / folder).mkdir(parents=True, exist_ok=True)

    # Create two exact-duplicate images with conflicting labels, plus distinct samples
    img_a = Image.new("RGB", (100, 100), color=(40, 80, 120))
    img_b = Image.new("RGB", (100, 100), color=(190, 200, 210))
    img_c = Image.new("RGB", (120, 100), color=(20, 30, 40))
    img_d = Image.new("RGB", (110, 110), color=(220, 220, 220))

    img_a.save(ortho / "distal_fracture" / "distal_1.jpg", format="JPEG")
    # Exact duplicate bytes in another class folder
    (ortho / "non_fracture" / "non_1.jpg").write_bytes(
        (ortho / "distal_fracture" / "distal_1.jpg").read_bytes()
    )
    img_b.save(ortho / "post_fracture" / "post_1.jpg", format="JPEG")
    img_c.save(ortho / "proximal_fracture" / "prox_1.jpg", format="JPEG")
    img_d.save(ortho / "distal_fracture" / "distal_2.jpg", format="JPEG")

    rows = [
        {
            "id": "distal_1",
            "age": "30",
            "gender": "male",
            "bone_type": "radius",
            "left_right": "left",
            "bone_width": "12.0",
            "fracture_gap": "1.2",
            "gap_visibility": "yes",
            "fracture_type": "distal",
            "primary_observation": "end of radius",
        },
        {
            "id": "non_1",
            "age": "31",
            "gender": "female",
            "bone_type": "tibia",
            "left_right": "right",
            "bone_width": "14.0",
            "fracture_gap": "0",
            "gap_visibility": "no",
            "fracture_type": "non_fracture",
            "primary_observation": "looks normal",
        },
        {
            "id": "post_1",
            "age": "40",
            "gender": "male",
            "bone_type": "radius",
            "left_right": "left",
            "bone_width": "11.5",
            "fracture_gap": "0",
            "gap_visibility": "no",
            "fracture_type": "post_fracture",
            "primary_observation": "callus present",
        },
        {
            "id": "prox_1",
            "age": "22",
            "gender": "female",
            "bone_type": "radius",
            "left_right": "right",
            "bone_width": "10.0",
            "fracture_gap": "2.0",
            "gap_visibility": "slight",
            "fracture_type": "proximal",
            "primary_observation": "begin of radius",
        },
        {
            "id": "distal_2",
            "age": "50",
            "gender": "female",
            "bone_type": "carpal",
            "left_right": "right",
            "bone_width": "9.0",
            "fracture_gap": "1.0",
            "gap_visibility": "yes",
            "fracture_type": "distal",
            "primary_observation": "end of radius",
        },
    ]
    with (ortho / "Bone_metadata.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    return root


def test_audit_detects_duplicates_conflicts_and_keeps_duplicates_in_same_split(
    tmp_path: Path,
) -> None:
    ds_root = _write_synthetic_dataset(tmp_path)
    report, records = run_audit(ds_root)

    assert report["image_audit"]["total_images"] == 5
    assert report["image_audit"]["decoding_failure_count"] == 0
    assert report["matching_audit"]["matched_images_count"] == 5
    assert report["patient_longitudinal_and_localization_audit"]["patient_identifier_columns_present"] is False
    assert report["wrist_isolation_feasibility"]["can_reliably_isolate_wrist_only_subset"] is False

    sha_dups = report["duplicate_and_conflict_audit"]["exact_sha256_duplicates"]
    assert sha_dups["duplicate_group_count"] == 1
    assert len(sha_dups["conflicting_folder_label_groups"]) == 1

    splits = build_exploratory_splits(records, seed=42)
    assert splits["metadata"]["subject_independent"] is False
    by_path = {row["rel_path"]: row["split"] for row in splits["rows"]}
    assert by_path["distal_fracture/distal_1.jpg"] == by_path["non_fracture/non_1.jpg"]


def test_annotation_validator_accepts_valid_clinician_record_and_rejects_invalid() -> None:
    valid_bundle = {
        "schema_version": "1.0.0",
        "annotations": [
            {
                "annotation_id": "ann-001",
                "image_id": "synthetic_wrist_001",
                "image_sha256": "a" * 64,
                "image_width_px": 512,
                "image_height_px": 512,
                "coordinate_convention": "top_left_pixel_xy",
                "provenance": {
                    "annotation_source": "clinician_reviewed",
                    "reviewer_id": "clinician-01",
                    "reviewer_role": "orthopedist",
                    "reviewed_at_utc": "2026-12-04T00:00:00Z",
                },
                "labels": {
                    "anatomical_region": "distal_radius",
                    "view_projection": "pa",
                    "anatomical_side": "left",
                    "fracture_status": "fracture_present",
                },
                "regions": [
                    {
                        "region_label": "distal_radius_fracture_line",
                        "bbox_px": {"x_min": 120, "y_min": 200, "x_max": 260, "y_max": 290},
                        "mask_polygon_px": [[120, 200], [260, 200], [260, 290], [120, 290]],
                    }
                ],
            }
        ],
    }
    assert validate_annotation_bundle(valid_bundle) == 1

    # Reject non-clinician / saliency provenance
    bad_source = {
        **valid_bundle,
        "annotations": [
            {
                **valid_bundle["annotations"][0],
                "provenance": {
                    **valid_bundle["annotations"][0]["provenance"],
                    "annotation_source": "gradcam_saliency",
                },
            }
        ],
    }
    with pytest.raises(AnnotationValidationError, match="clinician_reviewed"):
        validate_annotation_bundle(bad_source)

    # Reject out-of-bounds bounding box
    bad_bbox = {
        **valid_bundle,
        "annotations": [
            {
                **valid_bundle["annotations"][0],
                "regions": [
                    {
                        "region_label": "distal_radius",
                        "bbox_px": {"x_min": 100, "y_min": 100, "x_max": 600, "y_max": 200},
                    }
                ],
            }
        ],
    }
    with pytest.raises(AnnotationValidationError, match="exceeds image bounds"):
        validate_annotation_bundle(bad_bbox)
