import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ia_suprema.config import Settings


class SettingsTests(unittest.TestCase):
    def test_voice_autostart_defaults_to_off(self):
        self.assertFalse(Settings().voice_autostart)

    def test_voice_autostart_preference_is_persisted(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config_dir = root / "config"
            data_dir = root / "data"
            model_dir = data_dir / "models"
            with (
                patch("ia_suprema.config.APP_CONFIG_DIR", config_dir),
                patch("ia_suprema.config.APP_DATA_DIR", data_dir),
                patch("ia_suprema.config.MODEL_DIR", model_dir),
            ):
                settings = Settings(voice_autostart=True)
                settings.save()
                loaded = Settings.load()
                self.assertTrue(loaded.voice_autostart)

    def test_remove_root_revokes_and_persists_access(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            home = root / "home"
            projects = home / "projects"
            home.mkdir()
            projects.mkdir()
            config_dir = root / "config"
            data_dir = root / "data"
            model_dir = data_dir / "models"
            with (
                patch("ia_suprema.config.APP_CONFIG_DIR", config_dir),
                patch("ia_suprema.config.APP_DATA_DIR", data_dir),
                patch("ia_suprema.config.MODEL_DIR", model_dir),
            ):
                settings = Settings(approved_roots=[str(home), str(projects)])
                settings.save()
                self.assertTrue(settings.remove_root(str(projects)))
                self.assertEqual(settings.approved_roots, [str(home)])
                self.assertEqual(Settings.load().approved_roots, [str(home)])
                self.assertFalse(settings.remove_root(str(projects)))

    def test_invalid_voice_autostart_value_falls_back_to_off(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config_dir = root / "config"
            data_dir = root / "data"
            model_dir = data_dir / "models"
            config_dir.mkdir()
            (config_dir / "settings.json").write_text(
                json.dumps({"voice_autostart": "true"}), encoding="utf-8"
            )
            with (
                patch("ia_suprema.config.APP_CONFIG_DIR", config_dir),
                patch("ia_suprema.config.APP_DATA_DIR", data_dir),
                patch("ia_suprema.config.MODEL_DIR", model_dir),
            ):
                loaded = Settings.load()
                self.assertFalse(loaded.voice_autostart)


if __name__ == "__main__":
    unittest.main()
