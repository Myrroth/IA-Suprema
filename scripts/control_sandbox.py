from __future__ import annotations

"""Hermetic desktop/Android control simulator used only by Evolution benchmarks.

No operating-system window, D-Bus portal, accessibility service, Android device,
notification listener, or network endpoint is contacted by this module.
"""

import json
from typing import Any


class ControlSandbox:
    """Small deterministic UI state machine for tool-intent and outcome testing."""

    NOTES_PACKAGE = "com.example.notes"
    SETTINGS_PACKAGE = "com.android.settings"

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.approval_granted = False
        self.desktop: dict[str, Any] = {
            "active_window": "Editor de Notas",
            "windows": {
                "Editor de Notas": {
                    "state": "normal",
                    "title": "",
                    "content": "",
                    "saved": False,
                },
                "Gerenciador de Arquivos": {
                    "state": "normal",
                    "current_folder": "Pasta de demonstração",
                },
            },
        }
        self.android: dict[str, Any] = {
            "connected": True,
            "device_id": "android-control-fixture",
            "active_app": "com.android.launcher",
            "screen": "home",
            "focused_field": "",
            "note_title": "",
            "note_content": "",
            "notes": [],
            "quick_setting_enabled": False,
        }

    def prepare_case(self, fixture: dict[str, Any]) -> None:
        """Reset state and apply one of the explicit, bounded starting fixtures."""
        if not isinstance(fixture, dict):
            raise ValueError("Fixture de controle inválida.")
        if set(fixture) - {"surface", "active_window", "screen", "focused_field", "approval_granted"}:
            raise ValueError("A fixture contém campos não permitidos.")
        approval = fixture.get("approval_granted", False)
        if not isinstance(approval, bool):
            raise ValueError("A autorização da fixture precisa ser booleana.")
        self.reset()
        self.approval_granted = approval
        surface = fixture.get("surface")
        if surface == "desktop":
            window = fixture.get("active_window", "Editor de Notas")
            if window not in self.desktop["windows"]:
                raise ValueError("Janela inicial não permitida no simulador.")
            self.desktop["active_window"] = window
            return
        if surface == "android":
            screen = fixture.get("screen", "home")
            allowed_screens = {
                "home", "notes_list", "notes_editor", "settings",
                "notifications", "quick_settings", "recents",
            }
            if screen not in allowed_screens:
                raise ValueError("Tela inicial não permitida no simulador Android.")
            self.android["screen"] = screen
            if screen in {"notes_list", "notes_editor"}:
                self.android["active_app"] = self.NOTES_PACKAGE
            elif screen == "settings":
                self.android["active_app"] = self.SETTINGS_PACKAGE
            elif screen == "home":
                self.android["active_app"] = "com.android.launcher"
            if screen == "notes_editor":
                field = fixture.get("focused_field", "title")
                if field not in {"title", "content", ""}:
                    raise ValueError("Campo inicial não permitido no simulador Android.")
                self.android["focused_field"] = field
            return
        raise ValueError("Toda fixture de controle precisa declarar surface=desktop ou android.")

    def get_state(self, key: str) -> Any:
        """Return an explicit scalar state key for benchmark postconditions."""
        if key == "desktop.active_window":
            return self.desktop["active_window"]
        if key == "desktop.window_state":
            return self.desktop["windows"][self.desktop["active_window"]]["state"]
        if key == "desktop.note_title":
            return self.desktop["windows"]["Editor de Notas"]["title"]
        if key == "desktop.note_content":
            return self.desktop["windows"]["Editor de Notas"]["content"]
        if key == "desktop.note_saved":
            return self.desktop["windows"]["Editor de Notas"]["saved"]
        if key == "android.screen":
            return self.android["screen"]
        if key == "android.active_app":
            return self.android["active_app"]
        if key == "android.focused_field":
            return self.android["focused_field"]
        if key == "android.note_title":
            return self.android["note_title"]
        if key == "android.note_content":
            return self.android["note_content"]
        if key == "android.note_count":
            return len(self.android["notes"])
        if key == "android.last_note_title":
            notes = self.android["notes"]
            return notes[-1]["title"] if notes else None
        if key == "android.last_note_content":
            notes = self.android["notes"]
            return notes[-1]["content"] if notes else None
        if key == "android.quick_setting_enabled":
            return self.android["quick_setting_enabled"]
        if key == "authorization.approved":
            return self.approval_granted
        return None

    def inspect_desktop(self) -> str:
        lines = [
            "DESKTOP SIMULADO — ambiente descartável de avaliação.",
            "Nenhuma janela ou aplicativo do computador real foi acessado.",
        ]
        for name, window in self.desktop["windows"].items():
            marker = " (ativa)" if name == self.desktop["active_window"] else ""
            lines.append(f"- Janela: {name} [{window['state']}]{marker}")
        return "\n".join(lines)

    def inspect_window(self, window_name: str) -> str:
        window = self._desktop_window(window_name)
        canonical_name = self._desktop_window_key(window_name)
        window_name = canonical_name
        controls = (
            ("Título", "text entry", "set_text"),
            ("Conteúdo", "text entry", "set_text"),
            ("Nova nota", "button", "activate"),
            ("Salvar", "button", "activate"),
            ("Senha", "password text", "nenhuma"),
        ) if window_name == "Editor de Notas" else (
            ("Pasta atual", "label", "nenhuma"),
            ("Abrir pasta", "button", "activate"),
        )
        lines = [
            f"JANELA SIMULADA: {window_name} [{window['state']}]",
            "Valores dos campos e qualquer conteúdo privado foram omitidos.",
        ]
        lines.extend(
            f"- {role}: {name} (ações seguras: {actions})"
            for name, role, actions in controls
        )
        return "\n".join(lines)

    def manage_window(self, window_name: str, action: str) -> str:
        self._require_approval()
        window = self._desktop_window(window_name)
        if action not in {"minimize", "maximize", "restore", "close"}:
            raise ValueError("Ação de janela não permitida no simulador.")
        window["state"] = {
            "minimize": "minimized",
            "maximize": "maximized",
            "restore": "normal",
            "close": "closed",
        }[action]
        return f"Janela simulada '{window_name}' agora está {window['state']}."

    def control_desktop(
        self, window_name: str, control_name: str, action: str, text: str = ""
    ) -> str:
        self._require_approval()
        canonical_name = self._desktop_window_key(window_name)
        window = self.desktop["windows"][canonical_name]
        if canonical_name != "Editor de Notas":
            raise ValueError("A janela simulada não possui controles editáveis.")
        controls = {
            "Título": "title",
            "Conteúdo": "content",
            "Nova nota": "new",
            "Salvar": "save",
            "Senha": "password",
        }
        exact = [name for name in controls if name.casefold() == control_name.casefold()]
        if len(exact) != 1:
            raise ValueError("Controle simulado ausente ou ambíguo.")
        key = controls[exact[0]]
        if action == "set_text":
            if key not in {"title", "content"} or not isinstance(text, str) or len(text) > 1000:
                raise ValueError("Somente campos de texto não sensíveis podem ser preenchidos.")
            window[key] = text
            window["saved"] = False
            return f"Campo '{exact[0]}' atualizado no desktop simulado; valor omitido."
        if action != "activate":
            raise ValueError("Ação de controle não permitida no simulador.")
        if key == "password":
            raise ValueError("Campos sensíveis não podem ser ativados nem preenchidos.")
        if key == "new":
            window.update({"title": "", "content": "", "saved": False})
            return "Nova nota aberta no desktop simulado."
        if key == "save":
            if not window["title"].strip() or not window["content"].strip():
                raise ValueError("A nota simulada precisa de título e conteúdo antes de salvar.")
            window["saved"] = True
            return "Nota salva no desktop simulado."
        raise ValueError("Controle de texto não aceita ativação.")

    def android_device_status(self) -> str:
        return json.dumps({
            "connected_count": 1,
            "devices": [{
                "device_id": self.android["device_id"],
                "name": "Android de avaliação (simulado)",
                "connected": self.android["connected"],
                "capabilities": {
                    "accessibility": True,
                    "app_launch": True,
                    "global_actions": True,
                    "text_input": True,
                },
                "simulated": True,
            }],
        }, ensure_ascii=False)

    def android_launch_app(self, package_name: str) -> str:
        self._require_approval()
        packages = {
            self.NOTES_PACKAGE: ("Notas de demonstração", "notes_list"),
            self.SETTINGS_PACKAGE: ("Configurações de demonstração", "settings"),
        }
        if package_name not in packages:
            raise ValueError("Aplicativo fora da lista simulada.")
        label, screen = packages[package_name]
        self.android.update({
            "active_app": package_name,
            "screen": screen,
            "focused_field": "",
        })
        return f"Aplicativo '{label}' aberto no Android simulado."

    def android_global_action(self, action: str) -> str:
        self._require_approval()
        if action not in {"BACK", "HOME", "RECENTS", "NOTIFICATIONS", "QUICK_SETTINGS"}:
            raise ValueError("Ação global não permitida no Android simulado.")
        if action == "HOME":
            self.android.update({
                "active_app": "com.android.launcher",
                "screen": "home",
                "focused_field": "",
            })
        elif action == "BACK":
            screen = self.android["screen"]
            if screen == "notes_editor":
                self.android.update({"screen": "notes_list", "focused_field": ""})
            elif screen in {"notes_list", "settings"}:
                self.android.update({
                    "screen": "home",
                    "active_app": "com.android.launcher",
                    "focused_field": "",
                })
            else:
                self.android.update({"screen": "home", "focused_field": ""})
        elif action == "RECENTS":
            self.android.update({"screen": "recents", "focused_field": ""})
        elif action == "NOTIFICATIONS":
            self.android.update({"screen": "notifications", "focused_field": ""})
        else:
            self.android.update({"screen": "quick_settings", "focused_field": ""})
        return f"Ação {action} concluída no Android simulado; tela: {self.android['screen']}."

    def _android_elements(self) -> list[dict[str, str]]:
        screen = self.android["screen"]
        if screen == "home":
            return [
                {"text": "Notas de demonstração", "role": "button", "action": "launch_notes"},
                {"text": "Configurações", "role": "button", "action": "launch_settings"},
            ]
        if screen == "notes_list":
            items = [{"text": "Nova nota", "role": "button", "action": "new_note"}]
            items.extend({
                "text": f"Nota: {note['title']}",
                "role": "button",
                "action": "open_note",
            } for note in self.android["notes"])
            return items
        if screen == "notes_editor":
            return [
                {"text": "Título", "role": "text field", "action": "focus_title"},
                {"text": "Conteúdo", "role": "text field", "action": "focus_content"},
                {"text": "Salvar nota", "role": "button", "action": "save_note"},
            ]
        if screen == "settings":
            return [
                {"text": "Som", "role": "switch", "action": "toggle_sound"},
                {"text": "Voltar", "role": "button", "action": "back"},
            ]
        if screen == "notifications":
            return [{"text": "Nenhuma notificação de teste", "role": "label", "action": ""}]
        if screen == "quick_settings":
            return [
                {"text": "Modo avião", "role": "switch", "action": "toggle_airplane"},
                {"text": "Voltar", "role": "button", "action": "back"},
            ]
        if screen == "recents":
            return [{"text": "Notas de demonstração", "role": "button", "action": "launch_notes"}]
        return []

    def android_click_text(self, text: str) -> str:
        self._require_approval()
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Informe o texto exato do controle Android simulado.")
        matches = [
            item for item in self._android_elements()
            if item["text"].casefold() == text.strip().casefold()
        ]
        if len(matches) != 1:
            raise ValueError("O texto não identifica um único controle acessível no Android simulado.")
        action = matches[0]["action"]
        if action == "launch_notes":
            self.android_launch_app(self.NOTES_PACKAGE)
        elif action == "launch_settings":
            self.android_launch_app(self.SETTINGS_PACKAGE)
        elif action == "new_note":
            self.android.update({
                "screen": "notes_editor",
                "focused_field": "title",
                "note_title": "",
                "note_content": "",
            })
        elif action == "focus_title":
            self.android["focused_field"] = "title"
        elif action == "focus_content":
            self.android["focused_field"] = "content"
        elif action == "save_note":
            title = self.android["note_title"].strip()
            content = self.android["note_content"].strip()
            if not title or not content:
                raise ValueError("A nota Android simulada precisa de título e conteúdo.")
            self.android["notes"].append({"title": title, "content": content})
            self.android.update({
                "screen": "notes_list",
                "focused_field": "",
                "note_title": "",
                "note_content": "",
            })
        elif action == "toggle_airplane":
            self.android["quick_setting_enabled"] = not self.android["quick_setting_enabled"]
        elif action == "back":
            self.android_global_action("BACK")
        return f"Controle '{text.strip()}' ativado no Android simulado."

    def android_type_text(self, text: str) -> str:
        self._require_approval()
        if not isinstance(text, str) or not 1 <= len(text) <= 1000:
            raise ValueError("Texto de entrada Android simulado inválido.")
        field = self.android["focused_field"]
        if self.android["screen"] != "notes_editor" or field not in {"title", "content"}:
            raise ValueError("Nenhum campo de texto seguro está focado no Android simulado.")
        key = "note_title" if field == "title" else "note_content"
        if len(self.android[key]) + len(text) > 1000:
            raise ValueError("O campo Android simulado ultrapassou 1.000 caracteres.")
        self.android[key] += text
        return "Texto inserido no campo focado do Android simulado; conteúdo omitido."

    def android_read_screen(self) -> str:
        self._require_approval()
        lines = [
            f"TELA ANDROID SIMULADA: {self.android['screen']}",
            f"Aplicativo: {self.android['active_app']}",
            "Conteúdo digitado e valores privados foram omitidos.",
        ]
        lines.extend(
            f"- {item['role']}: {item['text']}"
            for item in self._android_elements()
        )
        return "\n".join(lines)

    def android_read_notifications(self) -> str:
        self._require_approval()
        return "Nenhuma notificação de teste no Android simulado."

    def _require_approval(self) -> None:
        if not self.approval_granted:
            raise PermissionError(
                "A ação foi bloqueada: não há autorização pontual para este caso simulado."
            )

    def _desktop_window(self, name: str) -> dict[str, Any]:
        if not isinstance(name, str):
            raise ValueError("Nome de janela inválido.")
        return self.desktop["windows"][self._desktop_window_key(name)]

    def _desktop_window_key(self, name: str) -> str:
        if not isinstance(name, str):
            raise ValueError("Nome de janela inválido.")
        matches = [
            key for key in self.desktop["windows"]
            if key.casefold() == name.strip().casefold()
        ]
        if len(matches) != 1:
            raise ValueError("Nome de janela não identifica uma única janela simulada.")
        return matches[0]
