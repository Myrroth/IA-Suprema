import unittest

from ia_suprema.desktop_accessibility import (
    control_accessible_desktop, control_accessible_window, inspect_accessible_desktop, inspect_accessible_window,
)


class FakeStateSet:
    def __init__(self, values=()):
        self.values = set(values)

    def contains(self, value):
        return value in self.values


class FakeNode:
    def __init__(self, name="", role="panel", children=None, states=()):
        self.name = name
        self.role = role
        self.children = list(children or [])
        self.states = FakeStateSet(states)
        self.text_reads = 0

    def getName(self):
        return self.name

    def getRoleName(self):
        return self.role

    def getState(self):
        return self.states

    def getChildCount(self):
        return len(self.children)

    def getChildAtIndex(self, index):
        return self.children[index]

    def getText(self, *_args):
        self.text_reads += 1
        raise AssertionError("AT-SPI Text must never be queried")


class FakeRegistry:
    desktop = None

    @classmethod
    def getDesktop(cls, _index):
        return cls.desktop


class FakeAtspi:
    Registry = FakeRegistry
    STATE_SHOWING = "showing"
    STATE_FOCUSED = "focused"
    STATE_SENSITIVE = "sensitive"



class FakeActionInterface:
    nActions = 1

    def __init__(self):
        self.called = False

    def getName(self, _index):
        return "click"

    def doAction(self, _index):
        self.called = True
        return True


class FakeEditableText:
    def __init__(self):
        self.value = ""

    def setTextContents(self, value):
        self.value = value
        return True


class ActionNode(FakeNode):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.action_interface = FakeActionInterface()
        self.editable_interface = FakeEditableText()

    def queryAction(self):
        return self.action_interface

    def queryEditableText(self):
        return self.editable_interface



class FakeWindowActionInterface:
    def __init__(self, names):
        self.names = list(names)
        self.nActions = len(self.names)
        self.called_index = None

    def getName(self, index):
        return self.names[index]

    def doAction(self, index):
        self.called_index = index
        return True


class WindowActionNode(FakeNode):
    def __init__(self, name, role="frame", actions=("close",), children=None):
        super().__init__(name, role, children=children)
        self.action_interface = FakeWindowActionInterface(actions)

    def queryAction(self):
        return self.action_interface


class DesktopAccessibilityTests(unittest.TestCase):
    def inspect(self, desktop, **kwargs):
        FakeRegistry.desktop = desktop
        return inspect_accessible_desktop(FakeAtspi, **kwargs)

    def test_reports_window_controls_and_states(self):
        button = FakeNode("Nova guia", "push button", states=("showing", "sensitive"))
        window = FakeNode("Brave", "frame", children=[button], states=("showing",))
        app = FakeNode("Brave Browser", "application", children=[window])
        desktop = FakeNode(role="desktop", children=[app])

        result = self.inspect(desktop)
        self.assertIn("Brave Browser", result)
        self.assertIn("frame: Brave", result)
        self.assertIn("push button: Nova guia", result)
        self.assertIn("visível", result)
        self.assertIn("habilitado", result)

    def test_omits_text_and_password_values(self):
        text = FakeNode("conteúdo digitado secreto", "text")
        password = FakeNode("minha-senha", "password text")
        window = FakeNode("Editor", "frame", children=[text, password])
        desktop = FakeNode(role="desktop", children=[window])

        result = self.inspect(desktop)
        self.assertIn("[conteúdo omitido]", result)
        self.assertNotIn("conteúdo digitado secreto", result)
        self.assertNotIn("minha-senha", result)
        self.assertEqual(text.text_reads, 0)
        self.assertEqual(password.text_reads, 0)

    def test_does_not_read_accessible_text_interface(self):
        text = FakeNode("segredo", "text")
        desktop = FakeNode(role="desktop", children=[text])
        self.inspect(desktop)
        self.assertEqual(text.text_reads, 0)

    def test_omits_static_page_text_nodes(self):
        heading = FakeNode("saldo bancário confidencial", "heading")
        paragraph = FakeNode("mensagem privada", "paragraph")
        desktop = FakeNode(role="desktop", children=[heading, paragraph])
        result = self.inspect(desktop)
        self.assertNotIn("saldo bancário confidencial", result)
        self.assertNotIn("mensagem privada", result)

    def test_limits_tree_size_and_depth(self):
        children = [FakeNode(f"Botão {i}", "push button") for i in range(10)]
        window = FakeNode("Aplicativo", "frame", children=children)
        desktop = FakeNode(role="desktop", children=[window])
        result = self.inspect(desktop, max_nodes=4)
        self.assertIn("árvore reduzida", result)
        self.assertLessEqual(result.count("\n- ") + result.count("\n  - "), 4)

    def test_empty_accessibility_tree_explains_limitation(self):
        result = self.inspect(FakeNode(role="desktop"))
        self.assertIn("não apresentou janelas", result)



    def test_activates_one_exact_named_button(self):
        button = ActionNode("Salvar", "push button")
        window = FakeNode("Editor", "frame", children=[button])
        desktop = FakeNode(role="desktop", children=[window])
        FakeRegistry.desktop = desktop

        result = control_accessible_desktop(
            "Editor", "Salvar", "activate", accessibility_module=FakeAtspi
        )
        self.assertIn("aceitou a solicitação de ativação", result)
        self.assertTrue(button.action_interface.called)

    def test_fills_non_sensitive_entry_without_reading_its_value(self):
        entry = ActionNode("Pesquisar", "entry")
        window = FakeNode("Brave", "frame", children=[entry])
        desktop = FakeNode(role="desktop", children=[window])
        FakeRegistry.desktop = desktop

        result = control_accessible_desktop(
            "Brave", "Pesquisar", "set_text", "CachyOS",
            accessibility_module=FakeAtspi,
        )
        self.assertIn("aceitou a solicitação de preenchimento", result)
        self.assertEqual(entry.editable_interface.value, "CachyOS")
        self.assertEqual(entry.text_reads, 0)

    def test_never_fills_password_fields(self):
        password = ActionNode("Senha", "password text")
        window = FakeNode("Login", "frame", children=[password])
        desktop = FakeNode(role="desktop", children=[window])
        FakeRegistry.desktop = desktop

        with self.assertRaisesRegex(RuntimeError, "senha"):
            control_accessible_desktop(
                "Login", "Senha", "set_text", "secret",
                accessibility_module=FakeAtspi,
            )
        self.assertEqual(password.editable_interface.value, "")

    def test_refuses_ambiguous_control_names(self):
        first = ActionNode("Abrir", "push button")
        second = ActionNode("Abrir", "push button")
        window = FakeNode("Editor", "frame", children=[first, second])
        desktop = FakeNode(role="desktop", children=[window])
        FakeRegistry.desktop = desktop

        with self.assertRaisesRegex(RuntimeError, "ambiguidade"):
            control_accessible_desktop(
                "Editor", "Abrir", "activate", accessibility_module=FakeAtspi
            )
        self.assertFalse(first.action_interface.called)
        self.assertFalse(second.action_interface.called)


    def test_can_clear_a_non_sensitive_text_field(self):
        entry = ActionNode("Pesquisar", "entry")
        window = FakeNode("Brave", "frame", children=[entry])
        FakeRegistry.desktop = FakeNode(role="desktop", children=[window])

        control_accessible_desktop(
            "Brave", "Pesquisar", "set_text", "",
            accessibility_module=FakeAtspi,
        )
        self.assertEqual(entry.editable_interface.value, "")


    def test_manages_window_using_exact_atspi_action(self):
        window = WindowActionNode("Brave", actions=("close", "minimize", "maximize", "restore"))
        FakeRegistry.desktop = FakeNode(role="desktop", children=[window])

        result = control_accessible_window("Brave", "minimize", accessibility_module=FakeAtspi)

        self.assertIn("minimizada", result)
        self.assertEqual(window.action_interface.called_index, 1)

    def test_window_close_does_not_terminate_the_application_process(self):
        window = WindowActionNode("Editor", actions=("close",))
        FakeRegistry.desktop = FakeNode(role="desktop", children=[window])

        result = control_accessible_window("Editor", "close", accessibility_module=FakeAtspi)

        self.assertIn("fecha somente a janela", result)
        self.assertIn("não encerra processos", result)

    def test_window_management_refuses_duplicate_window_names(self):
        first = WindowActionNode("Editor", actions=("close",))
        second = WindowActionNode("Editor", actions=("close",))
        FakeRegistry.desktop = FakeNode(role="desktop", children=[first, second])

        with self.assertRaisesRegex(RuntimeError, "ambiguidade"):
            control_accessible_window("Editor", "close", accessibility_module=FakeAtspi)

        self.assertIsNone(first.action_interface.called_index)
        self.assertIsNone(second.action_interface.called_index)

    def test_window_management_fails_closed_if_action_is_not_exported(self):
        window = WindowActionNode("Editor", actions=("close",))
        FakeRegistry.desktop = FakeNode(role="desktop", children=[window])

        with self.assertRaisesRegex(RuntimeError, "não expõe uma ação AT-SPI única"):
            control_accessible_window("Editor", "maximize", accessibility_module=FakeAtspi)

        self.assertIsNone(window.action_interface.called_index)

    def test_window_inspection_rejects_empty_or_overlong_window_names(self):
        with self.assertRaisesRegex(RuntimeError, "nome exato"):
            inspect_accessible_window("", accessibility_module=FakeAtspi)
        with self.assertRaisesRegex(RuntimeError, "100 caracteres"):
            inspect_accessible_window("A" * 101, accessibility_module=FakeAtspi)

    def test_inspects_one_window_with_safe_actions_and_states(self):
        button = ActionNode("Salvar", "push button")
        button.states = FakeStateSet(("showing", "sensitive"))
        entry = ActionNode("conteúdo digitado privado", "entry")
        window = WindowActionNode(
            "Editor", actions=("close", "minimize", "maximize"),
            children=[button, entry],
        )
        FakeRegistry.desktop = FakeNode(role="desktop", children=[window])

        result = inspect_accessible_window("Editor", accessibility_module=FakeAtspi)

        self.assertIn("JANELA: Editor", result)
        self.assertIn("push button: Salvar", result)
        self.assertIn("visível", result)
        self.assertIn("habilitado", result)
        self.assertIn("ações: activate", result)
        self.assertIn("ações: set_text", result)
        self.assertIn("minimize", result)
        self.assertIn("maximize", result)
        self.assertIn("close", result)
        self.assertNotIn("conteúdo digitado privado", result)
        self.assertIn("[conteúdo omitido]", result)
        self.assertEqual(entry.text_reads, 0)

    def test_inspects_application_when_it_is_the_only_matching_accessible_root(self):
        button = ActionNode("Abrir", "push button")
        app = FakeNode("Gerenciador", "application", children=[button])
        FakeRegistry.desktop = FakeNode(role="desktop", children=[app])

        result = inspect_accessible_window("Gerenciador", accessibility_module=FakeAtspi)

        self.assertIn("JANELA: Gerenciador", result)
        self.assertIn("push button: Abrir", result)

    def test_window_inspection_rejects_duplicate_titles(self):
        first = WindowActionNode("Editor")
        second = WindowActionNode("Editor")
        FakeRegistry.desktop = FakeNode(role="desktop", children=[first, second])

        with self.assertRaisesRegex(RuntimeError, "ambiguidade"):
            inspect_accessible_window("Editor", accessibility_module=FakeAtspi)

    def test_window_inspection_refuses_ambiguous_global_tree(self):
        window = WindowActionNode("Editor")
        primary = FakeNode("Editor Browser", "application", children=[window])
        extra_apps = [FakeNode(f"Aplicativo {index}", "application") for index in range(32)]
        FakeRegistry.desktop = FakeNode(role="desktop", children=[primary, *extra_apps])

        with self.assertRaisesRegex(RuntimeError, "árvore geral está truncada"):
            inspect_accessible_window("Editor", accessibility_module=FakeAtspi)

    def test_window_inspection_reports_bounded_local_tree(self):
        controls = [FakeNode(f"Botão {index}", "push button") for index in range(8)]
        window = WindowActionNode("Editor", children=controls)
        FakeRegistry.desktop = FakeNode(role="desktop", children=[window])

        result = inspect_accessible_window(
            "Editor", accessibility_module=FakeAtspi, max_nodes=4,
        )
        self.assertIn("inspeção reduzida", result)
        self.assertLessEqual(result.count("\n  - "), 4)

if __name__ == "__main__":
    unittest.main()
