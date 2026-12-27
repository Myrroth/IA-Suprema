import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import download_model


class ModelDownloadValidationTests(unittest.TestCase):
    def test_sha256_is_streamed_in_chunks(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "model.gguf"
            content = b"model data" * 10000
            target.write_bytes(content)
            self.assertEqual(
                download_model.sha256_file(target),
                hashlib.sha256(content).hexdigest(),
            )

    def test_valid_model_requires_expected_size_and_hash(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "model.gguf"
            content = b"known model"
            target.write_bytes(content)
            expected = hashlib.sha256(content).hexdigest()
            with patch.object(download_model, "MINIMUM_BYTES", len(content)),                  patch.object(download_model, "SHA256", expected):
                self.assertTrue(download_model.is_valid_model(target))

    def test_invalid_checksum_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "model.gguf"
            target.write_bytes(b"tampered model")
            with patch.object(download_model, "MINIMUM_BYTES", 1),                  patch.object(download_model, "SHA256", "0" * 64):
                self.assertFalse(download_model.is_valid_model(target))

    def test_incomplete_model_is_rejected_without_hashing(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "model.gguf"
            target.write_bytes(b"tiny")
            with patch.object(download_model, "MINIMUM_BYTES", 10):
                self.assertFalse(download_model.is_valid_model(target))


if __name__ == "__main__":
    unittest.main()
