import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import ia_suprema.config as config_module
from ia_suprema.config import Settings


class SettingsContextTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.config_dir = root / "config"
        self.data_dir = root / "data"
        self.model_dir = self.data_dir / "models"

    def tearDown(self):
        self.temp.cleanup()

    def _load_with_temp_paths(self):
        with patch.object(config_module, "APP_CONFIG_DIR", self.config_dir), patch.object(
            config_module, "APP_DATA_DIR", self.data_dir
        ), patch.object(config_module, "MODEL_DIR", self.model_dir):
            return Settings.load()

    def test_old_default_context_is_migrated_to_16k(self):
        self.config_dir.mkdir(parents=True)
        (self.config_dir / "settings.json").write_text(
            json.dumps({"context_size": 2048, "approved_roots": []}),
            encoding="utf-8",
        )
        result = self._load_with_temp_paths()
        self.assertEqual(result.context_size, 16384)
        stored = json.loads((self.config_dir / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(stored["context_size"], 16384)

    def test_previous_8k_context_is_migrated_to_16k(self):
        self.config_dir.mkdir(parents=True)
        (self.config_dir / "settings.json").write_text(
            json.dumps({"context_size": 8192, "approved_roots": []}),
            encoding="utf-8",
        )
        result = self._load_with_temp_paths()
        self.assertEqual(result.context_size, 16384)

    def test_context_setting_is_bounded_to_32k(self):
        self.config_dir.mkdir(parents=True)
        (self.config_dir / "settings.json").write_text(
            json.dumps({"context_size": 65536, "approved_roots": []}),
            encoding="utf-8",
        )
        result = self._load_with_temp_paths()
        self.assertEqual(result.context_size, 32768)

    def test_default_context_is_16k(self):
        self.assertEqual(Settings().context_size, 16384)


if __name__ == "__main__":
    unittest.main()
