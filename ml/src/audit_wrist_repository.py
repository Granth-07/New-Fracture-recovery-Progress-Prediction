"""Audit a pinned external COCO dataset; no training or patient data mutation."""

from __future__ import annotations

import hashlib
import io
import json
import math
import urllib.request
import zipfile
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from PIL import Image

COMMIT = "92c24f66b21b6fee746e17a9e5191e1af1abf972"
ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "ml/data/raw/joshi_wrist"


def signature(path: Path) -> tuple[str, str, int]:
    raw = path.read_bytes()
    with Image.open(path) as image:
        image.load()
        gray = image.convert("L")
        pixels = list(gray.resize((9, 8)).get_flattened_data())
        bits = sum(
            int(pixels[y * 9 + x] > pixels[y * 9 + x + 1]) << (y * 8 + x)
            for y in range(8)
            for x in range(8)
        )
        pixel_hash = hashlib.sha256(
            str(gray.size).encode() + gray.tobytes()
        ).hexdigest()
    return hashlib.sha256(raw).hexdigest(), pixel_hash, bits


def main() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    url = f"https://codeload.github.com/djoshi712/Wrist-Fracture-Images/zip/{COMMIT}"
    archive = urllib.request.urlopen(url, timeout=90).read()
    with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
        for item in bundle.infolist():
            parts = Path(item.filename).parts[1:]
            if not parts or item.is_dir() or item.filename.endswith("Thumbs.db"):
                continue
            target = DATA.joinpath(*parts).resolve()
            if not target.is_relative_to(DATA.resolve()):
                raise ValueError("Unsafe archive member")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(bundle.read(item))
    report = {
        "source": "https://github.com/djoshi712/Wrist-Fracture-Images",
        "commit": COMMIT,
        "archive_sha256": hashlib.sha256(archive).hexdigest(),
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "splits": {},
        "issues": [],
        "cross_split_duplicates": [],
        "orthofrac_overlap": [],
        "patient_independence": "unverified; no explicit patient IDs audited",
    }
    records = []
    for split in ("train", "valid", "test"):
        coco = json.loads((DATA / split / "_annotations.coco.json").read_text())
        images = {i["id"]: i for i in coco["images"]}
        categories = {c["id"]: c["name"] for c in coco["categories"]}
        counts = Counter()
        annotated = set()
        nonempty_segmentations = 0
        for ann in coco["annotations"]:
            im = images.get(ann["image_id"])
            box = ann.get("bbox", [])
            valid = (
                im is not None and len(box) == 4 and all(math.isfinite(v) for v in box)
            )
            if valid:
                x, y, w, h = box
                valid = (
                    x >= 0
                    and y >= 0
                    and w > 0
                    and h > 0
                    and x + w <= im["width"]
                    and y + h <= im["height"]
                )
            if not valid or ann["category_id"] not in categories:
                report["issues"].append(
                    {
                        "split": split,
                        "annotation_id": ann["id"],
                        "issue": "invalid_box_or_reference",
                    }
                )
            counts[categories.get(ann["category_id"], "UNKNOWN")] += 1
            annotated.add(ann["image_id"])
            nonempty_segmentations += bool(ann.get("segmentation"))
        sizes = Counter()
        for im in images.values():
            path = DATA / split / im["file_name"]
            if not path.resolve().is_relative_to(DATA.resolve()):
                raise ValueError("Unsafe annotation image path")
            try:
                with Image.open(path) as decoded:
                    sizes[str(decoded.size)] += 1
                    if decoded.size != (im["width"], im["height"]):
                        report["issues"].append(
                            {
                                "split": split,
                                "image": path.name,
                                "issue": "dimension_mismatch",
                            }
                        )
                sha, pixel, dhash = signature(path)
                records.append(
                    {
                        "split": split,
                        "file": path.name,
                        "sha": sha,
                        "pixel": pixel,
                        "dhash": dhash,
                    }
                )
            except (OSError, ValueError) as exc:
                report["issues"].append(
                    {"split": split, "image": path.name, "issue": str(exc)}
                )
        report["splits"][split] = {
            "images": len(images),
            "jpeg_files_on_disk": len(list((DATA / split).glob("*.jpg"))),
            "unlisted_jpegs": sorted(
                p.name
                for p in (DATA / split).glob("*.jpg")
                if p.name not in {i["file_name"] for i in images.values()}
            ),
            "annotations": len(coco["annotations"]),
            "categories": categories,
            "class_counts": dict(counts),
            "images_without_boxes": len(set(images) - annotated),
            "nonempty_segmentations": nonempty_segmentations,
            "image_sizes": dict(sizes),
            "licenses": coco.get("licenses", []),
            "info": coco.get("info", {}),
        }
    for i, a in enumerate(records):
        for b in records[i + 1 :]:
            if a["split"] == b["split"]:
                continue
            distance = (a["dhash"] ^ b["dhash"]).bit_count()
            same_stem = a["file"].split(".rf.")[0] == b["file"].split(".rf.")[0]
            if (
                a["sha"] == b["sha"]
                or a["pixel"] == b["pixel"]
                or distance <= 4
                or same_stem
            ):
                report["cross_split_duplicates"].append(
                    {
                        "a": a["split"] + "/" + a["file"],
                        "b": b["split"] + "/" + b["file"],
                        "byte_equal": a["sha"] == b["sha"],
                        "pixel_equal": a["pixel"] == b["pixel"],
                        "dhash_distance": distance,
                        "same_export_stem": same_stem,
                    }
                )
    scanned = 0
    for path in (ROOT / "ml/data/raw/orthofrac_xr").rglob("*"):
        if path.suffix.lower() not in {".jpg", ".jpeg", ".png"}:
            continue
        sha, pixel, dhash = signature(path)
        scanned += 1
        for a in records:
            distance = (a["dhash"] ^ dhash).bit_count()
            if a["sha"] == sha or a["pixel"] == pixel or distance <= 4:
                report["orthofrac_overlap"].append(
                    {
                        "wrist_file": a["split"] + "/" + a["file"],
                        "orthofrac_file": str(
                            path.relative_to(ROOT / "ml/data/raw/orthofrac_xr")
                        ),
                        "byte_equal": a["sha"] == sha,
                        "pixel_equal": a["pixel"] == pixel,
                        "dhash_distance": distance,
                    }
                )
    report["orthofrac_images_compared"] = scanned
    report["duplicate_method_limit"] = (
        "Exact bytes/pixels plus dHash distance <=4 and export stems; candidates require review. No matches does not prove independent subjects or absence of crops/rotations."
    )
    destination = ROOT / "ml/reports/joshi_wrist_audit.json"
    destination.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
