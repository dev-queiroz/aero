import hashlib
import tempfile
import unittest
from pathlib import Path

from baixar_modelo_nanodet import MODEL_SHA256, verify_model


class NanoDetModelArtifactTests(unittest.TestCase):
    def test_model_hash_verification_is_explicit_and_rejects_changed_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "model.onnx"
            path.write_bytes(b"expected")
            digest = hashlib.sha256(b"expected").hexdigest()
            self.assertEqual(verify_model(path, digest), path)
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                verify_model(path, MODEL_SHA256)


if __name__ == "__main__":
    unittest.main()
