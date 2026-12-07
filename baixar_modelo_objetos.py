"""Explicitly download the ignored, locally-run OpenCV Zoo YOLOX INT8 model."""

import hashlib
import urllib.request
from pathlib import Path


ROOT = Path(__file__).parent
MODEL_DIR = ROOT / "modelos"
FILES = {
    "object_detection_yolox_2022nov_int8bq.onnx": (
        "https://huggingface.co/opencv/object_detection_yolox/resolve/main/"
        "object_detection_yolox_2022nov_int8bq.onnx?download=true",
        "dcaae0aaa2fea4167f89235ee340eb869d3707b25712218d4c7ce921ac90e2ba"),
    "coco.names": (
        "https://raw.githubusercontent.com/pjreddie/darknet/master/data/coco.names",
        "634a1132eb33f8091d60f2c346ababe8b905ae08387037aed883953b7329af84"),
}


def verify(path, expected):
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != expected:
        raise ValueError(f"SHA-256 mismatch for {path.name}: {digest}")
    return digest


def install():
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    for name, (url, expected) in FILES.items():
        destination = MODEL_DIR / name
        if not destination.exists():
            temporary = destination.with_suffix(destination.suffix + ".part")
            try:
                urllib.request.urlretrieve(url, temporary)
                verify(temporary, expected)
                temporary.replace(destination)
            finally:
                temporary.unlink(missing_ok=True)
        else:
            verify(destination, expected)
        print(f"{name} SHA-256 {expected}")


if __name__ == "__main__":
    install()
