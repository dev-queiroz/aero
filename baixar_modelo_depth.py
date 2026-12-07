"""Explicit opt-in installer for the MiDaS v2.1 small ONNX relative-depth model."""

import hashlib
import urllib.request
from pathlib import Path


ROOT = Path(__file__).parent
MODEL_DIR = ROOT / "modelos" / "midas"
MODEL_NAME = "model-small.onnx"
MODEL_URL = "https://github.com/isl-org/MiDaS/releases/download/v2_1/model-small.onnx"
MODEL_SHA256 = "2d8c6cb8f415229daf1eb041024208e2608c9f98e17c81cc7c6ecb449c56fd58"


def verify_model(path):
    digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    if digest != MODEL_SHA256:
        raise ValueError(f"SHA-256 mismatch for {Path(path).name}: {digest}")
    return digest


def install():
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    destination = MODEL_DIR / MODEL_NAME
    if not destination.exists():
        temporary = destination.with_suffix(destination.suffix + ".part")
        try:
            urllib.request.urlretrieve(MODEL_URL, temporary)
            verify_model(temporary)
            temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)
    digest = verify_model(destination)
    print(f"{destination} SHA-256 {digest}")
    print("Licença upstream indicada pelo repositório MiDaS: MIT")
    return destination


if __name__ == "__main__":
    install()
