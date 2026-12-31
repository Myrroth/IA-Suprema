from __future__ import annotations

import tomllib
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class VoiceInstallationTests(unittest.TestCase):
    def test_voice_extra_declares_all_python_runtime_modules(self):
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        voice = project["optional-dependencies"]["voice"]
        normalized = [requirement.casefold() for requirement in voice]
        self.assertTrue(any(item.startswith("numpy") for item in normalized))
        self.assertTrue(any(item.startswith("onnxruntime") for item in normalized))
        self.assertTrue(any(item.startswith("vosk") for item in normalized))

    def test_arch_installer_exposes_native_pyaudio_to_the_project_venv(self):
        script = (ROOT / "scripts/install_arch.sh").read_text(encoding="utf-8")
        self.assertIn("python-pyaudio", script)
        self.assertIn("portaudio", script)
        self.assertIn("python -m venv --system-site-packages", script)
        self.assertIn('-e "${ROOT}[voice,desktop]"', script)
        self.assertIn("xdg-desktop-portal-kde", script)
        self.assertIn("pipewire", script)
        self.assertIn("gstreamer", script)
        self.assertIn("gst-plugin-pipewire", script)

    def test_voice_import_error_explains_arch_repair(self):
        source = (ROOT / "ia_suprema/voice.py").read_text(encoding="utf-8")
        self.assertIn("python-pyaudio portaudio", source)
        self.assertIn("scripts/install_arch.sh", source)


if __name__ == "__main__":
    unittest.main()
