import curses
import json
import queue
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from ia_suprema.config import Settings
from ia_suprema.memory import ConversationMemory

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

    def test_tela_on_refuses_when_multimodal_projector_was_not_loaded(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.settings = Settings()
        app.runtime = Mock(vision_enabled=False)
        app.tools = Mock()
        app.messages = []
        app.status = "PRONTA"
        with patch.object(app.settings, "save"):
            self.assertTrue(app._handle_local_command("/tela on"))

        self.assertFalse(app.settings.screen_capture_enabled)
        self.assertIn("projetor visual", app.messages[-1].text)
        app.tools.capture_desktop_image.assert_not_called()

    def test_tela_status_reports_multimodal_model_state(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.settings = Settings()
        app.runtime = Mock(vision_enabled=True)
        app.messages = []
        app.status = "PRONTA"

        self.assertTrue(app._handle_local_command("/tela status"))
        self.assertIn("Visão multimodal: carregada", app.messages[-1].text)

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

    def test_incomplete_csi_sequence_timeout_does_not_exit(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.running = True
        app._escape_buffer = "\x1b["

        app._finish_pending_escape()

        self.assertTrue(app.running)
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

    def test_wrapped_messages_keeps_markdown_styles_and_formats_tables(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.messages = [ChatLine(
            "assistant",
            "# Relatório\nUma frase com **negrito** e *itálico*.\n"
            "- Item importante\n> Observação\n"
            + chr(96) * 3 + "python\nprint('luma')\n" + chr(96) * 3 + "\n"
            "| Parte | Estado |\n| --- | --- |\n| Voz | Ativa |\n"
            "Consulte a [documentação](https://example.com/docs).",
        )]

        lines = app._wrapped_messages(64)
        runs = [run for _role, line in lines for run in line]
        output = "".join(value for value, _tags in runs)
        tags = [tag for _value, run_tags in runs for tag in run_tags]

        self.assertIn("Relatório", output)
        self.assertIn("negrito", output)
        self.assertIn("itálico", output)
        self.assertIn("• Item importante", output)
        self.assertIn("Observação", output)
        self.assertIn("print('luma')", output)
        self.assertIn("│ Parte", output)
        self.assertIn("│ Voz", output)
        self.assertIn("documentação <https://example.com/docs>", output)
        self.assertNotIn("# Relatório", output)
        self.assertNotIn("**", output)
        self.assertIn("md_heading", tags)
        self.assertIn("md_bold", tags)
        self.assertIn("md_italic", tags)
        self.assertIn("md_list", tags)
        self.assertIn("md_quote", tags)
        self.assertIn("md_code", tags)
        self.assertIn("md_rule", tags)
        self.assertIn("md_link", tags)

    def test_wrapped_markdown_respects_terminal_content_width(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.messages = [ChatLine(
            "assistant",
            "Esta é uma resposta longa com várias palavras que precisa quebrar "
            "corretamente sem ultrapassar a largura disponível no terminal.",
        )]
        lines = app._wrapped_messages(52)
        for _role, runs in lines:
            self.assertLessEqual(sum(len(value) for value, _tags in runs), 47)

    def test_mouse_wheel_scrolls_history_without_closing_the_tui(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.running = True
        app.input_buffer = ""
        app.scroll_offset = 0
        app.messages = [ChatLine("assistant", "linha de histórico " * 120)]
        app.screen = Mock()
        app.screen.getmaxyx.return_value = (24, 80)
        app.pending_action = None
        app.pending_permission = None
        app._escape_buffer = ""
        app._paste_active = False

        wheel_up = getattr(curses, "BUTTON4_PRESSED", 0) or getattr(curses, "BUTTON4_CLICKED", 0)
        wheel_down = getattr(curses, "BUTTON5_PRESSED", 0) or getattr(curses, "BUTTON5_CLICKED", 0)
        self.assertTrue(wheel_up)
        self.assertTrue(wheel_down)

        with patch("ia_suprema.tui.curses.getmouse", return_value=(0, 0, 0, 0, wheel_up)):
            app._handle_key(curses.KEY_MOUSE)
        self.assertEqual(app.scroll_offset, 3)
        self.assertTrue(app.running)

        with patch("ia_suprema.tui.curses.getmouse", return_value=(0, 0, 0, 0, wheel_down)):
            app._handle_key(curses.KEY_MOUSE)
        self.assertEqual(app.scroll_offset, 0)
        self.assertTrue(app.running)

    def test_raw_sgr_mouse_wheel_sequence_is_not_mistaken_for_escape(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.running = True
        app.input_buffer = ""
        app.scroll_offset = 0
        app.messages = [ChatLine("assistant", "linha de histórico " * 120)]
        app.screen = Mock()
        app.screen.getmaxyx.return_value = (24, 80)
        app.pending_action = None
        app.pending_permission = None
        app._escape_buffer = ""
        app._paste_active = False

        for char in "\x1b[<64;2;2M":
            app._handle_key(char)

        self.assertTrue(app.running)
        self.assertEqual(app.scroll_offset, 3)
        self.assertEqual(app._escape_buffer, "")

    def test_scroll_history_clamps_to_the_available_transcript(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.input_buffer = ""
        app.scroll_offset = 0
        app.messages = [ChatLine("assistant", "mensagem curta")]
        app.screen = Mock()
        app.screen.getmaxyx.return_value = (24, 80)

        app._scroll_history(1000)
        self.assertEqual(app.scroll_offset, 0)
        app._scroll_history(-1000)
        self.assertEqual(app.scroll_offset, 0)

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

    def test_self_update_questions_accept_natural_portuguese_variants(self):
        self.assertTrue(SupremaAgent._is_self_update_request(
            "Me diz o que você sabe sobre atualizações?"
        ))
        self.assertTrue(SupremaAgent._is_self_update_request(
            "Mas você não mencionou nada, quais são as atualizações?"
        ))

    def test_explicit_agent_commands_are_routed_without_false_positive(self):
        self.assertEqual(
            SupremaAgent._requested_agent_for_delegation(
                "Consulte o Codex para revisar esta implementação."
            ),
            "codex",
        )
        self.assertEqual(
            SupremaAgent._requested_agent_for_delegation(
                "Peça ao Goose para investigar esse erro."
            ),
            "goose",
        )
        self.assertIsNone(SupremaAgent._requested_agent_for_delegation(
            "Ela tem que aprender a chamar os outros agentes e transmitir informações também."
        ))
        self.assertIsNone(SupremaAgent._requested_agent_for_delegation(
            "Como funciona o Copilot?"
        ))

    def test_explicit_agent_request_creates_a_pending_approval_action(self):
        agent = SupremaAgent.__new__(SupremaAgent)
        agent.tools = Mock()
        agent.memory = Mock()
        agent._action_count = 0
        agent.max_actions_per_task = 8
        agent._pending_action = None
        agent._prepare_agent_handoff = Mock(side_effect=lambda action: action)

        action = agent._request_agent_delegation(
            "Consulte o Codex para revisar esta implementação.",
            "codex",
        )

        self.assertEqual(action["kind"], "action")
        self.assertEqual(action["tool"], "delegate_code_task")
        self.assertEqual(action["arguments"]["agent_id"], "codex")
        self.assertIs(agent._pending_action, action)
        self.assertEqual(agent._action_count, 1)
        self.assertEqual(agent.tools.validate.call_count, 2)
        self.assertTrue(agent._prepare_agent_handoff.called)

    def test_agent_handoff_contains_recent_conversation_and_project_state(self):
        agent = SupremaAgent.__new__(SupremaAgent)
        agent.memory = Mock()
        agent.memory.recent.return_value = [
            {"role": "user", "content": "O projeto usa Python e roda no CachyOS."},
            {"role": "assistant", "content": "Já decidimos preservar a interface TUI."},
            {"role": "user", "content": "Revise o fluxo de delegação."},
        ]
        agent.tools = Mock()
        agent.tools.project_context.return_value = (
            "repositório GitHub padrão: Myrroth/IA-Suprema; "
            "branch Git local atual: feat/web-control-prototype; commit: abc123"
        )
        action = {
            "kind": "action",
            "tool": "delegate_code_task",
            "arguments": {"prompt": "Investigue e corrija o problema de delegação.", "agent_id": "codex"},
            "reason": "Consultar Codex",
        }

        prepared = agent._prepare_agent_handoff(action)
        prompt = prepared["arguments"]["prompt"]

        self.assertIn("OBJETIVO E INSTRUÇÕES PRINCIPAIS", prompt)
        self.assertIn("Investigue e corrija o problema de delegação.", prompt)
        self.assertIn("Já decidimos preservar a interface TUI.", prompt)
        self.assertIn("Myrroth/IA-Suprema", prompt)
        self.assertIn("feat/web-control-prototype", prompt)
        self.assertIn("PROTOCOLO DE RETORNO", prompt)

    def test_agent_handoff_redacts_common_credentials(self):
        agent = SupremaAgent.__new__(SupremaAgent)
        agent.memory = Mock()
        token = "ghp_" + ("A" * 32)
        agent.memory.recent.return_value = [
            {"role": "user", "content": f"senha=nao-compartilhar token={token}"},
        ]
        agent.tools = Mock()
        agent.tools.project_context.return_value = "branch: test"
        action = {
            "kind": "action",
            "tool": "delegate_code_task",
            "arguments": {"prompt": f"Analise a falha sem expor senha=nao-compartilhar nem token={token}.", "agent_id": "auto"},
            "reason": "Delegar",
        }

        prompt = agent._prepare_agent_handoff(action)["arguments"]["prompt"]

        self.assertNotIn("nao-compartilhar", prompt)
        self.assertNotIn(token, prompt)
        self.assertIn("[CREDENCIAL REMOVIDA]", prompt)

    def test_agent_handoff_respects_the_transfer_size_without_truncating_the_task(self):
        agent = SupremaAgent.__new__(SupremaAgent)
        agent.memory = Mock()
        agent.memory.recent.return_value = [
            {"role": "user", "content": "Contexto longo e irrelevante. " * 400},
        ]
        agent.tools = Mock()
        agent.tools.project_context.return_value = "branch: test"
        task = "Corrija a implementação e preserve esta instrução completa. " * 200
        action = {
            "kind": "action",
            "tool": "delegate_code_task",
            "arguments": {"prompt": task, "agent_id": "auto"},
            "reason": "Delegar",
        }

        prepared = agent._prepare_agent_handoff(action)
        prompt = prepared["arguments"]["prompt"]

        self.assertEqual(prompt, task.strip())
        self.assertIn("contexto adicional foi omitido", prepared["reason"].lower())
        self.assertLessEqual(len(prompt), 12000)

    def test_second_agent_receives_previous_agent_result_as_context(self):
        agent = SupremaAgent.__new__(SupremaAgent)
        agent.memory = Mock()
        agent.memory.recent.return_value = [
            {"role": "user", "content": "Corrija o bug."},
            {"role": "user", "content": (
                "[RESULTADO DA FERRAMENTA APROVADA: delegate_code_task]\n"
                "O Codex encontrou a causa no módulo de roteamento e propôs uma correção."
            )},
        ]
        agent.tools = Mock()
        agent.tools.project_context.return_value = "branch: test"
        action = {
            "kind": "action",
            "tool": "delegate_code_task",
            "arguments": {"prompt": "Revise independentemente a análise do Codex.", "agent_id": "goose"},
            "reason": "Segunda opinião",
        }

        prompt = agent._prepare_agent_handoff(action)["arguments"]["prompt"]

        self.assertIn("O Codex encontrou a causa no módulo de roteamento", prompt)
        self.assertIn("Revise independentemente a análise do Codex.", prompt)

    def test_delegate_preview_shows_context_package_before_authorization(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.messages = []
        app.pending_action = None
        app.status = "PRONTA"
        packaged = "[PACOTE DE CONTEXTO DA LUMA]\nOBJETIVO\nCONTEXTO RECENTE\nbranch: test"
        action = {
            "tool": "delegate_code_task",
            "reason": "Encaminhar ao Codex",
            "arguments": {"agent_id": "codex", "prompt": packaged},
        }

        app._show_action(action)

        self.assertIn("Pacote completo de transferência", app.messages[-1].text)
        self.assertIn("CONTEXTO RECENTE", app.messages[-1].text)
        self.assertIn("Pressione Y", app.messages[-1].text)
        self.assertIs(app.pending_action, action)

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



    def test_clear_command_archives_visible_chat_and_preserves_facts(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = ConversationMemory(Path(temporary) / "memory.sqlite3")
            memory.record_chat_message("user", "Quero aprender Python.")
            memory.record_chat_message("assistant", "Vamos começar.")
            memory.remember("preferência", "respostas diretas")
            app = TerminalLuma.__new__(TerminalLuma)
            app.memory = memory
            app.messages = []
            app.status = "PRONTA"

            self.assertTrue(app._handle_local_command("/clear"))
            self.assertEqual(memory.chat_history(), [])
            self.assertEqual(len(memory.conversations()), 1)
            self.assertEqual(memory.recall("preferência"), "respostas diretas")
            self.assertIn("preservados", app.messages[-1].text)

    def test_conversations_command_lists_and_restores_an_archive(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = ConversationMemory(Path(temporary) / "memory.sqlite3")
            memory.record_chat_message("user", "Como funciona o Git?")
            memory.record_chat_message("assistant", "Git controla versões.")
            archived = memory.clear_active()
            app = TerminalLuma.__new__(TerminalLuma)
            app.memory = memory
            app.messages = []
            app.status = "PRONTA"

            app._handle_local_command("/conversas")
            self.assertTrue(app.conversation_browser)
            self.assertEqual(app.conversation_items[0]["title"], "Como funciona o Git?")
            app._handle_local_command("/resume " + archived["id"])
            self.assertEqual(len(memory.chat_history()), 2)
            self.assertIn("restaurada", app.messages[-1].text)

    def test_metric_command_displays_measured_tool_performance(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = ConversationMemory(Path(temporary) / "memory.sqlite3")
            memory.record_tool_metric("inspect_self", 12.5, True)
            app = TerminalLuma.__new__(TerminalLuma)
            app.memory = memory
            app.messages = []
            app.status = "PRONTA"

            app._handle_local_command("/metricas")
            self.assertIn("inspect_self", app.messages[-1].text)
            self.assertIn("12.5 ms", app.messages[-1].text)

    def test_local_commands_are_not_sent_to_the_model(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = ConversationMemory(Path(temporary) / "memory.sqlite3")
            app = TerminalLuma.__new__(TerminalLuma)
            app.memory = memory
            app.messages = []
            app.status = "PRONTA"
            app.busy = False
            app.pending_action = None
            app.pending_permission = None
            app.input_buffer = "/clear"
            app.pending_image_data_url = None
            app.pending_image_name = ""
            app.scroll_offset = 0
            app.agent = Mock()

            app._submit_input()
            app.agent.respond.assert_not_called()
            self.assertEqual(memory.chat_history(), [])


    def test_desktop_access_and_persistent_text_consent_are_revocable(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.settings = Settings(
            desktop_access_enabled=False,
            desktop_control_autonomous=False,
            agent_delegation_autonomous=False,
        )
        app.settings.save = Mock()
        app.messages = []
        app.status = "PRONTA"

        app._handle_local_command("/desktop on")
        self.assertTrue(app.settings.desktop_access_enabled)
        app._handle_local_command("/desktop-text-auto on")
        self.assertTrue(app.settings.desktop_control_autonomous)
        app._handle_local_command("/desktop-text-auto off")
        self.assertFalse(app.settings.desktop_control_autonomous)
        app._handle_local_command("/desktop-text-auto on")
        app._handle_local_command("/desktop off")
        self.assertFalse(app.settings.desktop_access_enabled)
        self.assertFalse(app.settings.desktop_control_autonomous)
        app._handle_local_command("/agentes-auto on")
        self.assertTrue(app.settings.agent_delegation_autonomous)
        app._handle_local_command("/agentes-auto off")
        self.assertFalse(app.settings.agent_delegation_autonomous)
        self.assertGreaterEqual(app.settings.save.call_count, 7)


    def test_rejected_action_is_saved_as_a_visible_assistant_message(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = ConversationMemory(Path(temporary) / "memory.sqlite3")
            app = TerminalLuma.__new__(TerminalLuma)
            app.memory = memory
            app.messages = []
            app.status = "AGUARDANDO AUTORIZAÇÃO"
            app.pending_permission = None
            app.pending_action = {"tool": "open_application"}
            app.agent = Mock()

            app._reject_action()

            history = memory.chat_history()
            self.assertEqual(history[-1], {
                "role": "assistant",
                "content": "Ação recusada; nenhuma alteração foi executada.",
            })
            app.agent.cancel_chain.assert_called_once()


    def test_terminal_live_syncs_messages_written_by_mobile_companion(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = ConversationMemory(Path(temporary) / "memory.sqlite3")
            app = TerminalLuma.__new__(TerminalLuma)
            app.memory = memory
            app.messages = []
            app._last_chat_history = []
            memory.record_chat_message("user", "Mensagem enviada pelo celular.")

            app._sync_visible_history()

            self.assertEqual(len(app.messages), 1)
            self.assertEqual(app.messages[0].role, "user")
            self.assertEqual(app.messages[0].text, "Mensagem enviada pelo celular.")

    def test_terminal_surfaces_a_remote_action_once_for_approval(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.bridge_ready = True
        app.busy = False
        app.pending_action = None
        app.pending_permission = None
        app.pending_action_source = None
        app._last_remote_action_id = None
        app.messages = []
        app.status = "PRONTA"
        app.task_client = Mock()
        action = {
            "kind": "action",
            "action_id": "f" * 32,
            "tool": "open_application",
            "arguments": {"app": "brave"},
            "reason": "Abrir navegador solicitado pelo celular.",
        }
        app.task_client.pending_action.return_value = action

        app._poll_remote_action(now=10.0)
        app._poll_remote_action(now=12.0)

        self.assertEqual(app.pending_action_source, "remote")
        self.assertEqual(app.pending_action["action_id"], "f" * 32)
        self.assertEqual(app.task_client.pending_action.call_count, 1)
        self.assertTrue(any("chat móvel" in item.text for item in app.messages))

    def test_remote_action_approval_uses_loopback_bridge_not_local_agent(self):
        class InlineThread:
            def __init__(self, target, **_kwargs):
                self.target = target
            def start(self):
                self.target()

        app = TerminalLuma.__new__(TerminalLuma)
        app.pending_action = {"action_id": "a" * 32, "tool": "open_application"}
        app.pending_action_source = "remote"
        app.pending_permission = None
        app.busy = False
        app.status = "AGUARDANDO AUTORIZAÇÃO"
        app.task_client = Mock()
        app.task_client.resolve_pending_action.return_value = {
            "kind": "message", "text": "Navegador aberto."
        }
        app.events = queue.Queue()
        app.agent = Mock()

        with patch("ia_suprema.tui.threading.Thread", InlineThread):
            app._approve_action()

        kind, result = app.events.get_nowait()
        self.assertEqual(kind, "remote_action_result")
        self.assertEqual(result["text"], "Navegador aberto.")
        app.task_client.resolve_pending_action.assert_called_once_with(True, "a" * 32)
        app.agent.execute_approved.assert_not_called()

    def test_remote_action_rejection_uses_loopback_bridge(self):
        class InlineThread:
            def __init__(self, target, **_kwargs):
                self.target = target
            def start(self):
                self.target()

        app = TerminalLuma.__new__(TerminalLuma)
        app.pending_action = {"action_id": "b" * 32, "tool": "open_application"}
        app.pending_action_source = "remote"
        app.pending_permission = None
        app.busy = False
        app.status = "AGUARDANDO AUTORIZAÇÃO"
        app.task_client = Mock()
        app.task_client.resolve_pending_action.return_value = {
            "kind": "message", "text": "Ação recusada."
        }
        app.events = queue.Queue()

        with patch("ia_suprema.tui.threading.Thread", InlineThread):
            app._reject_action()

        kind, result = app.events.get_nowait()
        self.assertEqual(kind, "remote_action_result")
        app.task_client.resolve_pending_action.assert_called_once_with(False, "b" * 32)


    def test_voice_command_toggles_are_persistent_and_reversible(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.settings = Settings(voice_autostart=False)
        app.settings.save = Mock()
        app.messages = []
        app.status = "PRONTA"
        app._start_voice = Mock()
        app._stop_voice = Mock()

        app._handle_local_command("/voz on")
        self.assertTrue(app.settings.voice_autostart)
        app._start_voice.assert_called_once()
        app._handle_local_command("/voz off")
        self.assertFalse(app.settings.voice_autostart)
        app._stop_voice.assert_called_once()
        self.assertEqual(app.settings.save.call_count, 2)

    def test_voice_command_is_submitted_to_the_normal_chat_pipeline(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.busy = False
        app.pending_action = None
        app.pending_permission = None
        app.input_buffer = ""
        app._submit_input = Mock()

        app._handle_voice_event("command", "Abra o Brave")

        self.assertEqual(app.input_buffer, "Abra o Brave")
        app._submit_input.assert_called_once()

    def test_voice_confirmation_routes_to_pending_action_approval(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.pending_action = {"tool": "open_application"}
        app.pending_permission = None
        app._approve_action = Mock()
        app.messages = []

        app._handle_voice_event("confirm", "")

        app._approve_action.assert_called_once()

    def test_action_preview_enables_voice_confirmation_and_speaks_prompt(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.pending_action = None
        app.pending_action_source = None
        app.pending_permission = None
        app.voice_controller = Mock()
        app.voice_controller.running = True
        app.messages = []
        app.status = "PRONTA"

        app._show_action({
            "kind": "action", "tool": "open_application",
            "arguments": {"app": "brave"}, "reason": "Abrir navegador.",
        })

        app.voice_controller.set_confirmation_pending.assert_called_once_with(True)
        app.voice_controller.speak.assert_called_once()


    def test_voice_controller_uses_the_configured_microphone_device(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.settings = Settings(voice_input_device_index=3)
        app.voice_controller = None
        app.pending_action = None
        app.pending_permission = None
        app.messages = []
        app.status = "PRONTA"

        with patch("ia_suprema.tui.VoiceController") as voice_cls:
            app._start_voice()

        voice_cls.assert_called_once_with(input_device_index=3)
        voice_cls.return_value.start.assert_called_once()
        voice_cls.return_value.set_confirmation_pending.assert_called_once_with(False)

    def test_run_starts_voice_automatically_when_preference_is_enabled(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.settings = Settings(voice_autostart=True)
        app.runtime = Mock()
        app.agent = Mock()
        app.voice_controller = Mock()
        app._start_voice = Mock()
        app.pending_permission = None

        with patch("ia_suprema.tui.curses.wrapper"):
            app.run()

        app.runtime.start.assert_called_once()
        app._start_voice.assert_called_once()
        app.agent.tools.close_desktop_portal.assert_called_once()
        app.voice_controller.stop.assert_called_once()
        app.runtime.stop.assert_called_once()


    def test_terminal_speaks_new_assistant_replies_from_mobile_chat_once(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = ConversationMemory(Path(temporary) / "memory.sqlite3")
            memory.record_chat_message("user", "Pergunta enviada pelo celular.")
            app = TerminalLuma.__new__(TerminalLuma)
            app.memory = memory
            app._last_chat_history = memory.chat_history(120)
            app.messages = [ChatLine("user", "Pergunta enviada pelo celular.")]
            app.voice_controller = Mock()
            app.voice_controller.running = True
            memory.record_chat_message("assistant", "Resposta sincronizada.")

            app._sync_visible_history()
            app._sync_visible_history()

            app.voice_controller.close_followup_window.assert_called_once()
            app.voice_controller.speak.assert_called_once_with(
                "Resposta sincronizada.", open_followup=True
            )


    def test_slash_command_palette_filters_and_completes_commands(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.input_buffer = "/tel"
        app.command_palette_index = 0
        matches = app._command_palette_items()
        self.assertEqual([item[0] for item in matches], ["/tela"])
        self.assertTrue(app._complete_selected_command())
        self.assertEqual(app.input_buffer, "/tela ")

    def test_conversation_browser_opens_and_restores_the_selected_archive(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = ConversationMemory(Path(temporary) / "memory.sqlite3")
            memory.record_chat_message("user", "Primeira conversa sobre Python.")
            memory.record_chat_message("assistant", "Vamos falar de Python.")
            older = memory.clear_active()
            memory.record_chat_message("user", "Segunda conversa sobre CachyOS.")
            memory.record_chat_message("assistant", "Vamos falar de CachyOS.")
            memory.clear_active()

            app = TerminalLuma.__new__(TerminalLuma)
            app.memory = memory
            app.messages = []
            app.status = "PRONTA"
            app._handle_local_command("/conversas")
            self.assertTrue(app.conversation_browser)
            self.assertEqual(len(app.conversation_items), 2)
            self.assertNotIn(older["id"], "\n".join(item["title"] for item in app.conversation_items))

            app._handle_conversation_browser_key(curses.KEY_DOWN)
            app._handle_conversation_browser_key("\n")
            self.assertFalse(app.conversation_browser)
            self.assertEqual(memory.chat_history()[0]["content"], "Primeira conversa sobre Python.")
            self.assertIn("Conversa aberta", app.messages[-1].text)

    def test_conversation_delete_requires_confirmation_and_removes_only_selected_archive(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = ConversationMemory(Path(temporary) / "memory.sqlite3")
            memory.record_chat_message("user", "Conversa que deve permanecer.")
            keep = memory.clear_active()
            memory.record_chat_message("user", "Conversa para excluir.")
            remove = memory.clear_active()
            app = TerminalLuma.__new__(TerminalLuma)
            app.memory = memory
            app.messages = []
            app.status = "PRONTA"

            app._handle_local_command("/conversas delete")
            self.assertTrue(app.conversation_browser)
            self.assertEqual(app.conversation_browser_mode, "delete")
            app._handle_conversation_browser_key("\n")
            self.assertTrue(app.conversation_delete_confirm)
            app._handle_conversation_browser_key("n")
            self.assertFalse(app.conversation_delete_confirm)
            self.assertEqual(len(memory.conversations()), 2)

            app._handle_conversation_browser_key("\n")
            app._handle_conversation_browser_key("y")
            self.assertEqual([item["id"] for item in memory.conversations()], [keep["id"]])
            self.assertEqual(memory.archived_chat_history(remove["id"]), [])
            self.assertIn("excluída permanentemente", app.messages[-1].text)

    def test_clear_archives_with_a_readable_title_without_showing_internal_id(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = ConversationMemory(Path(temporary) / "memory.sqlite3")
            memory.record_chat_message("user", "Quero organizar meus estudos.")
            app = TerminalLuma.__new__(TerminalLuma)
            app.memory = memory
            app.messages = []
            app.status = "PRONTA"

            app._handle_local_command("/clear")

            self.assertIn("Quero organizar meus estudos.", app.messages[-1].text)
            self.assertIn("/conversas", app.messages[-1].text)
            self.assertNotIn(memory.conversations()[0]["id"], app.messages[-1].text)

    def test_command_palette_arrows_move_highlight_down_before_scrolling(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.input_buffer = "/"
        app.command_palette_index = 0
        app._paste_active = False
        app.conversation_browser = False
        items = app._command_palette_items()

        # The highlight should descend through the six visible rows first.
        for expected_index in range(6):
            start, visible = app._command_palette_window(items)
            self.assertEqual(start, 0)
            self.assertEqual(
                visible[app.command_palette_index][0],
                items[expected_index][0],
            )
            if expected_index < 5:
                app._handle_key(curses.KEY_DOWN)
                self.assertEqual(app.command_palette_index, expected_index + 1)

        # Only after reaching the bottom row should the list scroll.
        app._handle_key(curses.KEY_DOWN)
        self.assertEqual(app.command_palette_index, 6)
        start, visible = app._command_palette_window(items)
        self.assertEqual(start, 1)
        self.assertEqual(visible[-1][0], items[6][0])

        # Moving upward returns the highlight into the previous visible row.
        app._handle_key(curses.KEY_UP)
        self.assertEqual(app.command_palette_index, 5)
        start, visible = app._command_palette_window(items)
        self.assertEqual(start, 0)
        self.assertEqual(visible[5][0], items[5][0])

    def test_command_palette_window_keeps_short_lists_stationary(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.input_buffer = "/tel"
        app.command_palette_index = 0
        items = app._command_palette_items()

        app.command_palette_index = len(items) - 1
        start, visible = app._command_palette_window(items)

        self.assertEqual(start, 0)
        self.assertEqual([item[0] for item in visible], ["/tela"])


    def test_self_improvement_request_is_recognized_before_local_model_routing(self):
        request = (
            "Luma, sabe aquele repositório onde a Suprema IA está, no caso o seu repositório? "
            "vê se tem como melhorar ele, sugerir novas ideias e aplicar elas publicando a PR? "
            "só confirme antes de publicar se está tudo certinho e funcionando com os testes"
        )

        self.assertTrue(SupremaAgent._is_self_improvement_request(request))
        self.assertFalse(SupremaAgent._is_self_improvement_request(
            "Luma, melhore a redação deste parágrafo."
        ))

    def test_self_improvement_request_prepares_code_team_with_verified_repo_identity(self):
        request = "Melhore seu próprio repositório e implemente uma melhoria com testes."
        app = SupremaAgent.__new__(SupremaAgent)
        app.tools = Mock()
        app.tools.project_context.return_value = (
            "Repositório GitHub padrão: Myrroth/IA-Suprema\\n"
            "Branch Git local atual: feat/web-control-prototype"
        )
        app.tools.validate = Mock()
        app.memory = Mock()
        app._prepare_agent_handoff = lambda action: action
        app._action_count = 0
        app.max_actions_per_task = 8
        app._pending_action = None

        action = app._request_self_improvement(request)

        self.assertEqual(action["kind"], "action")
        self.assertEqual(action["tool"], "delegate_code_team")
        self.assertEqual(action["arguments"]["agent_ids"], "auto")
        self.assertEqual(action["self_improvement_repo"], "Myrroth/IA-Suprema")
        self.assertEqual(action["self_improvement_base"], "feat/web-control-prototype")
        self.assertEqual(action["authorization_scope"], "self_improvement_once")
        self.assertIn("3 a 5 oportunidades", action["arguments"]["prompt"])
        self.assertIn("não faça commit, push", action["arguments"]["prompt"])
        app.tools.validate.assert_called_once_with("delegate_code_team", action["arguments"])
        self.assertIs(app._pending_action, action)

    def test_self_improvement_pr_action_requires_unqualified_independent_approval(self):
        report = {
            "decision": "review-ready",
            "implementation": {
                "task_id": "111111111111",
                "state": "completed",
                "diff_check": "passed",
                "diff": "diff --git a/module.py b/module.py",
                "branch": "ia-suprema/task-111111111111",
                "worktree": "/tmp/worktree",
                "result": (
                    "INVENTÁRIO: arquitetura e arquivos principais em ia_suprema/. "
                    "Oportunidades de melhoria: interface web, segurança e fluxos de agentes. "
                    "Implementei uma melhoria delimitada. Testes: suíte executada e aprovada."
                ),
            },
            "review": {
                "task_id": "222222222222",
                "state": "completed",
                "diff_check": "review-only",
                "read_only_verified": True,
                "result": "APROVADO. Sem ressalvas.",
            },
        }

        action = SupremaAgent._self_improvement_pr_action(
            json.dumps(report),
            repo="Myrroth/IA-Suprema",
            base_branch="feat/web-control-prototype",
            original_request="Melhore seu próprio repositório.",
        )
        self.assertEqual(action["kind"], "action")
        self.assertEqual(action["tool"], "github_publish_verified_pr")
        self.assertEqual(action["arguments"]["task_id"], "111111111111")
        self.assertEqual(action["arguments"]["review_task_id"], "222222222222")
        self.assertIn("não será integrada automaticamente", action["arguments"]["body"].lower())
        self.assertIn("não fará merge", action["reason"].lower())
        self.assertIn("INVENTÁRIO:", action["user_summary"])
        self.assertIn("Oportunidades de melhoria:", action["user_summary"])

        report["implementation"]["result"] = "Implementei a melhoria e os testes passaram."
        incomplete = SupremaAgent._self_improvement_pr_action(
            json.dumps(report),
            repo="Myrroth/IA-Suprema",
            base_branch="feat/web-control-prototype",
            original_request="Melhore seu próprio repositório.",
        )
        self.assertEqual(incomplete["kind"], "message")
        self.assertIn("inventário", incomplete["text"])
        self.assertIn("oportunidades de melhoria", incomplete["text"].lower())
        self.assertIn("Nenhuma branch foi enviada", incomplete["text"])
        report["implementation"]["result"] = (
            "INVENTÁRIO: arquitetura em ia_suprema/. "
            "Oportunidades de melhoria: web, segurança e agentes. "
            "Implementei uma melhoria. Testes: suíte aprovada."
        )

        report["review"]["result"] = "APROVADO COM RESSALVAS: falta um teste."
        blocked = SupremaAgent._self_improvement_pr_action(
            json.dumps(report),
            repo="Myrroth/IA-Suprema",
            base_branch="feat/web-control-prototype",
            original_request="Melhore seu próprio repositório.",
        )
        self.assertEqual(blocked["kind"], "message")
        self.assertIn("Nenhuma branch foi enviada", blocked["text"])

    def test_one_time_self_improvement_scope_does_not_enable_persistent_agent_delegation(self):
        app = SupremaAgent.__new__(SupremaAgent)
        app.tools = Mock()
        app.tools.settings.agent_delegation_autonomous = False

        self.assertTrue(app.is_autonomous_action({
            "kind": "action",
            "tool": "delegate_code_team",
            "arguments": {"prompt": "Melhoria", "agent_ids": "auto"},
            "authorization_scope": "self_improvement_once",
        }))
        self.assertFalse(app.is_autonomous_action({
            "kind": "action",
            "tool": "delegate_code_team",
            "arguments": {"prompt": "Melhoria", "agent_ids": "auto"},
        }))

    def test_publication_confirmation_displays_the_audit_report_before_arguments(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.messages = []
        app.status = "PRONTA"
        app.pending_action = None
        app.pending_action_source = None

        app._show_action({
            "kind": "action",
            "tool": "github_publish_verified_pr",
            "reason": "Confirme para enviar a branch e abrir a PR.",
            "arguments": {"repo": "Myrroth/IA-Suprema"},
            "user_summary": (
                "INVENTÁRIO: ia_suprema/agent.py e ia_suprema/tools.py\\n"
                "MELHORIA: correção de segurança.\\n"
                "TESTES: passed. REVISÃO: APROVADO."
            ),
        })

        self.assertIn("INVENTÁRIO:", app.messages[-1].text)
        self.assertIn("TESTES: passed", app.messages[-1].text)
        self.assertIn("Confirme para enviar", app.messages[-1].text)
        self.assertLess(
            app.messages[-1].text.index("INVENTÁRIO:"),
            app.messages[-1].text.index("Ferramenta:"),
        )


    def test_terminal_surfaces_a_mobile_mission_resume_request_once_for_approval(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.bridge_ready = True
        app.busy = False
        app.pending_action = None
        app.pending_permission = None
        app.pending_action_source = None
        app._last_mission_resume_request_id = None
        app.messages = []
        app.status = "PRONTA"
        app.task_client = Mock()
        app.agent = Mock()
        app.agent._pending_action = None
        def show_action(action, source="local"):
            app.pending_action = action
            app.pending_action_source = source
        app._show_action = Mock(side_effect=show_action)
        app.task_client.pending_mission_resume_request.return_value = {
            "id": "a" * 12,
            "mission_id": "b" * 12,
            "goal": "Concluir a Luma",
            "mission_state": "paused",
        }

        app._poll_remote_mission_resume_request(now=10.0)
        app._poll_remote_mission_resume_request(now=12.0)

        self.assertEqual(app.pending_action_source, "mission_remote")
        self.assertEqual(app.pending_action["tool"], "resume_mission")
        self.assertEqual(app.pending_action["arguments"], {"mission_id": "b" * 12})
        self.assertEqual(app.pending_action["mission_request_id"], "a" * 12)
        self.assertEqual(app.agent._pending_action, app.pending_action)
        app._show_action.assert_called_once_with(app.pending_action, source="mission_remote")
        self.assertEqual(app.task_client.pending_mission_resume_request.call_count, 1)
        self.assertTrue(any("celular" in item.text for item in app.messages))

    def test_mobile_mission_resume_runs_only_after_terminal_approval(self):
        class InlineThread:
            def __init__(self, target, **_kwargs):
                self.target = target
            def start(self):
                self.target()

        app = TerminalLuma.__new__(TerminalLuma)
        action = {
            "kind": "action", "tool": "resume_mission",
            "arguments": {"mission_id": "b" * 12}, "mission_request_id": "a" * 12,
        }
        app.pending_action = action
        app.pending_action_source = "mission_remote"
        app.pending_permission = None
        app.busy = False
        app.status = "AGUARDANDO AUTORIZAÇÃO"
        app.task_client = Mock()
        app.events = queue.Queue()
        app.agent = Mock()
        app.agent._pending_action = action
        app.agent.execute_approved.return_value = {
            "result": "missão executada",
            "next": {"kind": "message", "text": "Missão retomada com sucesso."},
        }

        with patch.object(app, "_set_voice_confirmation"), \
             patch("ia_suprema.tui.threading.Thread", InlineThread):
            app._approve_action()

        self.assertIsNone(app.pending_action)
        app.task_client.update_mission_resume_request.assert_any_call("a" * 12, "running")
        app.task_client.update_mission_resume_request.assert_any_call(
            "a" * 12, "completed", result="Missão retomada com sucesso."
        )
        app.agent.execute_approved.assert_called_once_with(action)
        kind, result = app.events.get_nowait()
        self.assertEqual(kind, "mission_resume_result")
        self.assertEqual(result, "Missão retomada com sucesso.")

    def test_mobile_mission_resume_rejection_does_not_execute_the_tool(self):
        class InlineThread:
            def __init__(self, target, **_kwargs):
                self.target = target
            def start(self):
                self.target()

        app = TerminalLuma.__new__(TerminalLuma)
        action = {
            "kind": "action", "tool": "resume_mission",
            "arguments": {"mission_id": "b" * 12}, "mission_request_id": "a" * 12,
        }
        app.pending_action = action
        app.pending_action_source = "mission_remote"
        app.pending_permission = None
        app.busy = False
        app.status = "AGUARDANDO AUTORIZAÇÃO"
        app.task_client = Mock()
        app.events = queue.Queue()
        app.agent = Mock()
        app.agent._pending_action = action

        with patch.object(app, "_set_voice_confirmation"), \
             patch("ia_suprema.tui.threading.Thread", InlineThread):
            app._reject_action()

        app.task_client.update_mission_resume_request.assert_called_once_with(
            "a" * 12, "rejected", error="Recusada no terminal."
        )
        app.agent.execute_approved.assert_not_called()
        app.agent.cancel_chain.assert_called_once()
        kind, result = app.events.get_nowait()
        self.assertEqual(kind, "mission_resume_rejected")
        self.assertIn("recusada", result.casefold())


    def test_terminal_plans_mobile_objective_and_surfaces_y_n_preview(self):
        class InlineThread:
            def __init__(self, target, **_kwargs):
                self.target = target
            def start(self):
                self.target()

        app = TerminalLuma.__new__(TerminalLuma)
        app.bridge_ready = True
        app.busy = False
        app.pending_action = None
        app.pending_permission = None
        app.pending_action_source = None
        app._last_mission_start_request_id = None
        app.messages = []
        app.status = "PRONTA"
        app.events = queue.Queue()
        app.task_client = Mock()
        app.task_client.pending_mission_start_request.return_value = {
            "id": "c" * 12,
            "goal": "Criar um aplicativo de estudos",
            "state": "pending",
        }
        app.agent = Mock()
        app.agent.plan_mission_from_goal.return_value = [
            {
                "title": "Investigar requisitos", "prompt": "Pesquise requisitos.",
                "kind": "research", "depends_on": [],
            },
            {
                "title": "Implementar", "prompt": "Implemente e teste.",
                "kind": "implementation", "depends_on": [0],
            },
        ]

        with patch("ia_suprema.tui.threading.Thread", InlineThread):
            app._poll_remote_mission_start_request(now=10.0)

        app.task_client.update_mission_start_request.assert_called_once_with("c" * 12, "running")
        app.agent.plan_mission_from_goal.assert_called_once_with("Criar um aplicativo de estudos")
        kind, action = app.events.get_nowait()
        self.assertEqual(kind, "mission_start_planned")
        self.assertEqual(action["tool"], "start_mission")
        self.assertEqual(action["mission_start_request_id"], "c" * 12)
        self.assertIn("Pressione Y", action["user_summary"])
        self.assertIn("Investigar requisitos", action["user_summary"])
        self.assertFalse(app.agent.execute_approved.called)

    def test_mobile_mission_start_executes_only_after_terminal_approval(self):
        class InlineThread:
            def __init__(self, target, **_kwargs):
                self.target = target
            def start(self):
                self.target()

        app = TerminalLuma.__new__(TerminalLuma)
        action = {
            "kind": "action",
            "tool": "start_mission",
            "arguments": {"goal": "Criar app", "steps_json": "[]"},
            "mission_start_request_id": "c" * 12,
        }
        app.pending_action = action
        app.pending_action_source = "mission_start_remote"
        app.pending_permission = None
        app.busy = False
        app.status = "AGUARDANDO AUTORIZAÇÃO"
        app.task_client = Mock()
        app.task_client.get_mission_start_request.return_value = {
            "id": "c" * 12, "state": "created", "mission_id": "d" * 12,
        }
        app.events = queue.Queue()
        app.agent = Mock()
        app.agent.tools.mission_start_request_id = None
        app.agent.execute_approved.return_value = {
            "result": '{"mission_id":"dddddddddddd"}',
            "next": {"kind": "message", "text": "Missão criada e executada."},
        }

        with patch.object(app, "_set_voice_confirmation"), \
             patch("ia_suprema.tui.threading.Thread", InlineThread):
            app._approve_action()

        app.task_client.update_mission_start_request.assert_called_once_with("c" * 12, "running")
        app.agent.execute_approved.assert_called_once_with(action)
        self.assertIsNone(app.agent.tools.mission_start_request_id)
        app.task_client.get_mission_start_request.assert_called_once_with("c" * 12)
        kind, payload = app.events.get_nowait()
        self.assertEqual(kind, "mission_start_result")
        self.assertEqual(payload["mission_id"], "d" * 12)
        self.assertIn("Missão criada", payload["answer"])

    def test_mobile_mission_start_rejection_never_executes_tool(self):
        class InlineThread:
            def __init__(self, target, **_kwargs):
                self.target = target
            def start(self):
                self.target()

        app = TerminalLuma.__new__(TerminalLuma)
        action = {
            "kind": "action", "tool": "start_mission",
            "arguments": {"goal": "Criar app", "steps_json": "[]"},
            "mission_start_request_id": "c" * 12,
        }
        app.pending_action = action
        app.pending_action_source = "mission_start_remote"
        app.pending_permission = None
        app.busy = False
        app.status = "AGUARDANDO AUTORIZAÇÃO"
        app.task_client = Mock()
        app.events = queue.Queue()
        app.agent = Mock()

        with patch.object(app, "_set_voice_confirmation"), \
             patch("ia_suprema.tui.threading.Thread", InlineThread):
            app._reject_action()

        app.task_client.update_mission_start_request.assert_called_once_with(
            "c" * 12, "rejected", error="Recusada no terminal."
        )
        app.agent.execute_approved.assert_not_called()
        app.agent.cancel_chain.assert_called_once()
        kind, message = app.events.get_nowait()
        self.assertEqual(kind, "mission_start_rejected")
        self.assertIn("recusada", message.casefold())

    def test_mobile_mission_planning_failure_is_recorded_without_execution(self):
        class InlineThread:
            def __init__(self, target, **_kwargs):
                self.target = target
            def start(self):
                self.target()

        app = TerminalLuma.__new__(TerminalLuma)
        app.bridge_ready = True
        app.busy = False
        app.pending_action = None
        app.pending_permission = None
        app._last_mission_start_request_id = None
        app.messages = []
        app.status = "PRONTA"
        app.events = queue.Queue()
        app.task_client = Mock()
        app.task_client.pending_mission_start_request.return_value = {
            "id": "c" * 12, "goal": "Criar app", "state": "pending",
        }
        app.agent = Mock()
        app.agent.plan_mission_from_goal.side_effect = RuntimeError("Modelo local indisponível.")

        with patch("ia_suprema.tui.threading.Thread", InlineThread):
            app._poll_remote_mission_start_request(now=10.0)

        app.task_client.update_mission_start_request.assert_any_call("c" * 12, "running")
        app.task_client.update_mission_start_request.assert_any_call(
            "c" * 12, "failed", error="Modelo local indisponível."
        )
        app.agent.execute_approved.assert_not_called()
        kind, error = app.events.get_nowait()
        self.assertEqual(kind, "mission_start_error")
        self.assertIn("indisponível", error)


    def test_voice_desktop_revocation_recognizes_accented_and_direct_phrases(self):
        self.assertTrue(TerminalLuma._is_voice_visual_revocation(
            "Luma, revogue o controle da tela", False
        ))
        self.assertTrue(TerminalLuma._is_voice_visual_revocation(
            "desative o controle visual", False
        ))
        self.assertTrue(TerminalLuma._is_voice_visual_revocation(
            "pare", True
        ))
        self.assertFalse(TerminalLuma._is_voice_visual_revocation(
            "pare", False
        ))
        self.assertFalse(TerminalLuma._is_voice_visual_revocation(
            "abra o navegador", True
        ))

    def test_voice_visual_revocation_bypasses_busy_queue_and_closes_portal(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.settings = Settings(desktop_visual_control_enabled=True)
        app.tools = Mock()
        app.agent = Mock()
        app.busy = True
        app.pending_action = {
            "kind": "action", "tool": "control_desktop_visual",
            "arguments": {"action": "click", "x": 10, "y": 10, "key": "", "scroll_y": 0},
        }
        app.pending_action_source = "local"
        app.pending_permission = None
        app.input_buffer = ""
        app._queued_voice_command = None
        app.messages = []
        app.status = "EXECUTANDO CONTROL_DESKTOP_VISUAL"
        app.voice_controller = None

        with patch.object(app.settings, "save"), patch.object(app, "_speak") as speak:
            app._handle_voice_event("command", "Luma, pare")

        self.assertFalse(app.settings.desktop_visual_control_enabled)
        app.tools.disable_desktop_visual_control.assert_called_once()
        app.tools.close_desktop_portal.assert_not_called()
        self.assertIsNone(app.pending_action)
        self.assertIsNone(app.pending_action_source)
        self.assertIsNone(app._queued_voice_command)
        app.agent.cancel_chain.assert_called_once()
        speak.assert_called_once_with("Controle visual revogado.")
        self.assertIn("revogado", app.messages[-1].text.casefold())

    def test_voice_visual_revocation_closes_entire_portal_when_input_close_fails(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.settings = Settings(desktop_visual_control_enabled=True)
        app.tools = Mock()
        app.tools.disable_desktop_visual_control.side_effect = RuntimeError("session closed")
        app.agent = Mock()
        app.busy = False
        app.pending_action = None
        app.pending_action_source = None
        app.pending_permission = None
        app.input_buffer = ""
        app._queued_voice_command = "comando atrasado"
        app.messages = []
        app.status = "PRONTA"
        app.voice_controller = None

        with patch.object(app.settings, "save"), patch.object(app, "_speak"):
            app._handle_voice_event("command", "revogue o controle visual")

        app.tools.close_desktop_portal.assert_called_once()
        self.assertFalse(app.settings.desktop_visual_control_enabled)
        self.assertEqual(app._queued_voice_command, "comando atrasado")
        self.assertIn("tentou encerrar", app.messages[-1].text)

    def test_terminal_visual_off_uses_the_same_fail_closed_revocation_path(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.settings = Settings(
            screen_capture_enabled=True,
            desktop_visual_control_enabled=True,
        )
        app.tools = Mock()
        app.agent = Mock()
        app.messages = []
        app.status = "PRONTA"
        app.pending_action = None
        app.pending_action_source = None
        app.pending_permission = None
        app.voice_controller = None

        with patch.object(app.settings, "save"), patch.object(app, "_speak"):
            handled = app._handle_local_command("/controle-visual off")

        self.assertTrue(handled)
        self.assertFalse(app.settings.desktop_visual_control_enabled)
        app.tools.disable_desktop_visual_control.assert_called_once()
        self.assertIn("revogado", app.messages[-1].text.casefold())


    def test_persistent_desktop_consent_is_requested_only_by_explicit_local_command(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.settings = Settings()
        app.tools = Mock()
        app.messages = []
        app.status = "PRONTA"

        with patch.object(app.settings, "save"):
            handled = app._handle_local_command("/controle-visual persist on")

        self.assertTrue(handled)
        self.assertTrue(app.settings.desktop_visual_persistence_requested)
        app.tools.clear_desktop_restore_token.assert_called_once()
        app.tools.disable_desktop_visual_control.assert_not_called()
        self.assertIn("Persistência solicitada", app.messages[-1].text)

    def test_persistence_toggle_aborts_when_both_portal_shutdown_paths_fail(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.settings = Settings(
            desktop_visual_control_enabled=True,
            desktop_visual_persistence_requested=True,
        )
        app.tools = Mock()
        app.tools.disable_desktop_visual_control.side_effect = RuntimeError("input close failed")
        app.tools.close_desktop_portal.side_effect = RuntimeError("portal disconnect failed")
        app.messages = []
        app.status = "PRONTA"

        with patch.object(app.settings, "save"):
            handled = app._handle_local_command("/controle-visual persist off")

        self.assertTrue(handled)
        self.assertFalse(app.settings.desktop_visual_control_enabled)
        self.assertFalse(app.settings.desktop_visual_persistence_requested)
        app.tools.disable_desktop_visual_control.assert_called_once()
        app.tools.close_desktop_portal.assert_called_once()
        app.tools.clear_desktop_restore_token.assert_called_once()
        self.assertIn("a sessão do portal pode continuar ativa", app.messages[-1].text)
        self.assertIn("revogue a sessão no KDE", app.messages[-1].text)

    def test_persistent_desktop_opt_out_closes_active_input_and_clears_wallet(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.settings = Settings(
            desktop_visual_control_enabled=True,
            desktop_visual_persistence_requested=True,
        )
        app.tools = Mock()
        app.messages = []
        app.status = "PRONTA"

        with patch.object(app.settings, "save"):
            handled = app._handle_local_command("/controle-visual persist off")

        self.assertTrue(handled)
        self.assertFalse(app.settings.desktop_visual_control_enabled)
        self.assertFalse(app.settings.desktop_visual_persistence_requested)
        app.tools.disable_desktop_visual_control.assert_called_once()
        app.tools.clear_desktop_restore_token.assert_called_once()
        self.assertIn("Persistência desativada", app.messages[-1].text)

    def test_voice_revocation_also_removes_persistent_restore_token(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.settings = Settings(
            desktop_visual_control_enabled=True,
            desktop_visual_persistence_requested=True,
        )
        app.tools = Mock()
        app.agent = Mock()
        app.busy = False
        app.pending_action = None
        app.pending_action_source = None
        app.pending_permission = None
        app.input_buffer = ""
        app._queued_voice_command = None
        app.messages = []
        app.status = "PRONTA"
        app.voice_controller = None

        with patch.object(app.settings, "save"), patch.object(app, "_speak"):
            app._handle_voice_event("command", "Luma, pare")

        self.assertFalse(app.settings.desktop_visual_persistence_requested)
        app.tools.disable_desktop_visual_control.assert_called_once()
        app.tools.clear_desktop_restore_token.assert_called_once()
        self.assertIn("revogado", app.messages[-1].text.casefold())

    def test_failed_persistent_portal_activation_disables_restore_preference(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.settings = Settings(
            screen_capture_enabled=True,
            desktop_visual_persistence_requested=True,
        )
        app.tools = Mock()
        app.tools.enable_desktop_visual_control.side_effect = RuntimeError(
            "RemoteDesktop v2 indisponível"
        )
        app.messages = []
        app.status = "PRONTA"

        with patch.object(app.settings, "save"):
            handled = app._handle_local_command("/controle-visual on")

        self.assertTrue(handled)
        self.assertFalse(app.settings.desktop_visual_control_enabled)
        self.assertFalse(app.settings.desktop_visual_persistence_requested)
        app.tools.clear_desktop_restore_token.assert_called_once()
        self.assertIn("Persistência desativada", app.messages[-1].text)

    def test_spoken_response_opens_followup_only_without_pending_approval(self):
        app = TerminalLuma.__new__(TerminalLuma)
        app.voice_controller = Mock()
        app.voice_controller.running = True
        app.pending_action = None
        app.pending_permission = None
        app._speak("Tudo certo.")
        app.voice_controller.close_followup_window.assert_called_once()
        app.voice_controller.speak.assert_called_once_with("Tudo certo.", open_followup=True)

        app.pending_action = {"tool": "delete_file"}
        app.voice_controller.reset_mock()
        app._speak("Confirme a ação.")
        app.voice_controller.close_followup_window.assert_called_once()
        app.voice_controller.speak.assert_called_once_with("Confirme a ação.", open_followup=False)

if __name__ == "__main__":
    unittest.main()
