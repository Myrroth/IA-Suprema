import unittest

from ia_suprema.desktop_accessibility import inspect_accessible_desktop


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


if __name__ == "__main__":
    unittest.main()
