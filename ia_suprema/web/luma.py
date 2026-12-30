from __future__ import annotations

import asyncio
import threading
from typing import Any

from ..agent import AUTONOMOUS_TOOL_NAMES, SupremaAgent
from ..config import DEFAULT_DB, Settings
from ..memory import ConversationMemory
from ..runtime import LocalModelRuntime
from ..tools import SafetyError, ToolExecutor


class LumaWebService:
    """Authenticated web surface over the same Luma agent, model and SQLite memory."""

    def __init__(self, manager: Any, brain: Any):
        self.manager = manager
        self.brain = brain
        self.settings = Settings.load()
        self.runtime = LocalModelRuntime(self.settings, attach_existing=True)
        self.memory = ConversationMemory(DEFAULT_DB)
        self.tools = ToolExecutor(self.settings, self.memory)
        self.agent: SupremaAgent | None = None
        self._lock = threading.RLock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self.tools.task_submitter = self._submit_task
        self.tools.task_reader = self._read_task
        self.tools.task_merger = self._merge_task

    def bind_event_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def _refresh_settings(self) -> None:
        """Reload persistent permissions so terminal and companion honor the same consent."""
        current = Settings.load()
        self.settings = current
        self.tools.settings = current
        if self.agent is not None:
            self.agent.tools.settings = current

    def _ensure_agent(self) -> SupremaAgent:
        # start() reuses a healthy loopback llama-server when desktop Luma
        # already loaded the model; it never exposes inference beyond localhost.
        self.runtime.start()
        if self.agent is None:
            self.agent = SupremaAgent(self.runtime, self.memory, self.tools)
        return self.agent

    def _submit_task(self, prompt: str, agent_id: str) -> dict[str, Any]:
        if self._loop is None or self._loop.is_closed():
            raise RuntimeError("O serviço de tarefas ainda não está pronto.")
        future = asyncio.run_coroutine_threadsafe(
            self.brain.submit(prompt, agent_id, str(self.manager.workspace)),
            self._loop,
        )
        return future.result(timeout=120)

    def _read_task(self, task_id: str) -> dict[str, Any] | None:
        return self.brain.public_task(task_id)

    def _merge_task(self, task_id: str) -> dict[str, Any]:
        return self.brain.merge_task(task_id)

    @staticmethod
    def _public_result(result: dict[str, Any]) -> dict[str, Any]:
        if result.get("kind") == "action":
            return {
                "kind": "action",
                "tool": result.get("tool", ""),
                "arguments": result.get("arguments", {}),
                "reason": result.get("reason", ""),
                "text": "A Luma precisa de sua autorização para executar esta etapa.",
            }
        return {"kind": "message", "text": str(result.get("text", ""))[:12000]}

    def respond(self, message: str) -> dict[str, Any]:
        with self._lock:
            self._refresh_settings()
            agent = self._ensure_agent()
            self.memory.record_chat_message("user", message)
            result = agent.respond(message)
            if result.get("kind") == "message":
                self.memory.record_chat_message("assistant", str(result.get("text", "")))
            return self._public_result(result)

    def approve_pending(self) -> dict[str, Any]:
        with self._lock:
            self._refresh_settings()
            agent = self._ensure_agent()
            pending = agent._pending_action
            if pending is None:
                raise SafetyError("Não há nenhuma ação aguardando autorização.")
            try:
                outcome = agent.execute_approved(pending)
            except SafetyError as exc:
                agent.cancel_chain()
                answer = "A ação foi bloqueada: " + str(exc)
                self.memory.add("assistant", answer)
                self.memory.record_chat_message("assistant", answer)
                return {"kind": "message", "text": answer}
            result = outcome.get("next", {"kind": "message", "text": "Etapa concluída."})
            # An approval can unlock a chain of read-only actions. Writes and
            # delegation stay outside the autonomous allowlist and pause again.
            while (
                result.get("kind") == "action"
                and self.settings.autonomous_mode
                and result.get("tool") in AUTONOMOUS_TOOL_NAMES
            ):
                outcome = agent.execute_approved(result)
                result = outcome.get("next", {"kind": "message", "text": "Etapa concluída."})
            if result.get("kind") == "message":
                self.memory.record_chat_message("assistant", str(result.get("text", "")))
            return self._public_result(result)

    def reject_pending(self) -> dict[str, Any]:
        with self._lock:
            agent = self._ensure_agent()
            if agent._pending_action is None:
                raise SafetyError("Não há nenhuma ação aguardando recusa.")
            agent.cancel_chain()
            answer = "Ação recusada. Nenhuma alteração foi executada."
            self.memory.add("assistant", "A ação solicitada foi recusada pelo usuário.")
            self.memory.record_chat_message("assistant", answer)
            return {"kind": "message", "text": answer}

    def history(self, limit: int = 120) -> list[dict[str, str]]:
        """Return only the visible user/Luma transcript shared with the terminal."""
        return self.memory.chat_history(limit)

    def status(self) -> dict[str, Any]:
        return {
            "assistant": "Luma",
            "model_loaded": self.runtime.ready(),
            "model": self.settings.model_path.rsplit("/", 1)[-1],
            "workspace": str(self.manager.workspace),
            "shared_memory": True,
            "shared_conversation": True,
            "delegation": self.tools.task_submitter is not None,
        }
