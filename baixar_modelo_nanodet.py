"""Opt-in SHA-256-verified fetch of the free OpenCV Zoo NanoDet-Plus ONNX model."""

import argparse
import hashlib
import os
from pathlib import Path
import tempfile
from urllib.request import Request, urlopen


MODEL_URL = ("https://huggingface.co/opencv/opencv_zoo/resolve/main/models/"
             "object_detection_nanodet/object_detection_nanodet_2022nov.onnx")
MODEL_SHA256 = "4b82da9944b88577175ee23a459dce2e26e6e4be573def65b1055dc2d9720186"
MODEL_SIZE = 3_800_954
MODEL_PATH = Path(__file__).parent / "modelos" / "nanodet" / "object_detection_nanodet_2022nov.onnx"


def verify_model(path, expected_sha256=MODEL_SHA256):
    path = Path(path)
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual != expected_sha256:
        raise ValueError(f"NanoDet model SHA-256 mismatch: {actual}")
    return path


def download_model(path=MODEL_PATH):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return verify_model(path)
    request = Request(MODEL_URL, headers={"User-Agent": "AERO-local-model/1.0"})
    with urlopen(request, timeout=60) as response:
        data = response.read(MODEL_SIZE + 1)
    if len(data) != MODEL_SIZE:
        raise ValueError(f"NanoDet model byte length mismatch: {len(data)}")
    if hashlib.sha256(data).hexdigest() != MODEL_SHA256:
        raise ValueError("NanoDet model SHA-256 mismatch")
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
        verify_model(temporary)
        Path(temporary).replace(path)
    except Exception:
        Path(temporary).unlink(missing_ok=True)
        raise
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=MODEL_PATH)
    args = parser.parse_args()
    print(download_model(args.output))
