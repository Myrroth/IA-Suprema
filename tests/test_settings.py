import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ia_suprema.config import Settings


class SettingsTests(unittest.TestCase):
    def test_voice_autostart_defaults_to_on(self):
        self.assertTrue(Settings().voice_autostart)

    def test_autonomy_and_home_access_default_to_on(self):
        settings = Settings()
        self.assertTrue(settings.autonomous_mode)
        self.assertTrue(settings.full_home_access)

    def test_desktop_access_defaults_to_off(self):
        self.assertFalse(Settings().desktop_access_enabled)

    def test_visual_desktop_permissions_default_to_off(self):
        settings = Settings()
        self.assertFalse(settings.screen_capture_enabled)
        self.assertFalse(settings.desktop_visual_control_enabled)

    def test_persistent_desktop_permission_is_explicit_opt_in(self):
        self.assertFalse(Settings().desktop_visual_persistence_requested)

    def test_persistent_desktop_preference_is_saved_without_portal_session_state(self):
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
                settings = Settings(desktop_visual_persistence_requested=True)
                settings.save()
                loaded = Settings.load()
                self.assertTrue(loaded.desktop_visual_persistence_requested)
                self.assertFalse(loaded.desktop_visual_control_enabled)
                saved = json.loads((config_dir / "settings.json").read_text(encoding="utf-8"))
                self.assertNotIn("desktop_restore_token", saved)

    def test_invalid_persistent_desktop_preference_defaults_to_off(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config_dir = root / "config"
            data_dir = root / "data"
            model_dir = data_dir / "models"
            config_dir.mkdir()
            (config_dir / "settings.json").write_text(json.dumps({
                "desktop_visual_persistence_requested": "yes",
            }), encoding="utf-8")
            with (
                patch("ia_suprema.config.APP_CONFIG_DIR", config_dir),
                patch("ia_suprema.config.APP_DATA_DIR", data_dir),
                patch("ia_suprema.config.MODEL_DIR", model_dir),
            ):
                loaded = Settings.load()
                self.assertFalse(loaded.desktop_visual_persistence_requested)

    def test_portal_permissions_are_not_restored_after_process_restart(self):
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
                settings = Settings(screen_capture_enabled=True, desktop_visual_control_enabled=True)
                settings.save()
                loaded = Settings.load()
                self.assertFalse(loaded.screen_capture_enabled)
                self.assertFalse(loaded.desktop_visual_control_enabled)
                saved = json.loads((config_dir / "settings.json").read_text(encoding="utf-8"))
                self.assertFalse(saved["screen_capture_enabled"])
                self.assertFalse(saved["desktop_visual_control_enabled"])

    def test_visual_control_is_revoked_when_screen_capture_is_off(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config_dir = root / "config"
            data_dir = root / "data"
            model_dir = data_dir / "models"
            config_dir.mkdir()
            (config_dir / "settings.json").write_text(json.dumps({
                "screen_capture_enabled": False,
                "desktop_visual_control_enabled": True,
                "voice_autostart": True,
                "voice_autostart_configured": True,
            }), encoding="utf-8")
            with (
                patch("ia_suprema.config.APP_CONFIG_DIR", config_dir),
                patch("ia_suprema.config.APP_DATA_DIR", data_dir),
                patch("ia_suprema.config.MODEL_DIR", model_dir),
            ):
                loaded = Settings.load()
                self.assertFalse(loaded.desktop_visual_control_enabled)

    def test_desktop_access_opt_in_is_persisted(self):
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
                settings = Settings(desktop_access_enabled=True)
                settings.save()
                self.assertTrue(Settings.load().desktop_access_enabled)

    def test_missing_desktop_access_setting_migrates_to_disabled(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config_dir = root / "config"
            data_dir = root / "data"
            model_dir = data_dir / "models"
            config_dir.mkdir()
            (config_dir / "settings.json").write_text(
                json.dumps({
                    "autonomous_mode": True,
                    "full_home_access": True,
                    "voice_autostart": True,
                    "voice_autostart_configured": True,
                }),
                encoding="utf-8",
            )
            with (
                patch("ia_suprema.config.APP_CONFIG_DIR", config_dir),
                patch("ia_suprema.config.APP_DATA_DIR", data_dir),
                patch("ia_suprema.config.MODEL_DIR", model_dir),
            ):
                loaded = Settings.load()
                self.assertFalse(loaded.desktop_access_enabled)
                self.assertIn("desktop_access_enabled", json.loads(
                    (config_dir / "settings.json").read_text(encoding="utf-8")
                ))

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
                settings = Settings(voice_autostart=True, voice_autostart_configured=True)
                settings.save()
                loaded = Settings.load()
                self.assertTrue(loaded.voice_autostart)

    def test_legacy_voice_opt_in_default_migrates_to_hands_free_once(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config_dir = root / "config"
            data_dir = root / "data"
            model_dir = data_dir / "models"
            config_dir.mkdir()
            (config_dir / "settings.json").write_text(
                json.dumps({"voice_autostart": False}), encoding="utf-8"
            )
            with (
                patch("ia_suprema.config.APP_CONFIG_DIR", config_dir),
                patch("ia_suprema.config.APP_DATA_DIR", data_dir),
                patch("ia_suprema.config.MODEL_DIR", model_dir),
            ):
                loaded = Settings.load()
                self.assertTrue(loaded.voice_autostart)
                self.assertTrue(loaded.voice_autostart_configured)
                loaded.voice_autostart = False
                loaded.voice_autostart_configured = True
                loaded.save()
                self.assertFalse(Settings.load().voice_autostart)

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

    def test_invalid_voice_autostart_value_defaults_to_hands_free(self):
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
                self.assertTrue(loaded.voice_autostart)


if __name__ == "__main__":
    unittest.main()
