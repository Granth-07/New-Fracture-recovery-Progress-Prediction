"""Clinician-reviewed fracture annotation schema and strict validator.

This module defines and validates structured fracture localization annotations
(bounding boxes and polygon masks) with explicit pixel coordinate conventions,
clinical labels, and reviewer provenance. It never fabricates annotations and
rejects unreviewed or saliency-derived pseudo-annotations.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

ALLOWED_REVIEWER_ROLES = {"clinician", "radiologist", "orthopedist"}
ALLOWED_ANATOMICAL_REGIONS = {
    "distal_radius",
    "distal_ulna",
    "carpal",
    "wrist_unspecified",
    "proximal_radius",
    "proximal_ulna",
    "other",
    "unknown",
}
ALLOWED_VIEWS = {"pa", "ap", "lateral", "oblique", "other", "unknown"}
ALLOWED_FRACTURE_STATUS = {"fracture_present", "no_fracture", "post_fracture_sequela", "uncertain"}
ALLOWED_SIDES = {"left", "right", "bilateral", "unknown"}


class AnnotationValidationError(ValueError):
    """Raised when a clinician fracture annotation record fails validation."""


def _require_non_empty_str(obj: dict[str, Any], key: str) -> str:
    val = obj.get(key)
    if not isinstance(val, str) or not val.strip():
        raise AnnotationValidationError(f"Field '{key}' must be a non-empty string.")
    return val.strip()


def _validate_iso_utc(value: str, field_name: str) -> None:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise AnnotationValidationError(
            f"Field '{field_name}' must be an ISO-8601 UTC timestamp."
        ) from exc
    if parsed.tzinfo is None:
        raise AnnotationValidationError(f"Field '{field_name}' must include timezone (UTC).")


def _validate_bbox(bbox: dict[str, Any], width_px: int, height_px: int, idx: int) -> None:
    required = ("x_min", "y_min", "x_max", "y_max")
    for k in required:
        if k not in bbox or not isinstance(bbox[k], (int, float)) or isinstance(bbox[k], bool):
            raise AnnotationValidationError(f"Region #{idx} bbox missing numeric '{k}'.")
    x_min = float(bbox["x_min"])
    y_min = float(bbox["y_min"])
    x_max = float(bbox["x_max"])
    y_max = float(bbox["y_max"])
    if x_min < 0 or y_min < 0 or x_max > width_px or y_max > height_px:
        raise AnnotationValidationError(
            f"Region #{idx} bbox ({x_min}, {y_min}, {x_max}, {y_max}) exceeds image bounds "
            f"{width_px}x{height_px}."
        )
    if x_min >= x_max or y_min >= y_max:
        raise AnnotationValidationError(
            f"Region #{idx} bbox must satisfy x_min < x_max and y_min < y_max."
        )


def _validate_polygon(points: Any, width_px: int, height_px: int, idx: int) -> None:
    if not isinstance(points, list) or len(points) < 3:
        raise AnnotationValidationError(
            f"Region #{idx} mask_polygon_px must have at least 3 [x, y] vertices."
        )
    for pt_idx, pt in enumerate(points):
        if (
            not isinstance(pt, list)
            or len(pt) != 2
            or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in pt)
        ):
            raise AnnotationValidationError(
                f"Region #{idx} mask_polygon_px vertex #{pt_idx} must be [x, y]."
            )
        x, y = float(pt[0]), float(pt[1])
        if x < 0 or y < 0 or x > width_px or y > height_px:
            raise AnnotationValidationError(
                f"Region #{idx} polygon vertex ({x}, {y}) exceeds image bounds {width_px}x{height_px}."
            )


def validate_annotation_record(record: dict[str, Any]) -> None:
    """Validate a single clinician-reviewed X-ray localization annotation record."""
    if not isinstance(record, dict):
        raise AnnotationValidationError("Annotation record must be a JSON object.")

    _require_non_empty_str(record, "annotation_id")
    _require_non_empty_str(record, "image_id")
    sha = _require_non_empty_str(record, "image_sha256")
    if len(sha) != 64 or any(c not in "0123456789abcdefABCDEF" for c in sha):
        raise AnnotationValidationError("Field 'image_sha256' must be a 64-character hex digest.")

    width_px = record.get("image_width_px")
    height_px = record.get("image_height_px")
    if (
        not isinstance(width_px, int)
        or not isinstance(height_px, int)
        or isinstance(width_px, bool)
        or isinstance(height_px, bool)
        or width_px <= 0
        or height_px <= 0
    ):
        raise AnnotationValidationError("'image_width_px' and 'image_height_px' must be positive integers.")

    if record.get("coordinate_convention") != "top_left_pixel_xy":
        raise AnnotationValidationError(
            "Field 'coordinate_convention' must be 'top_left_pixel_xy'."
        )

    # Provenance validation (reject unreviewed or AI/saliency pseudo-annotations)
    provenance = record.get("provenance")
    if not isinstance(provenance, dict):
        raise AnnotationValidationError("Field 'provenance' must be an object.")
    if provenance.get("annotation_source") != "clinician_reviewed":
        raise AnnotationValidationError(
            "Only 'clinician_reviewed' annotations are accepted; model/saliency outputs are rejected."
        )
    _require_non_empty_str(provenance, "reviewer_id")
    reviewer_role = _require_non_empty_str(provenance, "reviewer_role")
    if reviewer_role not in ALLOWED_REVIEWER_ROLES:
        raise AnnotationValidationError(
            f"reviewer_role '{reviewer_role}' must be one of {sorted(ALLOWED_REVIEWER_ROLES)}."
        )
    reviewed_at = _require_non_empty_str(provenance, "reviewed_at_utc")
    _validate_iso_utc(reviewed_at, "provenance.reviewed_at_utc")

    # Clinical labels
    labels = record.get("labels")
    if not isinstance(labels, dict):
        raise AnnotationValidationError("Field 'labels' must be an object.")
    anatomical_region = _require_non_empty_str(labels, "anatomical_region")
    if anatomical_region not in ALLOWED_ANATOMICAL_REGIONS:
        raise AnnotationValidationError(
            f"labels.anatomical_region '{anatomical_region}' is not allowed."
        )
    view_proj = _require_non_empty_str(labels, "view_projection")
    if view_proj not in ALLOWED_VIEWS:
        raise AnnotationValidationError(f"labels.view_projection '{view_proj}' is not allowed.")
    side = _require_non_empty_str(labels, "anatomical_side")
    if side not in ALLOWED_SIDES:
        raise AnnotationValidationError(f"labels.anatomical_side '{side}' is not allowed.")
    fracture_status = _require_non_empty_str(labels, "fracture_status")
    if fracture_status not in ALLOWED_FRACTURE_STATUS:
        raise AnnotationValidationError(
            f"labels.fracture_status '{fracture_status}' is not allowed."
        )

    regions = record.get("regions")
    if not isinstance(regions, list):
        raise AnnotationValidationError("Field 'regions' must be a list (empty only if no fracture).")

    if fracture_status == "no_fracture" and len(regions) > 0:
        raise AnnotationValidationError(
            "Records with fracture_status='no_fracture' must not contain fracture localization regions."
        )

    for idx, region in enumerate(regions):
        if not isinstance(region, dict):
            raise AnnotationValidationError(f"Region #{idx} must be an object.")
        _require_non_empty_str(region, "region_label")
        has_bbox = "bbox_px" in region and region["bbox_px"] is not None
        has_poly = "mask_polygon_px" in region and region["mask_polygon_px"] is not None
        if not (has_bbox or has_poly):
            raise AnnotationValidationError(
                f"Region #{idx} must provide 'bbox_px' and/or 'mask_polygon_px'."
            )
        if has_bbox:
            if not isinstance(region["bbox_px"], dict):
                raise AnnotationValidationError(f"Region #{idx} 'bbox_px' must be an object.")
            _validate_bbox(region["bbox_px"], width_px, height_px, idx)
        if has_poly:
            _validate_polygon(region["mask_polygon_px"], width_px, height_px, idx)


def validate_annotation_bundle(payload: dict[str, Any]) -> int:
    """Validate an annotation bundle JSON payload and return validated record count."""
    if not isinstance(payload, dict):
        raise AnnotationValidationError("Bundle root must be a JSON object.")
    if payload.get("schema_version") != "1.0.0":
        raise AnnotationValidationError("Bundle 'schema_version' must be '1.0.0'.")
    annotations = payload.get("annotations")
    if not isinstance(annotations, list):
        raise AnnotationValidationError("Bundle 'annotations' must be a list.")
    for idx, rec in enumerate(annotations):
        try:
            validate_annotation_record(rec)
        except AnnotationValidationError as exc:
            raise AnnotationValidationError(f"Record #{idx}: {exc}") from exc
    return len(annotations)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate clinician X-ray fracture annotations.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    val_cmd = subparsers.add_parser("validate")
    val_cmd.add_argument("annotation_file", type=Path)

    args = parser.parse_args(argv)
    if args.command == "validate":
        data = json.loads(args.annotation_file.read_text(encoding="utf-8"))
        try:
            count = validate_annotation_bundle(data)
        except AnnotationValidationError as exc:
            print(f"Annotation validation FAILED: {exc}", file=sys.stderr)
            return 1
        print(f"Annotation validation PASSED ({count} record(s)).")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
