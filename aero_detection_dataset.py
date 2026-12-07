"""Prepare a small Open Images V7 validation sample for local detector evaluation.

Downloads public dataset metadata and selected CVDF-hosted images only on explicit run.
Individual Open Images metadata declares CC BY 2.0, but upstream does not warrant it;
the manifest retains original author, landing URL and license for independent audit.
"""

import argparse
import csv
import hashlib
import json
import urllib.error
import urllib.request
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np


SOURCES = {
    "metadata.csv": "https://storage.googleapis.com/openimages/2018_04/validation/validation-images-with-rotation.csv",
    "boxes.csv": "https://storage.googleapis.com/openimages/v5/validation-annotations-bbox.csv",
    "classes.csv": "https://storage.googleapis.com/openimages/v7/oidv7-class-descriptions-boxable.csv",
}
COCO_NAME = {"Person": "person", "Car": "car", "Dog": "dog", "Cat": "cat"}
LICENSE = "https://creativecommons.org/licenses/by/2.0/"


def _download(url, destination):
    req = urllib.request.Request(url, headers={"User-Agent": "AERO-offline-evaluation/1.0"})
    with urllib.request.urlopen(req, timeout=30) as reply:
        data = reply.read()
    destination.write_bytes(data)
    return data


def prepare(root, per_class=5):
    if per_class < 1:
        raise ValueError("per_class must be positive")
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    for filename, url in SOURCES.items():
        if not (root / filename).exists():
            _download(url, root / filename)
    classes = {mid: display for mid, display in csv.reader((root / "classes.csv").open())}
    boxes = defaultdict(list)
    for row in csv.DictReader((root / "boxes.csv").open()):
        label = COCO_NAME.get(classes.get(row["LabelName"]))
        if label and row["IsGroupOf"] == "0" and row["IsDepiction"] == "0":
            boxes[row["ImageID"]].append({
                "label": label,
                "box_normalized": [float(row["XMin"]), float(row["YMin"]),
                                   float(row["XMax"]), float(row["YMax"])],
            })
    metadata = {row["ImageID"]: row for row in csv.DictReader((root / "metadata.csv").open())}
    eligible = {image_id: row for image_id, row in metadata.items()
                if image_id in boxes and row["License"] == LICENSE and not row["Rotation"]
                and 0 < int(row["OriginalSize"] or 0) <= 1_000_000}
    chosen = set()
    entries = []
    unavailable = []
    for label in COCO_NAME.values():
        ranked = sorted((image_id for image_id in eligible
                         if any(box["label"] == label for box in boxes[image_id])
                         and image_id not in chosen),
                        key=lambda image_id: hashlib.sha256(image_id.encode()).hexdigest())
        count = 0
        for image_id in ranked:
            file = f"{image_id}.jpg"
            path = root / file
            try:
                landing_request = urllib.request.Request(
                    eligible[image_id]["OriginalLandingURL"],
                    headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(landing_request, timeout=15) as reply:
                    landing_html = reply.read().decode("utf-8", "ignore")
                if f'"license": "{LICENSE}"' not in landing_html:
                    raise ValueError("original page does not confirm CC BY 2.0")
                data = path.read_bytes() if path.exists() else _download(
                    f"https://open-images-dataset.s3.amazonaws.com/validation/{file}", path)
                frame = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
                if frame is None:
                    raise ValueError("invalid image")
            except (OSError, urllib.error.URLError, ValueError) as exc:
                unavailable.append({"id": image_id, "reason": type(exc).__name__})
                path.unlink(missing_ok=True)
                continue
            row = eligible[image_id]
            chosen.add(image_id)
            entries.append({"id": image_id, "file": file,
                            "sha256": hashlib.sha256(data).hexdigest(),
                            "author": row["Author"], "title": row["Title"],
                            "original_url": row["OriginalURL"],
                            "original_landing_url": row["OriginalLandingURL"],
                            "license": row["License"],
                            "original_page_license_verified": True,
                            "ground_truth": boxes[image_id]})
            count += 1
            if count == per_class:
                break
        if count < per_class:
            raise RuntimeError(f"Only {count}/{per_class} usable {label} images")
    manifest = {
        "dataset": "Open Images V7 validation, CC BY 2.0 listed images / CC BY 4.0 annotations",
        "sample_selection": f"SHA-256(ImageID) order, first {per_class} usable images per selected class; image ID unique; no rotations; original size <=1 MB; no group/depiction boxes",
        "classes": list(COCO_NAME.values()),
        "metadata_sources": SOURCES,
        "license_notice": "Each selected Flickr landing page displayed CC BY 2.0 at sampling time; rights may change; verify again before redistribution.",
        "unavailable": unavailable, "images": entries,
    }
    destination = root / "manifest.json"
    destination.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return destination


def fetch_fixed_sample(manifest_path, root):
    """Fetch exactly the committed sample; reject changed image bytes."""
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    for item in manifest["images"]:
        if item["license"] != LICENSE:
            raise ValueError(f"Unexpected license metadata: {item['id']}")
        path = root / item["file"]
        data = path.read_bytes() if path.exists() else _download(
            f"https://open-images-dataset.s3.amazonaws.com/validation/{item['file']}", path)
        if hashlib.sha256(data).hexdigest() != item["sha256"]:
            path.unlink(missing_ok=True)
            raise ValueError(f"Image content changed: {item['id']}")
    return len(manifest["images"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path,
                        default=Path("resultados/datasets/openimages-v7-detector"))
    parser.add_argument("--per-class", type=int, default=5)
    parser.add_argument("--fixed-manifest", type=Path,
                        help="Download exact committed IDs and verify their hashes")
    args = parser.parse_args()
    if args.fixed_manifest:
        print(f"verified {fetch_fixed_sample(args.fixed_manifest, args.output_dir)} images")
    else:
        print(prepare(args.output_dir, args.per_class))
