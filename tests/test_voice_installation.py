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

    def test_arch_installer_installs_native_atspi_dependencies(self):
        script = (ROOT / "scripts/install_arch.sh").read_text(encoding="utf-8")
        self.assertIn("at-spi2-core", script)
        self.assertIn("python-atspi", script)

    def test_web_runtime_prepares_system_site_packages_and_all_runtime_extras(self):
        script = (ROOT / "scripts/prepare_web_environment.sh").read_text(encoding="utf-8")
        self.assertIn("uv venv --system-site-packages", script)
        self.assertIn("include-system-site-packages", script)
        self.assertIn("uv sync --extra web --extra desktop --extra voice", script)
        self.assertIn("dbus_next", script)
        self.assertIn("vosk", script)
        self.assertIn("pyatspi", script)

    def test_web_entrypoints_share_the_prepared_runtime(self):
        runner = (ROOT / "scripts/run_web.sh").read_text(encoding="utf-8")
        service = (ROOT / "scripts/install_web_service.sh").read_text(encoding="utf-8")
        self.assertIn("prepare_web_environment.sh", runner)
        self.assertIn("prepare_web_environment.sh", service)
        self.assertIn("--extra desktop --extra voice", runner)

    def test_voice_import_error_explains_arch_repair(self):
        source = (ROOT / "ia_suprema/voice.py").read_text(encoding="utf-8")
        self.assertIn("python-pyaudio portaudio", source)
        self.assertIn("scripts/install_arch.sh", source)


if __name__ == "__main__":
    unittest.main()
