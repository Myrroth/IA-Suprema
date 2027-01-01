from __future__ import annotations
import ipaddress
import json
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

APP_CONFIG_DIR = Path.home() / ".config" / "ia-suprema"
APP_DATA_DIR = Path.home() / ".local/share/ia-suprema"
MODEL_DIR = APP_DATA_DIR / "models"
DEFAULT_MODEL = MODEL_DIR / "Qwen3.5-2B-Q4_K_M.gguf"
VISION_PROJECTOR = MODEL_DIR / "mmproj-Qwen3.5-2B-f16.gguf"
DEFAULT_DB = APP_DATA_DIR / "memory.sqlite3"

DEFAULT_TRUSTED_RESEARCH_DOMAINS = (
    "gov.br", "gov", "edu.br", "edu", "int",
    "who.int", "un.org", "reuters.com", "apnews.com", "bbc.com",
    "britannica.com", "docs.python.org", "docs.github.com",
    "developer.android.com", "docs.kernel.org", "kernel.org",
    "kde.org", "freedesktop.org", "mozilla.org", "nist.gov",
)

@dataclass
class Settings:
    model_path: str = str(DEFAULT_MODEL)
    server_binary: str = "llama-server"
    host: str = "127.0.0.1"
    port: int = 12345
    context_size: int = 16384
    threads: int = 6
    memory_limit: str = "4G"
    approved_roots: list[str] = field(default_factory=list)
    trusted_research_domains: list[str] = field(
        default_factory=lambda: list(DEFAULT_TRUSTED_RESEARCH_DOMAINS)
    )
    autonomous_mode: bool = True
    full_home_access: bool = True
    desktop_access_enabled: bool = False
    screen_capture_enabled: bool = False
    desktop_visual_control_enabled: bool = False
    desktop_visual_persistence_requested: bool = False
    desktop_control_autonomous: bool = False
    agent_delegation_autonomous: bool = False
    voice_autostart: bool = True
    voice_autostart_configured: bool = False
    voice_input_device_index: int | None = None

    @classmethod
    def load(cls) -> "Settings":
        APP_CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
        MODEL_DIR.mkdir(parents=True, exist_ok=True)
        path = APP_CONFIG_DIR / "settings.json"
        if not path.exists():
            result = cls()
            result.save()
            return result
        data: dict = {}
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                raise ValueError("A configuração precisa ser um objeto JSON.")
            data = loaded
            allowed = {key: value for key, value in data.items() if key in cls.__dataclass_fields__}
            result = cls(**allowed)
        except (OSError, ValueError, TypeError):
            result = cls()
        try:
            configured_context = int(result.context_size)
            # The original 2K value was the application's initial default,
            # not an intentional user tuning option. Migrate it once to 8K.
            if configured_context in {2048, 8192}:
                configured_context = 16384
            result.context_size = min(32768, max(2048, configured_context))
        except (TypeError, ValueError):
            result.context_size = 16384
        try:
            result.threads = min(8, max(1, int(result.threads)))
        except (TypeError, ValueError):
            result.threads = 6
        result.host, result.port, result.memory_limit = "127.0.0.1", 12345, "4G"
        if not isinstance(result.autonomous_mode, bool):
            result.autonomous_mode = True
        if not isinstance(result.full_home_access, bool):
            result.full_home_access = True
        if not isinstance(result.desktop_access_enabled, bool):
            result.desktop_access_enabled = False
        # XDG portal grants belong to the live D-Bus session. They are never
        # restored from settings after the process exits; a fresh KDE consent
        # dialog is required for every new Luma process.
        screen_session_migrated = (
            data.get("screen_capture_enabled") is not False
            or data.get("desktop_visual_control_enabled") is not False
        )
        result.screen_capture_enabled = False
        result.desktop_visual_control_enabled = False
        if not isinstance(result.desktop_visual_persistence_requested, bool):
            result.desktop_visual_persistence_requested = False
        if not isinstance(result.desktop_control_autonomous, bool):
            result.desktop_control_autonomous = False
        if not result.desktop_access_enabled:
            result.desktop_control_autonomous = False
        if not isinstance(result.agent_delegation_autonomous, bool):
            result.agent_delegation_autonomous = False
        if not isinstance(result.voice_autostart, bool):
            result.voice_autostart = True
        if not isinstance(result.voice_autostart_configured, bool):
            result.voice_autostart_configured = False
        try:
            if result.voice_input_device_index is not None:
                result.voice_input_device_index = max(0, int(result.voice_input_device_index))
        except (TypeError, ValueError):
            result.voice_input_device_index = None
        # Migrate the former opt-in default to hands-free mode once. A later
        # explicit checkbox change sets voice_autostart_configured and is kept.
        voice_migrated = not result.voice_autostart_configured
        if voice_migrated:
            result.voice_autostart = True
            result.voice_autostart_configured = True
        result.approved_roots = result.clean_roots(result.approved_roots)
        raw_trusted_domains = result.trusted_research_domains
        result.trusted_research_domains = cls.clean_trusted_research_domains(
            raw_trusted_domains
        )
        trusted_domains_migrated = (
            "trusted_research_domains" not in data
            or not isinstance(raw_trusted_domains, list)
            or raw_trusted_domains != result.trusted_research_domains
        )
        # Persist safe migrations so every launch uses the same settings.
        autonomy_migrated = "autonomous_mode" not in data or "full_home_access" not in data
        desktop_access_migrated = "desktop_access_enabled" not in data
        screen_capture_migrated = "screen_capture_enabled" not in data
        visual_control_migrated = "desktop_visual_control_enabled" not in data
        desktop_persistence_migrated = (
            "desktop_visual_persistence_requested" not in data
            or not isinstance(data.get("desktop_visual_persistence_requested"), bool)
        )
        desktop_control_migrated = (
            "desktop_control_autonomous" in data
            and (
                not isinstance(data.get("desktop_control_autonomous"), bool)
                or (
                    data.get("desktop_control_autonomous") is True
                    and data.get("desktop_access_enabled") is not True
                )
            )
        )
        agent_delegation_migrated = (
            "agent_delegation_autonomous" in data
            and not isinstance(data.get("agent_delegation_autonomous"), bool)
        )
        if (
            result.context_size != data.get("context_size", 2048)
            or voice_migrated or autonomy_migrated or desktop_access_migrated
            or desktop_control_migrated or agent_delegation_migrated
            or screen_capture_migrated or visual_control_migrated
            or desktop_persistence_migrated or screen_session_migrated
            or trusted_domains_migrated
        ):
            result.save()
        return result


    @staticmethod
    def clean_trusted_research_domains(domains: list[str]) -> list[str]:
        """Accept explicit host/domain entries, not URLs, paths, wildcards or IPs."""
        if not isinstance(domains, list):
            return []
        cleaned: list[str] = []
        for item in domains[:100]:
            if not isinstance(item, str):
                continue
            domain = item.strip().casefold().rstrip(".")
            if not domain or "://" in domain or "/" in domain or "*" in domain:
                continue
            try:
                ipaddress.ip_address(domain)
                continue
            except ValueError:
                pass
            if domain not in {"gov", "edu", "int"} and not re.fullmatch(
                r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}",
                domain,
            ):
                continue
            if domain not in cleaned:
                cleaned.append(domain)
        return cleaned

    @staticmethod
    def clean_roots(roots: list[str]) -> list[str]:
        if not isinstance(roots, list):
            return []
        cleaned = []
        for item in roots:
            try:
                candidate = Path(os.path.expanduser(str(item))).resolve(strict=True)
                if candidate.is_dir() and str(candidate) not in cleaned:
                    cleaned.append(str(candidate))
            except (OSError, RuntimeError):
                continue
        return cleaned

    def add_root(self, root: str) -> bool:
        candidate = Path(os.path.expanduser(root)).resolve(strict=True)
        if not candidate.is_dir():
            raise ValueError("A pasta selecionada não é um diretório.")
        if str(candidate) in self.approved_roots:
            return False
        self.approved_roots.append(str(candidate))
        self.save()
        return True

    def remove_root(self, root: str) -> bool:
        """Revoga acesso a uma pasta e salva imediatamente a configuração."""
        candidate = Path(os.path.expanduser(root)).resolve(strict=False)
        retained = []
        removed = False
        for item in self.approved_roots:
            existing = Path(item).resolve(strict=False)
            if existing == candidate:
                removed = True
            else:
                retained.append(str(existing))
        if removed:
            self.approved_roots = retained
            self.save()
        return removed

    def save(self) -> None:
        APP_CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        temporary = APP_CONFIG_DIR / "settings.json.tmp"
        temporary.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(APP_CONFIG_DIR / "settings.json")
