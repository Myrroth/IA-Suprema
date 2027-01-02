from __future__ import annotations
import fcntl
import json
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from .config import APP_DATA_DIR, VISION_PROJECTOR, Settings

class LocalModelRuntime:
    """Gerencia llama-server local; nunca expõe a API na rede."""
    def __init__(self, settings: Settings, *, attach_existing: bool = False):
        self.settings = settings
        self.process: subprocess.Popen[bytes] | None = None
        self.log_handle = None
        self.base_url = f"http://127.0.0.1:{settings.port}"
        self.attach_existing = bool(attach_existing)
        self._attached_to_external = False
        self.reasoning_supported = False
        # True only when this process launched llama-server with the visual projector.
        self.vision_enabled = False

    def start(self, startup_timeout: int = 180) -> None:
        if self.process and self.process.poll() is None and self.ready():
            return
        APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
        lock_path = APP_DATA_DIR / "llama-server.start.lock"
        # Serialize startup across the desktop and web processes. A second
        # caller waits for the first model to become healthy, then attaches.
        with lock_path.open("a+b") as startup_lock:
            fcntl.flock(startup_lock.fileno(), fcntl.LOCK_EX)
            if self.process and self.process.poll() is None and self.ready():
                return
            # Reuse an already healthy model without requiring the launcher
            # binary to be installed in this process environment.
            if self.attach_existing and self.ready():
                self._attached_to_external = True
                binary = shutil.which(self.settings.server_binary)
                self.reasoning_supported = (
                    self._supports_bounded_reasoning(binary) if binary else False
                )
                return
            binary = shutil.which(self.settings.server_binary)
            if not binary:
                raise RuntimeError("llama-server não encontrado. Execute bash scripts/install_arch.sh.")
            self.reasoning_supported = self._supports_bounded_reasoning(binary)
            self._attached_to_external = False
            model = Path(self.settings.model_path).expanduser()
            if not model.is_file():
                raise RuntimeError(f"Modelo não encontrado: {model}. Execute scripts/download_model.py.")
            log_path = APP_DATA_DIR / "llama-server.log"
            self.log_handle = log_path.open("ab")
            args = [
                binary, "--model", str(model), "--host", "127.0.0.1",
                "--port", str(self.settings.port), "--ctx-size", str(self.settings.context_size),
                "--threads", str(self.settings.threads),
                "--threads-batch", str(min(4, self.settings.threads)),
                "--parallel", "1", "--n-gpu-layers", "0",
                "--batch-size", "256", "--ubatch-size", "64",
                "--cache-type-k", "q8_0", "--cache-type-v", "q8_0",
            ]
            if self.reasoning_supported:
                # Qwen3.5-2B defaults to non-thinking mode. Enabling reasoning here
                # lets each request apply its own bounded thinking token budget.
                args.extend(["--reasoning", "on"])
            # The visual projector is optional. When installed, llama.cpp enables
            # image input while keeping the encoder on CPU on this CPU-first setup.
            self.vision_enabled = VISION_PROJECTOR.is_file()
            if self.vision_enabled:
                args.extend(["--mmproj", str(VISION_PROJECTOR), "--no-mmproj-offload"])
            self.process = subprocess.Popen(
                args, stdin=subprocess.DEVNULL, stdout=self.log_handle,
                stderr=subprocess.STDOUT, close_fds=True,
            )
            deadline = time.monotonic() + startup_timeout
            while time.monotonic() < deadline:
                if self.process.poll() is not None:
                    raise RuntimeError(f"llama-server encerrou. Consulte {log_path}.")
                if self.ready():
                    return
                time.sleep(1)
            self.stop()
            raise RuntimeError(f"Tempo limite ao carregar o modelo. Consulte {log_path}.")

    @staticmethod
    def _supports_bounded_reasoning(binary: str) -> bool:
        """Detect llama.cpp builds with reasoning controls before enabling Qwen thinking."""
        try:
            result = subprocess.run(
                [binary, "--help"], capture_output=True, text=True,
                timeout=8, check=False,
            )
        except (OSError, subprocess.SubprocessError, TypeError):
            # Test doubles and restricted containers may not support the
            # subprocess context-manager protocol; keep reasoning disabled.
            return False
        help_text = (result.stdout or "") + "\n" + (result.stderr or "")
        return "--reasoning" in help_text and "--reasoning-budget" in help_text

    def ready(self) -> bool:
        """Return whether llama-server's loaded-model health endpoint is ready."""
        try:
            request = urllib.request.Request(f"{self.base_url}/health", method="GET")
            with urllib.request.urlopen(request, timeout=2) as response:
                return response.status == 200
        except (OSError, urllib.error.URLError):
            return False

    def _models_api_ready(self) -> bool:
        """Ensure the local API actually announces a loaded model, not only an open port."""
        try:
            request = urllib.request.Request(f"{self.base_url}/v1/models", method="GET")
            with urllib.request.urlopen(request, timeout=2) as response:
                data = json.loads(response.read().decode("utf-8"))
            models = data.get("data") or data.get("models") or []
            return isinstance(models, list) and any(
                isinstance(item, dict)
                and any(str(item.get(key) or "").strip() for key in ("id", "name", "model"))
                for item in models
            )
        except (OSError, ValueError, TypeError, urllib.error.URLError):
            return False

    def readiness(self) -> dict[str, Any]:
        """Read-only readiness for the local model and its safe on-demand startup path."""
        health_reachable = self.ready()
        online = health_reachable and self._models_api_ready()
        binary_available = bool(shutil.which(self.settings.server_binary))
        try:
            model_available = Path(self.settings.model_path).expanduser().is_file()
        except OSError:
            model_available = False
        # Do not claim it is safe to launch another server when an unknown or
        # unhealthy process already owns the configured port.
        can_start = not health_reachable and binary_available and model_available
        available = online or can_start
        if online:
            reason = "API local ativa; um modelo está anunciado em /v1/models."
            state = "online"
        elif health_reachable:
            reason = (
                "A porta do servidor responde, mas /v1/models não anuncia um modelo válido. "
                "A Luma não iniciará outro processo sobre uma porta já ocupada."
            )
            state = "unhealthy"
        elif can_start:
            reason = (
                "API local inativa; llama-server e arquivo GGUF estão disponíveis. "
                "O Autopiloto iniciará o modelo automaticamente quando a execução começar."
            )
            state = "stopped_startable"
        else:
            missing = []
            if not binary_available:
                missing.append("llama-server não encontrado no PATH")
            if not model_available:
                missing.append("arquivo do modelo GGUF não encontrado")
            reason = "Não é possível iniciar o modelo local: " + "; ".join(missing or ["requisito desconhecido"]) + "."
            state = "unavailable"
        return {
            "state": state,
            "endpoint": self.base_url,
            "online": online,
            "health_reachable": health_reachable,
            "server_binary_available": binary_available,
            "model_file_available": model_available,
            "can_start": can_start,
            "available": available,
            "will_start_on_demand": can_start,
            "reason": reason,
        }

    def chat(
        self,
        messages: list[dict[str, Any]],
        response_format: dict[str, Any] | None = None,
        *,
        thinking_budget_tokens: int = 0,
        response_tokens: int = 2200,
    ) -> str:
        """Generate a response with a bounded, per-request reasoning budget."""
        if isinstance(thinking_budget_tokens, bool) or not isinstance(thinking_budget_tokens, int):
            raise ValueError("thinking_budget_tokens precisa ser um inteiro.")
        if not 0 <= thinking_budget_tokens <= 2048:
            raise ValueError("thinking_budget_tokens precisa ficar entre 0 e 2048.")

        if isinstance(response_tokens, bool) or not isinstance(response_tokens, int):
            raise ValueError("response_tokens precisa ser um inteiro.")
        if not 256 <= response_tokens <= 4096:
            raise ValueError("response_tokens precisa ficar entre 256 e 4096.")

        # Reasoning and the visible answer both consume the generation budget.
        # Reserve a substantial answer space even for ordinary questions; long
        # requests receive a larger, still bounded output allowance.
        max_tokens = min(6144, thinking_budget_tokens + response_tokens)
        payload = {
            "model": "local",
            "messages": messages,
            "temperature": 0.6 if thinking_budget_tokens else 0.25,
            "top_p": 0.95,
            "top_k": 20,
            "presence_penalty": 0.0,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if self.reasoning_supported:
            payload["thinking_budget_tokens"] = thinking_budget_tokens
        else:
            # Compatibility path for older llama.cpp builds. Their request
            # templates do not expose a reliable per-request token budget.
            payload["chat_template_kwargs"] = {
                "enable_thinking": thinking_budget_tokens > 0
            }
        if response_format is not None:
            payload["response_format"] = response_format
        request = urllib.request.Request(
            f"{self.base_url}/v1/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                data: dict[str, Any] = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                detail = exc.read().decode("utf-8", errors="replace").strip()
            except OSError:
                detail = ""
            if len(detail) > 2400:
                detail = detail[:2400] + "…"
            suffix = f": {detail}" if detail else ""
            raise RuntimeError(
                f"llama-server rejeitou a requisição (HTTP {exc.code}){suffix}"
            ) from exc
        except (OSError, ValueError, urllib.error.URLError) as exc:
            raise RuntimeError(f"Falha ao conversar com o modelo local: {exc}") from exc
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError("Resposta inesperada do servidor local.") from exc
        if isinstance(content, list):
            content = "".join(item.get("text", "") for item in content if isinstance(item, dict))
        if not isinstance(content, str) or not content.strip():
            raise RuntimeError("O modelo retornou uma resposta vazia.")
        return content.strip()

    def stop(self) -> None:
        if self._attached_to_external:
            # This instance did not start the shared model; it must not kill a
            # process that may still be serving the other Luma interface.
            self._attached_to_external = False
            return
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=3)
        self.process = None
        self.vision_enabled = False
        if self.log_handle:
            self.log_handle.close()
            self.log_handle = None
