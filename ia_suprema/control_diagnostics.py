from __future__ import annotations

"""Read-only preflight for physical desktop and Android control integrations.

This module checks local prerequisites and companion heartbeats only. It never
opens an XDG portal session, requests KDE consent, reads an accessibility tree,
captures the screen, or sends an Android command.
"""

import importlib.util
import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

from .config import APP_CONFIG_DIR


def _configured_permissions(path: Path) -> dict[str, bool]:
    defaults = {
        "desktop_access_enabled": False,
    }
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return defaults
    if not isinstance(value, dict):
        return defaults
    for key in defaults:
        if isinstance(value.get(key), bool):
            defaults[key] = value[key]
    return defaults


def _module_available(
    name: str, finder: Callable[[str], Any] = importlib.util.find_spec
) -> bool:
    try:
        return finder(name) is not None
    except (ImportError, ValueError, AttributeError):
        return False


def _command_available(name: str, finder: Callable[[str], str | None]) -> bool:
    try:
        return bool(finder(name))
    except (OSError, TypeError):
        return False


def _bus_name_owned(
    service: str,
    *,
    command_runner: Callable[..., Any],
    busctl_available: bool,
) -> bool:
    if not busctl_available:
        return False
    try:
        result = command_runner(
            ["busctl", "--user", "status", service],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
    except (OSError, subprocess.SubprocessError, TypeError):
        return False
    return getattr(result, "returncode", 1) == 0


def _gstreamer_element_available(
    element: str,
    *,
    command_runner: Callable[..., Any],
    gst_inspect_available: bool,
) -> bool:
    if not gst_inspect_available:
        return False
    try:
        result = command_runner(
            ["gst-inspect-1.0", element],
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
        )
    except (OSError, subprocess.SubprocessError, TypeError):
        return False
    return getattr(result, "returncode", 1) == 0


def _android_readiness(mobile_store: Any | None, now: float) -> dict[str, Any]:
    if mobile_store is None or not callable(getattr(mobile_store, "device_status", None)):
        return {
            "paired_device_count": 0,
            "connected_device_count": 0,
            "command_bridge_ready": False,
            "accessibility_actions_ready": False,
            "notification_actions_ready": False,
            "devices": [],
            "physical_command_tested": False,
            "reason": "O armazenamento do companion Android não está conectado a este serviço.",
        }
    try:
        status = mobile_store.device_status()
    except Exception as exc:
        return {
            "paired_device_count": 0,
            "connected_device_count": 0,
            "command_bridge_ready": False,
            "accessibility_actions_ready": False,
            "notification_actions_ready": False,
            "devices": [],
            "physical_command_tested": False,
            "reason": f"Não foi possível consultar o estado do companion ({type(exc).__name__}).",
        }

    raw_devices = status.get("devices", []) if isinstance(status, dict) else []
    if not isinstance(raw_devices, list):
        raw_devices = []
    paired = [item for item in raw_devices if isinstance(item, dict) and not item.get("revoked")]
    connected = [item for item in paired if item.get("connected") is True]
    summaries = []
    for item in paired[:8]:
        capabilities = item.get("capabilities")
        capabilities = capabilities if isinstance(capabilities, dict) else {}
        try:
            age = max(0, int(now - float(item.get("last_seen") or 0)))
        except (TypeError, ValueError, OverflowError):
            age = None
        summaries.append({
            "connected": item.get("connected") is True,
            "foreground_service_active": capabilities.get("foreground_service_active") is True,
            "accessibility_enabled": capabilities.get("accessibility_enabled") is True,
            "notification_listener_enabled": capabilities.get("notification_listener_enabled") is True,
            "last_seen_age_seconds": age,
        })

    accessibility_ready = any(
        (item.get("capabilities") or {}).get("accessibility_enabled") is True
        for item in connected
        if isinstance(item.get("capabilities"), dict)
    )
    notifications_ready = any(
        (item.get("capabilities") or {}).get("notification_listener_enabled") is True
        for item in connected
        if isinstance(item.get("capabilities"), dict)
    )
    connected_count = len(connected)
    return {
        "paired_device_count": len(paired),
        "connected_device_count": connected_count,
        "command_bridge_ready": connected_count > 0,
        "accessibility_actions_ready": accessibility_ready,
        "notification_actions_ready": notifications_ready,
        "devices": summaries,
        "physical_command_tested": False,
        "reason": (
            "Heartbeat recente recebido; nenhum comando foi enviado."
            if connected_count else
            "Nenhum companion Android possui heartbeat recente e serviço em primeiro plano ativo."
        ),
    }


def collect_control_readiness(
    mobile_store: Any | None,
    *,
    settings_path: str | Path | None = None,
    environ: dict[str, str] | None = None,
    executable_finder: Callable[[str], str | None] = shutil.which,
    module_finder: Callable[[str], Any] = importlib.util.find_spec,
    command_runner: Callable[..., Any] = subprocess.run,
    now: float | None = None,
) -> dict[str, Any]:
    """Return readiness prerequisites without initiating any physical control action."""
    env = dict(os.environ if environ is None else environ)
    config_path = Path(settings_path) if settings_path is not None else APP_CONFIG_DIR / "settings.json"
    permissions = _configured_permissions(config_path)

    session_type = str(env.get("XDG_SESSION_TYPE", "")).casefold()
    wayland_session = (
        session_type == "wayland"
        and bool(env.get("WAYLAND_DISPLAY"))
        and bool(env.get("XDG_RUNTIME_DIR"))
    )
    dbus_session = bool(env.get("DBUS_SESSION_BUS_ADDRESS") or env.get("XDG_RUNTIME_DIR"))

    busctl_available = _command_available("busctl", executable_finder)
    portal_service = _bus_name_owned(
        "org.freedesktop.portal.Desktop",
        command_runner=command_runner,
        busctl_available=busctl_available,
    )
    accessibility_bus = _bus_name_owned(
        "org.a11y.Bus",
        command_runner=command_runner,
        busctl_available=busctl_available,
    )
    dbus_next = _module_available("dbus_next", module_finder)
    pyatspi = _module_available("pyatspi", module_finder)

    gst_launch = _command_available("gst-launch-1.0", executable_finder)
    gst_inspect = _command_available("gst-inspect-1.0", executable_finder)
    pipewire_source = _gstreamer_element_available(
        "pipewiresrc", command_runner=command_runner,
        gst_inspect_available=gst_inspect,
    )
    jpeg_encoder = _gstreamer_element_available(
        "jpegenc", command_runner=command_runner,
        gst_inspect_available=gst_inspect,
    )

    atspi_prerequisites = pyatspi and accessibility_bus and dbus_session
    accessibility_opt_in = permissions["desktop_access_enabled"]
    accessibility_ready = bool(atspi_prerequisites and accessibility_opt_in)

    visual_components = {
        "wayland_session": wayland_session,
        "user_dbus_session": dbus_session,
        "portal_service": portal_service,
        "dbus_next": dbus_next,
        "gstreamer_launcher": gst_launch,
        "gstreamer_pipewiresrc": pipewire_source,
        "gstreamer_jpegenc": jpeg_encoder,
    }
    visual_prerequisites = all(visual_components.values())
    visual_blockers = [
        key for key, available in visual_components.items() if not available
    ]
    if not visual_prerequisites:
        visual_reason = "Pré-requisitos ausentes: " + ", ".join(visual_blockers) + "."
    else:
        visual_reason = (
            "Pré-requisitos presentes. Ainda é necessário iniciar uma sessão pelo portal "
            "e aceitar o diálogo de consentimento do KDE."
        )

    if accessibility_ready:
        accessibility_reason = (
            "Dependências e opção de acesso AT-SPI habilitada. A árvore real não foi consultada."
        )
    elif not accessibility_opt_in:
        accessibility_reason = "A inspeção AT-SPI está desativada; habilite-a explicitamente na Luma."
    elif not pyatspi or not accessibility_bus or not dbus_session:
        missing = []
        if not pyatspi:
            missing.append("python-atspi")
        if not accessibility_bus:
            missing.append("serviço org.a11y.Bus")
        if not dbus_session:
            missing.append("sessão D-Bus")
        accessibility_reason = "Pré-requisitos ausentes: " + ", ".join(missing) + "."
    else:
        accessibility_reason = "A inspeção AT-SPI está pronta para ser testada sob demanda."

    timestamp = time.time() if now is None else float(now)
    android = _android_readiness(mobile_store, timestamp)
    return {
        "mode": "read_only_preflight",
        "physical_actions_executed": False,
        "desktop": {
            "session_type": "wayland" if wayland_session else (
                session_type or "não detectada"
            ),
            "accessibility": {
                "opt_in_enabled": accessibility_opt_in,
                "python_atspi_available": pyatspi,
                "accessibility_bus_available": accessibility_bus,
                "session_bus_available": dbus_session,
                "prerequisites_ready": bool(atspi_prerequisites),
                "ready_for_opt_in_inspection": accessibility_ready,
                "live_accessibility_tree_tested": False,
                "reason": accessibility_reason,
            },
            "visual_portal": {
                "prerequisites_ready": visual_prerequisites,
                "live_session_authorized": False,
                "fresh_kde_consent_required": True,
                "components": visual_components,
                "blockers": visual_blockers,
                "reason": visual_reason,
            },
        },
        "android": android,
        "interpretation": (
            "Prontidão de dependências e heartbeat não comprova que uma ação física "
            "foi executada. Testes de portal, AT-SPI e comandos Android devem ser feitos "
            "separadamente, com autorização explícita."
        ),
    }
