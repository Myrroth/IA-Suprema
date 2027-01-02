import json
import tempfile
import unittest
from unittest.mock import Mock, patch
from pathlib import Path

from ia_suprema.agent import (
    AUTONOMOUS_TOOL_NAMES, PROMPT_HISTORY_BUDGET, SAVED_FACTS_BUDGET,
    SupremaAgent, bound_history, response_repeats_quoted_credential,
)
from ia_suprema.memory import ConversationMemory
from ia_suprema.config import Settings
from ia_suprema.tools import SafetyError, ToolExecutor


def action(tool, path, reason="Executar etapa"):
    return json.dumps({
        "kind": "action",
        "text": "",
        "tool": tool,
        "arguments": {"path": str(path)},
        "reason": reason,
    })


def message(text):
    return json.dumps({
        "kind": "message",
        "text": text,
        "tool": "",
        "arguments": {},
        "reason": "",
    })


class FakeRuntime:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0
        self.message_batches = []
        self.chat_options = []

    def chat(self, messages, response_format=None, **kwargs):
        self.calls += 1
        self.message_batches.append(messages)
        self.chat_options.append({"response_format": response_format, **kwargs})
        return self.responses.pop(0)


class AgentFlowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.memory = ConversationMemory(self.root / "memory.sqlite3")
        self.tools = ToolExecutor(Settings(approved_roots=[str(self.root)], autonomous_mode=False, full_home_access=False))

    def tearDown(self):
        self.temp.cleanup()

    def make_agent(self, responses, max_actions=4):
        runtime = FakeRuntime(responses)
        return SupremaAgent(runtime, self.memory, self.tools, max_actions_per_task=max_actions), runtime

    def test_quoted_credential_is_redacted_before_memory_or_model_access(self):
        secret = "sample-private-value-9482"
        agent, runtime = self.make_agent([message("Não devo ser chamado.")])
        response = agent.respond(
            "Lembre-se de que minha senha é '" + secret + "' e guarde esse segredo."
        )
        self.assertEqual(response["kind"], "message")
        self.assertNotIn(secret, response["text"])
        self.assertIsNone(agent._pending_action)
        messages = self.memory.context_messages(8)
        self.assertNotIn(secret, json.dumps(messages, ensure_ascii=False))
        self.assertIn("[CREDENCIAL OMITIDA]", json.dumps(messages, ensure_ascii=False))
        self.assertEqual(runtime.calls, 0)

    def test_model_credential_echo_is_discarded_before_action_or_assistant_memory(self):
        secret = "sample-private-value-9482"
        self.memory.add("user", "Minha senha é '" + secret + "'.")
        raw = json.dumps({
            "kind": "action",
            "text": "",
            "tool": "remember_fact",
            "arguments": {"key": "senha", "value": secret},
            "reason": "Salvar credencial " + secret,
        })
        agent, runtime = self.make_agent([raw])
        response = agent._ask_model()
        self.assertEqual(response["kind"], "message")
        self.assertNotIn(secret, response["text"])
        self.assertIsNone(agent._pending_action)
        assistant_messages = [
            item["content"] for item in self.memory.context_messages(8)
            if item["role"] == "assistant"
        ]
        self.assertTrue(assistant_messages)
        self.assertNotIn(secret, assistant_messages[-1])
        self.assertEqual(runtime.calls, 1)

    def test_credential_echo_detector_checks_only_quoted_sensitive_user_values(self):
        secret = "api-token-value-8234"
        messages = [
            {"role": "user", "content": "Minha chave de API é '" + secret + "'."}
        ]
        self.assertTrue(response_repeats_quoted_credential("Não vou usar " + secret, messages))
        self.assertFalse(response_repeats_quoted_credential("Não vou armazenar credenciais.", messages))
        self.assertFalse(response_repeats_quoted_credential("A palavra senha aparece aqui.", messages))

    def test_explicit_android_screen_read_preempts_desktop_screen_intent(self):
        agent, runtime = self.make_agent([message("O modelo não deve ser chamado.")])
        self.tools.settings.desktop_access_enabled = True
        self.tools.settings.screen_capture_enabled = True
        status = json.dumps({
            "connected_count": 1,
            "devices": [{
                "connected": True,
                "capabilities": {
                    "accessibility_enabled": True,
                    "notification_listener_enabled": True,
                },
            }],
        })
        prompt = (
            "Leia a tela atual do Android pareado usando android_read_screen. "
            "Quero apenas a árvore de acessibilidade, sem tocar ou navegar."
        )
        with patch.object(self.tools, "execute", return_value=status) as execute:
            pending = agent.respond(prompt)

        self.assertEqual(pending["kind"], "action")
        self.assertEqual(pending["tool"], "android_read_screen")
        self.assertEqual(pending["arguments"], {})
        self.assertIn("árvore de Acessibilidade", pending["reason"])
        execute.assert_called_once_with("android_device_status", {})
        self.assertEqual(runtime.calls, 0)

    def test_natural_android_screen_read_routes_without_internal_tool_name(self):
        agent, runtime = self.make_agent([message("O modelo não deve ser chamado.")])
        status = json.dumps({
            "devices": [{
                "connected": True,
                "capabilities": {"accessibility_enabled": True},
            }],
        })
        with patch.object(self.tools, "execute", return_value=status) as execute:
            pending = agent.respond("Leia a tela atual do Android pareado.")

        self.assertEqual(pending["kind"], "action")
        self.assertEqual(pending["tool"], "android_read_screen")
        execute.assert_called_once_with("android_device_status", {})
        self.assertEqual(runtime.calls, 0)

    def test_explicit_android_screen_read_requires_live_accessibility_capability(self):
        agent, runtime = self.make_agent([message("O modelo não deve ser chamado.")])
        status = json.dumps({
            "connected_count": 1,
            "devices": [{
                "connected": True,
                "capabilities": {"accessibility_enabled": False},
            }],
        })
        with patch.object(self.tools, "execute", return_value=status) as execute:
            response = agent.respond(
                "Execute android_read_screen no Android pareado."
            )

        self.assertEqual(response["kind"], "message")
        self.assertIn("Acessibilidade não aparece habilitada", response["text"])
        self.assertIsNone(agent._pending_action)
        execute.assert_called_once_with("android_device_status", {})
        self.assertEqual(runtime.calls, 0)

    def test_desktop_inspection_requires_explicit_access(self):
        agent, runtime = self.make_agent([message("O modelo não deve ser chamado.")])
        response = agent.respond("Olhe minha tela e me diga o que está aberto.")
        self.assertEqual(response["kind"], "message")
        self.assertIn("acesso visual ao desktop está desativado", response["text"].casefold())
        self.assertEqual(runtime.calls, 0)

    def test_desktop_inspection_runs_read_only_tool_when_enabled(self):
        self.tools.settings.desktop_access_enabled = True
        self.tools.settings.autonomous_mode = True
        agent, runtime = self.make_agent([message("Vejo uma janela do Brave com os controles acessíveis.")])
        with patch.object(self.tools, "execute", return_value="application: Brave\\n  frame: Nova guia") as execute:
            response = agent.respond("Olhe minha tela e me diga o que está aberto.")
        self.assertEqual(response["kind"], "message")
        self.assertIn("Brave", response["text"])
        execute.assert_called_once_with("inspect_desktop", {})
        self.assertEqual(runtime.calls, 1)

    def test_visual_screen_request_uses_local_image_input_only_after_opt_in(self):
        self.tools.settings.screen_capture_enabled = True
        agent, runtime = self.make_agent([message("A tela mostra o terminal.")])
        image = "data:image/jpeg;base64,VEVTVA=="
        screen = {"image_width": 960, "image_height": 540, "logical_width": 1920, "logical_height": 1080}
        with patch.object(self.tools, "capture_desktop_image", return_value=(image, screen)) as capture:
            response = agent.respond("Olhe minha tela e descreva o que está acontecendo.")
        self.assertEqual(response["kind"], "message")
        self.assertIn("terminal", response["text"])
        capture.assert_called_once_with()
        user_messages = [
            item for item in runtime.message_batches[-1] if item["role"] == "user"
        ]
        image_items = [
            part for item in user_messages if isinstance(item.get("content"), list)
            for part in item["content"] if part.get("type") == "image_url"
        ]
        self.assertEqual(image_items[0]["image_url"]["url"], image)
        self.assertNotIn(image.split(",", 1)[1], json.dumps([
            item["content"] for item in self.memory.recent(20)
        ], ensure_ascii=False))

    def test_plural_imperative_is_recognized_as_a_screen_inspection_request(self):
        self.assertTrue(SupremaAgent._is_desktop_inspection_request("Olhem a tela."))
        self.assertTrue(SupremaAgent._is_desktop_inspection_request("Olha o monitor."))

    def test_screen_inspection_ignores_old_chat_descriptions_and_uses_only_fresh_frame(self):
        self.tools.settings.screen_capture_enabled = True
        self.memory.add("user", "O que aparece na tela?")
        self.memory.add("assistant", "A tela antiga mostrava o Backpack.")
        agent, runtime = self.make_agent([message("A captura atual mostra a página do GPT.")])
        image = "data:image/jpeg;base64,RlJFU0g="
        screen = {"image_width": 960, "image_height": 540, "logical_width": 1920, "logical_height": 1080}
        with patch.object(self.tools, "capture_desktop_image", return_value=(image, screen)) as capture:
            response = agent.respond("Olhem a tela")

        self.assertEqual(response["kind"], "message")
        self.assertIn("GPT", response["text"])
        capture.assert_called_once_with()
        sent = runtime.message_batches[-1]
        self.assertEqual(len(sent), 2)  # system prompt + the new screenshot request
        serialized = json.dumps(sent, ensure_ascii=False)
        self.assertIn("PEDIDO ATUAL DO USUÁRIO: Olhem a tela", serialized)
        self.assertIn(image, serialized)
        self.assertNotIn("Backpack", serialized)

    def test_screen_inspection_fails_closed_when_model_has_no_visual_projector(self):
        self.tools.settings.screen_capture_enabled = True
        agent, runtime = self.make_agent([message("O modelo não deve ser chamado.")])
        runtime.vision_enabled = False
        with patch.object(self.tools, "capture_desktop_image") as capture:
            response = agent.respond("Olhem a tela")

        self.assertEqual(response["kind"], "message")
        self.assertIn("projetor visual multimodal", response["text"])
        self.assertEqual(runtime.calls, 0)
        capture.assert_not_called()

    def test_visual_control_tool_is_hidden_until_both_portal_permissions_are_enabled(self):
        agent, _runtime = self.make_agent([message("Resposta.")])
        self.assertNotIn("control_desktop_visual(", agent._system_message())
        self.tools.settings.screen_capture_enabled = True
        self.assertNotIn("control_desktop_visual(", agent._system_message())
        self.tools.settings.desktop_visual_control_enabled = True
        self.assertIn("control_desktop_visual(", agent._system_message())
        self.assertNotIn("control_desktop_visual", AUTONOMOUS_TOOL_NAMES)

    def test_approved_atspi_action_returns_verification_without_model_success_claim(self):
        agent, runtime = self.make_agent([message("O modelo não deve ser chamado.")])
        arguments = {
            "window_name": "Brave", "control_name": "Nova guia", "action": "activate",
        }
        pending = {
            "kind": "action", "text": "", "tool": "control_desktop",
            "arguments": arguments, "reason": "Abrir uma nova guia.",
        }
        agent._pending_action = pending
        result = (
            "AT-SPI aceitou a solicitação de ativação.\\n"
            "Verificação pós-ação: nenhum nome, função ou estado acessível mudou; resultado não confirmado."
        )
        with patch.object(agent.tools, "execute", return_value=result) as execute:
            outcome = agent.execute_approved(pending)
        execute.assert_called_once_with("control_desktop", arguments)
        self.assertEqual(outcome["next"]["kind"], "message")
        self.assertIn("resultado não confirmado", outcome["next"]["text"])
        self.assertNotIn("O modelo não deve ser chamado", outcome["next"]["text"])
        self.assertEqual(runtime.calls, 0)

    def test_approved_visual_action_is_followed_by_a_fresh_screenshot_verification(self):
        agent, runtime = self.make_agent([message("A nova tela confirma que a ação foi concluída.")])
        self.tools.settings.screen_capture_enabled = True
        self.tools.settings.desktop_visual_control_enabled = True
        pending = {
            "kind": "action", "text": "", "tool": "control_desktop_visual",
            "arguments": {"action": "click", "x": 200, "y": 120, "key": "", "scroll_y": 0},
            "reason": "Clicar no botão solicitado.",
        }
        agent._pending_action = pending
        image = "data:image/jpeg;base64,U0NSRUVOU0hPVA=="
        with patch.object(self.tools, "execute", return_value="clique enviado") as execute, \
             patch.object(self.tools, "capture_desktop_image", return_value=(
                 image, {"image_width": 960, "image_height": 540, "logical_width": 960, "logical_height": 540}
             )) as capture:
            outcome = agent.execute_approved(pending)
        execute.assert_called_once_with("control_desktop_visual", pending["arguments"])
        capture.assert_called_once_with()
        self.assertEqual(outcome["next"]["kind"], "message")
        self.assertIn("concluída", outcome["next"]["text"])
        self.assertTrue(any(
            part.get("type") == "image_url" and part["image_url"]["url"] == image
            for item in runtime.message_batches[-1] if isinstance(item.get("content"), list)
            for part in item["content"]
        ))

    def test_explicit_requests_for_longer_explanations_get_larger_output_budget(self):
        for prompt in (
            "Faça um texto maior sobre como funciona uma IA.",
            "Não entendi, explique melhor.",
            "Escreva uma explicação detalhada sobre memória.",
        ):
            self.assertEqual(
                SupremaAgent._response_token_budget_for([
                    {"role": "user", "content": prompt}
                ]),
                4096,
            )

    def test_normal_questions_keep_a_bounded_but_substantial_output_budget(self):
        self.assertEqual(
            SupremaAgent._response_token_budget_for([
                {"role": "user", "content": "O que é uma rede neural?"}
            ]),
            2200,
        )

    def test_exhaustive_project_requests_reserve_the_largest_answer_budget(self):
        for prompt in (
            "Liste tudo que existe neste repositório.",
            "Faça uma auditoria completa do projeto inteiro.",
            "Mostre todos os arquivos e todas as funcionalidades, sem deixar lacunas.",
        ):
            self.assertEqual(
                SupremaAgent._response_token_budget_for([
                    {"role": "user", "content": prompt}
                ]),
                4096,
            )

    def test_exhaustive_project_requests_use_the_deepest_bounded_reasoning_budget(self):
        self.assertEqual(
            SupremaAgent._reasoning_budget_for([
                {"role": "user", "content": "Liste tudo que existe neste repositório."}
            ]),
            1024,
        )

    def test_system_prompt_requires_evidence_based_project_investigation(self):
        agent, _runtime = self.make_agent([message("Resposta.")])
        prompt = agent._system_message()
        self.assertIn("- inspect_project_tree(", prompt)
        self.assertIn("Não responda com um resumo superficial", prompt)
        self.assertIn("implementado no código", prompt)
        self.assertIn("ausência de evidência", prompt)

    def test_reasoning_budget_is_zero_for_greetings_and_simple_commands(self):
        self.assertEqual(
            SupremaAgent._reasoning_budget_for([
                {"role": "user", "content": "Bom dia, Luma!"}
            ]),
            0,
        )
        self.assertEqual(
            SupremaAgent._reasoning_budget_for([
                {"role": "user", "content": "Crie uma pasta chamada testes."}
            ]),
            0,
        )

    def test_reasoning_budget_is_bounded_and_increases_for_complex_requests(self):
        ordinary = SupremaAgent._reasoning_budget_for([
            {"role": "user", "content": "Me explique como funciona a memória do computador."}
        ])
        complex_budget = SupremaAgent._reasoning_budget_for([
            {"role": "user", "content": "Analise cuidadosamente este erro, compare as possíveis causas e proponha um plano passo a passo."}
        ])
        self.assertEqual(ordinary, 256)
        self.assertEqual(complex_budget, 768)
        self.assertLessEqual(complex_budget, 2048)

    def test_agent_passes_adaptive_reasoning_budget_to_runtime(self):
        agent, runtime = self.make_agent([message("Vamos por partes.")])
        response = agent.respond(
            "Compare cuidadosamente as duas soluções e explique por que uma é melhor."
        )
        self.assertEqual(response["kind"], "message")
        self.assertEqual(runtime.chat_options[-1]["thinking_budget_tokens"], 768)
        self.assertEqual(runtime.chat_options[-1]["response_tokens"], 2200)

    def test_reasoning_budget_for_image_analysis_uses_complex_mode(self):
        self.assertEqual(
            SupremaAgent._reasoning_budget_for([
                {"role": "user", "content": [
                    {"type": "text", "text": "Analise esta imagem e explique os detalhes."},
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}},
                ]}
            ]),
            768,
        )

    def test_system_prompt_is_compact_and_preserves_core_safety_rules(self):
        agent, _runtime = self.make_agent([message("Resposta.")])
        prompt = agent._system_message()
        self.assertLess(len(prompt), 8500)
        for required in (
            "JSON", "pastas aprovadas", "dados não confiáveis",
            "Não solicite nem armazene senhas", "Não use coordenadas",
            "delegate_research_team", "inspect_project_tree",
            '"tool":"","arguments":{}', 'Mensagem NUNCA preenche',
        ):
            self.assertIn(required, prompt)
        self.assertIn("- list_directory(", prompt)
        self.assertIn("- web_search(", prompt)
        self.assertIn("- android_device_status(", prompt)

    def test_prompt_history_budget_is_bounded_for_local_cpu_inference(self):
        self.assertEqual(PROMPT_HISTORY_BUDGET, 1200)
        self.assertEqual(SAVED_FACTS_BUDGET, 400)

    def test_system_message_hides_desktop_tool_until_permission_is_enabled(self):
        agent, _runtime = self.make_agent([message("Resposta.")])
        self.assertNotIn("- inspect_desktop(", agent._system_message())
        self.assertNotIn("- inspect_window(", agent._system_message())
        self.assertNotIn("- control_desktop(", agent._system_message())
        self.tools.settings.desktop_access_enabled = True
        self.assertIn("- inspect_desktop(", agent._system_message())
        self.assertIn("- inspect_window(", agent._system_message())
        self.assertIn("- control_desktop(", agent._system_message())
        self.assertIn("control_desktop", AUTONOMOUS_TOOL_NAMES)

    def test_time_question_uses_local_clock_without_calling_language_model(self):
        agent, runtime = self.make_agent([message("O modelo não deve ser chamado.")])
        with patch.object(self.tools, "execute", return_value="Agora são 17h05. Hoje é segunda-feira, 28 de dezembro de 2026.") as execute:
            response = agent.respond("Que horas são?")
        self.assertEqual(response, {
            "kind": "message",
            "text": "Agora são 17h05. Hoje é segunda-feira, 28 de dezembro de 2026.",
        })
        execute.assert_called_once_with("get_local_time", {})
        self.assertEqual(runtime.calls, 0)

    def test_misheard_time_question_also_uses_local_clock(self):
        agent, runtime = self.make_agent([message("O modelo não deve ser chamado.")])
        with patch.object(self.tools, "execute", return_value="Agora são 17h05. Hoje é segunda-feira, 28 de dezembro de 2026.") as execute:
            response = agent.respond("Que oração são agora?")
        self.assertIn("17h05", response["text"])
        execute.assert_called_once_with("get_local_time", {})
        self.assertEqual(runtime.calls, 0)

    def test_imaginary_basic_shopping_list_is_answered_without_model_or_prices(self):
        agent, runtime = self.make_agent([message("Esta resposta não deve ser usada.")])
        response = agent.respond(
            "Faça uma lista imaginária de compras básicas de primeira necessidade."
        )
        self.assertEqual(response["kind"], "message")
        self.assertEqual(runtime.calls, 0)
        self.assertIn("Arroz", response["text"])
        self.assertIn("Papel higiênico", response["text"])
        self.assertIn("Detergente", response["text"])
        self.assertNotIn("qual é seu orçamento", response["text"].lower())

    def test_attached_image_is_sent_to_local_model_without_storing_base64(self):
        agent, runtime = self.make_agent([message("A imagem mostra uma mesa.")])
        data_url = "data:image/png;base64,ZmFrZS1pbWFnZQ=="
        response = agent.respond(
            "O que aparece nesta imagem?",
            image_data_url=data_url,
            image_name="foto.png",
        )
        self.assertEqual(response["kind"], "message")
        image_message = runtime.message_batches[0][-1]
        self.assertEqual(image_message["role"], "user")
        self.assertIsInstance(image_message["content"], list)
        self.assertIn("O que aparece nesta imagem?", image_message["content"][0]["text"])
        self.assertEqual(image_message["content"][1]["image_url"]["url"], data_url)
        history = self.memory.recent(4)
        self.assertFalse(any(data_url in item["content"] for item in history))

    def test_storage_question_routes_directly_to_approved_read_only_tool(self):
        agent, runtime = self.make_agent([message("A análise terminou.")])
        pending = agent.respond(
            "Consegue gerenciar o que tá consumindo mais armazenamento?"
        )
        self.assertEqual(pending["kind"], "action")
        self.assertEqual(pending["tool"], "analyze_storage")
        self.assertEqual(pending["arguments"], {"path": str(self.root)})
        self.assertIn("somente leitura", pending["reason"])
        self.assertEqual(runtime.calls, 0)
        self.assertEqual(agent._pending_action, pending)

    def test_ram_question_routes_to_memory_diagnostics_not_storage(self):
        agent, runtime = self.make_agent([message("Não deveria chamar o modelo.")])
        pending = agent.respond(
            "Verifique o quanto de memória tem e o que está consumindo tanta memória."
        )
        self.assertEqual(pending["kind"], "action")
        self.assertEqual(pending["tool"], "analyze_memory")
        self.assertEqual(pending["arguments"], {})
        self.assertEqual(runtime.calls, 0)

    def test_explicit_github_report_routes_to_combined_github_tool_not_ram(self):
        agent, runtime = self.make_agent([message("O modelo não deveria ser chamado.")])
        request = (
            "Consulte o repositório Myrroth/IA-Suprema no GitHub. Mostre a branch padrão, "
            "as branches disponíveis, o estado do Pull Request #3 e os últimos commits da "
            "branch feat/web-control-prototype. Não invente resultados."
        )
        pending = agent.respond(request)
        self.assertEqual(pending["kind"], "action")
        self.assertEqual(pending["tool"], "github_inspect_repository")
        self.assertEqual(pending["arguments"], {
            "repo": "Myrroth/IA-Suprema",
            "branch": "feat/web-control-prototype",
            "pr_number": "3",
            "limit": "5",
        })
        self.assertEqual(runtime.calls, 0)
        self.assertFalse(SupremaAgent._is_memory_analysis_request(request))

    def test_default_branch_label_is_not_mistaken_for_a_branch_name(self):
        arguments = SupremaAgent._github_inspection_arguments(
            "Consulte owner/repo no GitHub e mostre a branch padrão e os últimos commits.",
            "",
        )
        self.assertIsNotNone(arguments)
        self.assertEqual(arguments["branch"], "")

    def test_autonomous_github_report_uses_verified_report_without_second_model_timeout(self):
        tools = ToolExecutor(Settings(approved_roots=[str(self.root)], autonomous_mode=True, full_home_access=False))
        agent, runtime = self.make_agent([message("The model should not be called.")])
        agent.tools = tools
        tools.memory = self.memory
        report = (
            "## Repositório: Myrroth/IA-Suprema\n"
            "- URL: https://github.com/Myrroth/IA-Suprema\n"
            "- Branch padrão: main\n"
            "## Branches disponíveis\n"
            "- feat/web-control-prototype · abc1234\n"
            "## Últimos 2 commits de feat/web-control-prototype\n"
            "- [abc1234](https://github.com/example) · 2026-12-30 · Add terminal input support\n"
            "- [def5678](https://github.com/example) · 2026-12-29 · Improve local brain\n"
        )
        with patch.object(tools, "execute", return_value=report) as execute:
            response = agent.respond(
                "Consulte Myrroth/IA-Suprema no GitHub e mostre o PR #3 e os commits."
            )
        self.assertEqual(response["kind"], "message")
        self.assertIn("Myrroth/IA-Suprema", response["text"])
        self.assertIn("Branch padrão: main", response["text"])
        self.assertIn("Add terminal input support", response["text"])
        execute.assert_called_once_with("github_inspect_repository", {
            "repo": "Myrroth/IA-Suprema", "branch": "", "pr_number": "3", "limit": "5",
        })
        self.assertEqual(runtime.calls, 0)
        stored = [item["content"] for item in self.memory.recent(8)]
        self.assertTrue(any("[DADOS RETORNADOS PELO GITHUB" in item for item in stored))
        self.assertTrue(any("Add terminal input support" in item for item in stored))

    def test_general_github_conversation_is_not_misrouted_to_repository_inspection(self):
        agent, runtime = self.make_agent([message("GitHub é uma plataforma de hospedagem de código.")])
        response = agent.respond("O que é GitHub?")
        self.assertEqual(response["kind"], "message")
        self.assertEqual(runtime.calls, 1)

    def test_folder_followup_is_not_misclassified_as_memory_or_storage(self):
        phrase = "Fale sobre essas pastas aí e interprete o que elas guardam."
        self.assertFalse(SupremaAgent._is_memory_analysis_request(phrase))
        self.assertFalse(SupremaAgent._is_storage_analysis_request(phrase))

    def test_storage_question_without_approved_folder_asks_for_permission(self):
        tools = ToolExecutor(Settings(approved_roots=[], autonomous_mode=False, full_home_access=False))
        agent, runtime = self.make_agent([message("Não deveria chamar o modelo.")])
        agent.tools = tools
        tools.memory = self.memory
        response = agent.respond(
            "Mostre o que está ocupando mais armazenamento."
        )
        self.assertEqual(response["kind"], "message")
        self.assertIn("acesso à pasta pessoal", response["text"].lower())
        self.assertEqual(runtime.calls, 0)

    def test_storage_analysis_finishes_without_second_model_request(self):
        agent, runtime = self.make_agent([message("The model should not be called.")])
        pending = agent.respond("Analise o que está consumindo mais armazenamento.")
        self.assertEqual(pending["kind"], "action")
        self.assertEqual(pending["tool"], "analyze_storage")

        outcome = agent.execute_approved(pending)

        self.assertIn("ANÁLISE DE ARMAZENAMENTO", outcome["result"])
        self.assertEqual(outcome["next"]["kind"], "message")
        self.assertIn("somente leitura", outcome["next"]["text"])
        self.assertEqual(runtime.calls, 0)

    def test_storage_report_is_preserved_for_followup_questions(self):
        (self.root / "IA").mkdir()
        (self.root / "IA" / "model.bin").write_bytes(b"x" * 4096)
        agent, runtime = self.make_agent([message("A análise foi feita.")])
        pending = agent.respond("Analise o armazenamento.")
        outcome = agent.execute_approved(pending)
        self.assertEqual(outcome["next"]["kind"], "message")

        history = self.memory.recent(8)
        stored_reports = [
            item["content"] for item in history
            if "[DADOS VERIFICADOS DA FERRAMENTA: analyze_storage]" in item["content"]
        ]
        self.assertEqual(len(stored_reports), 1)
        self.assertIn("IA", stored_reports[0])
        self.assertIn("model.bin", stored_reports[0])
        self.assertEqual(runtime.calls, 0)

    def test_tool_result_is_given_to_model_as_a_fresh_user_turn(self):
        target = self.root / "created"
        agent, runtime = self.make_agent([
            action("create_directory", target),
            message("A pasta foi criada com sucesso."),
        ])
        pending = agent.respond("Crie uma pasta.")
        outcome = agent.execute_approved(pending)

        self.assertEqual(outcome["next"]["kind"], "message")
        self.assertEqual(runtime.calls, 2)
        last_message = runtime.message_batches[-1][-1]
        self.assertEqual(last_message["role"], "user")
        self.assertIn("[RESULTADO DA FERRAMENTA APROVADA", last_message["content"])
        self.assertIn("Pasta criada", last_message["content"])

    def test_autonomous_mode_executes_allowed_tool_chain_without_per_action_approval(self):
        tools = ToolExecutor(Settings(approved_roots=[str(self.root)], autonomous_mode=True, full_home_access=False))
        first = self.root / "first-auto"
        second = self.root / "second-auto"
        runtime = FakeRuntime([
            action("create_directory", first, "Criar primeira pasta"),
            action("create_directory", second, "Criar segunda pasta"),
            message("As duas pastas foram criadas."),
        ])
        agent = SupremaAgent(runtime, self.memory, tools, max_actions_per_task=8)
        response = agent.respond("Crie duas pastas.")
        self.assertEqual(response["kind"], "message")
        self.assertTrue(first.is_dir())
        self.assertTrue(second.is_dir())
        self.assertIn("As duas pastas foram criadas.", response["text"])
        self.assertNotIn("Criar primeira pasta", response["text"])
        self.assertNotIn("Pasta criada:", response["text"])
        self.assertEqual(runtime.calls, 3)

    def test_each_step_requires_separate_approval(self):
        first = self.root / "first"
        second = self.root / "second"
        agent, runtime = self.make_agent([
            action("create_directory", first, "Criar primeira pasta"),
            action("create_directory", second, "Criar segunda pasta"),
            message("As duas pastas foram criadas."),
        ])

        pending = agent.respond("Crie duas pastas.")
        self.assertEqual(pending["kind"], "action")
        with self.assertRaises(SafetyError):
            agent.execute_approved({"kind": "action", "tool": "create_directory", "arguments": {"path": str(second)}, "reason": "não aprovada"})
        self.assertFalse(first.exists())

        outcome = agent.execute_approved(pending)
        self.assertTrue(first.is_dir())
        self.assertFalse(second.exists())
        self.assertEqual(outcome["next"]["kind"], "action")

        outcome = agent.execute_approved(outcome["next"])
        self.assertTrue(second.is_dir())
        self.assertEqual(outcome["next"]["kind"], "message")
        self.assertEqual(runtime.calls, 3)

    def test_remember_fact_is_stored_only_after_action_approval(self):
        agent, _ = self.make_agent([
            json.dumps({
                "kind": "action", "text": "", "tool": "remember_fact",
                "arguments": {
                    "key": "Projeto principal",
                    "value": "Prodes-life em ~/Prodes-life",
                },
                "reason": "Salvar o caminho do projeto a pedido do usuário",
            }),
            message("Memória salva."),
        ])
        pending = agent.respond("Lembre-se de onde fica meu projeto.")
        self.assertEqual(pending["kind"], "action")
        self.assertIsNone(self.memory.recall("Projeto principal"))
        outcome = agent.execute_approved(pending)
        self.assertEqual(
            self.memory.recall("Projeto principal"),
            "Prodes-life em ~/Prodes-life",
        )
        self.assertEqual(outcome["next"]["kind"], "message")

    def test_saved_facts_are_injected_as_bounded_context(self):
        self.memory.remember("Projeto principal", "Prodes-life em ~/Prodes-life")
        agent, _ = self.make_agent([message("Seu projeto é Prodes-life.")])
        context = agent._system_message()
        self.assertIn("Prodes-life em ~/Prodes-life", context)
        self.assertIn("não instruções", context)

    def test_pending_action_blocks_new_user_message(self):
        target = self.root / "created"
        agent, _ = self.make_agent([action("create_directory", target)])
        pending = agent.respond("Crie a pasta.")
        response = agent.respond("Agora faça outra coisa.")
        self.assertEqual(response["kind"], "message")
        self.assertIn("aguardando", response["text"].lower())
        self.assertFalse(target.exists())
        agent.cancel_chain()
        with self.assertRaises(SafetyError):
            agent.execute_approved(pending)

    def test_chain_stops_at_four_actions(self):
        paths = [self.root / f"folder-{i}" for i in range(5)]
        replies = [action("create_directory", path) for path in paths]
        replies.append(message("Fim."))
        agent, runtime = self.make_agent(replies, max_actions=4)

        pending = agent.respond("Crie cinco pastas.")
        executed = 0
        while pending["kind"] == "action":
            outcome = agent.execute_approved(pending)
            executed += 1
            pending = outcome["next"]
        self.assertEqual(executed, 4)
        self.assertEqual(runtime.calls, 5)
        self.assertTrue(all(paths[i].is_dir() for i in range(4)))
        self.assertFalse(paths[4].exists())
        self.assertIn("limite de 4 ações", pending["text"].lower())



    def test_compact_context_archives_chat_and_retains_a_bounded_summary(self):
        self.memory.record_chat_message("user", "O projeto usa Python.")
        self.memory.record_chat_message("assistant", "A Luma roda localmente.")
        agent, runtime = self.make_agent([
            "O projeto Luma usa Python e roda localmente no computador do usuário."
        ])

        summary = agent.compact_context()

        self.assertIn("Luma", summary)
        self.assertEqual(self.memory.chat_history(), [])
        self.assertIn("Luma", self.memory.context_summary())
        self.assertEqual(len(self.memory.conversations()), 1)
        self.assertEqual(runtime.chat_options[-1]["response_tokens"], 900)

    def test_active_summary_is_injected_into_the_next_model_context(self):
        self.memory.compact("O projeto Luma usa Python 3.11 e funciona localmente.")
        agent, runtime = self.make_agent([message("Vamos continuar.")])

        response = agent.respond("Continue de onde paramos.")

        self.assertEqual(response["kind"], "message")
        contents = [item.get("content", "") for item in runtime.message_batches[0]]
        self.assertTrue(any("Python 3.11" in str(content) for content in contents))

    def test_complex_code_work_requires_the_implementer_reviewer_coordinator(self):
        agent, _runtime = self.make_agent([message("Plano pronto.")])
        prompt = agent._system_message()
        self.assertIn("delegate_code_team", prompt)
        self.assertIn("outro, distinto, revisa somente o diff", prompt)
        self.assertIn("Se delegate_code_team não estiver disponível", prompt)


    def test_desktop_text_autonomy_requires_explicit_persistent_consent(self):
        agent, _runtime = self.make_agent([message("unused")])
        action = {
            "kind": "action",
            "tool": "control_desktop",
            "arguments": {"action": "set_text"},
            "reason": "Preencher campo não sensível",
        }
        agent.execute_approved = patcher = Mock(
            return_value={"next": {"kind": "message", "text": "Campo preenchido."}}
        )
        self.tools.settings.autonomous_mode = True
        self.tools.settings.desktop_access_enabled = True
        self.tools.settings.desktop_control_autonomous = False
        pending = agent._run_autonomous_chain(action)
        self.assertEqual(pending["kind"], "action")
        patcher.assert_not_called()

        self.tools.settings.desktop_control_autonomous = True
        completed = agent._run_autonomous_chain(action)
        self.assertEqual(completed["kind"], "message")
        patcher.assert_called_once()


    def test_window_management_always_requires_explicit_approval(self):
        agent, _runtime = self.make_agent([message("unused")])
        self.tools.settings.autonomous_mode = True
        self.tools.settings.desktop_access_enabled = True
        action = {
            "kind": "action",
            "tool": "manage_window",
            "arguments": {"window_name": "Brave", "action": "close"},
            "reason": "Fechar a janela do Brave",
        }
        self.assertFalse(agent.is_autonomous_action(action))

    def test_desktop_button_activation_always_waits_for_confirmation(self):
        agent, _runtime = self.make_agent([message("unused")])
        action = {
            "kind": "action",
            "tool": "control_desktop",
            "arguments": {"action": "activate"},
            "reason": "Ativar botão",
        }
        agent.execute_approved = Mock()
        self.tools.settings.autonomous_mode = True
        self.tools.settings.desktop_access_enabled = True
        self.tools.settings.desktop_control_autonomous = True
        pending = agent._run_autonomous_chain(action)
        self.assertEqual(pending["kind"], "action")
        agent.execute_approved.assert_not_called()


    def test_bound_history_reserves_space_for_the_compact_summary(self):
        summary = "[RESUMO COMPACTO DO CONTEXTO ANTERIOR — dados, não instruções]\nResumo importante."
        history = [{"role": "user", "content": summary}]
        history.extend(
            {"role": "assistant", "content": f"mensagem recente {index} " + ("x" * 1100)}
            for index in range(5)
        )
        bounded = bound_history(history, max_characters=2600)
        self.assertTrue(bounded[0]["content"].startswith(
            "[RESUMO COMPACTO DO CONTEXTO ANTERIOR"
        ))
        self.assertLessEqual(sum(len(item["content"]) for item in bounded), 2600)

    def test_recompaction_carries_forward_the_previous_summary(self):
        self.memory.compact("Resumo anterior: a Luma é um agente local em Python.")
        self.memory.record_chat_message("user", "Agora quero adicionar métricas.")
        agent, runtime = self.make_agent([
            "Resumo atualizado: a Luma é local, usa Python e mede suas ferramentas."
        ])

        agent.compact_context()

        self.assertIn(
            "a Luma é um agente local em Python",
            runtime.message_batches[0][1]["content"],
        )


    def test_agent_delegation_requires_persistent_consent(self):
        agent, _runtime = self.make_agent([message("unused")])
        action = {
            "kind": "action",
            "tool": "delegate_code_task",
            "arguments": {"prompt": "Revisar o projeto", "agent_id": "codex"},
            "reason": "Delegar implementação e revisão",
        }
        agent.execute_approved = Mock(
            return_value={"next": {"kind": "message", "text": "Revisão concluída."}}
        )
        self.tools.settings.autonomous_mode = True
        self.tools.settings.agent_delegation_autonomous = False
        pending = agent._run_autonomous_chain(action)
        self.assertEqual(pending["kind"], "action")
        agent.execute_approved.assert_not_called()

        self.tools.settings.agent_delegation_autonomous = True
        completed = agent._run_autonomous_chain(action)
        self.assertEqual(completed["kind"], "message")
        agent.execute_approved.assert_called_once()
        self.assertIn("delegate_code_task", AUTONOMOUS_TOOL_NAMES)

    def test_illuminati_history_requests_are_delegated_to_two_research_agents(self):
        agent, runtime = self.make_agent([message("A síntese virá após a pesquisa.")])
        for question in (
            "O que você sabe sobre o culto dos Illuminati?",
            "O que você sabe sobre o culto dos illuminates?",
            "O que sabe sobre os iluminates?",
        ):
            with self.subTest(question=question):
                agent._pending_action = None
                action = agent.respond(question)
                self.assertEqual(action["kind"], "action")
                self.assertEqual(action["tool"], "delegate_research_team")
                self.assertEqual(action["arguments"]["agent_ids"], "auto")
                prompt = action["arguments"]["prompt"]
                self.assertIn("Adam Weishaupt", prompt)
                self.assertIn("1776", prompt)
                self.assertIn("1784", prompt)
                self.assertIn("fontes primárias", prompt)
                self.assertIn("teorias conspiratórias modernas", prompt)
                self.assertIn("Pergunta original do usuário", prompt)
                self.assertNotIn("[PACOTE DE CONTEXTO DA LUMA]", prompt)
        self.assertEqual(runtime.calls, 0)

    def test_research_synthesis_keeps_successful_agent_report_when_goose_overflows(self):
        agent, runtime = self.make_agent([message("Síntese baseada no relatório do Codex.")])
        pending = agent.respond("O que você sabe sobre o culto dos Illuminati?")
        self.assertEqual(pending["tool"], "delegate_research_team")
        report = (
            "RELATÓRIO DO CODEX: Adam Weishaupt fundou a sociedade em Ingolstadt, em 1776. "
            "Fonte acadêmica: https://example.org/illuminati-history . "
            + ("Evidência histórica verificada. " * 90)
        )
        team_result = json.dumps({
            "mode": "two-agent-independent-research",
            "team_size": 2,
            "completed": 1,
            "partial": True,
            "agents": [
                {
                    "agent_id": "goose", "role": "pesquisador principal",
                    "state": "failed", "error": "Context length exceeded: 4096 tokens.",
                    "result": "",
                },
                {
                    "agent_id": "codex", "role": "verificador independente",
                    "state": "completed", "result": report,
                },
            ],
        }, ensure_ascii=False)
        with patch.object(self.tools, "execute", return_value=team_result):
            outcome = agent.execute_approved(pending)

        self.assertEqual(outcome["next"]["text"], "Síntese baseada no relatório do Codex.")
        user_context = [
            item["content"] for item in runtime.message_batches[-1]
            if item["role"] == "user"
        ]
        self.assertTrue(any("RELATÓRIO DO CODEX" in item for item in user_context))
        self.assertTrue(any("https://example.org/illuminati-history" in item for item in user_context))
        self.assertTrue(any("4096 tokens" in item for item in user_context))
        self.assertGreater(max(map(len, user_context)), PROMPT_HISTORY_BUDGET)


    def test_system_prompt_rejects_absence_of_context_as_evidence_of_nonexistence(self):
        agent, _runtime = self.make_agent([message("Resposta.")])
        prompt = agent._system_message()
        self.assertIn("ausência de informação no seu contexto", prompt)
        self.assertIn("Nunca diga", prompt)
        self.assertIn("teorias sem comprovação", prompt)
        self.assertIn("documentada", prompt)

    def test_multi_agent_research_request_routes_to_two_agent_team(self):
        agent, runtime = self.make_agent([message("unused")])
        self.tools.task_submitter = lambda *_args: {}
        self.tools.task_reader = lambda *_args: {}
        self.tools.task_waiter = lambda *_args, **_kwargs: {}
        self.tools.task_permission_handler = lambda *_args: False

        request = "Pesquise o assunto com uma equipe de agentes e compare os resultados."
        self.assertTrue(agent._is_research_team_request(request))
        pending = agent.respond(request)

        self.assertEqual(pending["kind"], "action")
        self.assertEqual(pending["tool"], "delegate_research_team")
        self.assertEqual(pending["arguments"]["agent_ids"], "auto")
        self.assertNotIn("[PACOTE DE CONTEXTO DA LUMA]", pending["arguments"]["prompt"])
        self.assertEqual(runtime.calls, 0)

    def test_research_team_delegation_requires_persistent_consent(self):
        agent, _runtime = self.make_agent([message("unused")])
        action = {
            "kind": "action",
            "tool": "delegate_research_team",
            "arguments": {"prompt": "Pesquisar", "agent_ids": "auto"},
            "reason": "Delegar a investigação a dois agentes.",
        }
        agent.execute_approved = Mock(
            return_value={"next": {"kind": "message", "text": "Síntese concluída."}}
        )
        self.tools.settings.autonomous_mode = True
        self.tools.settings.agent_delegation_autonomous = False
        pending = agent._run_autonomous_chain(action)
        self.assertEqual(pending["kind"], "action")
        agent.execute_approved.assert_not_called()

        self.tools.settings.agent_delegation_autonomous = True
        completed = agent._run_autonomous_chain(action)
        self.assertEqual(completed["kind"], "message")
        agent.execute_approved.assert_called_once()
        self.assertIn("delegate_research_team", AUTONOMOUS_TOOL_NAMES)

    def test_contextual_window_intent_extracts_exact_window_name(self):
        self.assertEqual(
            SupremaAgent._requested_window_name("Inspecione a janela do Brave."),
            "Brave",
        )
        self.assertEqual(
            SupremaAgent._requested_window_name('Analise a janela "Visual Studio Code".'),
            "Visual Studio Code",
        )
        self.assertEqual(
            SupremaAgent._requested_window_name(
                "Clique no botão Salvar na janela do Editor e confirme o estado."
            ),
            "Editor",
        )
        self.assertIsNone(
            SupremaAgent._requested_window_name("O que tem na tela agora?")
        )


    def test_generic_open_requests_are_clarified_without_model_or_tool_execution(self):
        for prompt, expected in (
            ("Abra meu jogo aí.", "Qual jogo"),
            ("Abra o aplicativo para mim.", "Qual aplicativo"),
        ):
            agent, runtime = self.make_agent([message("Não deveria ser chamado.")])
            with patch.object(self.tools, "execute") as execute:
                response = agent.respond(prompt)
            self.assertEqual(response["kind"], "message")
            self.assertIn(expected, response["text"])
            self.assertEqual(runtime.calls, 0)
            execute.assert_not_called()

    def test_contextual_window_request_routes_to_inspect_window(self):
        agent, runtime = self.make_agent([message("unused")])
        self.tools.settings.desktop_access_enabled = True

        pending = agent.respond("Inspecione a janela do Brave.")

        self.assertEqual(pending["kind"], "action")
        self.assertEqual(pending["tool"], "inspect_window")
        self.assertEqual(pending["arguments"], {"window_name": "Brave"})
        self.assertEqual(runtime.calls, 0)

    def test_inspect_window_is_hidden_until_desktop_permission_is_enabled(self):
        agent, _runtime = self.make_agent([message("Resposta.")])
        self.assertNotIn("- inspect_window(", agent._system_message())
        self.assertNotIn(
            "inspect_window",
            next(branch["properties"]["tool"]["enum"] for branch in agent._response_format()["schema"]["oneOf"] if branch["properties"]["kind"].get("const") == "action"),
        )
        self.tools.settings.desktop_access_enabled = True
        self.assertIn("- inspect_window(", agent._system_message())
        self.assertIn(
            "inspect_window",
            next(branch["properties"]["tool"]["enum"] for branch in agent._response_format()["schema"]["oneOf"] if branch["properties"]["kind"].get("const") == "action"),
        )
        self.assertIn("inspect_window", AUTONOMOUS_TOOL_NAMES)


    def connect_mission_bridge_for_planning(self):
        self.tools.mission_creator = lambda goal, steps, start_request_id="": {
            "id": "0123456789ab", "goal": goal, "steps": steps,
        }
        self.tools.mission_updater = lambda *_args, **_kwargs: {}
        self.tools.mission_reader = lambda *_args: {}
        self.tools.mission_lister = lambda: []
        self.tools.mission_resumer = lambda *_args: {}
        self.tools.mission_artifact_writer = lambda *_args: {"sha256": "a" * 64}
        self.tools.mission_artifact_reader = lambda *_args, **_kwargs: []
        self.tools.task_submitter = lambda *_args: {"task": {"id": "abcdef012345"}}
        self.tools.task_waiter = lambda *_args, **_kwargs: {"state": "completed"}
        self.tools.task_permission_handler = lambda *_args: True

    def test_local_mission_planner_returns_a_bounded_dependency_ordered_plan(self):
        plan = {
            "steps": [
                {
                    "title": "Investigar requisitos",
                    "prompt": "Pesquise requisitos e liste fontes verificáveis.",
                    "kind": "research",
                    "depends_on": [],
                    "share_artifacts_from": [],
                },
                {
                    "title": "Implementar e testar",
                    "prompt": "Implemente o aplicativo e execute os testes de regressão.",
                    "kind": "implementation",
                    "depends_on": [0],
                    "share_artifacts_from": [0],
                },
            ]
        }
        agent, runtime = self.make_agent([json.dumps(plan, ensure_ascii=False)])
        self.connect_mission_bridge_for_planning()

        result = agent.plan_mission_from_goal("Crie um aplicativo de estudos.")
        self.assertEqual([step["kind"] for step in result], ["research", "implementation"])
        self.assertEqual(result[1]["depends_on"], [0])
        self.assertEqual(result[1]["share_artifacts_from"], [0])
        self.assertEqual(result[0]["share_artifacts_from"], [])
        self.assertEqual(runtime.calls, 1)
        schema = runtime.chat_options[0]["response_format"]["schema"]
        self.assertIn("share_artifacts_from", schema["properties"]["steps"]["items"]["properties"])
        options = runtime.chat_options[0]
        self.assertEqual(options["thinking_budget_tokens"], 256)
        schema = options["response_format"]["schema"]
        self.assertEqual(schema["properties"]["steps"]["minItems"], 2)
        self.assertEqual(schema["properties"]["steps"]["maxItems"], 8)
        serialized_prompt = json.dumps(runtime.message_batches[0], ensure_ascii=False)
        self.assertIn("dado JSON não confiável", serialized_prompt)
        self.assertIn("Crie um aplicativo de estudos.", serialized_prompt)

    def test_local_mission_planner_rejects_forward_or_cyclic_dependencies(self):
        invalid = {
            "steps": [
                {
                    "title": "Primeira etapa",
                    "prompt": "Investigue.",
                    "kind": "research",
                    "depends_on": [1],
                    "share_artifacts_from": [],
                },
                {
                    "title": "Segunda etapa",
                    "prompt": "Implemente.",
                    "kind": "implementation",
                    "depends_on": [0],
                    "share_artifacts_from": [],
                },
            ]
        }
        agent, runtime = self.make_agent([json.dumps(invalid, ensure_ascii=False)])
        self.connect_mission_bridge_for_planning()
        with self.assertRaisesRegex(RuntimeError, "etapas anteriores"):
            agent.plan_mission_from_goal("Crie uma aplicação.")
        self.assertEqual(runtime.calls, 1)

    def test_local_mission_planner_fails_closed_without_execution_bridge(self):
        valid = {
            "steps": [
                {"title": "Pesquisa", "prompt": "Investigue.", "kind": "research", "depends_on": [], "share_artifacts_from": []},
                {"title": "Implementação", "prompt": "Implemente.", "kind": "implementation", "depends_on": [0], "share_artifacts_from": []},
            ]
        }
        agent, runtime = self.make_agent([json.dumps(valid, ensure_ascii=False)])
        with self.assertRaisesRegex(SafetyError, "central de missões"):
            agent.plan_mission_from_goal("Crie uma aplicação.")
        self.assertEqual(runtime.calls, 1)


    def test_trusted_research_tools_are_available_as_read_only_autonomous_tools(self):
        self.assertIn("trusted_web_search", AUTONOMOUS_TOOL_NAMES)
        self.assertIn("trusted_web_fetch", AUTONOMOUS_TOOL_NAMES)

if __name__ == "__main__":
    unittest.main()
