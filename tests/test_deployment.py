from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from ia_suprema.config import Settings
from ia_suprema.runtime import LocalModelRuntime


ROOT = Path(__file__).resolve().parents[1]


class DeploymentSafetyTests(unittest.TestCase):
    def test_installed_launcher_invokes_launch_script_through_bash(self):
        installer = (ROOT / "scripts" / "install_arch.sh").read_text(encoding="utf-8")
        self.assertIn('exec bash %q "$@"', installer)

    def test_user_service_enforces_hard_memory_cap_and_no_swap(self):
        installer = (ROOT / "scripts" / "install_arch.sh").read_text(encoding="utf-8")
        self.assertIn("MemoryHigh=3584M", installer)
        self.assertIn("MemoryMax=4G", installer)
        self.assertIn("MemorySwapMax=0", installer)
        self.assertIn("luma.service", installer)
        self.assertIn("systemctl --user daemon-reload", installer)
        self.assertIn("systemctl --user enable luma.service", installer)
        self.assertIn("habilitada para iniciar automaticamente no login", installer)

    def test_launch_script_starts_one_background_service_and_reopens_it(self):
        launcher = (ROOT / "scripts" / "launch.sh").read_text(encoding="utf-8")
        self.assertIn("/sys/fs/cgroup/cgroup.controllers", launcher)
        self.assertIn("systemctl --user start --no-block luma.service", launcher)
        self.assertIn("--kill-whom=main --signal=SIGUSR1 luma.service", launcher)
        self.assertNotIn("systemd-run --user --scope", launcher)

    def test_runtime_can_attach_to_a_healthy_shared_model_without_owning_it(self):
        runtime = LocalModelRuntime(Settings(), attach_existing=True)
        with patch.object(runtime, "ready", return_value=True), \
             patch("ia_suprema.runtime.subprocess.Popen") as popen:
            runtime.start()
            self.assertTrue(runtime._attached_to_external)
            popen.assert_not_called()
            runtime.stop()
            self.assertFalse(runtime._attached_to_external)

    def test_runtime_starts_its_own_model_when_attachment_is_disabled(self):
        with tempfile.TemporaryDirectory() as folder:
            model = Path(folder) / "model.gguf"
            model.write_bytes(b"dummy")
            runtime = LocalModelRuntime(Settings(model_path=str(model)))
            process = Mock()
            process.poll.return_value = None
            with patch("ia_suprema.runtime.APP_DATA_DIR", Path(folder) / "data"), \
                 patch("ia_suprema.runtime.shutil.which", return_value="/usr/bin/llama-server"), \
                 patch("ia_suprema.runtime.subprocess.Popen", return_value=process) as popen, \
                 patch.object(runtime, "ready", side_effect=[False, True]):
                runtime.start()
                popen.assert_called_once()
                runtime.stop()

    def test_runtime_forces_cpu_only_and_localhost(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            model = root / "model.gguf"
            model.write_bytes(b"dummy")
            data_dir = root / "app-data"
            settings = Settings(model_path=str(model), context_size=2048, threads=6)
            runtime = LocalModelRuntime(settings)
            process = Mock()
            process.poll.return_value = None

            with (
                patch("ia_suprema.runtime.APP_DATA_DIR", data_dir),
                patch("ia_suprema.runtime.shutil.which", return_value="/usr/bin/llama-server"),
                patch("ia_suprema.runtime.subprocess.Popen", return_value=process) as popen,
                patch.object(runtime, "ready", return_value=True),
            ):
                runtime.start()
                args = popen.call_args.args[0]
                self.assertIn("--host", args)
                self.assertEqual(args[args.index("--host") + 1], "127.0.0.1")
                self.assertIn("--n-gpu-layers", args)
                self.assertEqual(args[args.index("--n-gpu-layers") + 1], "0")
                self.assertEqual(args[args.index("--ctx-size") + 1], "2048")
                self.assertEqual(args[args.index("--parallel") + 1], "1")
                self.assertEqual(args[args.index("--batch-size") + 1], "256")
                self.assertEqual(args[args.index("--ubatch-size") + 1], "64")
                runtime.stop()


if __name__ == "__main__":
    unittest.main()
