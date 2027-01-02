from __future__ import annotations

import asyncio
import fcntl
import ipaddress
import os
import pty
import shutil
import signal
import struct
import termios
import uuid
import subprocess
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class AgentSpec:
    id: str
    name: str
    executable: str
    args: tuple[str, ...]
    category: str
    description: str
    install_command: str
    docs_url: str
    note: str = ""


# Static capability and cost metadata describes integration classes, never account status or exact prices.
AGENT_PROFILES: dict[str, dict[str, Any]] = {
    "codex": {
        "capabilities": ("coding", "repository_analysis", "file_changes", "test_execution"),
        "limitations": ("Requires an eligible signed-in Codex account.", "Authentication and App Server handshake are checked only when a task starts."),
        "cost_model": "account_plan_or_usage",
        "cost_note": "Quota and price depend on the signed-in ChatGPT/Codex plan and account limits; no exact price is inferred here.",
    },
    "devin": {
        "capabilities": ("coding", "repository_analysis", "task_execution"),
        "limitations": ("Listed as a CLI only; no ACP/Codex connector is implemented in this task-delegation path.", "Availability and quota depend on the Devin account."),
        "cost_model": "account_plan_or_usage",
        "cost_note": "Price and quota depend on the Devin plan or organization; account billing is not queried.",
    },
    "antigravity": {
        "capabilities": ("coding", "repository_analysis", "file_changes", "tool_calls"),
        "limitations": ("ACP adapter is supported; sign-in and handshake are verified only when a task starts.",),
        "cost_model": "account_plan_or_usage",
        "cost_note": "Availability, quota, and any charges depend on the signed-in Google account; no exact price is inferred.",
    },
    "copilot": {
        "capabilities": ("coding", "repository_analysis", "file_changes", "tool_calls"),
        "limitations": ("ACP adapter is supported; sign-in and handshake are verified only when a task starts.",),
        "cost_model": "account_plan_or_usage",
        "cost_note": "Plan entitlements and request quotas depend on the signed-in GitHub Copilot account; no exact price is inferred.",
    },
    "kiro": {
        "capabilities": ("coding", "repository_analysis", "file_changes", "tool_calls"),
        "limitations": ("ACP adapter is supported; sign-in and handshake are verified only when a task starts.",),
        "cost_model": "account_plan_or_usage",
        "cost_note": "Plan entitlements and usage limits depend on the signed-in AWS/Kiro account; no exact price is inferred.",
    },
    "claude": {
        "capabilities": ("coding", "repository_analysis", "file_changes", "terminal_workflows"),
        "limitations": ("Listed as a CLI only; no ACP/Codex connector is implemented in this task-delegation path.", "Requires eligible Claude Code access."),
        "cost_model": "account_plan_or_usage",
        "cost_note": "Access and usage depend on the Anthropic/Claude plan or usage agreement; account billing is not queried.",
    },
    "goose": {
        "capabilities": ("coding", "repository_analysis", "file_changes", "tool_extensions", "provider_selection"),
        "limitations": ("ACP adapter is supported; the selected model/provider determines actual inference capability and resource usage.", "Authentication and handshake are verified only when a task starts."),
        "cost_model": "provider_or_model",
        "cost_note": "Goose is open-source; the configured model provider may be local or may charge separately. The provider is not assumed.",
    },
    "aider": {
        "capabilities": ("coding", "repository_analysis", "file_changes", "git_workflows", "provider_selection"),
        "limitations": ("Listed as a CLI only; no ACP/Codex connector is implemented in this task-delegation path.", "The configured model/provider determines capability and usage cost."),
        "cost_model": "provider_or_model",
        "cost_note": "Aider is open-source; the configured model provider may be local or may charge separately. The provider is not assumed.",
    },
    "ollama": {
        "capabilities": ("local_inference", "model_management", "text_generation"),
        "limitations": ("Not an ACP/Codex coding connector by itself.", "Quality, latency, and memory use depend on the installed model and hardware."),
        "cost_model": "local_hardware_only",
        "cost_note": "Local inference has no per-token API fee; it uses the computer's RAM, CPU, storage, and electricity.",
    },
}


AGENTS: tuple[AgentSpec, ...] = (
    AgentSpec("codex", "OpenAI Codex", "codex", (), "Coding",
        "Agente de programação da OpenAI com autenticação oficial do Codex CLI.",
        "curl -fsSL https://chatgpt.com/codex/install.sh | sh",
        "https://developers.openai.com/codex/cli/",
        "No primeiro uso, faça login com sua conta ChatGPT dentro do terminal."),
    AgentSpec("devin", "Devin CLI", "devin", (), "Coding",
        "Agente local da Cognition, conectado à sua conta Devin.",
        "curl -fsSL https://cli.devin.ai/install.sh | bash",
        "https://docs.devin.ai/cli",
        "A disponibilidade e a cota dependem do plano da sua conta Devin."),
    AgentSpec("antigravity", "Google Antigravity", "agy", (), "Coding",
        "CLI de agentes do Google em modo interativo.",
        "Consulte https://antigravity.google/docs/cli/",
        "https://antigravity.google/docs/cli/",
        "Faça login com sua conta Google usando agy login."),
    AgentSpec("copilot", "GitHub Copilot", "copilot", (), "Coding",
        "Agente de desenvolvimento do GitHub com interface de terminal.",
        "npm install -g @github/copilot",
        "https://docs.github.com/en/copilot/concepts/copilot-surfaces/copilot-cli",
        "Use /login no terminal para autenticar."),
    AgentSpec("kiro", "Amazon Kiro", "kiro-cli", (), "Coding",
        "Agente de programação da AWS com modo interativo e suporte ACP.",
        "Consulte https://kiro.dev/docs/cli/",
        "https://kiro.dev/docs/cli/reference/cli-commands/",
        "A autenticação é feita pelo próprio Kiro CLI."),
    AgentSpec("claude", "Claude Code", "claude", (), "Coding",
        "Agente de programação da Anthropic.",
        "curl -fsSL https://claude.ai/install.sh | bash",
        "https://code.claude.com/docs/en/quickstart",
        "Requer acesso elegível ao Claude Code; o plano Claude Free não o inclui."),
    AgentSpec("goose", "Goose", "goose", (), "Local",
        "Agente open-source com extensões e provedores locais.",
        "curl -fsSL https://github.com/block/goose/releases/download/stable/download_cli.sh | bash",
        "https://block.github.io/goose/docs/getting-started/installation/",
        "Configure Ollama ou outro provedor em goose configure."),
    AgentSpec("aider", "Aider", "aider", (), "Local",
        "Assistente de programação focado em repositórios e Git.",
        "curl -LsSf https://aider.chat/install.sh | sh",
        "https://aider.chat/docs/install.html",
        "Pode usar um modelo do Ollama já instalado."),
    AgentSpec("ollama", "Ollama (local)", "ollama", (), "Local",
        "Modelos locais executados no próprio computador.",
        "sudo pacman -S --needed ollama",
        "https://ollama.com/",
        "Selecione um modelo já instalado para iniciar uma sessão."),
)


@dataclass
class AgentSession:
    id: str
    agent_id: str
    agent_name: str
    command: list[str]
    workspace: str
    process: asyncio.subprocess.Process
    master_fd: int
    started_at: float
    history: deque[tuple[int, str]] = field(default_factory=lambda: deque(maxlen=180))
    output_queue: asyncio.Queue[tuple[int, str]] = field(default_factory=lambda: asyncio.Queue(maxsize=180))
    next_sequence: int = 0
    reader_task: asyncio.Task[None] | None = None
    finished: bool = False


def default_workspace() -> Path:
    configured = os.environ.get("SUPREMA_WORKSPACE")
    if configured:
        candidate = Path(configured).expanduser()
    else:
        candidate = Path.cwd()
        if not (candidate / "ia_suprema").is_dir():
            candidate = Path(__file__).resolve().parents[2]
    return candidate.resolve()


def is_lan_or_local(address: str | None) -> bool:
    if not address:
        return False
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private or ip.is_link_local


class AgentManager:
    """Starts allow-listed provider CLIs in PTYs rooted in one authorized workspace."""

    def __init__(self, workspace: Path | None = None, max_sessions: int = 2):
        self.workspace = (workspace or default_workspace()).resolve()
        self.max_sessions = max(1, min(3, int(max_sessions)))
        self.sessions: dict[str, AgentSession] = {}
        self._lock = asyncio.Lock()

    def _find_executable(self, name: str) -> str | None:
        extra = [
            str(Path.home() / ".local/bin"),
            str(Path.home() / ".npm-global/bin"),
            str(Path.home() / ".cargo/bin"),
            str(Path.home() / ".bun/bin"),
        ]
        search_path = os.pathsep.join(extra + [os.environ.get("PATH", "/usr/bin:/bin")])
        return shutil.which(name, path=search_path)

    def catalog(self) -> list[dict[str, Any]]:
        result = []
        for spec in AGENTS:
            executable = self._find_executable(spec.executable)
            result.append({
                "id": spec.id,
                "name": spec.name,
                "category": spec.category,
                "description": spec.description,
                "installed": bool(executable),
                "executable": executable,
                "install_command": spec.install_command,
                "docs_url": spec.docs_url,
                "note": spec.note,
                **AGENT_PROFILES[spec.id],
                "running": any(s.agent_id == spec.id and not s.finished for s in self.sessions.values()),
                "models": self.ollama_models() if spec.id == "ollama" and executable else [],
            })
        return result

    def ollama_models(self) -> list[str]:
        executable = self._find_executable("ollama")
        if not executable:
            return []
        try:
            completed = subprocess.run(
                [executable, "list"], capture_output=True, text=True, timeout=4, check=False
            )
        except (OSError, subprocess.TimeoutExpired):
            return []
        models: list[str] = []
        for line in completed.stdout.splitlines()[1:]:
            parts = line.split()
            if parts and parts[0] not in models:
                models.append(parts[0])
        return models

    def _resolve_workspace(self, requested: str | None) -> Path:
        candidate = Path(requested).expanduser() if requested else self.workspace
        try:
            resolved = candidate.resolve(strict=True)
            resolved.relative_to(self.workspace)
        except (OSError, ValueError, RuntimeError) as exc:
            raise ValueError("O espaço de trabalho precisa estar dentro da pasta do repositório IA-Suprema.") from exc
        if not resolved.is_dir():
            raise ValueError("O espaço de trabalho selecionado não é uma pasta.")
        return resolved

    async def start(
        self, agent_id: str, workspace: str | None = None, model: str | None = None
    ) -> AgentSession:
        spec = next((item for item in AGENTS if item.id == agent_id), None)
        if spec is None:
            raise ValueError("Agente desconhecido.")
        async with self._lock:
            for current in self.sessions.values():
                if current.agent_id == agent_id and not current.finished:
                    return current
            active = [s for s in self.sessions.values() if not s.finished and s.process.returncode is None]
            if len(active) >= self.max_sessions:
                raise RuntimeError(
                    f"Limite de {self.max_sessions} sessões simultâneas atingido. Encerre uma sessão antes."
                )
            executable = self._find_executable(spec.executable)
            if not executable:
                raise FileNotFoundError(f"{spec.executable} não foi encontrado no PATH.")
            args = list(spec.args)
            if agent_id == "ollama":
                available = self.ollama_models()
                if not model or model not in available:
                    raise ValueError("Selecione um modelo Ollama já instalado.")
                args = ["run", model]
            cwd = self._resolve_workspace(workspace)
            command = [executable, *args]
            master_fd, slave_fd = pty.openpty()
            fcntl.ioctl(slave_fd, termios.TIOCSWINSZ, struct.pack("HHHH", 34, 112, 0, 0))
            env = os.environ.copy()
            env["PATH"] = os.pathsep.join([
                str(Path.home() / ".local/bin"),
                str(Path.home() / ".npm-global/bin"),
                str(Path.home() / ".cargo/bin"),
                str(Path.home() / ".bun/bin"),
                env.get("PATH", "/usr/bin:/bin"),
            ])
            env.setdefault("TERM", "xterm-256color")
            env.setdefault("COLORTERM", "truecolor")
            env["IA_SUPREMA_WEB_SESSION"] = "1"
            try:
                process = await asyncio.create_subprocess_exec(
                    *command, cwd=str(cwd), env=env,
                    stdin=slave_fd, stdout=slave_fd, stderr=slave_fd,
                    start_new_session=True,
                )
            except Exception:
                os.close(master_fd)
                raise
            finally:
                os.close(slave_fd)
            os.set_blocking(master_fd, False)
            session = AgentSession(
                id=uuid.uuid4().hex,
                agent_id=agent_id,
                agent_name=spec.name,
                command=command,
                workspace=str(cwd),
                process=process,
                master_fd=master_fd,
                started_at=time.time(),
            )
            self.sessions[session.id] = session
            session.reader_task = asyncio.create_task(self._read_output(session))
            return session

    async def _read_output(self, session: AgentSession) -> None:
        import errno
        try:
            while True:
                try:
                    data = os.read(session.master_fd, 8192)
                except BlockingIOError:
                    if session.process.returncode is not None:
                        break
                    await asyncio.sleep(0.035)
                    continue
                except OSError as exc:
                    if exc.errno == errno.EIO:
                        break
                    if session.process.returncode is not None:
                        break
                    await asyncio.sleep(0.05)
                    continue
                if not data:
                    if session.process.returncode is not None:
                        break
                    await asyncio.sleep(0.035)
                    continue
                chunk = data.decode("utf-8", errors="replace")
                session.next_sequence += 1
                item = (session.next_sequence, chunk)
                session.history.append(item)
                if session.output_queue.full():
                    try:
                        session.output_queue.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                session.output_queue.put_nowait(item)
        finally:
            session.finished = True
            try:
                os.close(session.master_fd)
            except OSError:
                pass
            await session.process.wait()

    async def write(self, session_id: str, data: str) -> None:
        session = self.sessions.get(session_id)
        if not session or session.finished or session.process.returncode is not None:
            raise ValueError("A sessão não está mais ativa.")
        if not isinstance(data, str) or len(data) > 8192:
            raise ValueError("Entrada inválida ou muito longa.")
        os.write(session.master_fd, data.encode("utf-8", errors="replace"))

    async def resize(self, session_id: str, columns: int, rows: int) -> None:
        session = self.sessions.get(session_id)
        if not session or session.finished:
            return
        columns = max(40, min(220, int(columns)))
        rows = max(12, min(70, int(rows)))
        fcntl.ioctl(session.master_fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))
        try:
            os.killpg(session.process.pid, signal.SIGWINCH)
        except ProcessLookupError:
            pass

    async def stop(self, session_id: str) -> bool:
        session = self.sessions.get(session_id)
        if not session:
            return False
        if session.process.returncode is None:
            try:
                os.killpg(session.process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(session.process.wait(), timeout=4)
            except asyncio.TimeoutError:
                try:
                    os.killpg(session.process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                await session.process.wait()
        session.finished = True
        if session.reader_task and session.reader_task is not asyncio.current_task():
            try:
                await asyncio.wait_for(session.reader_task, timeout=1)
            except asyncio.TimeoutError:
                session.reader_task.cancel()
        return True

    async def stop_all(self) -> None:
        await asyncio.gather(
            *(self.stop(session_id) for session_id in list(self.sessions)),
            return_exceptions=True,
        )

    def public_sessions(self) -> list[dict[str, Any]]:
        return [
            {
                "id": session.id,
                "agent_id": session.agent_id,
                "agent_name": session.agent_name,
                "workspace": session.workspace,
                "started_at": session.started_at,
                "running": not session.finished and session.process.returncode is None,
            }
            for session in sorted(self.sessions.values(), key=lambda item: item.started_at, reverse=True)
        ]
