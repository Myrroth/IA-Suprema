"""Read-only inspection of the desktop's AT-SPI accessibility tree.

This module deliberately reads control metadata only. It never calls AT-SPI Text
interfaces, queries editable values, captures pixels, or sends input events.
"""
from __future__ import annotations

from typing import Any

MAX_ACCESSIBLE_NODES = 120
MAX_ACCESSIBLE_DEPTH = 6
MAX_CHILDREN_PER_NODE = 32
MAX_OUTPUT_CHARS = 6500

_SENSITIVE_ROLE_MARKERS = (
    "password", "text", "entry", "editable", "combo box",
    "spin button", "slider", "list item", "table cell", "tree item",
    "static", "paragraph", "heading", "label",
)
_STATE_MARKERS = (
    ("STATE_SHOWING", "visível"),
    ("STATE_FOCUSED", "com foco"),
    ("STATE_SENSITIVE", "habilitado"),
)


def _clean_label(value: Any, limit: int = 100) -> str:
    if value is None:
        return ""
    return " ".join(str(value).replace("\x00", " ").split())[:limit]


def _state_contains(state_set: Any, state: Any) -> bool:
    if state is None or state_set is None:
        return False
    contains = getattr(state_set, "contains", None)
    try:
        return bool(contains(state)) if callable(contains) else state in state_set
    except Exception:
        return False


def _role_name(accessible: Any) -> str:
    try:
        return _clean_label(accessible.getRoleName(), 48) or "elemento"
    except Exception:
        return "elemento"


def _accessible_name(accessible: Any, role: str) -> str:
    normalized_role = role.casefold()
    if any(marker in normalized_role for marker in _SENSITIVE_ROLE_MARKERS):
        return "[conteúdo omitido]"
    try:
        return _clean_label(accessible.getName())
    except Exception:
        return ""


def _state_labels(accessible: Any, module: Any) -> list[str]:
    try:
        state_set = accessible.getState()
    except Exception:
        return []
    labels = []
    for constant_name, label in _STATE_MARKERS:
        constant = getattr(module, constant_name, None)
        if _state_contains(state_set, constant):
            labels.append(label)
    return labels


def inspect_accessible_desktop(
    accessibility_module: Any | None = None,
    *,
    max_nodes: int = MAX_ACCESSIBLE_NODES,
    max_depth: int = MAX_ACCESSIBLE_DEPTH,
) -> str:
    """Return a bounded, privacy-conscious summary of the exported AT-SPI tree."""
    if accessibility_module is None:
        try:
            import pyatspi as accessibility_module
        except ImportError as exc:
            raise RuntimeError(
                "O leitor AT-SPI não está instalado. No CachyOS/Arch, execute "
                "'sudo pacman -S --needed at-spi2-core python-atspi'."
            ) from exc

    node_limit = max(1, min(int(max_nodes), 250))
    depth_limit = max(1, min(int(max_depth), 8))
    try:
        desktop = accessibility_module.Registry.getDesktop(0)
        child_count = int(desktop.getChildCount())
    except Exception as exc:
        raise RuntimeError(
            "Não consegui acessar a árvore AT-SPI do desktop. Verifique a sessão D-Bus "
            "e se o serviço de acessibilidade está ativo."
        ) from exc

    if child_count <= 0:
        return (
            "A árvore AT-SPI do desktop não apresentou janelas ou aplicativos acessíveis. "
            "Isso não significa que a tela esteja vazia: alguns aplicativos não exportam "
            "elementos de acessibilidade."
        )

    lines = [
        "MAPA DE ACESSIBILIDADE DO DESKTOP (somente leitura)",
        "Campos de texto, senhas e valores editáveis não foram lidos.",
    ]
    stack: list[tuple[Any, int]] = []
    initial_count = min(child_count, MAX_CHILDREN_PER_NODE)
    for index in range(initial_count - 1, -1, -1):
        try:
            stack.append((desktop.getChildAtIndex(index), 0))
        except Exception:
            continue

    visited = 0
    truncated = child_count > initial_count
    while stack and visited < node_limit:
        accessible, depth = stack.pop()
        visited += 1
        role = _role_name(accessible)
        name = _accessible_name(accessible, role)
        states = _state_labels(accessible, accessibility_module)
        suffix = f" [{', '.join(states)}]" if states else ""
        label = f": {name}" if name else ""
        lines.append(f"{'  ' * depth}- {role}{label}{suffix}")

        if depth >= depth_limit:
            try:
                if int(accessible.getChildCount()) > 0:
                    truncated = True
            except Exception:
                pass
            continue

        try:
            count = int(accessible.getChildCount())
        except Exception:
            continue
        if count > MAX_CHILDREN_PER_NODE:
            truncated = True
        for index in range(min(count, MAX_CHILDREN_PER_NODE) - 1, -1, -1):
            try:
                child = accessible.getChildAtIndex(index)
                stack.append((child, depth + 1))
            except Exception:
                continue

    if stack:
        truncated = True
    if truncated:
        lines.append("… árvore reduzida para manter a consulta rápida e compacta.")

    result = "\n".join(lines)
    if len(result) > MAX_OUTPUT_CHARS:
        result = result[:MAX_OUTPUT_CHARS].rstrip() + "\n… saída limitada."
    return result



def inspect_accessible_window(
    window_name: str,
    accessibility_module: Any | None = None,
    *,
    max_nodes: int = MAX_ACCESSIBLE_NODES,
    max_depth: int = MAX_ACCESSIBLE_DEPTH,
) -> str:
    """Inspect one exact AT-SPI window, exposing only bounded, privacy-safe metadata."""
    if not isinstance(window_name, str):
        raise RuntimeError("O nome da janela deve ser um texto.")
    window_name = _clean_label(window_name, 101)
    if not window_name or len(window_name) > 100:
        raise RuntimeError("Informe o nome exato da janela com até 100 caracteres.")

    if accessibility_module is None:
        try:
            import pyatspi as accessibility_module
        except ImportError as exc:
            raise RuntimeError(
                "O leitor AT-SPI não está instalado. No CachyOS/Arch, execute "
                "'sudo pacman -S --needed at-spi2-core python-atspi'."
            ) from exc

    node_limit = max(1, min(int(max_nodes), MAX_ACCESSIBLE_NODES, 250))
    depth_limit = max(1, min(int(max_depth), MAX_ACCESSIBLE_DEPTH, 8))
    try:
        desktop = accessibility_module.Registry.getDesktop(0)
    except Exception as exc:
        raise RuntimeError("Não consegui acessar a árvore AT-SPI do desktop.") from exc

    # Resolve a unique top-level window before inspecting its descendants.
    # Truncation at this stage is ambiguous and therefore fails closed.
    stack = [(desktop, 0)]
    frame_matches: list[Any] = []
    application_matches: list[Any] = []
    visited = 0
    truncated = False
    while stack and visited < 250:
        accessible, depth = stack.pop()
        visited += 1
        role = _role_name(accessible).casefold()
        try:
            name = _clean_label(accessible.getName(), 100)
        except Exception:
            name = ""
        if "frame" in role or "window" in role:
            if name.casefold() == window_name.casefold():
                frame_matches.append(accessible)
            # Top-level frame children are controls/content, not other desktop windows.
            # Inspect them only after the exact window has been selected.
            continue
        if name.casefold() == window_name.casefold() and "application" in role:
            application_matches.append(accessible)

        if depth >= 8:
            try:
                truncated = truncated or int(accessible.getChildCount()) > 0
            except Exception:
                pass
            continue
        try:
            count = max(0, int(accessible.getChildCount()))
        except Exception:
            continue
        if count > MAX_CHILDREN_PER_NODE:
            truncated = True
        for index in range(min(count, MAX_CHILDREN_PER_NODE) - 1, -1, -1):
            try:
                stack.append((accessible.getChildAtIndex(index), depth + 1))
            except Exception:
                continue

    if stack or truncated:
        raise RuntimeError(
            "A árvore geral está truncada; não é possível garantir que o nome identifique "
            "uma única janela. Nenhum conteúdo foi inspecionado."
        )
    matches = frame_matches or application_matches
    if not matches:
        raise RuntimeError(
            f"Não encontrei uma janela acessível chamada '{window_name}'. "
            "Use inspect_desktop para consultar os títulos disponíveis."
        )
    if len(matches) != 1:
        raise RuntimeError(
            f"Há {len(matches)} janelas chamadas '{window_name}'. "
            "A inspeção foi cancelada por ambiguidade."
        )
    window = matches[0]

    def safe_actions(item: Any, role: str) -> list[str]:
        normalized = role.casefold()
        if any(marker in normalized for marker in (
            "password", "secure", "entry", "text", "editable",
            "combo box", "spin button", "slider",
        )):
            return ["set_text"] if any(marker in normalized for marker in (
                "entry", "text", "editable", "combo box",
            )) and "password" not in normalized and "secure" not in normalized else []

        safe = []
        if any(marker in normalized for marker in (
            "button", "menu item", "check box", "radio button", "link", "tab",
        )):
            try:
                interface = item.queryAction()
                names = []
                for index in range(min(max(0, int(interface.nActions)), 32)):
                    names.append(str(interface.getName(index)).strip().casefold())
                candidates = [
                    name for name in names
                    if any(word in name for word in ("click", "press", "activate", "open"))
                ]
                if len(candidates) == 1:
                    safe.append("activate")
            except Exception:
                pass

        if "frame" in normalized or "window" in normalized:
            try:
                interface = item.queryAction()
                names = [
                    str(interface.getName(index)).strip().casefold().replace("_", " ")
                    for index in range(min(max(0, int(interface.nActions)), 32))
                ]
                for action, aliases in (
                    ("minimize", {"minimize", "iconify"}),
                    ("maximize", {"maximize"}),
                    ("restore", {"restore", "unminimize", "unmaximize"}),
                    ("close", {"close"}),
                ):
                    if sum(1 for name in names if name in aliases) == 1:
                        safe.append(action)
            except Exception:
                pass
        return safe

    lines = [
        f"JANELA: {window_name}",
        "INSPEÇÃO CONTEXTUAL AT-SPI — somente metadados.",
        "Valores digitados, texto de páginas, senhas, conteúdo de campos e texto estático foram omitidos.",
        "As ações listadas são somente as operações seguras que a interface AT-SPI expõe neste momento.",
    ]
    visited = 0
    truncated = False
    stack = [(window, 0)]
    while stack and visited < node_limit:
        accessible, depth = stack.pop()
        visited += 1
        role = _role_name(accessible)
        name = _accessible_name(accessible, role)
        states = _state_labels(accessible, accessibility_module)
        actions = safe_actions(accessible, role)
        suffixes = []
        if states:
            suffixes.append(", ".join(states))
        if actions:
            suffixes.append("ações: " + ", ".join(actions))
        suffix = f" [{'; '.join(suffixes)}]" if suffixes else ""
        label = f": {name}" if name else ""
        lines.append(f"{'  ' * depth}- {role}{label}{suffix}")

        if depth >= depth_limit:
            try:
                if int(accessible.getChildCount()) > 0:
                    truncated = True
            except Exception:
                pass
            continue
        try:
            count = max(0, int(accessible.getChildCount()))
        except Exception:
            continue
        if count > MAX_CHILDREN_PER_NODE:
            truncated = True
        for index in range(min(count, MAX_CHILDREN_PER_NODE) - 1, -1, -1):
            try:
                stack.append((accessible.getChildAtIndex(index), depth + 1))
            except Exception:
                continue

    if stack:
        truncated = True
    if truncated:
        lines.append("… inspeção reduzida pelos limites de profundidade/tamanho.")
    result = "\\n".join(lines)
    if len(result) > MAX_OUTPUT_CHARS:
        result = result[:MAX_OUTPUT_CHARS].rstrip() + "\\n… saída limitada."
    return result


def control_accessible_desktop(
    window_name: str,
    control_name: str,
    action: str,
    text: str = "",
    accessibility_module: Any | None = None,
) -> str:
    """Activate one named accessible control or set text in a non-password field."""
    window_name = _clean_label(window_name, 100)
    control_name = _clean_label(control_name, 100)
    if not window_name or not control_name:
        raise RuntimeError("Informe o nome exato da janela e do controle.")
    if action not in {"activate", "set_text"}:
        raise RuntimeError("Ação de desktop não permitida. Use activate ou set_text.")
    if action == "set_text":
        if not isinstance(text, str) or len(text) > 4000 or "\x00" in text:
            raise RuntimeError("O texto pode ter até 4.000 caracteres e não pode conter NUL.")
    elif text:
        raise RuntimeError("A ação activate não aceita o argumento text.")

    if accessibility_module is None:
        try:
            import pyatspi as accessibility_module
        except ImportError as exc:
            raise RuntimeError(
                "O leitor AT-SPI não está instalado. No CachyOS/Arch, execute "
                "'sudo pacman -S --needed at-spi2-core python-atspi'."
            ) from exc
    try:
        desktop = accessibility_module.Registry.getDesktop(0)
    except Exception as exc:
        raise RuntimeError("Não consegui acessar a árvore de acessibilidade AT-SPI.") from exc

    def name_of(item: Any) -> str:
        try:
            return _clean_label(item.getName(), 100)
        except Exception:
            return ""

    truncated = False

    def bounded_children(item: Any) -> list[Any]:
        nonlocal truncated
        try:
            count = max(0, int(item.getChildCount()))
        except Exception:
            return []
        if count > 32:
            truncated = True
        found = []
        for index in range(min(count, 32)):
            try:
                found.append(item.getChildAtIndex(index))
            except Exception:
                continue
        return found

    stack = [(desktop, 0)]
    frame_matches = []
    application_matches = []
    visited = 0
    while stack and visited < 250:
        item, depth = stack.pop()
        visited += 1
        role = _role_name(item).casefold()
        if name_of(item).casefold() == window_name.casefold():
            if "frame" in role or "window" in role:
                frame_matches.append(item)
            elif "application" in role:
                application_matches.append(item)
        if depth < 8:
            stack.extend((child, depth + 1) for child in bounded_children(item))
    if stack or truncated:
        raise RuntimeError("A árvore AT-SPI é grande demais para garantir um alvo único; nenhuma ação foi executada.")
    window_matches = frame_matches or application_matches
    if not window_matches:
        raise RuntimeError(
            f"Não encontrei uma janela acessível chamada '{window_name}'. "
            "Use inspect_desktop para conferir os nomes exportados."
        )
    if len(window_matches) > 1:
        raise RuntimeError(
            f"Há várias janelas chamadas '{window_name}'. A ação foi cancelada por ambiguidade."
        )
    window = window_matches[0]

    matches = []
    stack = [(window, 0)]
    visited = 0
    truncated = False
    while stack and visited < 250:
        item, depth = stack.pop()
        visited += 1
        if item is not window and name_of(item).casefold() == control_name.casefold():
            matches.append(item)
        if depth < 8:
            stack.extend((child, depth + 1) for child in bounded_children(item))
    if stack or truncated:
        raise RuntimeError("A árvore de controles excede o limite seguro; nenhuma ação foi executada.")
    if not matches:
        raise RuntimeError(
            f"Não encontrei o controle '{control_name}' na janela '{window_name}'."
        )
    if len(matches) > 1:
        raise RuntimeError(
            f"Há {len(matches)} controles chamados '{control_name}'. "
            "A ação foi cancelada por ambiguidade."
        )

    target = matches[0]
    role = _role_name(target).casefold()
    if "password" in role or "secure" in role:
        raise RuntimeError("Campos de senha ou controles seguros nunca podem ser manipulados.")

    if action == "activate":
        if not any(marker in role for marker in (
            "button", "menu item", "check box", "radio button", "link", "tab",
        )):
            raise RuntimeError(
                f"O controle '{control_name}' não é um botão, item de menu, link ou opção ativável."
            )
        try:
            interface = target.queryAction()
            count = int(interface.nActions)
            candidates = []
            for index in range(count):
                action_name = str(interface.getName(index)).casefold()
                if any(word in action_name for word in ("click", "press", "activate", "open")):
                    candidates.append(index)
            if len(candidates) != 1:
                raise RuntimeError("O controle não expõe uma ação de ativação única.")
            if not interface.doAction(candidates[0]):
                raise RuntimeError("O aplicativo recusou a ativação do controle.")
        except RuntimeError:
            raise
        except Exception as exc:
            raise RuntimeError("Não foi possível ativar o controle pela interface AT-SPI.") from exc
        return f"AT-SPI aceitou a solicitação de ativação de '{control_name}' na janela '{window_name}'."

    if not any(marker in role for marker in ("entry", "text", "editable", "combo box")):
        raise RuntimeError("O controle escolhido não é um campo de texto editável.")
    try:
        editable = target.queryEditableText()
        if not editable.setTextContents(text):
            raise RuntimeError("O aplicativo recusou o texto informado.")
    except RuntimeError:
        raise
    except Exception as exc:
        raise RuntimeError("Não foi possível preencher o campo pela interface AT-SPI.") from exc
    return f"AT-SPI aceitou a solicitação de preenchimento de '{control_name}' na janela '{window_name}'. O conteúdo não foi relido."


def control_accessible_window(
    window_name: str,
    action: str,
    accessibility_module: Any | None = None,
) -> str:
    """Run one exact window-manager action exposed by a unique AT-SPI window."""
    window_name = _clean_label(window_name, 100)
    allowed_actions = {
        "minimize": {"minimize", "iconify"},
        "maximize": {"maximize"},
        "restore": {"restore", "unminimize", "unmaximize"},
        "close": {"close"},
    }
    if not window_name:
        raise RuntimeError("Informe o nome exato da janela.")
    if action not in allowed_actions:
        raise RuntimeError("Ação de janela não permitida. Use minimize, maximize, restore ou close.")

    if accessibility_module is None:
        try:
            import pyatspi as accessibility_module
        except ImportError as exc:
            raise RuntimeError(
                "O leitor AT-SPI não está instalado. No CachyOS/Arch, execute "
                "'sudo pacman -S --needed at-spi2-core python-atspi'."
            ) from exc
    try:
        desktop = accessibility_module.Registry.getDesktop(0)
    except Exception as exc:
        raise RuntimeError("Não consegui acessar a árvore de acessibilidade AT-SPI.") from exc

    matches = []
    stack = [(desktop, 0)]
    visited = 0
    truncated = False
    while stack and visited < 250:
        item, depth = stack.pop()
        visited += 1
        role = _role_name(item).casefold()
        try:
            name = _clean_label(item.getName(), 100)
        except Exception:
            name = ""
        if name and name.casefold() == window_name.casefold() and ("frame" in role or "window" in role):
            matches.append(item)
        if depth >= 8:
            try:
                truncated = truncated or int(item.getChildCount()) > 0
            except Exception:
                pass
            continue
        try:
            count = max(0, int(item.getChildCount()))
        except Exception:
            continue
        if count > 32:
            truncated = True
        for index in range(min(count, 32) - 1, -1, -1):
            try:
                stack.append((item.getChildAtIndex(index), depth + 1))
            except Exception:
                continue
    if stack or truncated:
        raise RuntimeError("A árvore AT-SPI é grande demais para garantir uma janela única; nenhuma ação foi executada.")
    if not matches:
        raise RuntimeError(
            f"Não encontrei uma janela acessível chamada '{window_name}'. "
            "Use inspect_desktop para conferir os nomes exportados."
        )
    if len(matches) != 1:
        raise RuntimeError(
            f"Há {len(matches)} janelas chamadas '{window_name}'. A ação foi cancelada por ambiguidade."
        )

    window = matches[0]
    try:
        interface = window.queryAction()
        candidates = []
        for index in range(int(interface.nActions)):
            action_name = str(interface.getName(index)).strip().casefold().replace("_", " ")
            if action_name in allowed_actions[action]:
                candidates.append(index)
        if len(candidates) != 1:
            raise RuntimeError(
                f"A janela '{window_name}' não expõe uma ação AT-SPI única para '{action}'. "
                "Nenhuma ação foi executada."
            )
        if not interface.doAction(candidates[0]):
            raise RuntimeError(f"A janela '{window_name}' recusou a ação '{action}'.")
    except RuntimeError:
        raise
    except Exception as exc:
        raise RuntimeError(f"Não foi possível executar '{action}' na janela '{window_name}'.") from exc

    labels = {
        "minimize": "minimizada",
        "maximize": "maximizada",
        "restore": "restaurada",
        "close": "fechada",
    }
    suffix = (
        " Isso fecha somente a janela; não encerra processos nem força o fechamento de outros aplicativos."
        if action == "close" else ""
    )
    return f"Janela '{window_name}' {labels[action]} pela ação AT-SPI.{suffix}"
