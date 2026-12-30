import unittest
from unittest.mock import Mock, patch

from ia_suprema.agent import SupremaAgent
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

    def test_escape_exits_after_standalone_key_timeout(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.running = True
        app._escape_buffer = ""
        app._paste_active = False
        app.pending_action = None
        app.pending_permission = None

        app._handle_key("\x1b")
        self.assertTrue(app.running)  # wait briefly for a possible terminal sequence
        self.assertEqual(app._escape_buffer, "\x1b")

        app._finish_pending_escape()
        self.assertFalse(app.running)
        self.assertEqual(app._escape_buffer, "")

    def test_escape_followed_by_non_sequence_cancels(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.running = True
        app._escape_buffer = ""
        app.input_buffer = ""
        app._paste_active = False
        app.pending_action = None
        app.pending_permission = None

        app._handle_key("\x1b")
        app._handle_key("x")

        self.assertFalse(app.running)
        self.assertEqual(app.input_buffer, "")

    def test_escape_sequence_is_not_treated_as_exit(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.running = True
        app._escape_buffer = ""
        app.input_buffer = ""
        app._paste_active = False
        app._paste_buffer = ""
        app._paste_truncated = False
        app.messages = []
        app.pending_action = None
        app.pending_permission = None

        for char in "\x1b[200~texto colado\x1b[201~":
            app._handle_key(char)

        self.assertTrue(app.running)
        self.assertEqual(app.input_buffer, "texto colado")
        self.assertFalse(app._paste_active)

    def test_shift_enter_inserts_a_new_line_without_sending(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.input_buffer = "primeira linha"
        app._escape_buffer = ""
        app._paste_active = False
        app._paste_buffer = ""
        app._paste_truncated = False
        app.pending_action = None
        app.pending_permission = None
        app._handle_key("\x1b[13;2u")
        self.assertEqual(app.input_buffer, "primeira linha\n")

    def test_bracketed_paste_keeps_multiple_lines_as_one_prompt(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.input_buffer = ""
        app._escape_buffer = ""
        app._paste_active = False
        app._paste_buffer = ""
        app._paste_truncated = False
        app.messages = []
        app.pending_action = None
        app.pending_permission = None
        for char in "\x1b[200~linha um\nlinha dois\x1b[201~":
            app._handle_key(char)
        self.assertEqual(app.input_buffer, "linha um\nlinha dois")
        self.assertFalse(app._paste_active)

    def test_ctrl_v_attaches_clipboard_image_for_next_message(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.input_buffer = "O que aparece nesta imagem?"
        app._paste_active = False
        app._escape_buffer = ""
        app.pending_action = None
        app.pending_permission = None
        app.messages = []
        app.status = "PRONTA"
        with patch.object(
            app, "_read_clipboard_image",
            return_value=("data:image/png;base64,aGVsbG8=", "clipboard.png"),
        ):
            app._handle_key("\x16")
        self.assertTrue(app.pending_image_data_url.startswith("data:image/png;"))
        self.assertEqual(app.pending_image_name, "clipboard.png")
        self.assertIn("Imagem anexada", app.messages[-1].text)

    def test_update_question_is_routed_to_github_without_local_model_guessing(self):
        self.assertTrue(SupremaAgent._is_self_update_request(
            "Quais foram minhas atualizações mais recentes?"
        ))
        self.assertTrue(SupremaAgent._is_self_update_request(
            "Você tem consciência das suas atualizações?"
        ))

    def test_github_timeout_fallback_keeps_verified_commit_lines(self):
        report = (
            "## Repositório: Myrroth/IA-Suprema\n"
            "- Branch padrão: main\n"
            "## Branches disponíveis\n- feat/tui-multiline-clipboard · abc1234\n"
            "## Últimos 2 commits de feat/test\n"
            "- [abc1234](https://github.com/example) · 2026-12-30 · Ajusta terminal\n"
        )
        answer = SupremaAgent._github_report_fallback(report)
        self.assertIn("Branch padrão: main", answer)
        self.assertIn("Ajusta terminal", answer)

    def test_terminal_renderer_keeps_blank_lines_between_paragraphs(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.messages = [ChatLine("assistant", "Primeiro parágrafo.\n\nSegundo parágrafo.")]
        lines = app._wrapped_messages(80)
        blank_indices = [i for i, (_role, text) in enumerate(lines) if not text]
        self.assertTrue(blank_indices)

    def test_terminal_renderer_wraps_long_messages(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.messages = [ChatLine("assistant", "Luma " * 30)]
        lines = app._wrapped_messages(40)
        self.assertGreater(len(lines), 2)
        self.assertTrue(all(len(line) <= 35 for _role, line in lines))


if __name__ == "__main__":
    unittest.main()
