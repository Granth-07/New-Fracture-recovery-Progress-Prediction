"""Reproducible audit and duplicate-grouped exploratory split generator for OrthoFrac-XR."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from statistics import mean, median
from typing import Any

from PIL import Image, UnidentifiedImageError

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}


def compute_dhash_and_thumb(img: Image.Image, hash_size: int = 8) -> tuple[str, list[int]]:
    """Compute a 64-bit dHash and a 32x32 grayscale thumbnail vector for duplicate checks."""
    gray_hash = img.convert("L").resize((hash_size + 1, hash_size), Image.Resampling.BILINEAR)
    pixels = list(gray_hash.get_flattened_data())
    bits: list[str] = []
    for row in range(hash_size):
        offset = row * (hash_size + 1)
        for col in range(hash_size):
            bits.append("1" if pixels[offset + col] < pixels[offset + col + 1] else "0")
    thumb = list(img.convert("L").resize((32, 32), Image.Resampling.BILINEAR).get_flattened_data())
    return f"{int(''.join(bits), 2):016x}", thumb


def _mean_l1(a: list[int], b: list[int]) -> float:
    return sum(abs(x - y) for x, y in zip(a, b, strict=True)) / len(a)


def _find_orthofrac_root(dataset_root: Path) -> Path:
    candidate = dataset_root / "OrthoFrac-XR"
    if candidate.is_dir() and (candidate / "Bone_metadata.csv").is_file():
        return candidate
    if (dataset_root / "Bone_metadata.csv").is_file():
        return dataset_root
    raise FileNotFoundError(
        f"Could not find Bone_metadata.csv under {dataset_root} or {candidate}."
    )


def _summarize_numeric(values: list[float]) -> dict[str, float | int | None]:
    if not values:
        return {"count": 0, "min": None, "max": None, "mean": None, "median": None}
    return {
        "count": len(values),
        "min": round(min(values), 4),
        "max": round(max(values), 4),
        "mean": round(mean(values), 4),
        "median": round(median(values), 4),
    }


def _normalize_label(value: str | None) -> str:
    return (value or "").strip()


def _union_find_clusters(
    records: list[dict[str, Any]],
    near_dup_l1_threshold: float = 2.0,
) -> dict[str, list[dict[str, Any]]]:
    """Group records sharing identical SHA-256 bytes or verified near-duplicate pixels."""
    parent = {rec["rel_path"]: rec["rel_path"] for rec in records}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    by_sha: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_dhash: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rec in records:
        by_sha[rec["sha256"]].append(rec)
        if rec["dhash"]:
            by_dhash[rec["dhash"]].append(rec)

    for group in by_sha.values():
        if len(group) > 1:
            first = group[0]["rel_path"]
            for other in group[1:]:
                union(first, other["rel_path"])

    for group in by_dhash.values():
        if len(group) > 1:
            for i in range(len(group)):
                for j in range(i + 1, len(group)):
                    t1 = group[i].get("thumb_32")
                    t2 = group[j].get("thumb_32")
                    if t1 and t2 and _mean_l1(t1, t2) <= near_dup_l1_threshold:
                        union(group[i]["rel_path"], group[j]["rel_path"])

    clusters: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rec in records:
        clusters[find(rec["rel_path"])].append(rec)
    return dict(clusters)


def build_exploratory_splits(
    records: list[dict[str, Any]],
    seed: int = 42,
    train_ratio: float = 0.70,
    val_ratio: float = 0.15,
) -> dict[str, Any]:
    """Build duplicate-grouped stratified exploratory splits.

    Note: Because OrthoFrac-XR omits patient identifiers, this split groups only
    detected exact/perceptual duplicates and CANNOT guarantee subject independence.
    """
    clusters = _union_find_clusters(records)
    cluster_items: list[tuple[str, str, list[dict[str, Any]]]] = []
    for root_key, members in sorted(clusters.items()):
        # Majority folder class for stratification
        cls_counts = Counter(m["folder_class"] for m in members)
        primary_class = min(cls_counts.items(), key=lambda kv: (-kv[1], kv[0]))[0]
        cluster_items.append((root_key, primary_class, sorted(members, key=lambda m: m["rel_path"])))

    by_class: dict[str, list[tuple[str, list[dict[str, Any]]]]] = defaultdict(list)
    for root_key, primary_class, members in cluster_items:
        by_class[primary_class].append((root_key, members))

    rng = random.Random(seed)
    assignments: dict[str, str] = {}
    split_counts: dict[str, Counter[str]] = {
        "train": Counter(),
        "val": Counter(),
        "test": Counter(),
    }

    for primary_class in sorted(by_class):
        cls_clusters = list(by_class[primary_class])
        rng.shuffle(cls_clusters)
        n = len(cls_clusters)
        n_train = max(1, round(n * train_ratio))
        n_val = max(1, round(n * val_ratio)) if n >= 3 else 0
        if n_train + n_val >= n >= 3:
            n_train = max(1, n - n_val - 1)

        for idx, (_root_key, members) in enumerate(cls_clusters):
            if idx < n_train:
                split_name = "train"
            elif idx < n_train + n_val:
                split_name = "val"
            else:
                split_name = "test"
            for m in members:
                assignments[m["rel_path"]] = split_name
                split_counts[split_name][m["folder_class"]] += 1

    manifest_rows = []
    for rec in sorted(records, key=lambda r: r["rel_path"]):
        manifest_rows.append(
            {
                "rel_path": rec["rel_path"],
                "image_id": rec["image_id"],
                "folder_class": rec["folder_class"],
                "bone_type": rec["bone_type"],
                "fracture_type": rec["fracture_type"],
                "sha256": rec["sha256"],
                "dhash": rec["dhash"],
                "split": assignments[rec["rel_path"]],
            }
        )

    return {
        "metadata": {
            "dataset": "OrthoFrac-XR",
            "split_type": "duplicate_grouped_exploratory_only",
            "subject_independent": False,
            "seed": seed,
            "ratios": {"train": train_ratio, "val": val_ratio, "test": round(1.0 - train_ratio - val_ratio, 4)},
            "total_images": len(records),
            "total_duplicate_clusters": len(clusters),
            "evaluation_limitation": (
                "Bone_metadata.csv contains no patient/subject identifier, whereas the "
                "Data Validation Certificate reports ~1,300 individual patients across 1,493 images. "
                "Duplicates are kept together in the same split, but distinct views from the same "
                "patient cannot be linked and patient-independent evaluation cannot be established."
            ),
            "counts_by_split": {k: dict(v) for k, v in split_counts.items()},
        },
        "rows": manifest_rows,
    }


def run_audit(dataset_root: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Audit OrthoFrac-XR images, metadata, duplicates, labels, and task feasibility."""
    ortho_root = _find_orthofrac_root(dataset_root)
    csv_path = ortho_root / "Bone_metadata.csv"

    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        columns = list(reader.fieldnames or [])
        csv_rows = list(reader)

    missing_by_col: dict[str, int] = {col: 0 for col in columns}
    categorical_counts: dict[str, Counter[str]] = {
        col: Counter()
        for col in ("gender", "bone_type", "left_right", "gap_visibility", "fracture_type")
    }
    numeric_values: dict[str, list[float]] = {"age": [], "bone_width": [], "fracture_gap": []}
    numeric_parse_errors: dict[str, int] = {"age": 0, "bone_width": 0, "fracture_gap": 0}
    csv_by_id: dict[str, list[dict[str, str]]] = defaultdict(list)
    primary_obs_counter: Counter[str] = Counter()

    for row in csv_rows:
        row_id = _normalize_label(row.get("id"))
        if row_id:
            csv_by_id[row_id].append(row)
        for col in columns:
            val = _normalize_label(row.get(col))
            if not val or val.lower() in {"na", "n/a", "null", "none", "nan"}:
                missing_by_col[col] += 1
            if col in categorical_counts:
                categorical_counts[col][val or "<MISSING>"] += 1
            elif col in numeric_values and val:
                try:
                    numeric_values[col].append(float(val))
                except ValueError:
                    numeric_parse_errors[col] += 1
        primary_obs_counter[_normalize_label(row.get("primary_observation")) or "<MISSING>"] += 1

    duplicate_csv_ids = {k: len(v) for k, v in csv_by_id.items() if len(v) > 1}

    # Walk image files
    image_files = sorted(
        p for p in ortho_root.rglob("*") if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS
    )
    non_image_files = sorted(
        p
        for p in dataset_root.rglob("*")
        if p.is_file() and p.suffix.lower() not in IMAGE_EXTENSIONS
    )

    folder_counts: Counter[str] = Counter()
    ext_counts: Counter[str] = Counter()
    mode_counts: Counter[str] = Counter()
    widths: list[float] = []
    heights: list[float] = []
    exif_present_count = 0
    decoding_failures: list[dict[str, str]] = []
    image_stems: Counter[str] = Counter()

    records: list[dict[str, Any]] = []
    unmatched_images: list[str] = []
    folder_vs_csv_mismatches: list[dict[str, str]] = []
    folder_to_expected_csv_type = {
        "distal_fracture": "distal",
        "proximal_fracture": "proximal",
        "non_fracture": "non_fracture",
        "post_fracture": "post_fracture",
    }

    for img_path in image_files:
        rel_path = img_path.relative_to(ortho_root).as_posix()
        folder_class = img_path.parent.name
        folder_counts[folder_class] += 1
        ext_counts[img_path.suffix.lower()] += 1
        stem = img_path.stem
        image_stems[stem] += 1

        raw_bytes = img_path.read_bytes()
        sha256_hex = hashlib.sha256(raw_bytes).hexdigest()
        dhash_hex = ""
        thumb_32: list[int] = []
        width = 0
        height = 0
        img_mode = "unknown"

        try:
            with Image.open(img_path) as probe:
                probe.verify()
            with Image.open(img_path) as img:
                img.load()
                width, height = img.size
                img_mode = img.mode
                mode_counts[img_mode] += 1
                widths.append(float(width))
                heights.append(float(height))
                if len(img.getexif()) > 0:
                    exif_present_count += 1
                dhash_hex, thumb_32 = compute_dhash_and_thumb(img)
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            decoding_failures.append({"rel_path": rel_path, "error": str(exc)})

        meta_matches = csv_by_id.get(stem, [])
        if not meta_matches:
            unmatched_images.append(rel_path)
            meta = {}
        else:
            meta = meta_matches[0]

        csv_ftype = _normalize_label(meta.get("fracture_type"))
        expected_ftype = folder_to_expected_csv_type.get(folder_class)
        if meta and expected_ftype and csv_ftype != expected_ftype:
            folder_vs_csv_mismatches.append(
                {
                    "rel_path": rel_path,
                    "folder_class": folder_class,
                    "csv_fracture_type": csv_ftype,
                }
            )

        records.append(
            {
                "rel_path": rel_path,
                "image_id": stem,
                "folder_class": folder_class,
                "bone_type": _normalize_label(meta.get("bone_type")),
                "left_right": _normalize_label(meta.get("left_right")),
                "fracture_type": csv_ftype,
                "primary_observation": _normalize_label(meta.get("primary_observation")),
                "age": _normalize_label(meta.get("age")),
                "gender": _normalize_label(meta.get("gender")),
                "sha256": sha256_hex,
                "dhash": dhash_hex,
                "thumb_32": thumb_32,
                "width_px": width,
                "height_px": height,
                "mode": img_mode,
            }
        )

    matched_image_ids = {r["image_id"] for r in records if r["image_id"] in csv_by_id}
    unmatched_csv_ids = sorted(set(csv_by_id.keys()) - {r["image_id"] for r in records})
    duplicate_stems = {k: v for k, v in image_stems.items() if v > 1}

    # Exact SHA-256 and verified near-duplicate clusters
    by_sha: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rec in records:
        by_sha[rec["sha256"]].append(rec)

    verified_clusters = _union_find_clusters(records)
    near_dup_groups = {
        k: v
        for k, v in verified_clusters.items()
        if len(v) > 1 and len({item["sha256"] for item in v}) > 1
    }

    def summarize_dup_groups(groups: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
        multi = {k: v for k, v in groups.items() if len(v) > 1}
        conflicting_folder = []
        conflicting_bone = []
        conflicting_side = []
        sample_groups = []
        for key, items in sorted(multi.items()):
            folders = sorted({i["folder_class"] for i in items})
            bones = sorted({i["bone_type"] for i in items})
            sides = sorted({i["left_right"] for i in items})
            if len(folders) > 1:
                conflicting_folder.append({"hash": key, "folders": folders, "ids": [i["image_id"] for i in items]})
            if len(bones) > 1:
                conflicting_bone.append({"hash": key, "bones": bones, "ids": [i["image_id"] for i in items]})
            if len(sides) > 1:
                conflicting_side.append({"hash": key, "sides": sides, "ids": [i["image_id"] for i in items]})
            if len(sample_groups) < 10:
                sample_groups.append(
                    {
                        "hash": key,
                        "count": len(items),
                        "rel_paths": [i["rel_path"] for i in items],
                        "folders": folders,
                        "bones": bones,
                    }
                )
        return {
            "duplicate_group_count": len(multi),
            "images_in_duplicate_groups": sum(len(v) for v in multi.values()),
            "conflicting_folder_label_groups": conflicting_folder,
            "conflicting_bone_type_groups": conflicting_bone,
            "conflicting_side_groups": conflicting_side,
            "sample_groups": sample_groups,
        }

    # Cross-tabulations
    bone_by_folder: dict[str, Counter[str]] = defaultdict(Counter)
    obs_by_folder: dict[str, Counter[str]] = defaultdict(Counter)
    radius_obs_by_folder: dict[str, Counter[str]] = defaultdict(Counter)
    ulna_obs_by_folder: dict[str, Counter[str]] = defaultdict(Counter)

    for rec in records:
        bone_by_folder[rec["bone_type"] or "<MISSING>"][rec["folder_class"]] += 1
        obs_by_folder[rec["folder_class"]][rec["primary_observation"] or "<MISSING>"] += 1
        if rec["bone_type"] == "radius":
            radius_obs_by_folder[rec["folder_class"]][rec["primary_observation"] or "<MISSING>"] += 1
        if rec["bone_type"] == "ulna":
            ulna_obs_by_folder[rec["folder_class"]][rec["primary_observation"] or "<MISSING>"] += 1

    # Wrist isolation breakdown
    carpal_count = sum(1 for r in records if r["bone_type"] == "carpal")
    radius_total = sum(1 for r in records if r["bone_type"] == "radius")
    ulna_total = sum(1 for r in records if r["bone_type"] == "ulna")
    radius_explicit_distal = sum(
        1
        for r in records
        if r["bone_type"] == "radius"
        and (
            r["folder_class"] == "distal_fracture"
            or "end of radius" in r["primary_observation"].lower()
        )
    )
    radius_explicit_proximal = sum(
        1
        for r in records
        if r["bone_type"] == "radius"
        and (
            r["folder_class"] == "proximal_fracture"
            or "begin of radius" in r["primary_observation"].lower()
        )
    )
    radius_ambiguous_region = radius_total - radius_explicit_distal - radius_explicit_proximal

    ulna_explicit_distal = sum(
        1
        for r in records
        if r["bone_type"] == "ulna"
        and (
            r["folder_class"] == "distal_fracture"
            or "end of" in r["primary_observation"].lower()
        )
    )
    ulna_explicit_proximal = sum(
        1
        for r in records
        if r["bone_type"] == "ulna"
        and (
            r["folder_class"] == "proximal_fracture"
            or "begin of" in r["primary_observation"].lower()
        )
    )
    ulna_ambiguous_region = ulna_total - ulna_explicit_distal - ulna_explicit_proximal

    audit_report: dict[str, Any] = {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "dataset_name": "OrthoFrac-XR",
        "image_audit": {
            "total_images": len(image_files),
            "decoding_failure_count": len(decoding_failures),
            "decoding_failures": decoding_failures,
            "folder_counts": dict(sorted(folder_counts.items())),
            "extension_counts": dict(sorted(ext_counts.items())),
            "color_mode_counts": dict(sorted(mode_counts.items())),
            "exif_present_image_count": exif_present_count,
            "width_px_summary": _summarize_numeric(widths),
            "height_px_summary": _summarize_numeric(heights),
            "non_image_files": [p.relative_to(dataset_root).as_posix() for p in non_image_files],
        },
        "metadata_audit": {
            "csv_row_count": len(csv_rows),
            "columns": columns,
            "missing_values_by_column": missing_by_col,
            "duplicate_csv_ids": duplicate_csv_ids,
            "categorical_distributions": {
                k: dict(v.most_common()) for k, v in categorical_counts.items()
            },
            "numeric_summaries": {
                k: _summarize_numeric(v) for k, v in numeric_values.items()
            },
            "numeric_parse_errors": numeric_parse_errors,
            "unit_ambiguity_note": (
                "Bone_metadata.csv provides numeric bone_width and fracture_gap columns without "
                "explicit unit headers or pixel-to-millimeter calibration metadata."
            ),
            "primary_observation_counts": dict(primary_obs_counter.most_common()),
        },
        "matching_audit": {
            "matched_images_count": len(matched_image_ids),
            "unmatched_image_count": len(unmatched_images),
            "unmatched_images": unmatched_images,
            "unmatched_csv_row_count": len(unmatched_csv_ids),
            "unmatched_csv_ids": unmatched_csv_ids,
            "duplicate_image_stem_count": len(duplicate_stems),
            "duplicate_image_stems": duplicate_stems,
            "folder_vs_csv_fracture_type_mismatches": folder_vs_csv_mismatches,
        },
        "distributions": {
            "bone_type_by_folder_class": {
                bone: dict(counts) for bone, counts in sorted(bone_by_folder.items())
            },
            "primary_observation_by_folder_class": {
                folder: dict(counts.most_common()) for folder, counts in sorted(obs_by_folder.items())
            },
            "radius_observations_by_folder": {
                folder: dict(counts) for folder, counts in sorted(radius_obs_by_folder.items())
            },
            "ulna_observations_by_folder": {
                folder: dict(counts) for folder, counts in sorted(ulna_obs_by_folder.items())
            },
        },
        "duplicate_and_conflict_audit": {
            "exact_sha256_duplicates": summarize_dup_groups(by_sha),
            "verified_near_duplicates_l1_le_2": summarize_dup_groups(near_dup_groups),
        },
        "patient_longitudinal_and_localization_audit": {
            "patient_identifier_columns_present": False,
            "patient_count_from_validation_certificate": "approximately 1,300 individual patients across 1,493 images",
            "subject_independent_split_possible": False,
            "dates_or_follow_up_labels_present": False,
            "post_fracture_meaning_note": (
                "post_fracture rows contain single-timepoint observations ('callus present', "
                "'mal union', 'poor alignment') without patient linkage or follow-up dates, so "
                "post_fracture cannot be treated as a longitudinal healing stage."
            ),
            "bounding_boxes_or_masks_present": False,
            "radiographic_view_labels_present": False,
        },
        "wrist_isolation_feasibility": {
            "total_dataset_images": len(records),
            "carpal_count": carpal_count,
            "radius_total": radius_total,
            "radius_explicit_distal": radius_explicit_distal,
            "radius_explicit_proximal": radius_explicit_proximal,
            "radius_ambiguous_region_non_or_post_fracture": radius_ambiguous_region,
            "ulna_total": ulna_total,
            "ulna_explicit_distal": ulna_explicit_distal,
            "ulna_explicit_proximal": ulna_explicit_proximal,
            "ulna_ambiguous_region_non_or_post_fracture": ulna_ambiguous_region,
            "can_reliably_isolate_wrist_only_subset": False,
            "reason": (
                "17 skeletal bone_type categories exist; radius and ulna span both proximal (elbow) "
                "and distal (wrist) regions, and non_fracture/post_fracture rows lack proximal vs "
                "distal or radiographic-view metadata."
            ),
        },
        "task_feasibility": {
            "anatomical_region": "partially_supported_for_coarse_bone_type_only_not_wrist_region",
            "image_view": "unavailable",
            "fracture_classification": "partially_supported_exploratory_only_multi_body_region_and_no_patient_ids",
            "fracture_localization": "unavailable",
        },
    }

    return audit_report, records


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit OrthoFrac-XR dataset and generate splits.")
    parser.add_argument(
        "--dataset-root",
        type=Path,
        default=Path("ml/data/raw/orthofrac_xr"),
        help="Directory containing extracted OrthoFrac-XR files.",
    )
    parser.add_argument(
        "--report-out",
        type=Path,
        default=Path("ml/reports/dataset_audit.json"),
        help="Path to write JSON audit report.",
    )
    parser.add_argument(
        "--splits-dir",
        type=Path,
        default=Path("ml/data/splits"),
        help="Directory to write duplicate-grouped exploratory split manifests.",
    )
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)

    audit_report, records = run_audit(args.dataset_root)
    splits = build_exploratory_splits(records, seed=args.seed)
    audit_report["exploratory_split_summary"] = splits["metadata"]

    args.report_out.parent.mkdir(parents=True, exist_ok=True)
    args.report_out.write_text(json.dumps(audit_report, indent=2), encoding="utf-8")

    args.splits_dir.mkdir(parents=True, exist_ok=True)
    split_json = args.splits_dir / "orthofrac_xr_exploratory_splits.json"
    split_csv = args.splits_dir / "orthofrac_xr_exploratory_splits.csv"
    split_json.write_text(json.dumps(splits, indent=2), encoding="utf-8")

    with split_csv.open("w", encoding="utf-8", newline="") as f:
        fieldnames = [
            "rel_path",
            "image_id",
            "folder_class",
            "bone_type",
            "fracture_type",
            "sha256",
            "dhash",
            "split",
        ]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(splits["rows"])

    print(f"Wrote audit report to {args.report_out}")
    print(f"Wrote exploratory split manifests to {split_json} and {split_csv}")
    print(
        f"Images: {audit_report['image_audit']['total_images']}, "
        f"Decoding failures: {audit_report['image_audit']['decoding_failure_count']}, "
        f"Exact dup groups: {audit_report['duplicate_and_conflict_audit']['exact_sha256_duplicates']['duplicate_group_count']}, "
        f"Verified near-dup groups: {audit_report['duplicate_and_conflict_audit']['verified_near_duplicates_l1_le_2']['duplicate_group_count']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
