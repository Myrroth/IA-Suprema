from __future__ import annotations

import argparse
import curses
import queue
import textwrap
import threading
from dataclasses import dataclass
from typing import Any

from .agent import SupremaAgent
from .config import DEFAULT_DB, Settings
from .memory import ConversationMemory
from .runtime import LocalModelRuntime
from .tools import ToolExecutor
from .web.luma_client import LumaTaskClient


@dataclass
class ChatLine:
    role: str
    text: str


class TerminalLuma:
    """Single terminal interface for the local Luma agent."""

    def __init__(self) -> None:
        self.settings = Settings.load()
        self.runtime = LocalModelRuntime(self.settings)
        self.memory = ConversationMemory(DEFAULT_DB)
        self.task_client = LumaTaskClient()
        self.events: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.tools = ToolExecutor(self.settings, self.memory)
        bridge_ready = bool(self.task_client.available and self.task_client.server_ready())
        self.bridge_ready = bridge_ready
        self.tools.task_submitter = self.task_client.submit if bridge_ready else None
        self.tools.task_reader = self.task_client.get_task if bridge_ready else None
        self.tools.task_waiter = self.task_client.wait_for_task if bridge_ready else None
        self.tools.task_permission_handler = self._request_agent_permission if bridge_ready else None
        self.tools.task_merger = self.task_client.merge_task if bridge_ready else None
        self.agent = SupremaAgent(self.runtime, self.memory, self.tools)
        bridge_message = (
            "Cérebro central conectado: delegação e integração local disponíveis."
            if bridge_ready else
            "Cérebro central offline: conversa local disponível; delegação e integração indisponíveis."
        )
        self.messages = [
            ChatLine("system", "Luma pronta. Converse em português; Ctrl+C encerra."),
            ChatLine("system", bridge_message),
        ]
        self.input_buffer = ""
        self.status = "INICIANDO"
        self.busy = False
        self.pending_action: dict[str, Any] | None = None
        self.pending_permission: tuple[dict[str, Any], threading.Event, dict[str, bool]] | None = None
        self.scroll_offset = 0
        self.running = True
        self.screen: Any = None

    def _request_agent_permission(self, permission: dict[str, Any]) -> bool:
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

    def _start_response(self, prompt: str) -> None:
        if self.busy or self.pending_action or self.pending_permission:
            return
        prompt = prompt.strip()
        if not prompt:
            return
        self.messages.append(ChatLine("user", prompt))
        self.busy = True
        self.status = "LUMA ESTÁ PENSANDO"

        def worker() -> None:
            try:
                self.events.put(("response", self.agent.respond(prompt)))
            except Exception as exc:
                self.events.put(("error", str(exc)))

        threading.Thread(target=worker, name="luma-response", daemon=True).start()

    def _approve_action(self) -> None:
        if self.pending_permission is not None:
            _permission, event, decision = self.pending_permission
            decision["approved"] = True
            self.pending_permission = None
            event.set()
            self.status = "AGENTE AUXILIAR AUTORIZADO UMA VEZ"
            self.messages.append(ChatLine("system", "Permissão concedida uma única vez."))
            return
        action = self.pending_action
        if action is None or self.busy:
            return
        self.pending_action = None
        self.busy = True
        self.status = f"EXECUTANDO {action.get('tool', 'FERRAMENTA').upper()}"

        def worker() -> None:
            try:
                self.events.put(("action_result", (action.get("tool", ""), self.agent.execute_approved(action))))
            except Exception as exc:
                self.events.put(("error", str(exc)))

        threading.Thread(target=worker, name="luma-tool", daemon=True).start()

    def _reject_action(self) -> None:
        if self.pending_permission is not None:
            _permission, event, decision = self.pending_permission
            decision["approved"] = False
            self.pending_permission = None
            event.set()
            self.status = "PERMISSÃO RECUSADA"
            self.messages.append(ChatLine("system", "Permissão recusada."))
            return
        if self.pending_action is not None:
            self.pending_action = None
            self.agent.cancel_chain()
            self.status = "AÇÃO RECUSADA"
            self.messages.append(ChatLine("system", "Ação recusada; nenhuma alteração foi executada."))

    def _show_action(self, action: dict[str, Any]) -> None:
        self.pending_action = action
        self.status = "AGUARDANDO AUTORIZAÇÃO"
        self.messages.append(ChatLine(
            "action",
            f"{action.get('reason', 'A Luma solicitou uma ação.')}\n"
            f"Ferramenta: {action.get('tool', 'desconhecida')}\n"
            f"Argumentos: {self._display_value(action.get('arguments', {}))}\n\n"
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
                self.status = "PRONTA"
        elif kind == "action_result":
            self.busy = False
            tool_name, outcome = payload
            result = str(outcome.get("result", "")).strip()
            if result and tool_name not in {
                "delegate_code_task", "inspect_self", "list_available_agents",
                "github_inspect_repository", "github_list_commits", "integrate_delegated_task",
            }:
                self.messages.append(ChatLine("tool", result[:6000]))
            next_step = outcome.get("next") or {"kind": "message", "text": "Etapa concluída."}
            if next_step.get("kind") == "action":
                self._show_action(next_step)
            else:
                answer = str(next_step.get("text", "")).strip()
                if answer:
                    self.messages.append(ChatLine("assistant", answer))
                self.status = "PRONTA"
        elif kind == "permission":
            permission, event, decision = payload
            self.pending_permission = (permission, event, decision)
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

    def _wrapped_messages(self, width: int) -> list[tuple[str, str]]:
        rendered: list[tuple[str, str]] = []
        width = max(12, width - 5)
        for message in self.messages:
            label = {
                "user": "VOCÊ", "assistant": "LUMA", "system": "SISTEMA",
                "action": "AUTORIZAÇÃO", "tool": "RESULTADO", "error": "ERRO",
            }.get(message.role, message.role.upper())
            rendered.append((message.role, f" {label} "))
            for paragraph in message.text.splitlines() or [""]:
                if not paragraph:
                    rendered.append((message.role, ""))
                    continue
                rendered.extend(
                    (message.role, line)
                    for line in textwrap.wrap(
                        paragraph, width=width, replace_whitespace=False,
                        drop_whitespace=True, break_long_words=True,
                    ) or [""]
                )
            rendered.append((message.role, ""))
        return rendered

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
        body_top, body_bottom = 2, height - 4
        lines = self._wrapped_messages(width)
        visible = max(1, body_bottom - body_top)
        end = max(0, len(lines) - self.scroll_offset)
        start = max(0, end - visible)
        y = body_top
        for role, content in lines[start:end]:
            attr = {
                "user": cyan, "assistant": white, "system": muted,
                "action": red, "tool": muted, "error": red,
            }.get(role, white)
            self._safe_add(screen, y, 2, content, attr)
            y += 1
            if y >= body_bottom:
                break
        screen.hline(height - 4, 2, curses.ACS_HLINE, width - 4)
        hint = ("[Y] Permitir uma vez    [N] Recusar"
                if self.pending_permission is not None or self.pending_action is not None
                else "Enter enviar   •   Ctrl+C sair   •   PgUp/PgDn rolar")
        self._safe_add(screen, height - 3, 2, hint, muted)
        self._safe_add(screen, height - 2, 2, "› " + self.input_buffer, cyan)
        bridge_label = "delegação online" if getattr(self, "bridge_ready", False) else "delegação offline"
        self._safe_add(screen, height - 1, 2, f"Luma • modelo local • memória local • {bridge_label}", muted)
        try:
            screen.move(height - 2, min(width - 2, 4 + len(self.input_buffer)))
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
        screen.timeout(100)
        while self.running:
            while True:
                try:
                    kind, payload = self.events.get_nowait()
                except queue.Empty:
                    break
                self._handle_event(kind, payload)
            self._draw()
            try:
                key = screen.get_wch()
            except curses.error:
                continue
            if key == "\x03":
                self.running = False
            elif key == curses.KEY_RESIZE:
                continue
            elif key == curses.KEY_PPAGE:
                self.scroll_offset = min(len(self._wrapped_messages(screen.getmaxyx()[1])), self.scroll_offset + 8)
            elif key == curses.KEY_NPAGE:
                self.scroll_offset = max(0, self.scroll_offset - 8)
            elif key in ("\n", "\r", curses.KEY_ENTER):
                if self.pending_action is not None or self.pending_permission is not None:
                    continue
                prompt, self.input_buffer = self.input_buffer, ""
                self.scroll_offset = 0
                self._start_response(prompt)
            elif key in ("\x7f", "\b", curses.KEY_BACKSPACE):
                self.input_buffer = self.input_buffer[:-1]
            elif key == "\x15":
                self.input_buffer = ""
            elif isinstance(key, str) and key.lower() == "y" and (
                self.pending_action is not None or self.pending_permission is not None
            ) and not self.input_buffer:
                self._approve_action()
            elif isinstance(key, str) and key.lower() == "n" and (
                self.pending_action is not None or self.pending_permission is not None
            ) and not self.input_buffer:
                self._reject_action()
            elif isinstance(key, str) and key.isprintable() and len(self.input_buffer) < 3000:
                self.input_buffer += key

    def run(self) -> None:
        print("Iniciando o cérebro local da Luma…", flush=True)
        self.runtime.start()
        self.status = "PRONTA"
        try:
            curses.wrapper(self._loop)
        finally:
            if self.pending_permission is not None:
                _permission, event, decision = self.pending_permission
                decision["approved"] = False
                event.set()
            self.agent.cancel_chain()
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
