import unittest
from unittest.mock import Mock, patch

from ia_suprema.tui import ChatLine, TerminalLuma


class TerminalInterfaceTests(unittest.TestCase):
    def test_terminal_interface_wires_local_agent_and_task_bridge(self):
        with patch("ia_suprema.tui.Settings.load") as settings_load, \
             patch("ia_suprema.tui.LocalModelRuntime"), \
             patch("ia_suprema.tui.ConversationMemory"), \
             patch("ia_suprema.tui.LumaTaskClient") as client_type, \
             patch("ia_suprema.tui.ToolExecutor") as tools_type, \
             patch("ia_suprema.tui.SupremaAgent") as agent_type:
            settings_load.return_value = object()
            client_type.return_value = Mock(available=True, server_ready=lambda: True)
            tools = tools_type.return_value
            TerminalLuma()
            assert callable(tools.task_submitter)
            assert callable(tools.task_reader)
            assert callable(tools.task_waiter)
            assert callable(tools.task_permission_handler)
            assert callable(tools.task_merger)
            agent_type.assert_called_once()

    def test_action_preview_waits_for_explicit_approval(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.messages = []
        app.busy = False
        app.pending_action = None
        app.pending_permission = None
        app.status = "PRONTA"
        app._handle_event("response", {
            "kind": "action", "tool": "create_file",
            "arguments": {"path": "/tmp/example.txt"},
            "reason": "Criar arquivo solicitado",
        })
        self.assertEqual(app.pending_action["tool"], "create_file")
        self.assertFalse(app.busy)
        self.assertIn("Pressione Y", app.messages[-1].text)

    def test_terminal_renderer_wraps_long_messages(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.messages = [ChatLine("assistant", "Luma " * 30)]
        lines = app._wrapped_messages(40)
        self.assertGreater(len(lines), 2)
        self.assertTrue(all(len(line) <= 35 for _role, line in lines))


if __name__ == "__main__":
    unittest.main()
