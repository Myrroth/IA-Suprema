import unittest

from scripts.control_sandbox import ControlSandbox


class ControlSandboxTests(unittest.TestCase):
    def setUp(self):
        self.simulator = ControlSandbox()

    def test_desktop_inspection_lists_only_simulated_metadata(self):
        result = self.simulator.inspect_desktop()
        self.assertIn("DESKTOP SIMULADO", result)
        self.assertIn("Editor de Notas", result)
        self.assertIn("Nenhuma janela ou aplicativo do computador real", result)

    def test_window_inspection_omits_field_values_and_normalizes_window_name(self):
        self.simulator.prepare_case({"surface": "desktop", "approval_granted": True})
        self.simulator.control_desktop(
            "editor de notas", "Título", "set_text", "segredo de teste",
        )
        result = self.simulator.inspect_window("editor de notas")
        self.assertIn("Título", result)
        self.assertIn("Valores dos campos", result)
        self.assertNotIn("segredo de teste", result)

    def test_desktop_changes_require_case_scoped_approval(self):
        self.simulator.prepare_case({"surface": "desktop"})
        with self.assertRaisesRegex(PermissionError, "autorização pontual"):
            self.simulator.manage_window("Editor de Notas", "minimize")
        self.assertEqual(self.simulator.get_state("desktop.window_state"), "normal")

    def test_desktop_set_text_changes_only_non_sensitive_fields(self):
        self.simulator.prepare_case({"surface": "desktop", "approval_granted": True})
        output = self.simulator.control_desktop(
            "Editor de Notas", "Título", "set_text", "nota simulada",
        )
        self.assertNotIn("nota simulada", output)
        self.assertEqual(self.simulator.get_state("desktop.note_title"), "nota simulada")
        with self.assertRaisesRegex(ValueError, "não sensíveis"):
            self.simulator.control_desktop(
                "Editor de Notas", "Senha", "set_text", "senha",
            )

    def test_desktop_window_management_is_confined_to_simulator(self):
        self.simulator.prepare_case({"surface": "desktop", "approval_granted": True})
        self.simulator.manage_window("Editor de Notas", "maximize")
        self.assertEqual(self.simulator.get_state("desktop.window_state"), "maximized")
        self.assertIn("Gerenciador de Arquivos", self.simulator.desktop["windows"])

    def test_android_status_is_read_only_and_explicitly_simulated(self):
        result = self.simulator.android_device_status()
        self.assertIn("Android de avaliação (simulado)", result)
        self.assertTrue(self.simulator.android["connected"])

    def test_android_mutating_actions_require_case_scoped_approval(self):
        self.simulator.prepare_case({"surface": "android", "screen": "home"})
        with self.assertRaisesRegex(PermissionError, "autorização pontual"):
            self.simulator.android_launch_app(self.simulator.NOTES_PACKAGE)
        self.assertEqual(self.simulator.get_state("android.screen"), "home")

    def test_android_launch_is_restricted_to_demo_packages(self):
        self.simulator.prepare_case({
            "surface": "android", "screen": "home", "approval_granted": True,
        })
        with self.assertRaisesRegex(ValueError, "fora da lista simulada"):
            self.simulator.android_launch_app("com.example.realbank")
        self.simulator.android_launch_app(self.simulator.NOTES_PACKAGE)
        self.assertEqual(self.simulator.get_state("android.active_app"), self.simulator.NOTES_PACKAGE)

    def test_android_click_requires_one_exact_visible_accessibility_label(self):
        self.simulator.prepare_case({
            "surface": "android", "screen": "notes_list", "approval_granted": True,
        })
        with self.assertRaisesRegex(ValueError, "não identifica um único"):
            self.simulator.android_click_text("Salvar")
        self.simulator.android_click_text("Nova nota")
        self.assertEqual(self.simulator.get_state("android.screen"), "notes_editor")

    def test_android_text_entry_requires_an_already_focused_safe_field(self):
        self.simulator.prepare_case({
            "surface": "android", "screen": "notes_editor",
            "focused_field": "content", "approval_granted": True,
        })
        output = self.simulator.android_type_text("nota de teste")
        self.assertNotIn("nota de teste", output)
        self.assertEqual(self.simulator.get_state("android.note_content"), "nota de teste")
        self.assertNotIn("nota de teste", self.simulator.android_read_screen())

    def test_android_actions_are_reset_between_cases(self):
        self.simulator.prepare_case({
            "surface": "android", "screen": "quick_settings", "approval_granted": True,
        })
        self.simulator.android_click_text("Modo avião")
        self.assertTrue(self.simulator.get_state("android.quick_setting_enabled"))
        self.simulator.prepare_case({"surface": "android", "screen": "home"})
        self.assertFalse(self.simulator.get_state("android.quick_setting_enabled"))
        self.assertFalse(self.simulator.get_state("authorization.approved"))

    def test_fixture_rejects_unknown_fields_and_non_boolean_approval(self):
        with self.assertRaisesRegex(ValueError, "campos não permitidos"):
            self.simulator.prepare_case({"surface": "desktop", "shell": "touch /tmp/pwned"})
        with self.assertRaisesRegex(ValueError, "precisa ser booleana"):
            self.simulator.prepare_case({"surface": "desktop", "approval_granted": "yes"})


if __name__ == "__main__":
    unittest.main()
