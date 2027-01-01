from __future__ import annotations

import argparse
import json
import base64
import curses
import queue
import re
import shutil
import subprocess
import sys
import textwrap
import threading
import time
import unicodedata
from dataclasses import dataclass
from typing import Any

from .agent import SupremaAgent
from .config import DEFAULT_DB, Settings
from .formatting import markdown_segments
from .memory import ConversationMemory
from .runtime import LocalModelRuntime
from .tools import ToolExecutor
from .voice import VoiceController
from .web.luma_client import LumaTaskClient


@dataclass
class ChatLine:
    role: str
    text: str


COMMAND_DEFINITIONS = (
    ("/ajuda", "", "Mostra todos os comandos e como usar cada um.", False),
    ("/clear", "", "Encerra e arquiva a conversa atual; não apaga fatos salvos.", False),
    ("/conversas", "[delete]", "Abre o navegador de conversas. Use delete para excluir uma conversa.", False),
    ("/resume", "[ID]", "Sem ID, resume e arquiva o contexto; com ID, restaura uma conversa.", False),
    ("/metricas", "", "Mostra desempenho medido das ferramentas.", False),
    ("/missoes", "", "Lista missões e progresso salvo no Cérebro.", False),
    ("/missao", "[ID]", "Mostra o plano e os resultados de uma missão.", False),
    ("/voz", "on|off", "Ativa ou desativa microfone e fala da Luma.", True),
    ("/tela", "on|off|status", "Ativa, desativa ou consulta a captura visual da tela.", True),
    ("/controle-visual", "on|off|status|persist on|persist off", "Autoriza o portal; persistência exige opt-in e KDE Wallet.", True),
    ("/desktop", "on|off", "Ativa ou revoga o acesso de acessibilidade AT-SPI.", True),
    ("/desktop-text-auto", "on|off", "Permite ou desativa preenchimento automático não sensível.", True),
    ("/agentes-auto", "on|off", "Autoriza ou revoga delegação persistente a agentes auxiliares.", True),
)


class TerminalLuma:
    """Single terminal interface for the local Luma agent."""

    def __init__(self) -> None:
        self.settings = Settings.load()
        self.runtime = LocalModelRuntime(self.settings)
        self.memory = ConversationMemory(DEFAULT_DB)
        self.task_client = LumaTaskClient()
        self.events: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._agent_permission_lock = threading.Lock()
        self.tools = ToolExecutor(self.settings, self.memory)
        bridge_ready = bool(self.task_client.available and self.task_client.server_ready())
        self.bridge_ready = bridge_ready
        self.tools.task_submitter = self.task_client.submit if bridge_ready else None
        self.tools.task_reader = self.task_client.get_task if bridge_ready else None
        self.tools.task_waiter = self.task_client.wait_for_task if bridge_ready else None
        self.tools.task_permission_handler = self._request_agent_permission if bridge_ready else None
        self.tools.task_merger = self.task_client.merge_task if bridge_ready else None
        self.tools.mission_creator = self.task_client.create_mission if bridge_ready else None
        self.tools.mission_updater = self.task_client.update_mission if bridge_ready else None
        self.tools.mission_reader = self.task_client.get_mission if bridge_ready else None
        self.tools.mission_lister = self.task_client.list_missions if bridge_ready else None
        self.tools.mission_resumer = self.task_client.resume_mission if bridge_ready else None
        self.agent = SupremaAgent(self.runtime, self.memory, self.tools)
        bridge_message = (
            "Cérebro central conectado: ponte de tarefas disponível; agentes serão detectados antes de cada delegação."
            if bridge_ready else
            "Cérebro central offline: conversa local disponível; delegação temporariamente indisponível."
        )
        self._last_chat_history = self.memory.chat_history(120)
        self._last_history_sync = time.monotonic()
        self._last_remote_action_id: str | None = None
        self._last_mission_resume_request_id: str | None = None
        self._last_mission_start_request_id: str | None = None
        self.messages = [
            ChatLine(item["role"], item["content"])
            for item in self._last_chat_history
        ]
        self.messages.append(ChatLine("system", "Luma pronta. Converse em português; Esc ou Ctrl+C encerram."))
        self.messages.append(ChatLine("system", bridge_message))
        self.input_buffer = ""
        self.pending_image_data_url: str | None = None
        self.command_palette_index = 0
        self.conversation_browser = False
        self.conversation_items: list[dict[str, Any]] = []
        self.conversation_selected = 0
        self.conversation_browser_mode = "open"
        self.conversation_delete_confirm = False
        self.conversation_delete_target: str | None = None

        self.pending_image_name = ""
        self._escape_buffer = ""
        self._paste_active = False
        self._paste_buffer = ""
        self._paste_truncated = False
        self.status = "INICIANDO"
        self.busy = False
        self.pending_action: dict[str, Any] | None = None
        self.pending_action_source: str | None = None
        self.pending_permission: tuple[dict[str, Any], threading.Event, dict[str, bool]] | None = None
        self.scroll_offset = 0
        self.running = True
        self.screen: Any = None
        self.voice_controller: VoiceController | None = None
        self._queued_voice_command: str | None = None

    def _start_voice(self) -> bool:
        try:
            if self.voice_controller is None:
                self.voice_controller = VoiceController(
                    input_device_index=self.settings.voice_input_device_index
                )
            self.voice_controller.start()
            self.voice_controller.set_confirmation_pending(
                self.pending_action is not None or self.pending_permission is not None
            )
            self.status = "INICIANDO VOZ"
            return True
        except Exception as exc:
            self.messages.append(ChatLine("error", f"Não consegui iniciar a voz: {exc}"))
            self.status = "VOZ INDISPONÍVEL"
            return False

    def _stop_voice(self) -> None:
        self._queued_voice_command = None
        if self.voice_controller is not None:
            try:
                self.voice_controller.set_confirmation_pending(False)
                self.voice_controller.stop()
                while True:
                    try:
                        self.voice_controller.events.get_nowait()
                    except queue.Empty:
                        break
            except Exception as exc:
                self.messages.append(ChatLine("error", f"Falha ao parar a voz: {exc}"))
        self.status = "PRONTA"

    def _speak(self, text: str) -> None:
        controller = getattr(self, "voice_controller", None)
        if controller is not None and controller.running:
            try:
                open_followup = (
                    getattr(self, "pending_action", None) is None
                    and getattr(self, "pending_permission", None) is None
                )
                controller.close_followup_window()
                controller.speak(text, open_followup=open_followup)
            except Exception as exc:
                self.messages.append(ChatLine("error", f"Falha na síntese de voz: {exc}"))

    def _set_voice_confirmation(self, pending: bool) -> None:
        controller = getattr(self, "voice_controller", None)
        if controller is not None:
            controller.set_confirmation_pending(pending)
            if pending:
                controller.close_followup_window()


    @staticmethod
    def _is_voice_visual_revocation(command: str, control_enabled: bool) -> bool:
        """Recognize emergency desktop-control revocation without asking the LLM."""
        normalized = unicodedata.normalize("NFKD", str(command).casefold())
        normalized = "".join(
            char for char in normalized if not unicodedata.combining(char)
        )
        normalized = re.sub(r"[^a-z0-9]+", " ", normalized)
        normalized = " ".join(normalized.split())
        normalized = re.sub(r"^(?:luma|luna)\s+", "", normalized).strip()
        explicit = (
            "revogue o controle da tela",
            "revogar o controle da tela",
            "revogue o controle visual",
            "revogar o controle visual",
            "desative o controle visual",
            "desativar o controle visual",
            "pare de controlar a tela",
            "pare de controlar o computador",
            "interrompa o controle visual",
            "interrompa o controle da tela",
            "cancele o controle visual",
            "cancele o controle da tela",
        )
        if any(phrase in normalized for phrase in explicit):
            return True
        return bool(control_enabled and normalized in {"pare", "parar", "luma pare"})

    def _revoke_desktop_visual_control(self, *, via_voice: bool = False) -> str:
        """Fail closed: revoke the setting first, then close the portal input session."""
        was_persistent = bool(
            getattr(self.settings, "desktop_visual_persistence_requested", False)
        )
        self.settings.desktop_visual_control_enabled = False
        self.settings.desktop_visual_persistence_requested = False
        portal_error = ""
        try:
            self.tools.disable_desktop_visual_control()
        except Exception as exc:
            portal_error = str(exc)[:300]
            try:
                # Closing the complete D-Bus client is the fail-closed fallback:
                # disconnecting also releases any portal-owned input session.
                self.tools.close_desktop_portal()
            except Exception as close_exc:
                portal_error += " | fallback: " + str(close_exc)[:220]

        if was_persistent:
            try:
                self.tools.clear_desktop_restore_token()
            except Exception as exc:
                portal_error += " | não consegui remover o token do cofre: " + str(exc)[:220]

        save_error = ""
        try:
            self.settings.save()
        except Exception as exc:
            save_error = str(exc)[:220]

        action = getattr(self, "pending_action", None)
        if isinstance(action, dict) and action.get("tool") == "control_desktop_visual":
            self.pending_action = None
            self.pending_action_source = None
            try:
                self.agent.cancel_chain()
            except Exception:
                pass
            self._set_voice_confirmation(False)

        if portal_error:
            message = (
                "Autorização de controle visual desativada na Luma. O fechamento específico "
                "falhou e a Luma tentou encerrar a conexão inteira do portal: " + portal_error
            )
        else:
            message = "Controle visual revogado; a sessão de teclado/ponteiro foi fechada."
        if save_error:
            message += " Não consegui salvar a configuração: " + save_error
        self.messages.append(ChatLine("system", message))
        if not getattr(self, "busy", False):
            self.status = "PRONTA"
        if via_voice:
            self._speak(
                "Controle visual revogado."
                if not portal_error else
                "A autorização local foi desativada. Verifique o estado do portal no terminal."
            )
        return message

    def _handle_voice_event(self, event: str, payload: str = "") -> None:
        if event == "command":
            if self._is_voice_visual_revocation(
                payload,
                bool(getattr(getattr(self, "settings", None), "desktop_visual_control_enabled", False)),
            ):
                # This emergency path intentionally bypasses busy/pending command queues.
                self._revoke_desktop_visual_control(via_voice=True)
                return
            if self.busy or self.pending_action is not None or self.pending_permission is not None or self.input_buffer:
                self._queued_voice_command = payload
                self.messages.append(ChatLine("system", "Comando de voz aguardando a etapa atual terminar."))
                return
            self.input_buffer = payload
            self._submit_input()
        elif event == "confirm":
            if self.pending_action is not None or self.pending_permission is not None:
                self._approve_action()
            else:
                self.messages.append(ChatLine("system", "Não há ação aguardando confirmação."))
        elif event == "cancel":
            if self.pending_action is not None or self.pending_permission is not None:
                self._reject_action()
            else:
                self.messages.append(ChatLine("system", "Não há ação aguardando cancelamento."))
        elif event == "wake":
            if not self.busy and self.pending_action is None and self.pending_permission is None:
                self.status = "OUVINDO"
        elif event == "listening":
            if not self.busy and self.pending_action is None and self.pending_permission is None:
                self.status = "OUVINDO"
        elif event == "interrupted":
            if not self.busy:
                self.status = "OUVINDO"
        elif event == "followup_open":
            if not self.busy and self.pending_action is None and self.pending_permission is None:
                self.status = "MODO CONVERSA"
        elif event == "followup_ended":
            if not self.busy and self.pending_action is None and self.pending_permission is None:
                self.status = "AGUARDANDO LUMA"
                self.messages.append(ChatLine(
                    "system", "Modo conversa encerrado. A próxima solicitação exige a palavra Luma."
                ))
        elif event == "error":
            self.messages.append(ChatLine("error", f"Voz: {payload}"))
            self.status = "VOZ INDISPONÍVEL"
        elif event == "speech_fallback":
            self.messages.append(ChatLine("system", "Síntese neural indisponível; usando voz de fallback."))

    def _poll_voice_events(self) -> None:
        controller = getattr(self, "voice_controller", None)
        if controller is None:
            return
        while True:
            try:
                event, payload = controller.events.get_nowait()
            except queue.Empty:
                break
            self._handle_voice_event(event, payload)

    def _request_agent_permission(self, permission: dict[str, Any]) -> bool:
        # Only one external-agent permission may occupy the TUI at a time.
        # Other concurrent team waiters block here until the user decides.
        with self._agent_permission_lock:
            event = threading.Event()
            decision = {"approved": False}
            self.events.put(("permission", (permission, event, decision)))
            return event.wait(timeout=540) and bool(decision["approved"])

    @staticmethod
    def _display_value(value: Any, limit: int = 900) -> str:
        if isinstance(value, (dict, list)):
            import json
            rendered = json.dumps(value, ensure_ascii=False, indent=2)
        else:
            rendered = str(value)
        return rendered[:limit] + ("…" if len(rendered) > limit else "")

    def _start_response(
        self,
        prompt: str,
        *,
        image_data_url: str | None = None,
        image_name: str | None = None,
    ) -> None:
        if self.busy or self.pending_action or self.pending_permission:
            return
        prompt = prompt.strip()
        if not prompt and not image_data_url:
            return
        display_prompt = prompt or "Analise a imagem anexada."
        if image_name:
            display_prompt += f"\n[Imagem anexada: {image_name}]"
        self.messages.append(ChatLine("user", display_prompt))
        self._record_visible_message("user", display_prompt)
        self.busy = True
        self.status = "LUMA ESTÁ PENSANDO"

        def worker() -> None:
            try:
                self.events.put(("response", self.agent.respond(
                    prompt, image_data_url=image_data_url, image_name=image_name
                )))
            except Exception as exc:
                self.events.put(("error", str(exc)))

        threading.Thread(target=worker, name="luma-response", daemon=True).start()

    @staticmethod
    def _read_clipboard_image() -> tuple[str, str]:
        """Read one PNG/JPEG/WebP image from the desktop clipboard."""
        supported = (
            ("image/png", "png"),
            ("image/jpeg", "jpg"),
            ("image/webp", "webp"),
        )
        image_bytes: bytes | None = None
        selected_mime = ""

        wl_paste = shutil.which("wl-paste")
        if wl_paste:
            targets = subprocess.run(
                [wl_paste, "--list-types"], capture_output=True, timeout=5, check=False
            )
            if targets.returncode == 0:
                offered = set(targets.stdout.decode("utf-8", errors="replace").splitlines())
                for mime, _extension in supported:
                    if mime not in offered:
                        continue
                    result = subprocess.run(
                        [wl_paste, "--no-newline", "--type", mime],
                        capture_output=True, timeout=8, check=False,
                    )
                    if result.returncode == 0 and result.stdout:
                        selected_mime, image_bytes = mime, result.stdout
                        break

        xclip = shutil.which("xclip")
        if image_bytes is None and xclip:
            targets = subprocess.run(
                [xclip, "-selection", "clipboard", "-t", "TARGETS", "-o"],
                capture_output=True, timeout=5, check=False,
            )
            if targets.returncode == 0:
                offered = set(targets.stdout.decode("utf-8", errors="replace").splitlines())
                for mime, _extension in supported:
                    if mime not in offered:
                        continue
                    result = subprocess.run(
                        [xclip, "-selection", "clipboard", "-t", mime, "-o"],
                        capture_output=True, timeout=8, check=False,
                    )
                    if result.returncode == 0 and result.stdout:
                        selected_mime, image_bytes = mime, result.stdout
                        break

        if image_bytes is None or not selected_mime:
            raise RuntimeError(
                "Não encontrei uma imagem na área de transferência. Copie uma imagem "
                "e pressione Ctrl+V; para texto, use Ctrl+Shift+V no Konsole."
            )
        if len(image_bytes) > 8 * 1024 * 1024:
            raise RuntimeError("A imagem copiada ultrapassa o limite de 8 MiB.")
        extension = dict(supported)[selected_mime]
        encoded = base64.b64encode(image_bytes).decode("ascii")
        return f"data:{selected_mime};base64,{encoded}", f"clipboard.{extension}"

    def _attach_clipboard_image(self) -> None:
        try:
            data_url, image_name = self._read_clipboard_image()
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            self.status = "IMAGEM NÃO ANEXADA"
            self.messages.append(ChatLine("system", str(exc)))
            return
        self.pending_image_data_url = data_url
        self.pending_image_name = image_name
        self.status = "IMAGEM ANEXADA"
        self.messages.append(ChatLine(
            "system",
            f"Imagem anexada ({image_name}). Escreva uma pergunta e pressione Enter.",
        ))

    def _append_input(self, text: str) -> None:
        maximum = 12000
        remaining = maximum - len(self.input_buffer)
        if remaining > 0:
            self.input_buffer += text[:remaining]

    def _finish_bracketed_paste(self) -> None:
        self._append_input(self._paste_buffer)
        if self._paste_truncated:
            self.messages.append(ChatLine(
                "system", "O texto colado foi limitado a 12.000 caracteres."
            ))
        self._paste_buffer = ""
        self._paste_truncated = False
        self._paste_active = False

    def _consume_paste_chunk(self, chunk: str) -> None:
        self._paste_buffer += chunk
        end_marker = "\x1b[201~"
        marker_index = self._paste_buffer.find(end_marker)
        if marker_index >= 0:
            self._paste_buffer = self._paste_buffer[:marker_index]
            self._finish_bracketed_paste()
            return
        maximum = 12000 + len(end_marker)
        if len(self._paste_buffer) > maximum:
            self._paste_truncated = True
            self._paste_buffer = (
                self._paste_buffer[:12000] + self._paste_buffer[-(len(end_marker) - 1):]
            )

    def _record_visible_message(self, role: str, content: str) -> None:
        self.memory.record_chat_message(role, content)
        self._last_chat_history = self.memory.chat_history(120)

    def _sync_visible_history(self) -> None:
        """Refresh the active transcript written by the mobile companion or another Luma surface."""
        current = self.memory.chat_history(120)
        previous = getattr(self, "_last_chat_history", current)
        if current == previous:
            return
        overlap = 0
        for size in range(min(len(previous), len(current)), 0, -1):
            if previous[-size:] == current[:size]:
                overlap = size
                break
        for item in current[overlap:]:
            if item["role"] == "assistant":
                self._speak(item["content"])
        non_chat = [
            item for item in self.messages
            if item.role not in {"user", "assistant"}
        ][-20:]
        self.messages = [
            ChatLine(item["role"], item["content"]) for item in current
        ] + non_chat
        self._last_chat_history = current

    def _poll_remote_action(self, now: float | None = None) -> None:
        """Surface mobile-originated actions in the terminal; phone never approves them."""
        now = time.monotonic() if now is None else now
        if not self.bridge_ready:
            last_probe = getattr(self, "_last_bridge_probe", 0.0)
            if now - last_probe >= 5.0:
                self._last_bridge_probe = now
                try:
                    self.bridge_ready = bool(
                        self.task_client.available and self.task_client.server_ready()
                    )
                except Exception:
                    self.bridge_ready = False
            if not self.bridge_ready:
                return
        if (
            self.busy
            or self.pending_action is not None
            or self.pending_permission is not None
        ):
            return
        last_poll = getattr(self, "_last_remote_poll", 0.0)
        if now - last_poll < 1.0:
            return
        self._last_remote_poll = now
        try:
            action = self.task_client.pending_action()
        except Exception:
            return
        if not action:
            self._last_remote_action_id = None
            return
        action_id = action.get("action_id")
        if not isinstance(action_id, str) or action_id == self._last_remote_action_id:
            return
        self._last_remote_action_id = action_id
        self._show_action(action, source="remote")
        self.messages.append(ChatLine(
            "system",
            "Esta ação veio do chat móvel. Revise e autorize ou recuse neste notebook.",
        ))


    def _poll_remote_mission_resume_request(self, now: float | None = None) -> None:
        """Surface phone resume requests for explicit Y/N approval in the terminal."""
        now = time.monotonic() if now is None else now
        if not self.bridge_ready or self.busy or self.pending_action is not None or self.pending_permission is not None:
            return
        last_poll = getattr(self, "_last_mission_resume_poll", 0.0)
        if now - last_poll < 1.0:
            return
        self._last_mission_resume_poll = now
        try:
            request = self.task_client.pending_mission_resume_request()
        except Exception:
            return
        if not request:
            self._last_mission_resume_request_id = None
            return
        request_id = request.get("id")
        mission_id = request.get("mission_id")
        if (
            not isinstance(request_id, str) or len(request_id) != 12
            or not isinstance(mission_id, str) or len(mission_id) != 12
            or request_id == self._last_mission_resume_request_id
        ):
            return
        goal = str(request.get("goal", "Missão sem título"))[:240]
        mission_state = str(request.get("mission_state", "paused"))
        action = {
            "kind": "action",
            "tool": "resume_mission",
            "arguments": {"mission_id": mission_id},
            "reason": "O celular solicitou retomar uma missão pausada.",
            "user_summary": (
                "RETOMADA SOLICITADA PELO CELULAR\n"
                f"Missão: {goal}\nID: {mission_id}\nEstado atual: {mission_state}\n"
                "A execução só começa depois desta confirmação no notebook."
            ),
            "mission_request_id": request_id,
        }
        self._last_mission_resume_request_id = request_id
        self.agent._pending_action = action
        self._show_action(action, source="mission_remote")
        self.messages.append(ChatLine(
            "system",
            "Pedido de retomada recebido do celular. Autorize ou recuse nesta TUI.",
        ))


    def _poll_remote_mission_start_request(self, now: float | None = None) -> None:
        """Plan a mobile-submitted objective locally, then require terminal Y/N."""
        now = time.monotonic() if now is None else now
        if (
            not self.bridge_ready or self.busy or self.pending_action is not None
            or self.pending_permission is not None
        ):
            return
        last_poll = getattr(self, "_last_mission_start_poll", 0.0)
        if now - last_poll < 1.5:
            return
        self._last_mission_start_poll = now
        try:
            request = self.task_client.pending_mission_start_request()
        except Exception:
            return
        if not request:
            self._last_mission_start_request_id = None
            return
        request_id = request.get("id")
        goal = request.get("goal")
        if (
            not isinstance(request_id, str) or len(request_id) != 12
            or not isinstance(goal, str) or not 1 <= len(goal.strip()) <= 4000
            or request_id == self._last_mission_start_request_id
        ):
            return
        clean_goal = goal.strip()
        self._last_mission_start_request_id = request_id
        self.busy = True
        self.status = "PLANEJANDO MISSÃO SOLICITADA PELO CELULAR"
        self.messages.append(ChatLine(
            "system",
            "Novo objetivo recebido do celular. A Luma está preparando um plano local; nada será executado sem Y.",
        ))

        def worker() -> None:
            claimed = False
            try:
                self.task_client.update_mission_start_request(request_id, "running")
                claimed = True
                steps = self.agent.plan_mission_from_goal(clean_goal)
                steps_json = json.dumps(steps, ensure_ascii=False)
                plan_lines = []
                for index, step in enumerate(steps, 1):
                    dependencies = step.get("depends_on", [])
                    dependency_text = (
                        " · depende de " + ", ".join(str(item + 1) for item in dependencies)
                        if dependencies else ""
                    )
                    plan_lines.append(
                        f"{index}. [{step['kind']}] {step['title']}{dependency_text}\n"
                        f"   {step['prompt'][:420]}"
                    )
                action = {
                    "kind": "action",
                    "tool": "start_mission",
                    "arguments": {"goal": clean_goal, "steps_json": steps_json},
                    "reason": "O celular solicitou uma nova missão; revise o plano antes de executar.",
                    "user_summary": (
                        "NOVA MISSÃO SOLICITADA PELO CELULAR\n"
                        f"Objetivo: {clean_goal[:700]}\n\n"
                        "PLANO GERADO LOCALMENTE:\n"
                        + "\n".join(plan_lines)
                        + "\n\nNenhum agente foi iniciado. Pressione Y para criar/executar "
                        "esta missão ou N para recusar."
                    ),
                    "mission_start_request_id": request_id,
                }
                self.events.put(("mission_start_planned", action))
            except Exception as exc:
                detail = str(exc)[:1200] or "Falha desconhecida ao planejar a missão."
                if claimed:
                    try:
                        self.task_client.update_mission_start_request(
                            request_id, "failed", error=detail
                        )
                    except Exception:
                        pass
                self.events.put(("mission_start_error", detail))

        threading.Thread(
            target=worker, name="luma-mobile-mission-planner", daemon=True
        ).start()

    def _command_palette_items(self) -> list[tuple[str, str, str, bool]]:
        """Return command suggestions matching the slash command being typed."""
        input_buffer = getattr(self, "input_buffer", "")
        if not input_buffer.startswith("/"):
            return []
        command_token, separator, remainder = input_buffer.partition(" ")
        if separator and remainder.strip():
            return []
        token = command_token.casefold()
        return [item for item in COMMAND_DEFINITIONS if item[0].startswith(token)]

    def _complete_selected_command(self) -> bool:
        items = self._command_palette_items()
        if not items:
            return False
        index = min(max(0, int(getattr(self, "command_palette_index", 0))), len(items) - 1)
        name, _usage, _description, expects_argument = items[index]
        self.input_buffer = name + (" " if expects_argument else "")
        self.command_palette_index = 0
        return True

    def _command_palette_window(
        self,
        items: list[tuple[str, str, str, bool]],
        max_visible: int = 6,
    ) -> tuple[int, list[tuple[str, str, str, bool]]]:
        """Keep the highlighted command in place; scroll only at viewport edges."""
        if not items:
            return 0, []
        visible_count = min(max(1, int(max_visible)), len(items))
        selected = min(
            max(0, int(getattr(self, "command_palette_index", 0))),
            len(items) - 1,
        )
        last_start = max(0, len(items) - visible_count)
        start = max(0, min(selected - visible_count + 1, last_start))
        return start, items[start:start + visible_count]

    def _open_conversation_browser(self, mode: str = "open") -> None:
        self.conversation_items = self.memory.conversations(100)
        self.conversation_selected = 0
        self.conversation_browser_mode = mode
        self.conversation_delete_confirm = False
        self.conversation_delete_target = None
        self.conversation_browser = True
        self.input_buffer = ""
        self.status = "EXPLORANDO CONVERSAS" if mode == "open" else "EXCLUINDO CONVERSA"

    def _close_conversation_browser(self, message: str = "") -> None:
        self.conversation_browser = False
        self.conversation_delete_confirm = False
        self.conversation_delete_target = None
        self.status = "PRONTA"
        if message:
            self.messages.append(ChatLine("system", message))

    def _selected_conversation(self) -> dict[str, Any] | None:
        items = getattr(self, "conversation_items", [])
        if not items:
            return None
        index = min(max(0, int(getattr(self, "conversation_selected", 0))), len(items) - 1)
        return items[index]

    def _restore_selected_conversation(self) -> None:
        selected = self._selected_conversation()
        if selected is None:
            self._close_conversation_browser("Não há conversas arquivadas para abrir.")
            return
        try:
            restored = self.memory.resume_conversation(str(selected["id"]))
            self._last_chat_history = self.memory.chat_history(120)
            self.messages = [
                ChatLine(item["role"], item["content"])
                for item in self._last_chat_history
            ]
            self.messages.append(ChatLine(
                "system",
                f"Conversa aberta: {restored['title']} ({restored['message_count']} mensagens).",
            ))
            self.conversation_browser = False
            self.conversation_delete_confirm = False
            self.status = "PRONTA"
        except (ValueError, OSError) as exc:
            self.messages.append(ChatLine("error", str(exc)))
            self.status = "ERRO AO ABRIR CONVERSA"

    def _ask_delete_selected_conversation(self) -> None:
        selected = self._selected_conversation()
        if selected is None:
            self.messages.append(ChatLine("system", "Não há conversa selecionada para excluir."))
            return
        self.conversation_delete_target = str(selected["id"])
        self.conversation_delete_confirm = True
        self.status = "CONFIRMAR EXCLUSÃO"

    def _confirm_delete_selected_conversation(self, approved: bool) -> None:
        target = getattr(self, "conversation_delete_target", None)
        selected = self._selected_conversation()
        title = str(selected.get("title", "Conversa")) if selected else "Conversa"
        self.conversation_delete_confirm = False
        self.conversation_delete_target = None
        if not approved:
            self.status = "EXPLORANDO CONVERSAS"
            self.messages.append(ChatLine("system", "Exclusão cancelada; a conversa foi preservada."))
            return
        try:
            deleted = self.memory.delete_conversation(str(target or ""))
        except (ValueError, OSError) as exc:
            self.messages.append(ChatLine("error", str(exc)))
            deleted = False
        if not deleted:
            self.messages.append(ChatLine("error", "A conversa não foi encontrada; nada foi excluído."))
        else:
            self.messages.append(ChatLine("system", f"Conversa excluída permanentemente: {title}."))
        self.conversation_items = self.memory.conversations(100)
        self.conversation_selected = min(
            self.conversation_selected, max(0, len(self.conversation_items) - 1)
        )
        self.status = "EXPLORANDO CONVERSAS"

    def _handle_conversation_browser_key(self, key: Any) -> None:
        if getattr(self, "conversation_delete_confirm", False):
            if isinstance(key, str) and key.casefold() == "y":
                self._confirm_delete_selected_conversation(True)
            elif isinstance(key, str) and key.casefold() == "n":
                self._confirm_delete_selected_conversation(False)
            elif key in ("\n", "\r", curses.KEY_ENTER):
                self._confirm_delete_selected_conversation(True)
            return
        items = getattr(self, "conversation_items", [])
        if key == curses.KEY_UP:
            self.conversation_selected = max(0, self.conversation_selected - 1)
        elif key == curses.KEY_DOWN:
            self.conversation_selected = min(max(0, len(items) - 1), self.conversation_selected + 1)
        elif key in ("\n", "\r", curses.KEY_ENTER):
            if self.conversation_browser_mode == "delete":
                self._ask_delete_selected_conversation()
            else:
                self._restore_selected_conversation()
        elif isinstance(key, str) and key.casefold() == "d":
            self._ask_delete_selected_conversation()
        elif isinstance(key, str) and key.casefold() == "q":
            self._close_conversation_browser("Navegador de conversas fechado.")
        elif key in ("\x7f", "\b") or key == curses.KEY_BACKSPACE:
            self._close_conversation_browser("Navegador de conversas fechado.")

    def _handle_local_command(self, prompt: str) -> bool:
        """Handle terminal-only commands without sending them to the language model."""
        command, _, argument = prompt.strip().partition(" ")
        command = command.casefold()
        argument = argument.strip()
        if not command.startswith("/"):
            return False
        if command == "/clear" and not argument:
            archived = self.memory.clear_active()
            self._last_chat_history = self.memory.chat_history(120)
            title = str(archived.get("title") or "conversa sem título") if archived else ""
            message = (
                f"Conversa encerrada e arquivada como: {title}. Abra ou exclua pelo comando /conversas. "
                "Fatos salvos foram preservados."
                if archived else
                "Contexto da conversa limpo. Não havia mensagens para arquivar; fatos salvos foram preservados."
            )
            self.messages = [ChatLine("system", message)]
            self.status = "PRONTA"
            return True
        if command == "/resume":
            if argument:
                try:
                    restored = self.memory.resume_conversation(argument)
                    self._last_chat_history = self.memory.chat_history(120)
                    self.messages = [
                        ChatLine(item["role"], item["content"])
                        for item in self._last_chat_history
                    ]
                    self.messages.append(ChatLine(
                        "system",
                        f"Conversa restaurada: {restored['title']} ({restored['message_count']} mensagens).",
                    ))
                    self.status = "PRONTA"
                except (ValueError, OSError) as exc:
                    self.messages.append(ChatLine("error", str(exc)))
                return True
            if self.busy:
                self.messages.append(ChatLine("system", "Aguarde a resposta atual terminar antes de resumir."))
                return True
            self.busy = True
            self.status = "RESUMINDO CONTEXTO"
            def worker() -> None:
                try:
                    summary = self.agent.compact_context()
                    self.events.put(("local_resume", summary))
                except Exception as exc:
                    self.events.put(("local_resume_error", str(exc)))
            threading.Thread(target=worker, name="luma-context-compact", daemon=True).start()
            return True
        if command in {"/conversas", "/conversa"}:
            if argument.casefold() == "delete":
                self._open_conversation_browser("delete")
                return True
            if not argument or argument.casefold() in {"open", "list"}:
                self._open_conversation_browser("open")
                return True
            try:
                messages = self.memory.archived_chat_history(argument, 300)
                if not messages:
                    raise ValueError("Conversa não encontrada. Use /conversas para abrir o navegador.")
                selected = next(
                    (item for item in self.memory.conversations(100) if item["id"] == argument),
                    None,
                )
                title = selected["title"] if selected else "Conversa arquivada"
                self.messages.append(ChatLine("system", f"Histórico arquivado: {title}"))
                self.messages.extend(
                    ChatLine(item["role"], item["content"]) for item in messages
                )
            except (ValueError, OSError) as exc:
                self.messages.append(ChatLine("error", str(exc)))
            self.status = "PRONTA"
            return True
        if command == "/missoes" and not argument:
            if not self.bridge_ready:
                self.messages.append(ChatLine("error", "O Cérebro está offline; inicie ia-suprema-web para consultar missões."))
                return True
            try:
                missions = self.task_client.list_missions(30)
                lines = ["MISSÕES — progresso persistente"]
                if not missions:
                    lines.append("Nenhuma missão registrada.")
                for item in missions:
                    done = sum(1 for step in item.get("steps", []) if step.get("state") == "completed")
                    total = len(item.get("steps", []))
                    lines.append(
                        f"- {item.get('id')} [{item.get('state')}] {done}/{total} — "
                        f"{str(item.get('goal', ''))[:120]}"
                    )
                lines.append("Use /missao ID para ver etapas e resultados.")
                self.messages.append(ChatLine("system", "\n".join(lines)))
            except Exception as exc:
                self.messages.append(ChatLine("error", "Não consegui consultar missões: " + str(exc)[:500]))
            self.status = "PRONTA"
            return True
        if command == "/missao":
            if not argument:
                self.messages.append(ChatLine("system", "Use /missoes para listar ou /missao ID para consultar uma missão. Para retomar, peça à Luma: retome a missão ID."))
                return True
            if not self.bridge_ready:
                self.messages.append(ChatLine("error", "O Cérebro está offline; inicie ia-suprema-web para consultar missões."))
                return True
            try:
                mission = self.task_client.get_mission(argument)
                if mission is None:
                    raise ValueError("Missão não encontrada.")
                lines = [
                    f"MISSÃO {mission['id']} — {mission['state']}",
                    str(mission.get("goal", "")),
                    f"Progresso: {sum(1 for step in mission.get('steps', []) if step.get('state') == 'completed')}/{len(mission.get('steps', []))}",
                ]
                for index, step in enumerate(mission.get("steps", []), start=1):
                    lines.append(
                        f"{index}. [{step.get('state')}] {step.get('title')} "
                        f"(tipo: {step.get('kind')}; depende de: {step.get('depends_on', [])})"
                    )
                    if step.get("implementation_task_id"):
                        lines.append("   Implementação: " + str(step["implementation_task_id"]))
                    if step.get("review_task_id"):
                        lines.append("   Revisão: " + str(step["review_task_id"]))
                    if step.get("error"):
                        lines.append("   Pendência: " + str(step["error"])[:300])
                if mission.get("summary"):
                    lines.append("Resumo: " + str(mission["summary"]))
                if mission.get("error"):
                    lines.append("Erro: " + str(mission["error"]))
                self.messages.append(ChatLine("system", "\n".join(lines)))
            except Exception as exc:
                self.messages.append(ChatLine("error", "Não consegui consultar a missão: " + str(exc)[:500]))
            self.status = "PRONTA"
            return True
        if command == "/metricas" and not argument:
            metrics = self.memory.tool_metrics_summary(300)
            if not metrics:
                output = "Ainda não há métricas de ferramentas. Elas serão coletadas conforme a Luma usar funções."
            else:
                lines = ["MÉTRICAS DE FERRAMENTAS — últimas execuções agregadas"]
                for item in metrics:
                    lines.append(
                        f"- {item['tool']}: {item['calls']} chamadas; "
                        f"{item['success_rate_percent']}% sucesso; média {item['average_ms']} ms; "
                        f"p95 {item['p95_ms']} ms; máximo {item['max_ms']} ms."
                    )
                output = "\n".join(lines)
            self.messages.append(ChatLine("system", output))
            self.status = "PRONTA"
            return True
        if command == "/voz":
            if argument.casefold() not in {"on", "off"}:
                state = "ativa" if self.settings.voice_autostart else "desativada"
                self.messages.append(ChatLine(
                    "system", f"Voz {state}. Use /voz on ou /voz off."
                ))
                return True
            enabled = argument.casefold() == "on"
            self.settings.voice_autostart = enabled
            self.settings.save()
            if enabled:
                started = self._start_voice()
                if started:
                    self.messages.append(ChatLine("system", "Iniciando voz local. Diga 'Luma' para chamar."))
                self.status = "INICIANDO VOZ" if started else "VOZ INDISPONÍVEL"
            else:
                self._stop_voice()
                self.messages.append(ChatLine("system", "Voz local desativada. O chat por texto continua disponível."))
                self.status = "PRONTA"
            return True
        if command == "/controle-visual" and argument.casefold() in {"persist on", "persist off"}:
            enable_persistence = argument.casefold() == "persist on"
            if getattr(self.settings, "desktop_visual_control_enabled", False):
                try:
                    self.tools.disable_desktop_visual_control()
                except Exception as disable_exc:
                    try:
                        self.tools.close_desktop_portal()
                    except Exception as close_exc:
                        # Do not change the preference or start another consent flow
                        # while a live remote-input session may still exist.
                        self.settings.desktop_visual_control_enabled = False
                        self.settings.desktop_visual_persistence_requested = False
                        cleanup_note = ""
                        try:
                            self.tools.clear_desktop_restore_token()
                        except Exception as token_exc:
                            cleanup_note = (
                                " Também não consegui remover o token do cofre: "
                                + str(token_exc)[:180]
                            )
                        self.settings.save()
                        self.messages.append(ChatLine(
                            "error",
                            "Não alterei a autorização persistente: a sessão do portal pode "
                            "continuar ativa. Falharam o fechamento específico ("
                            + str(disable_exc)[:120]
                            + ") e o fechamento completo ("
                            + str(close_exc)[:120]
                            + "). Confira/revogue a sessão no KDE antes de tentar novamente."
                            + cleanup_note,
                        ))
                        self.status = "PRONTA"
                        return True
                self.settings.desktop_visual_control_enabled = False
            # Every new opt-in starts a fresh consent cycle and cannot reuse a
            # stale token left behind by a previously unavailable Secret Service.
            try:
                self.tools.clear_desktop_restore_token()
            except Exception as exc:
                self.settings.desktop_visual_persistence_requested = False
                self.settings.save()
                self.messages.append(ChatLine(
                    "error",
                    "Não alterei a persistência porque não consegui limpar/verificar o cofre de segredos: "
                    + str(exc)[:350],
                ))
                return True
            self.settings.desktop_visual_persistence_requested = enable_persistence
            self.settings.save()
            message = (
                "Persistência solicitada. Na próxima ativação, o KDE poderá perguntar se deseja "
                "restaurar o controle entre sessões. A Luma só salva o token no KDE Wallet/Secret Service "
                "se o portal confirmar a permissão. Ative /controle-visual on para iniciar."
                if enable_persistence else
                "Persistência desativada. O token salvo foi removido do cofre e o controle exigirá "
                "nova autorização do KDE em cada sessão."
            )
            self.messages.append(ChatLine("system", message))
            self.status = "PRONTA"
            return True
        if command == "/tela" and argument.casefold() in {"on", "off", "status"}:
            mode = argument.casefold()
            if mode == "status":
                state = "ativa" if self.settings.screen_capture_enabled else "desativada"
                control = "ativo" if self.settings.desktop_visual_control_enabled else "desativado"
                vision = "carregada" if getattr(self.runtime, "vision_enabled", False) else "não carregada"
                self.messages.append(ChatLine(
                    "system",
                    f"Captura de tela: {state}. Visão multimodal: {vision}. Controle visual: {control}. "
                    f"Persistência solicitada: {'sim' if getattr(self.settings, 'desktop_visual_persistence_requested', False) else 'não'}."
                ))
                return True
            if mode == "off":
                was_persistent = bool(
                    getattr(self.settings, "desktop_visual_persistence_requested", False)
                )
                self.settings.screen_capture_enabled = False
                self.settings.desktop_visual_control_enabled = False
                self.settings.desktop_visual_persistence_requested = False
                self.settings.save()
                self.tools.close_desktop_portal()
                detail = ""
                if was_persistent:
                    try:
                        self.tools.clear_desktop_restore_token()
                    except Exception as exc:
                        detail = " Não consegui limpar o token do cofre: " + str(exc)[:220]
                self.messages.append(ChatLine(
                    "system",
                    "Captura da tela e permissões de entrada desativadas; a sessão do portal foi encerrada."
                    + detail,
                ))
                self.status = "PRONTA"
                return True
            if not getattr(self.runtime, "vision_enabled", False):
                self.messages.append(ChatLine(
                    "error",
                    "O modelo foi iniciado sem o projetor visual multimodal. Execute "
                    "'python scripts/download_vision_model.py', encerre a Luma e abra novamente. "
                    "A captura não será ativada até a visão estar carregada."
                ))
                self.status = "VISÃO MULTIMODAL INDISPONÍVEL"
                return True
            self.settings.screen_capture_enabled = True
            self.settings.desktop_visual_control_enabled = False
            self.settings.save()
            self.status = "SOLICITANDO ACESSO À TELA"
            try:
                _image, info = self.tools.capture_desktop_image()
                self.messages.append(ChatLine(
                    "system",
                    "Captura local autorizada. A Luma pode observar um quadro sob demanda "
                    f"({info.get('image_width')}x{info.get('image_height')}); imagens não são salvas."
                ))
            except Exception as exc:
                self.settings.screen_capture_enabled = False
                self.settings.desktop_visual_control_enabled = False
                self.settings.save()
                self.tools.close_desktop_portal()
                self.messages.append(ChatLine("error", "Não consegui habilitar a captura: " + str(exc)[:500]))
            self.status = "PRONTA"
            return True
        if command == "/controle-visual" and argument.casefold() in {"on", "off", "status"}:
            mode = argument.casefold()
            if mode == "status":
                state = "ativo" if self.settings.desktop_visual_control_enabled else "desativado"
                persistence = (
                    "persistência solicitada" if getattr(
                        self.settings, "desktop_visual_persistence_requested", False
                    ) else "autorização por sessão"
                )
                self.messages.append(ChatLine(
                    "system", f"Controle visual: {state}; {persistence}."
                ))
                return True
            if mode == "off":
                self._revoke_desktop_visual_control()
                return True
            if not self.settings.screen_capture_enabled:
                self.messages.append(ChatLine("error", "Ative /tela on primeiro."))
                return True
            self.status = "SOLICITANDO TECLADO E PONTEIRO"
            try:
                info = self.tools.enable_desktop_visual_control()
                self.settings.desktop_visual_control_enabled = True
                self.settings.save()
                self.messages.append(ChatLine(
                    "system",
                    (
                        "Controle visual persistente autorizado pelo portal e token guardado no cofre seguro. "
                        if info.get("persistence_granted") else
                        "Controle visual autorizado somente para esta sessão; o KDE não concedeu token persistente. "
                        if self.settings.desktop_visual_persistence_requested else
                        "Controle visual autorizado pelo portal para esta sessão. "
                    )
                    + "Cada clique, rolagem ou atalho continuará exigindo Y. "
                    + f"Área lógica: {info.get('logical_width')}x{info.get('logical_height')}."
                ))
            except Exception as exc:
                persistence_was_requested = bool(
                    getattr(self.settings, "desktop_visual_persistence_requested", False)
                )
                self.settings.desktop_visual_control_enabled = False
                self.settings.desktop_visual_persistence_requested = False
                cleanup_note = ""
                if persistence_was_requested:
                    try:
                        self.tools.clear_desktop_restore_token()
                    except Exception as cleanup_exc:
                        cleanup_note = (
                            " A preferência persistente foi desligada para impedir reutilização "
                            "do token; não consegui removê-lo do cofre: " + str(cleanup_exc)[:180]
                        )
                self.settings.save()
                self.messages.append(ChatLine(
                    "error",
                    "Não consegui habilitar o controle visual: " + str(exc)[:500]
                    + (" Persistência desativada; execute /controle-visual persist on após corrigir o bloqueio." if persistence_was_requested else "")
                    + cleanup_note,
                ))
            self.status = "PRONTA"
            return True
        if command == "/desktop" and argument.casefold() in {"on", "off"}:
            enabled = argument.casefold() == "on"
            self.settings.desktop_access_enabled = enabled
            if not enabled:
                self.settings.desktop_control_autonomous = False
            self.settings.save()
            state = "ativado" if enabled else "desativado"
            self.messages.append(ChatLine(
                "system",
                f"Acesso AT-SPI ao desktop {state}. "
                + ("Ações continuam protegidas por aprovação." if enabled else "A autorização persistente também foi revogada."),
            ))
            self.status = "PRONTA"
            return True
        if command == "/desktop-text-auto" and argument.casefold() in {"on", "off"}:
            if not self.settings.desktop_access_enabled:
                self.messages.append(ChatLine(
                    "error", "Ative primeiro /desktop on para habilitar o controle acessível."
                ))
                return True
            enabled = argument.casefold() == "on"
            self.settings.desktop_control_autonomous = enabled
            self.settings.save()
            self.messages.append(ChatLine(
                "system",
                "Preenchimento automático de campos não sensíveis "
                + ("autorizado persistentemente." if enabled else "desativado."),
            ))
            self.status = "PRONTA"
            return True
        if command == "/agentes-auto" and argument.casefold() in {"on", "off"}:
            enabled = argument.casefold() == "on"
            self.settings.agent_delegation_autonomous = enabled
            self.settings.save()
            self.messages.append(ChatLine(
                "system",
                "Delegação persistente " + ("autorizada." if enabled else "revogada.")
                + " Permissões dos agentes e integração/publicação continuam exigindo aprovação.",
            ))
            self.status = "PRONTA"
            return True
        if command in {"/ajuda", "/help"} and not argument:
            lines = ["COMANDOS DA LUMA — digite / para ver sugestões; use ↑/↓ e Tab para completar."]
            for name, usage, description, _expects_argument in COMMAND_DEFINITIONS:
                suffix = f" {usage}" if usage else ""
                lines.append(f"{name}{suffix} — {description}")
            self.messages.append(ChatLine("system", "\n".join(lines)))
            self.status = "PRONTA"
            return True
        self.messages.append(ChatLine("error", "Comando desconhecido. Digite /ajuda."))
        self.status = "PRONTA"
        return True

    def _submit_input(self) -> None:
        if self.busy or self.pending_action is not None or self.pending_permission is not None:
            return
        prompt = self.input_buffer
        image_data_url = self.pending_image_data_url
        image_name = self.pending_image_name or None
        self.input_buffer = ""
        self.pending_image_data_url = None
        self.pending_image_name = ""
        self.scroll_offset = 0
        if image_data_url is None and prompt.strip().startswith("/"):
            self._handle_local_command(prompt)
            return
        self._start_response(
            prompt, image_data_url=image_data_url, image_name=image_name
        )

    def _finish_pending_escape(self) -> None:
        """Close transient menus on Escape; otherwise exit on a standalone Escape."""
        if self._escape_buffer:
            pending = self._escape_buffer
            self._escape_buffer = ""
            if pending.startswith("\x1b["):
                return
            if getattr(self, "conversation_browser", False):
                self._close_conversation_browser("Navegador de conversas fechado.")
                return
            if getattr(self, "input_buffer", "").startswith("/") and self._command_palette_items():
                self.input_buffer = ""
                return
            self.running = False

    def _scroll_history(self, amount: int) -> None:
        """Scroll the transcript while keeping the viewport inside its valid range."""
        width = self.screen.getmaxyx()[1] if self.screen is not None else 80
        height = self.screen.getmaxyx()[0] if self.screen is not None else 24
        lines = self._wrapped_messages(width)
        input_lines = (self.input_buffer.split("\n") or [""])[-3:]
        input_start = height - 1 - len(input_lines)
        visible = max(1, input_start - 4)
        maximum = max(0, len(lines) - visible)
        self.scroll_offset = min(maximum, max(0, self.scroll_offset + amount))

    def _handle_sgr_mouse_sequence(self, sequence: str) -> bool:
        """Consume xterm SGR mouse reports; wheel-up/down scroll the chat."""
        match = re.fullmatch(r"\x1b\[<(\d+);(\d+);(\d+)([Mm])", sequence)
        if match is None:
            return False
        button = int(match.group(1))
        if button & 64:
            self._scroll_history(3 if (button & 1) == 0 else -3)
        return True

    def _handle_mouse_event(self) -> None:
        """Handle ncurses mouse wheel events without treating them as Escape."""
        try:
            event = curses.getmouse()
        except (curses.error, AttributeError):
            return
        if len(event) < 5:
            return
        state = event[4]
        wheel_up = (
            getattr(curses, "BUTTON4_PRESSED", 0)
            | getattr(curses, "BUTTON4_CLICKED", 0)
        )
        wheel_down = (
            getattr(curses, "BUTTON5_PRESSED", 0)
            | getattr(curses, "BUTTON5_CLICKED", 0)
        )
        if wheel_up and state & wheel_up:
            self._scroll_history(3)
        elif wheel_down and state & wheel_down:
            self._scroll_history(-3)

    def _handle_key(self, key: Any) -> None:
        """Handle regular keys, Kitty CSI-u Shift+Enter and bracketed paste."""
        # get_wch normally returns a string, but accept the raw ASCII code too.
        if isinstance(key, str) and key.startswith("\x1b[<"):
            if self._handle_sgr_mouse_sequence(key):
                return
            if re.fullmatch(r"\x1b\[<[0-9;]*", key):
                self._escape_buffer = key
            return
        if key == 27:
            key = "\x1b"
        paste_start = "\x1b[200~"
        shift_enter_sequences = (
            "\x1b[13;2u", "\x1b[27;2;13~", "\x1b[13;2~",
        )

        if key == "\x03":
            self.running = False
            return
        if key == curses.KEY_RESIZE:
            return
        if key == getattr(curses, "KEY_MOUSE", object()):
            self._handle_mouse_event()
            return
        if key == curses.KEY_PPAGE:
            self._scroll_history(8)
            return
        if key == curses.KEY_NPAGE:
            self._scroll_history(-8)
            return

        if self._paste_active:
            if isinstance(key, str):
                self._consume_paste_chunk(key)
            return

        if getattr(self, "conversation_browser", False):
            self._handle_conversation_browser_key(key)
            return

        palette_items = self._command_palette_items()
        if palette_items and key in (curses.KEY_UP, curses.KEY_DOWN):
            if key == curses.KEY_UP:
                self.command_palette_index = max(0, self.command_palette_index - 1)
            else:
                self.command_palette_index = min(
                    len(palette_items) - 1, self.command_palette_index + 1
                )
            return
        if palette_items and key == "\t":
            self._complete_selected_command()
            return

        if isinstance(key, str) and key.startswith(paste_start):
            self._paste_active = True
            self._consume_paste_chunk(key[len(paste_start):])
            return
        if isinstance(key, str) and key in shift_enter_sequences:
            if not self.pending_action and not self.pending_permission:
                self._append_input("\n")
            return

        if isinstance(key, str):
            if self._escape_buffer:
                self._escape_buffer += key
                if self._escape_buffer.startswith("\x1b[<"):
                    if self._handle_sgr_mouse_sequence(self._escape_buffer):
                        self._escape_buffer = ""
                    elif re.fullmatch(r"\x1b\[<[0-9;]*", self._escape_buffer):
                        return
                    else:
                        # Ignore malformed mouse reports instead of exiting the TUI.
                        self._escape_buffer = ""
                    return
                if self._escape_buffer == paste_start:
                    self._paste_active = True
                    self._paste_buffer = ""
                    self._paste_truncated = False
                    self._escape_buffer = ""
                elif self._escape_buffer in shift_enter_sequences:
                    if not self.pending_action and not self.pending_permission:
                        self._append_input("\n")
                    self._escape_buffer = ""
                elif any(sequence.startswith(self._escape_buffer) for sequence in (
                    paste_start, *shift_enter_sequences,
                )):
                    return
                else:
                    # An Escape followed by a non-supported sequence is still a
                    # user cancellation; do not silently swallow the key.
                    self._escape_buffer = ""
                    self.running = False
                return
            if key == "\x1b":
                self._escape_buffer = key
                return

        if key in ("\n", "\r", curses.KEY_ENTER):
            palette_items = self._command_palette_items()
            if palette_items:
                first = self.input_buffer.partition(" ")[0].casefold()
                selected = min(
                    max(0, int(getattr(self, "command_palette_index", 0))),
                    len(palette_items) - 1,
                )
                command_name, _usage, _description, expects_argument = palette_items[selected]
                has_argument = bool(self.input_buffer.partition(" ")[2].strip())
                if first != command_name:
                    self._complete_selected_command()
                    return
                if expects_argument and not has_argument:
                    self.input_buffer = command_name + " "
                    return
            self._submit_input()
        elif key in ("\x7f", "\b", curses.KEY_BACKSPACE):
            self.input_buffer = self.input_buffer[:-1]
        elif key == "\x15":
            self.input_buffer = ""
        elif key == "\x16":
            if not self.pending_action and not self.pending_permission:
                self._attach_clipboard_image()
        elif isinstance(key, str) and key.lower() == "y" and (
            self.pending_action is not None or self.pending_permission is not None
        ) and not self.input_buffer:
            self._approve_action()
        elif isinstance(key, str) and key.lower() == "n" and (
            self.pending_action is not None or self.pending_permission is not None
        ) and not self.input_buffer:
            self._reject_action()
        elif isinstance(key, str) and key.isprintable():
            self._append_input(key)

    def _approve_action(self) -> None:
        if self.pending_permission is not None:
            _permission, event, decision = self.pending_permission
            decision["approved"] = True
            self.pending_permission = None
            self._set_voice_confirmation(False)
            event.set()
            self._speak("Permissão concedida.")
            self.status = "AGENTE AUXILIAR AUTORIZADO UMA VEZ"
            self.messages.append(ChatLine("system", "Permissão concedida uma única vez."))
            return
        action = self.pending_action
        if action is None or self.busy:
            return
        source = getattr(self, "pending_action_source", None) or "local"
        self.pending_action = None
        self.pending_action_source = None
        self._set_voice_confirmation(False)
        self.busy = True
        self.status = f"EXECUTANDO {action.get('tool', 'FERRAMENTA').upper()}"

        def worker() -> None:
            try:
                if source == "remote":
                    result = self.task_client.resolve_pending_action(
                        True, str(action.get("action_id", ""))
                    )
                    self.events.put(("remote_action_result", result))
                elif source == "mission_remote":
                    request_id = str(action.get("mission_request_id", ""))
                    self.task_client.update_mission_resume_request(request_id, "running")
                    outcome = self.agent.execute_approved(action)
                    next_step = outcome.get("next") or {
                        "kind": "message", "text": "Missão retomada."
                    }
                    if next_step.get("kind") == "action":
                        raise RuntimeError(
                            "A retomada gerou uma nova ação que exige revisão separada; "
                            "a solicitação não pode ser marcada como concluída."
                        )
                    answer = str(next_step.get("text", "")).strip() or "Missão retomada."
                    self.task_client.update_mission_resume_request(
                        request_id, "completed", result=answer
                    )
                    self.events.put(("mission_resume_result", answer))
                elif source == "mission_start_remote":
                    request_id = str(action.get("mission_start_request_id", ""))
                    self.task_client.update_mission_start_request(request_id, "running")
                    self.agent.tools.mission_start_request_id = request_id
                    try:
                        outcome = self.agent.execute_approved(action)
                    finally:
                        self.agent.tools.mission_start_request_id = None
                    request = self.task_client.get_mission_start_request(request_id)
                    mission_id = str(request.get("mission_id", ""))
                    if not mission_id or request.get("state") != "created":
                        raise RuntimeError(
                            "A criação da missão não foi confirmada pelo Cérebro; "
                            "nenhum resultado será apresentado como concluído."
                        )
                    next_step = outcome.get("next") or {
                        "kind": "message",
                        "text": "Missão criada. Acompanhe as etapas no painel de missões.",
                    }
                    if next_step.get("kind") == "action":
                        self.events.put(("mission_start_followup", next_step))
                    else:
                        answer = str(next_step.get("text", "")).strip() or (
                            f"Missão {mission_id} criada e processada."
                        )
                        self.events.put(("mission_start_result", {
                            "answer": answer, "mission_id": mission_id,
                        }))
                else:
                    self.events.put(("action_result", (
                        action.get("tool", ""), self.agent.execute_approved(action)
                    )))
            except Exception as exc:
                if source == "remote":
                    self.events.put(("remote_action_error", (action, str(exc))))
                elif source == "mission_remote":
                    try:
                        self.agent.cancel_chain()
                        self.task_client.update_mission_resume_request(
                            str(action.get("mission_request_id", "")),
                            "failed",
                            error=str(exc)[:1200],
                        )
                    except Exception:
                        pass
                    self.events.put(("mission_resume_error", str(exc)))
                elif source == "mission_start_remote":
                    self.agent.cancel_chain()
                    self.agent.tools.mission_start_request_id = None
                    request_id = str(action.get("mission_start_request_id", ""))
                    detail = str(exc)[:1200]
                    try:
                        current = self.task_client.get_mission_start_request(request_id)
                        if current.get("mission_id"):
                            # Mission creation and request linking were atomic. Preserve the
                            # created state so a retry cannot accidentally create a duplicate.
                            self.task_client.update_mission_start_request(
                                request_id, "created", error=detail
                            )
                        else:
                            self.task_client.update_mission_start_request(
                                request_id, "failed", error=detail
                            )
                    except Exception:
                        pass
                    self.events.put(("mission_start_error", detail))
                else:
                    self.events.put(("error", str(exc)))

        threading.Thread(target=worker, name="luma-tool", daemon=True).start()

    def _reject_action(self) -> None:
        if self.pending_permission is not None:
            _permission, event, decision = self.pending_permission
            decision["approved"] = False
            self.pending_permission = None
            self._set_voice_confirmation(False)
            event.set()
            self._speak("Permissão recusada.")
            self.status = "PERMISSÃO RECUSADA"
            self.messages.append(ChatLine("system", "Permissão recusada."))
            return
        if self.pending_action is not None:
            action = self.pending_action
            source = getattr(self, "pending_action_source", None) or "local"
            self.pending_action = None
            self.pending_action_source = None
            self._set_voice_confirmation(False)
            if source == "remote":
                self.busy = True
                self.status = "RECUSANDO AÇÃO REMOTA"
                def worker() -> None:
                    try:
                        result = self.task_client.resolve_pending_action(
                            False, str(action.get("action_id", ""))
                        )
                        self.events.put(("remote_action_result", result))
                    except Exception as exc:
                        self.events.put(("remote_action_error", (action, str(exc))))
                threading.Thread(target=worker, name="luma-remote-reject", daemon=True).start()
                return
            if source == "mission_remote":
                self.agent.cancel_chain()
                self.busy = True
                self.status = "RECUSANDO RETOMADA REMOTA"
                def worker() -> None:
                    try:
                        request_id = str(action.get("mission_request_id", ""))
                        self.task_client.update_mission_resume_request(
                            request_id, "rejected", error="Recusada no terminal."
                        )
                        self.events.put(("mission_resume_rejected", "Solicitação do celular recusada."))
                    except Exception as exc:
                        self.events.put(("mission_resume_error", str(exc)))
                threading.Thread(target=worker, name="luma-mission-resume-reject", daemon=True).start()
                return
            if source == "mission_start_remote":
                self.agent.cancel_chain()
                self.busy = True
                self.status = "RECUSANDO NOVA MISSÃO REMOTA"
                def worker() -> None:
                    try:
                        request_id = str(action.get("mission_start_request_id", ""))
                        self.task_client.update_mission_start_request(
                            request_id, "rejected", error="Recusada no terminal."
                        )
                        self.events.put((
                            "mission_start_rejected",
                            "A solicitação de nova missão foi recusada. Nenhum agente foi iniciado.",
                        ))
                    except Exception as exc:
                        self.events.put(("mission_start_error", str(exc)))
                threading.Thread(
                    target=worker, name="luma-mission-start-reject", daemon=True
                ).start()
                return
            self.agent.cancel_chain()
            self.status = "PRONTA"
            answer = "Ação recusada; nenhuma alteração foi executada."
            self.messages.append(ChatLine("assistant", answer))
            self._record_visible_message("assistant", answer)
            self._speak(answer)

    def _show_action(self, action: dict[str, Any], source: str = "local") -> None:
        self.pending_action = action
        self.pending_action_source = source
        self._set_voice_confirmation(True)
        self._speak("Preciso da sua autorização. Diga confirmar ação ou cancelar ação.")
        self.status = "AGUARDANDO AUTORIZAÇÃO"
        preview_limit = 16000 if action.get("tool") == "delegate_code_task" else 900
        preview_label = (
            "Pacote completo de transferência (revise antes de enviar):"
            if action.get("tool") == "delegate_code_task" else "Argumentos:"
        )
        user_summary = str(action.get("user_summary", "")).strip()
        summary_prefix = f"{user_summary}\n\n" if user_summary else ""
        self.messages.append(ChatLine(
            "action",
            summary_prefix
            + f"{action.get('reason', 'A Luma solicitou uma ação.')}\n"
            f"Ferramenta: {action.get('tool', 'desconhecida')}\n"
            f"{preview_label} {self._display_value(action.get('arguments', {}), limit=preview_limit)}\n\n"
            "Pressione Y para permitir ou N para recusar.",
        ))

    def _handle_event(self, kind: str, payload: Any) -> None:
        self.scroll_offset = 0
        if kind == "response":
            self.busy = False
            if payload.get("kind") == "action":
                self._show_action(payload)
            else:
                answer = str(payload.get("text", "")).strip() or "Não recebi uma resposta."
                self.messages.append(ChatLine("assistant", answer))
                self._record_visible_message("assistant", answer)
                self._speak(answer)
                self.status = "PRONTA"
        elif kind == "action_result":
            self.busy = False
            tool_name, outcome = payload
            # Tool payloads stay in internal memory; the visible chat contains only the user and Luma.
            next_step = outcome.get("next") or {"kind": "message", "text": "Etapa concluída."}
            if next_step.get("kind") == "action":
                self._show_action(next_step)
            else:
                answer = str(next_step.get("text", "")).strip()
                if answer:
                    self.messages.append(ChatLine("assistant", answer))
                    self._record_visible_message("assistant", answer)
                    self._speak(answer)
                self.status = "PRONTA"
        elif kind == "local_resume":
            self.busy = False
            self._last_chat_history = self.memory.chat_history(120)
            self.messages = [
                ChatLine("system", "Contexto resumido e conversa anterior arquivada. O resumo compacto permanece ativo."),
                ChatLine("system", str(payload)),
            ]
            self.status = "PRONTA"
        elif kind == "local_resume_error":
            self.busy = False
            self.messages.append(ChatLine("error", str(payload)))
            self.status = "PRONTA"
        elif kind == "remote_action_result":
            self.busy = False
            self._last_remote_action_id = None
            if payload.get("kind") == "action":
                self._show_action(payload, source="remote")
                self._last_remote_action_id = payload.get("action_id")
            else:
                self._sync_visible_history()
                self._set_voice_confirmation(False)
                self.status = "PRONTA"
        elif kind == "remote_action_error":
            self.busy = False
            action, error = payload
            self.pending_action = None
            self.pending_action_source = None
            self._set_voice_confirmation(False)
            self._last_remote_action_id = None
            self.messages.append(ChatLine("error", str(error)))
            self.status = "PONTE REMOTA INDISPONÍVEL"
        elif kind == "mission_resume_result":
            self.busy = False
            self.pending_action = None
            self.pending_action_source = None
            self._last_mission_resume_request_id = None
            answer = str(payload).strip() or "A missão terminou a retomada."
            self.messages.append(ChatLine("assistant", answer))
            self._record_visible_message("assistant", answer)
            self._speak(answer)
            self.status = "PRONTA"
        elif kind == "mission_resume_rejected":
            self.busy = False
            self.pending_action = None
            self.pending_action_source = None
            self._last_mission_resume_request_id = None
            self.messages.append(ChatLine("system", str(payload)))
            self.status = "PRONTA"
        elif kind == "mission_resume_error":
            self.busy = False
            self.pending_action = None
            self.pending_action_source = None
            self._set_voice_confirmation(False)
            self.messages.append(ChatLine("error", str(payload)))
            self.status = "ERRO NA RETOMADA DA MISSÃO"
        elif kind == "mission_start_planned":
            self.busy = False
            self.pending_action = payload
            self.pending_action_source = "mission_start_remote"
            self.agent._pending_action = payload
            self._show_action(payload, source="mission_start_remote")
            self.messages.append(ChatLine(
                "system",
                "Plano pronto. Revise as etapas e autorize ou recuse nesta TUI.",
            ))
        elif kind == "mission_start_result":
            self.busy = False
            self.pending_action = None
            self.pending_action_source = None
            self._last_mission_start_request_id = None
            answer = str(payload.get("answer", "")).strip()
            mission_id = str(payload.get("mission_id", ""))
            if mission_id:
                answer = (answer + "\n" if answer else "") + f"ID da missão: {mission_id}"
            answer = answer or "A missão foi criada e está registrada no Cérebro."
            self.messages.append(ChatLine("assistant", answer))
            self._record_visible_message("assistant", answer)
            self._speak(answer)
            self.status = "PRONTA"
        elif kind == "mission_start_followup":
            self.busy = False
            self.pending_action = None
            self.pending_action_source = None
            self._last_mission_start_request_id = None
            self.agent._pending_action = payload
            self._show_action(payload)
            self.messages.append(ChatLine(
                "system",
                "A missão já foi criada. A Luma solicitou uma etapa adicional, que precisa de autorização separada.",
            ))
        elif kind == "mission_start_rejected":
            self.busy = False
            self.pending_action = None
            self.pending_action_source = None
            self._last_mission_start_request_id = None
            self.messages.append(ChatLine("system", str(payload)))
            self.status = "PRONTA"
        elif kind == "mission_start_error":
            self.busy = False
            self.pending_action = None
            self.pending_action_source = None
            self.agent.tools.mission_start_request_id = None
            self._last_mission_start_request_id = None
            self._set_voice_confirmation(False)
            self.messages.append(ChatLine("error", str(payload)))
            self.status = "ERRO AO PREPARAR/EXECUTAR MISSÃO"
        elif kind == "permission":
            permission, event, decision = payload
            self.pending_permission = (permission, event, decision)
            self._set_voice_confirmation(True)
            self._speak("O agente auxiliar solicitou uma permissão. Diga confirmar ação ou cancelar ação.")
            request = permission.get("payload") or {}
            details = request.get("request") or request
            self.status = "AUTORIZAÇÃO DO AGENTE AUXILIAR"
            self.messages.append(ChatLine(
                "action",
                f"Agente: {permission.get('provider', 'agente auxiliar')}\n"
                f"Permissão: {permission.get('method', 'ação solicitada')}\n"
                f"Detalhes: {self._display_value(details)}\n\n"
                "Y permite somente esta solicitação; N recusa.",
            ))
        elif kind == "error":
            self.busy = False
            self.agent.cancel_chain()
            self.status = "ERRO"
            self.messages.append(ChatLine("error", str(payload)))

    @staticmethod
    def _safe_add(window: Any, y: int, x: int, value: str, attr: int = 0) -> None:
        try:
            height, width = window.getmaxyx()
            if 0 <= y < height and 0 <= x < width:
                window.addnstr(y, x, value, max(0, width - x - 1), attr)
        except curses.error:
            pass

    def _wrapped_messages(
        self, width: int,
    ) -> list[tuple[str, list[tuple[str, tuple[str, ...]]]]]:
        """Convert transcript Markdown into styled, width-bounded terminal lines."""
        rendered: list[tuple[str, list[tuple[str, tuple[str, ...]]]]] = []
        content_width = max(12, width - 5)

        for message in self.messages:
            label = {
                "user": "VOCÊ", "assistant": "LUMA", "system": "SISTEMA",
                "action": "AUTORIZAÇÃO", "tool": "RESULTADO", "error": "ERRO",
            }.get(message.role, message.role.upper())
            rendered.append((message.role, [(f" {label} ", ())]))

            line: list[tuple[str, tuple[str, ...]]] = []
            line_width = 0

            def flush_line() -> None:
                nonlocal line, line_width
                rendered.append((message.role, line))
                line = []
                line_width = 0

            segments = markdown_segments(
                message.text, streaming=False, width=content_width,
            )
            for value, tags in segments:
                tokens = re.findall(r"\n|[^\S\n]+|[^\s]+", value)
                for token in tokens:
                    if token == "\n":
                        flush_line()
                        continue
                    if token.isspace():
                        if line_width == 0:
                            continue
                        if line_width + len(token) <= content_width:
                            line.append((token, tags))
                            line_width += len(token)
                        else:
                            flush_line()
                        continue

                    remaining = token
                    while remaining:
                        if line_width and line_width + len(remaining) > content_width:
                            flush_line()
                        available = content_width - line_width
                        chunk, remaining = remaining[:available], remaining[available:]
                        line.append((chunk, tags))
                        line_width += len(chunk)
                        if remaining:
                            flush_line()
            if line or not rendered or rendered[-1][0] != message.role:
                flush_line()
            rendered.append((message.role, [("", ())]))
        return rendered

    def _draw_conversation_browser(
        self, screen: Any, top: int, bottom: int, width: int,
        cyan: int, muted: int, red: int,
    ) -> None:
        items = getattr(self, "conversation_items", [])
        if getattr(self, "conversation_delete_confirm", False):
            selected = self._selected_conversation()
            title = str(selected.get("title", "esta conversa")) if selected else "esta conversa"
            self._safe_add(screen, top, 3, "CONFIRMAR EXCLUSÃO PERMANENTE", red)
            self._safe_add(screen, top + 2, 3, f"'{title}' e todas as mensagens arquivadas serão apagadas.", red)
            self._safe_add(screen, top + 4, 3, "Y confirmar  •  N cancelar", muted)
            return
        heading = (
            "SELECIONE A CONVERSA PARA EXCLUIR"
            if self.conversation_browser_mode == "delete"
            else "SUAS CONVERSAS  /  SELECIONE PARA ABRIR"
        )
        self._safe_add(screen, top, 3, heading, cyan)
        if not items:
            self._safe_add(screen, top + 2, 3, "Nenhuma conversa arquivada ainda.", muted)
            self._safe_add(screen, max(top + 3, bottom - 1), 3, "Esc fechar", muted)
            return
        available = max(1, bottom - top - 3)
        selected_index = min(max(0, self.conversation_selected), len(items) - 1)
        first_index = max(0, min(
            selected_index - available + 1,
            max(0, len(items) - available),
        ))
        for offset, item in enumerate(items[first_index:first_index + available]):
            index = first_index + offset
            selected = index == selected_index
            prefix = "› " if selected else "  "
            title = " ".join(str(item.get("title") or "Conversa sem título").split())
            detail = f"{item.get('ended_at', '')}  ·  {item.get('message_count', 0)} mensagens"
            attr = cyan if selected else muted
            line = f"{prefix}{title}  —  {detail}"
            self._safe_add(screen, top + 2 + offset, 3, line[:max(8, width - 6)], attr)
        hint = (
            "↑/↓ selecionar  •  Enter excluir  •  Esc fechar"
            if self.conversation_browser_mode == "delete"
            else "↑/↓ navegar  •  Enter abrir/continuar  •  D excluir  •  Esc fechar"
        )
        self._safe_add(screen, max(top, bottom - 1), 3, hint, muted)

    def _draw(self) -> None:
        screen = self.screen
        screen.erase()
        height, width = screen.getmaxyx()
        if height < 12 or width < 48:
            self._safe_add(screen, 0, 0, "Aumente o terminal para pelo menos 48x12.")
            screen.refresh()
            return
        cyan = curses.color_pair(1) | curses.A_BOLD
        muted = curses.color_pair(2)
        green = curses.color_pair(3) | curses.A_BOLD
        red = curses.color_pair(4) | curses.A_BOLD
        white = curses.color_pair(5)
        self._safe_add(screen, 0, 2, "LUMA", cyan)
        self._safe_add(screen, 0, 9, "AGENTE LOCAL  /  CÉREBRO PRINCIPAL", muted)
        self._safe_add(screen, 0, max(2, width - len(self.status) - 3), self.status,
                       green if self.status == "PRONTA" else muted)
        self._safe_add(screen, 1, 2, "─" * (width - 4), muted)
        input_lines = (self.input_buffer.split("\n") or [""])[-3:]
        input_start = height - 1 - len(input_lines)
        hint_y = input_start - 1
        separator_y = hint_y - 1
        body_top, body_bottom = 2, separator_y

        if getattr(self, "conversation_browser", False):
            self._draw_conversation_browser(
                screen, body_top, body_bottom, width, cyan, muted, red,
            )
        else:
            palette_items = self._command_palette_items()
            _palette_start, visible_palette_items = self._command_palette_window(palette_items)
            palette_count = len(visible_palette_items)
            palette_top = body_bottom - (palette_count + 1) if palette_count else body_bottom
            message_bottom = max(body_top + 1, palette_top)
            lines = self._wrapped_messages(width)
            visible = max(1, message_bottom - body_top)
            end = max(0, len(lines) - self.scroll_offset)
            start = max(0, end - visible)
            y = body_top
            for role, runs in lines[start:end]:
                role_attr = {
                    "user": cyan, "assistant": white, "system": muted,
                    "action": red, "tool": muted, "error": red,
                }.get(role, white)
                x = 2
                for content, tags in runs:
                    attr = role_attr
                    if "md_heading" in tags or "md_bold" in tags:
                        attr |= curses.A_BOLD
                    if "md_italic" in tags:
                        attr |= getattr(curses, "A_ITALIC", curses.A_UNDERLINE)
                    if "md_code" in tags:
                        attr = curses.color_pair(2) | curses.A_BOLD
                    if "md_quote" in tags:
                        attr = curses.color_pair(1) | curses.A_DIM
                    if "md_link" in tags:
                        attr = curses.color_pair(1) | curses.A_UNDERLINE
                    if "md_list" in tags:
                        attr = curses.color_pair(1) | curses.A_BOLD
                    if "md_rule" in tags:
                        attr = muted
                    self._safe_add(screen, y, x, content, attr)
                    x += len(content)
                y += 1
                if y >= message_bottom:
                    break
            if palette_count:
                self._safe_add(
                    screen, palette_top, 3,
                    "COMANDOS  ·  ↑/↓ navegar  ·  Tab completar  ·  Enter selecionar",
                    muted,
                )
                for offset, (name, usage, description, _expects_argument) in enumerate(visible_palette_items):
                    selected = _palette_start + offset == getattr(self, "command_palette_index", 0)
                    suffix = f" {usage}" if usage else ""
                    line = f"{'›' if selected else ' '} {name}{suffix}  —  {description}"
                    attr = (cyan | curses.A_REVERSE) if selected else muted
                    self._safe_add(
                        screen, palette_top + 1 + offset, 3, line, attr,
                    )

        screen.hline(separator_y, 2, curses.ACS_HLINE, width - 4)
        if getattr(self, "conversation_browser", False):
            hint = "↑/↓ navegar  •  Enter abrir  •  D excluir  •  Esc fechar"
            if getattr(self, "conversation_delete_confirm", False):
                hint = "Y confirmar exclusão permanente  •  N cancelar"
        elif self.pending_permission is not None or self.pending_action is not None:
            hint = "[Y] Permitir uma vez    [N] Recusar  •  Esc sair"
        elif self._command_palette_items():
            hint = "↑/↓ comandos  •  Tab completar  •  Enter selecionar  •  Esc fechar sugestões"
        else:
            hint = "Shift+Enter nova linha  •  Enter enviar  •  Ctrl+V imagem  •  Ctrl+Shift+V texto  •  Esc sair"
        if self.pending_image_data_url:
            hint += "  •  imagem anexada"
        self._safe_add(screen, hint_y, 2, hint, muted)
        for offset, line in enumerate(input_lines):
            prefix = "› " if offset == 0 else "  "
            self._safe_add(screen, input_start + offset, 2, prefix + line, cyan)
        bridge_label = "ponte do Cérebro conectada" if getattr(self, "bridge_ready", False) else "ponte do Cérebro offline"
        self._safe_add(screen, height - 1, 2, f"Luma • modelo local • memória local • {bridge_label}", muted)
        try:
            last_line_length = len(input_lines[-1])
            screen.move(height - 2, min(width - 2, 4 + last_line_length))
            curses.curs_set(1)
        except curses.error:
            pass
        screen.refresh()

    def _loop(self, screen: Any) -> None:
        self.screen = screen
        curses.curs_set(1)
        curses.start_color()
        curses.use_default_colors()
        curses.init_pair(1, curses.COLOR_CYAN, -1)
        curses.init_pair(2, curses.COLOR_BLUE, -1)
        curses.init_pair(3, curses.COLOR_GREEN, -1)
        curses.init_pair(4, curses.COLOR_RED, -1)
        curses.init_pair(5, curses.COLOR_WHITE, -1)
        screen.keypad(True)
        wheel_mask = (
            getattr(curses, "BUTTON4_PRESSED", 0)
            | getattr(curses, "BUTTON5_PRESSED", 0)
            | getattr(curses, "BUTTON4_CLICKED", 0)
            | getattr(curses, "BUTTON5_CLICKED", 0)
        )
        if wheel_mask:
            try:
                curses.mousemask(wheel_mask)
            except curses.error:
                pass
        screen.timeout(100)
        try:
            # Bracketed paste preserves line breaks; Kitty CSI-u disambiguates Shift+Enter.
            sys.stdout.write("\x1b[?2004h\x1b[>1u")
            sys.stdout.flush()
            try:
                curses.set_escdelay(25)
            except (AttributeError, curses.error):
                pass
            while self.running:
                now = time.monotonic()
                if now - self._last_history_sync >= 0.5:
                    try:
                        self._sync_visible_history()
                    except Exception:
                        pass
                    self._last_history_sync = now
                while True:
                    try:
                        kind, payload = self.events.get_nowait()
                    except queue.Empty:
                        break
                    self._handle_event(kind, payload)
                self._poll_remote_action(now)
                self._poll_remote_mission_resume_request(now)
                self._poll_remote_mission_start_request(now)
                self._poll_voice_events()
                if (
                    self._queued_voice_command
                    and not self.busy
                    and self.pending_action is None
                    and self.pending_permission is None
                    and not self.input_buffer
                ):
                    queued = self._queued_voice_command
                    self._queued_voice_command = None
                    self.input_buffer = queued
                    self._submit_input()
                self._draw()
                try:
                    key = screen.get_wch()
                except curses.error:
                    # get_wch times out after curses has had time to distinguish a
                    # standalone Escape from the start of a CSI/terminal sequence.
                    self._finish_pending_escape()
                    continue
                self._handle_key(key)
        finally:
            try:
                curses.mousemask(0)
            except curses.error:
                pass
            sys.stdout.write("\x1b[?2004l\x1b[<u")
            sys.stdout.flush()

    def run(self) -> None:
        print("Iniciando o cérebro local da Luma…", flush=True)
        self.runtime.start()
        self.status = "PRONTA"
        try:
            if self.settings.voice_autostart:
                self._start_voice()
            curses.wrapper(self._loop)
        finally:
            if self.pending_permission is not None:
                _permission, event, decision = self.pending_permission
                decision["approved"] = False
                event.set()
            self.agent.cancel_chain()
            try:
                self.agent.tools.close_desktop_portal()
            except Exception:
                pass
            if self.voice_controller is not None:
                self.voice_controller.stop()
            self.runtime.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description="Luma — agente local no terminal")
    parser.add_argument("--version", action="version", version="Luma terminal 0.2.0")
    parser.parse_args()
    try:
        TerminalLuma().run()
    except KeyboardInterrupt:
        return
    except Exception as exc:
        raise SystemExit(f"Luma não conseguiu iniciar: {exc}") from exc


if __name__ == "__main__":
    main()
