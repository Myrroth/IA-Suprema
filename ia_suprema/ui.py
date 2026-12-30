from __future__ import annotations

import base64
import json
import mimetypes
import os
import queue
import signal
import socket
import threading
import time
from difflib import unified_diff
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext

from .agent import SupremaAgent
from .formatting import markdown_segments
from .hud import HUD_HEIGHT, HUD_WIDTH, clamp_position
from .config import DEFAULT_DB, Settings, VISION_PROJECTOR
from .memory import ConversationMemory
from .runtime import LocalModelRuntime
from .tools import ToolExecutor
from .web.luma_client import LumaTaskClient
from .voice import VoiceController, VOICE_MODEL_DIR, normalize_phrase

BG, PANEL, ALT = "#06121D", "#0A1D2B", "#103448"
FG, MUTED, ACCENT, PURPLE, RED = "#DDF7FF", "#82A9B9", "#46DDF4", "#A5A2FF", "#FF8193"


class LumaApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        # Keep the full chat hidden from the first frame; Luma starts in her
        # independent floating HUD and the expand control opens this window.
        root.withdraw()
        root.title("Luma")
        root.geometry("980x720")
        root.minsize(740, 560)
        root.configure(bg=BG)
        root.option_add("*Button.activeBackground", ACCENT)
        root.option_add("*Button.activeForeground", BG)
        root.option_add("*Entry.selectBackground", ACCENT)
        root.option_add("*Listbox.selectBackground", ACCENT)

        self.settings = Settings.load()
        self.runtime = LocalModelRuntime(self.settings, attach_existing=True)
        self.memory = ConversationMemory(DEFAULT_DB)
        self.task_client = LumaTaskClient()
        self.tools = self._create_tool_executor()
        self.agent: SupremaAgent | None = None
        self.pending: dict | None = None
        self.agent_permission_waiting: dict | None = None
        self.image_path: Path | None = None
        self.busy = False
        self._model_lock = threading.RLock()
        self._model_booting = False
        self._model_unloading = False
        self._reload_after_unload = False
        self._queued_request: tuple[str, Path | None] | None = None
        self._idle_unload_timer: str | None = None
        self.voice = VoiceController(VOICE_MODEL_DIR, self.settings.voice_input_device_index)
        self._voice_fallback_notified = False
        self._typing_serial = 0
        self._active_typing: tuple[int, str, str] | None = None
        self._typing_answer: str | None = None
        self._typing_display_chars = 0
        self._typing_target_chars = 0
        self._typing_chars_per_second = 22.0
        self._typing_last_update = 0.0
        self._typing_last_blink = 0.0
        self._typing_cursor_visible = True
        self._typing_finishing = False
        self._typing_timer: str | None = None
        self.hud: tk.Toplevel | None = None
        self._hud_canvas: tk.Canvas | None = None
        self._hud_hide_timer: str | None = None
        self._hud_drag_offset: tuple[int, int] | None = None
        self._hud_drag_moved = False
        self._hud_drag_origin: tuple[int, int] | None = None
        self._hud_last_question = ""
        self._hud_last_answer = ""
        self._hud_position = (0, 0)
        self._hud_status_item: int | None = None
        self._hud_indicator_item: int | None = None
        self._hud_outer_ring_item: int | None = None
        self._hud_shape_applied = False
        self._hud_fade_timer: str | None = None
        self._hud_pulse_timer: str | None = None
        self._hud_pulse_active = False
        self._hud_pulse_on = False
        self._hud_alpha_supported = True
        self._build()
        self._build_hud()
        self._append("system", "Luma conectada. Diga “Luma” para me chamar.")
        root.protocol("WM_DELETE_WINDOW", self.hide_main_window)
        root.after(100, self._activate_voice_on_startup)
        root.after(200, self._poll_voice)

    def _build(self) -> None:
        """Prepare settings state; the floating HUD is the only visible interface."""
        self.autonomy_var = tk.BooleanVar(value=self.settings.autonomous_mode)
        self.home_access_var = tk.BooleanVar(value=self.settings.full_home_access)
        self.desktop_access_var = tk.BooleanVar(
            value=self.settings.desktop_access_enabled
        )
        self.voice_autostart_var = tk.BooleanVar(
            value=self.settings.voice_autostart
        )
        # Kept only for permission callbacks; it is never packed or displayed.
        self.roots_label = tk.Label(self.root, text=self._roots_summary())

    def _roots_summary(self) -> str:
        if self.settings.full_home_access:
            return "Pasta pessoal completa"
        roots = self.settings.approved_roots
        if not roots:
            return "Nenhuma pasta autorizada"
        return roots[0] if len(roots) == 1 else f"{len(roots)} pastas autorizadas"

    def _insert_markdown(
        self, text: str, role: str, *, streaming: bool = False, index: str = "end"
    ) -> None:
        for value, style_tags in markdown_segments(text, streaming=streaming):
            self.chat.insert(index, value, (role, *style_tags))

    def _append(self, role: str, text: str) -> None:
        labels = {"user": "VOCÊ", "assistant": "LUMA", "system": "SISTEMA", "result": "RESULTADO", "action": "CONFIRMAÇÃO NECESSÁRIA", "error": "ERRO"}
        self.chat.configure(state="normal")
        self.chat.insert("end", labels.get(role, "LUMA") + "\n", role)
        if role == "assistant":
            self._insert_markdown(text, role)
        else:
            self.chat.insert("end", text, role)
        self.chat.insert("end", "\n\n", role)
        self.chat.configure(state="disabled")
        self.chat.see("end")

    def _begin_assistant_stream(self, answer: str) -> tuple[int, str, str]:
        self._typing_serial += 1
        serial = self._typing_serial
        start_mark = f"assistant_stream_start_{serial}"
        end_mark = f"assistant_stream_end_{serial}"

        self.chat.configure(state="normal")
        self.chat.insert("end", "LUMA\n", "assistant")
        body_start = self.chat.index("end-1c")
        self.chat.mark_set(start_mark, body_start)
        self.chat.mark_gravity(start_mark, "left")
        self.chat.mark_set(end_mark, body_start)
        self.chat.mark_gravity(end_mark, "left")
        self.chat.insert("end", "\n\n", "assistant")
        self.chat.configure(state="disabled")
        self.chat.see("end")

        self._active_typing = (serial, start_mark, end_mark)
        self._typing_answer = answer
        return serial, start_mark, end_mark

    def _render_assistant_stream(
        self, serial: int, start_mark: str, end_mark: str,
        text: str, progress: float,
    ) -> None:
        if self._active_typing != (serial, start_mark, end_mark):
            return
        progress = max(0.0, min(1.0, float(progress)))
        self._typing_target_chars = (
            len(text) if progress >= 1.0 else int(len(text) * progress)
        )
        if progress >= 1.0:
            self._typing_finishing = True
        if self._typing_timer is None:
            self._typing_last_update = time.monotonic()
            self._typing_last_blink = self._typing_last_update
            self._typing_timer = self.root.after(
                35,
                lambda: self._typing_animation_tick(
                    serial, start_mark, end_mark, text
                ),
            )

    def _draw_typing_frame(
        self, start_mark: str, end_mark: str, text: str,
        *, show_cursor: bool, complete: bool = False,
    ) -> None:
        partial = text[:self._typing_display_chars]
        # Never briefly reveal half of a Markdown delimiter during animation.
        while partial.endswith(("*", "_", "`")):
            partial = partial[:-1]

        self.chat.configure(state="normal")
        self.chat.delete(start_mark, end_mark)
        self.chat.mark_set("insert", start_mark)
        self._insert_markdown(
            partial, "assistant", streaming=not complete, index="insert"
        )
        if show_cursor and not complete:
            self.chat.insert("insert", "▍", ("assistant", "typing_cursor"))
        self.chat.mark_set(end_mark, "insert")
        self.chat.configure(state="disabled")
        self.chat.see("end")

    def _typing_animation_tick(
        self, serial: int, start_mark: str, end_mark: str, text: str,
    ) -> None:
        self._typing_timer = None
        if self._active_typing != (serial, start_mark, end_mark):
            return

        now = time.monotonic()
        elapsed = max(0.0, now - self._typing_last_update)
        self._typing_last_update = now

        if self._typing_display_chars < self._typing_target_chars:
            increment = max(1, int(self._typing_chars_per_second * elapsed))
            self._typing_display_chars = min(
                self._typing_target_chars,
                self._typing_display_chars + increment,
            )

        if now - self._typing_last_blink >= 0.45:
            self._typing_cursor_visible = not self._typing_cursor_visible
            self._typing_last_blink = now

        complete = (
            self._typing_finishing
            and self._typing_display_chars >= len(text)
        )
        self._draw_typing_frame(
            start_mark, end_mark, text,
            show_cursor=self._typing_cursor_visible and not complete,
            complete=complete,
        )

        if complete:
            self.chat.mark_unset(start_mark, end_mark)
            self._active_typing = None
            self._typing_answer = None
            self._typing_display_chars = 0
            self._typing_target_chars = 0
            self._typing_finishing = False
            return

        self._typing_timer = self.root.after(
            35,
            lambda: self._typing_animation_tick(
                serial, start_mark, end_mark, text
            ),
        )

    def _cancel_assistant_stream(self) -> None:
        self._typing_serial += 1
        if self._typing_timer is not None:
            try:
                self.root.after_cancel(self._typing_timer)
            except tk.TclError:
                pass
            self._typing_timer = None
        if self._active_typing is None:
            return
        _serial, start_mark, end_mark = self._active_typing
        answer = self._typing_answer or ""
        try:
            self._draw_typing_frame(
                start_mark, end_mark, answer, show_cursor=False
            )
            self.chat.mark_unset(start_mark, end_mark)
        except tk.TclError:
            pass
        self._active_typing = None
        self._typing_answer = None
        self._typing_display_chars = 0
        self._typing_target_chars = 0
        self._typing_finishing = False

    def _finish_assistant_stream(self) -> None:
        if self._active_typing is None or self._typing_answer is None:
            return
        if self._typing_timer is not None:
            try:
                self.root.after_cancel(self._typing_timer)
            except tk.TclError:
                pass
            self._typing_timer = None
        _serial, start_mark, end_mark = self._active_typing
        answer = self._typing_answer
        self._typing_display_chars = len(answer)
        self._typing_target_chars = len(answer)
        self._typing_finishing = True
        self._draw_typing_frame(
            start_mark, end_mark, answer, show_cursor=False, complete=True
        )
        self.chat.mark_unset(start_mark, end_mark)
        self._active_typing = None
        self._typing_answer = None
        self._typing_display_chars = 0
        self._typing_target_chars = 0
        self._typing_finishing = False

    def _append_assistant_response(self, answer: str) -> None:
        if self._active_typing is not None:
            self._cancel_assistant_stream()
        serial, start_mark, end_mark = self._begin_assistant_stream(answer)
        self._typing_display_chars = 0
        self._typing_target_chars = 0
        self._typing_chars_per_second = 22.0
        self._typing_finishing = False
        self._typing_cursor_visible = True

        def update_progress(progress: float) -> None:
            try:
                def render() -> None:
                    self._render_assistant_stream(
                        serial, start_mark, end_mark, answer, progress
                    )
                    if progress >= 1.0:
                        self._schedule_hud_hide(12000)
                        self._schedule_model_idle_unload()

                self.root.after(0, render)
            except tk.TclError:
                pass

        self._show_hud(answer=answer, status="LUMA • RESPONDENDO")
        started = self.voice.speak(answer, on_progress=update_progress)
        if started:
            self._set_hud_status("LUMA • FALANDO")
        else:
            self._typing_chars_per_second = 48.0
            self._render_assistant_stream(
                serial, start_mark, end_mark, answer, 1.0
            )
            self._schedule_hud_hide(15000)
            self._schedule_model_idle_unload()

    def _build_hud(self) -> None:
        """Build Luma's single frameless, always-on-top desktop HUD."""
        hud = tk.Toplevel(self.root)
        self.hud = hud
        hud.withdraw()
        hud.title("Luma")
        hud.overrideredirect(True)
        hud.configure(bg=BG)
        try:
            hud.attributes("-topmost", True)
        except tk.TclError:
            pass
        try:
            hud.attributes("-alpha", 0.97)
        except tk.TclError:
            self._hud_alpha_supported = False

        screen_width = hud.winfo_screenwidth()
        screen_height = hud.winfo_screenheight()
        x = max(16, screen_width - HUD_WIDTH - 54)
        y = max(16, (screen_height - HUD_HEIGHT) // 2)
        self._hud_position = (x, y)
        hud.geometry(f"{HUD_WIDTH}x{HUD_HEIGHT}+{x}+{y}")
        hud.protocol("WM_DELETE_WINDOW", self.hide_main_window)

        shell = tk.Frame(
            hud, bg=BG, highlightthickness=1,
            highlightbackground="#18728D", bd=0,
        )
        shell.pack(fill="both", expand=True)
        header = tk.Frame(shell, bg=BG, padx=18, pady=12)
        header.pack(fill="x")
        brand = tk.Frame(header, bg=BG)
        brand.pack(side="left", fill="x", expand=True)
        tk.Label(
            brand, text="L U M A", bg=BG, fg=ACCENT,
            font=("Noto Sans", 15, "bold"),
        ).pack(anchor="w")
        tk.Label(
            brand, text="ASSISTENTE PESSOAL  /  PROCESSAMENTO LOCAL",
            bg=BG, fg=MUTED, font=("Noto Sans", 7, "bold"),
        ).pack(anchor="w", pady=(1, 0))
        self.status = tk.Label(
            header, text="EM ESPERA", bg="#0D2938", fg=ACCENT,
            padx=10, pady=6, font=("Noto Sans", 8, "bold"),
            highlightthickness=1, highlightbackground="#185B73",
        )
        self.status.pack(side="right", padx=(8, 0))
        self.voice_button = tk.Button(
            header, text=("MIC ON" if self.settings.voice_autostart else "MIC OFF"), command=self.toggle_voice,
            bg=ALT, fg=ACCENT, activebackground="#1B5066",
            activeforeground=FG, relief="flat", bd=0,
            padx=10, pady=6, font=("Noto Sans", 8, "bold"),
        )
        self.voice_button.pack(side="right", padx=(8, 0))
        self.settings_button = tk.Button(
            header, text="⋯", command=self._open_hud_menu,
            bg=BG, fg=MUTED, activebackground=ALT,
            activeforeground=FG, relief="flat", bd=0,
            padx=8, pady=4, font=("Noto Sans", 15, "bold"),
        )
        self.settings_button.pack(side="right")
        close_button = tk.Button(
            header, text="×", command=self.hide_main_window,
            bg=BG, fg=MUTED, activebackground="#3A1E2A",
            activeforeground=RED, relief="flat", bd=0,
            padx=8, pady=4, font=("Noto Sans", 16),
        )
        close_button.pack(side="right", padx=(0, 5))
        for widget in (header, brand, *brand.winfo_children()):
            widget.bind("<Button-1>", self._hud_start_drag)
            widget.bind("<B1-Motion>", self._hud_drag)
            widget.bind("<ButtonRelease-1>", self._hud_end_drag)

        tk.Frame(shell, bg="#174458", height=1).pack(fill="x")
        content = tk.Frame(shell, bg=BG, padx=16, pady=12)
        content.pack(fill="both", expand=True)
        core = tk.Frame(content, bg=BG, width=202)
        core.pack(side="left", fill="y", padx=(0, 14))
        core.pack_propagate(False)
        tk.Label(
            core, text="NÚCLEO", bg=BG, fg=MUTED,
            font=("Noto Sans", 7, "bold"),
        ).pack(anchor="center", pady=(0, 4))

        canvas_size = 184
        canvas = tk.Canvas(
            core, width=canvas_size, height=canvas_size,
            bg=BG, highlightthickness=0, bd=0,
        )
        self._hud_canvas = canvas
        canvas.pack(anchor="center")
        center = canvas_size / 2
        canvas.create_oval(7, 7, 177, 177, outline="#15465D", width=1)
        self._hud_outer_ring_item = canvas.create_oval(
            17, 17, 167, 167, outline="#24728A", width=2,
        )
        canvas.create_arc(
            21, 21, 163, 163, start=24, extent=278,
            style=tk.ARC, outline=ACCENT, width=2,
        )
        canvas.create_oval(35, 35, 149, 149, outline="#1B536B", width=1)
        canvas.create_arc(
            43, 43, 141, 141, start=205, extent=220,
            style=tk.ARC, outline="#65B9CF", width=1,
        )
        import math
        for angle in range(0, 360, 15):
            radians = math.radians(angle)
            inner = 77 if angle % 45 else 73
            outer = 84
            x1 = center + math.cos(radians) * inner
            y1 = center + math.sin(radians) * inner
            x2 = center + math.cos(radians) * outer
            y2 = center + math.sin(radians) * outer
            canvas.create_line(
                x1, y1, x2, y2,
                fill="#3B9DB4" if angle % 45 == 0 else "#1D5268",
                width=2 if angle % 45 == 0 else 1,
            )
        canvas.create_oval(
            57, 57, 127, 127, fill="#0B2433",
            outline="#287A91", width=1,
        )
        canvas.create_oval(
            69, 69, 115, 115, fill="#10364A",
            outline="#55CBE2", width=1,
        )
        canvas.create_text(
            92, 91, text="L", fill="#E8FCFF",
            font=("Noto Sans", 24, "bold"),
        )
        self._hud_status_item = canvas.create_text(
            92, 145, text="STANDBY", fill="#83B7C6",
            font=("Noto Sans", 7, "bold"),
        )
        self._hud_indicator_item = canvas.create_oval(
            145, 26, 155, 36, fill=ACCENT, outline="",
        )
        canvas.bind("<Button-1>", self._hud_start_drag)
        canvas.bind("<B1-Motion>", self._hud_drag)
        canvas.bind("<ButtonRelease-1>", self._hud_end_drag)
        tk.Label(
            core, text="ESCUTA LOCAL  •  LUMA",
            bg=BG, fg="#65A9BC",
            font=("Noto Sans", 7, "bold"),
        ).pack(anchor="center", pady=(1, 0))

        channel = tk.Frame(
            content, bg=PANEL, highlightthickness=1,
            highlightbackground="#17485D", bd=0,
        )
        channel.pack(side="left", fill="both", expand=True)
        channel_header = tk.Frame(channel, bg=PANEL, padx=12, pady=8)
        channel_header.pack(fill="x")
        tk.Label(
            channel_header, text="CANAL DE COMUNICAÇÃO",
            bg=PANEL, fg="#7FB7C8",
            font=("Noto Sans", 8, "bold"),
        ).pack(side="left")
        self.hud_hint = tk.Label(
            channel_header, text="DIGA “LUMA” PARA COMEÇAR",
            bg=PANEL, fg=MUTED, font=("Noto Sans", 7), anchor="e",
        )
        self.hud_hint.pack(side="right", padx=(8, 0))

        self.chat = scrolledtext.ScrolledText(
            channel, wrap="word", state="disabled",
            bg="#071722", fg=FG, insertbackground=ACCENT,
            relief="flat", borderwidth=0, highlightthickness=0,
            padx=14, pady=12, font=("Noto Sans", 9),
        )
        self.chat.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        for tag, color in (
            ("user", ACCENT), ("assistant", FG), ("system", MUTED),
            ("result", "#A8D9E5"), ("action", PURPLE), ("error", RED),
        ):
            self.chat.tag_config(tag, foreground=color)
        self.chat.tag_config("md_bold", font=("Noto Sans", 9, "bold"))
        self.chat.tag_config("md_italic", font=("Noto Sans", 9, "italic"))
        self.chat.tag_config(
            "md_heading", font=("Noto Sans", 10, "bold"),
            foreground=ACCENT, spacing1=5,
        )
        self.chat.tag_config("md_quote", foreground=MUTED, lmargin1=16, lmargin2=24)
        self.chat.tag_config("md_list", lmargin1=12, lmargin2=26)
        self.chat.tag_config("md_code", font=("monospace", 8), background=ALT)
        self.chat.tag_config("md_rule", foreground="#356173")
        self.chat.tag_config(
            "typing_cursor", foreground=ACCENT,
            font=("Noto Sans", 10, "bold"),
        )

        self.action_bar = tk.Frame(shell, bg=BG, padx=22, pady=4)
        self.approve = tk.Button(
            self.action_bar, text="CONFIRMAR", command=self.approve_action,
            bg=ACCENT, fg="#04131C", activebackground="#A7F3FF",
            activeforeground="#04131C", relief="flat", bd=0,
            padx=14, pady=7, font=("Noto Sans", 8, "bold"),
        )
        self.reject = tk.Button(
            self.action_bar, text="CANCELAR", command=self.reject_action,
            bg=ALT, fg=FG, activebackground="#3B2430",
            activeforeground=RED, relief="flat", bd=0,
            padx=14, pady=7, font=("Noto Sans", 8, "bold"),
        )
        self.action_bar.pack_forget()

        composer = tk.Frame(
            shell, bg="#081A27", padx=14, pady=10,
            highlightthickness=1, highlightbackground="#17485D",
        )
        composer.pack(fill="x", padx=16, pady=(0, 12))
        self.composer = composer
        self.image_button = tk.Button(
            composer, text="＋", command=self.choose_image,
            bg=ALT, fg=ACCENT, activebackground="#1B5066",
            activeforeground=FG, relief="flat", bd=0,
            padx=10, pady=6, font=("Noto Sans", 12, "bold"),
        )
        self.image_button.pack(side="left", padx=(0, 8))
        self.image_attachment_label = tk.Label(
            composer, text="", bg="#081A27", fg=MUTED,
            font=("Noto Sans", 7), anchor="w",
        )
        self.image_attachment_label.pack(side="left", padx=(0, 6))
        self.image_clear_button = tk.Button(
            composer, text="×", command=self.clear_image,
            bg=ALT, fg=RED, activebackground="#3A1E2A",
            activeforeground=RED, relief="flat", bd=0,
            padx=7, pady=6, state="disabled",
        )
        self.image_clear_button.pack(side="left", padx=(0, 8))
        self.entry = tk.Entry(
            composer, bg="#102C3D", fg=FG, insertbackground=ACCENT,
            relief="flat", bd=0, highlightthickness=1,
            highlightbackground="#1B5268", highlightcolor=ACCENT,
            font=("Noto Sans", 10),
        )
        self.entry.pack(side="left", fill="x", expand=True, ipady=9, padx=(0, 9))
        self.entry.bind("<Return>", lambda _event: self.send())
        self.entry.bind("<KeyPress>", self._keep_hud_open)
        self.send_button = tk.Button(
            composer, text="ENVIAR  ↗", command=self.send,
            bg=ACCENT, fg="#04131C",
            activebackground="#A7F3FF", activeforeground="#04131C",
            relief="flat", bd=0, padx=14, pady=8,
            font=("Noto Sans", 8, "bold"),
        )
        self.send_button.pack(side="right")
        tk.Label(
            shell, text="LUMA  /  PRIVADO  /  EXECUÇÃO LOCAL",
            bg=BG, fg="#527F90", font=("Noto Sans", 7, "bold"),
        ).pack(anchor="e", padx=18, pady=(0, 8))

        self.hud_menu = tk.Menu(
            hud, tearoff=0, bg=PANEL, fg=FG,
            activebackground=ACCENT, activeforeground="#04131C",
            relief="flat", bd=0,
        )
        self.hud_menu.add_command(
            label="Selecionar microfone…", command=self.manage_microphone
        )
        self.hud_menu.add_command(
            label="Gerenciar pastas…", command=self.manage_workspaces
        )
        self.hud_menu.add_command(
            label="Adicionar pasta…", command=self.add_workspace
        )
        self.hud_menu.add_command(
            label="Memórias…", command=self.manage_memories
        )
        self.hud_menu.add_separator()
        self.hud_menu.add_command(
            label="Limpar conversa", command=self.clear_conversation
        )
        self.hud_menu.add_command(label="Encerrar Luma", command=self.close)

        hud.bind("<Escape>", lambda _event: self.hide_main_window())
        hud.bind("<Control-Return>", lambda _event: self.send())

    def _open_hud_menu(self) -> None:
        if self.hud is None:
            return
        try:
            self.hud_menu.tk_popup(
                self.settings_button.winfo_rootx(),
                self.settings_button.winfo_rooty() + self.settings_button.winfo_height(),
            )
        finally:
            self.hud_menu.grab_release()

    def _keep_hud_open(self, _event=None) -> None:
        if self._hud_hide_timer is not None:
            try:
                self.root.after_cancel(self._hud_hide_timer)
            except tk.TclError:
                pass
            self._hud_hide_timer = None

    def _hud_start_drag(self, event) -> None:
        if self.hud is None:
            return
        x, y = self._hud_position
        self._hud_drag_offset = (event.x_root - x, event.y_root - y)
        self._hud_drag_origin = (event.x_root, event.y_root)
        self._hud_drag_moved = False

    def _hud_drag(self, event) -> None:
        if self.hud is None or self._hud_drag_offset is None:
            return
        offset_x, offset_y = self._hud_drag_offset
        if self._hud_drag_origin is not None:
            start_x, start_y = self._hud_drag_origin
            if abs(event.x_root - start_x) + abs(event.y_root - start_y) > 5:
                self._hud_drag_moved = True
        if not self._hud_drag_moved:
            return
        x, y = clamp_position(
            event.x_root - offset_x, event.y_root - offset_y,
            128, 128, self.hud.winfo_screenwidth(),
            self.hud.winfo_screenheight(),
        )
        self._hud_position = (x, y)
        self.hud.geometry(f"128x128+{x}+{y}")

    def _hud_end_drag(self, _event) -> None:
        self._hud_drag_offset = None
        self._hud_drag_origin = None
        self._hud_drag_moved = False
        try:
            self.entry.focus_set()
        except tk.TclError:
            pass

    def _resize_hud(self) -> None:
        if self.hud is None:
            return
        try:
            x, y = clamp_position(
                self._hud_position[0], self._hud_position[1],
                HUD_WIDTH, HUD_HEIGHT,
                self.hud.winfo_screenwidth(), self.hud.winfo_screenheight(),
            )
            self._hud_position = (x, y)
            self.hud.geometry(f"{HUD_WIDTH}x{HUD_HEIGHT}+{x}+{y}")
        except tk.TclError:
            pass

    def _set_hud_status(self, status: str) -> None:
        if self._hud_canvas is None or self._hud_status_item is None:
            return
        normalized = status.upper()
        if "ERRO" in normalized:
            label = "ERRO"
        elif any(token in normalized for token in ("AUTORIZAÇÃO", "ATENÇÃO", "CONFIRMAÇÃO")):
            label = "CONFIRME"
        elif "OUVINDO" in normalized or "ESCUTA" in normalized:
            label = "OUVINDO"
        elif any(token in normalized for token in ("ANALISANDO", "PENSANDO", "CARREGANDO", "PREPARANDO")):
            label = "PENSANDO"
        elif any(token in normalized for token in ("FALANDO", "RESPONDENDO")):
            label = "FALANDO"
        elif "PAUSA" in normalized:
            label = "PAUSA"
        else:
            label = "PRONTA"
        self._hud_canvas.itemconfigure(self._hud_status_item, text=label)
        if hasattr(self, "status"):
            self.status.configure(text=label)
        self._hud_pulse_active = any(
            token in normalized
            for token in (
                "OUVINDO", "ESCUTA", "ANALISANDO", "PENSANDO",
                "RESPONDENDO", "FALANDO", "CARREGANDO", "PREPARANDO",
            )
        )
        if self._hud_pulse_active:
            if self._hud_pulse_timer is None:
                self._hud_pulse_on = False
                self._pulse_hud_indicator()
        else:
            if self._hud_pulse_timer is not None:
                try:
                    self.root.after_cancel(self._hud_pulse_timer)
                except tk.TclError:
                    pass
                self._hud_pulse_timer = None
            self._set_orb_illumination(True)

    def _set_orb_illumination(self, active: bool) -> None:
        if self._hud_canvas is None:
            return
        color = ACCENT if active else "#75808E"
        if self._hud_indicator_item is not None:
            self._hud_canvas.itemconfigure(self._hud_indicator_item, fill=color)
        if self._hud_outer_ring_item is not None:
            self._hud_canvas.itemconfigure(
                self._hud_outer_ring_item,
                outline="#AEB9C8" if active else "#3B4655",
            )

    def _pulse_hud_indicator(self) -> None:
        if (
            not self._hud_pulse_active
            or self._hud_canvas is None
            or self.hud is None
        ):
            self._hud_pulse_timer = None
            return
        self._hud_pulse_on = not self._hud_pulse_on
        self._set_orb_illumination(self._hud_pulse_on)
        self._hud_pulse_timer = self.root.after(520, self._pulse_hud_indicator)

    def _animate_hud_alpha(self, target: float, on_complete=None) -> None:
        if self.hud is None:
            if on_complete is not None:
                on_complete()
            return
        if self._hud_fade_timer is not None:
            try:
                self.root.after_cancel(self._hud_fade_timer)
            except tk.TclError:
                pass
            self._hud_fade_timer = None
        if not self._hud_alpha_supported:
            if on_complete is not None:
                on_complete()
            return
        try:
            start = float(self.hud.attributes("-alpha"))
        except (tk.TclError, TypeError, ValueError):
            self._hud_alpha_supported = False
            if on_complete is not None:
                on_complete()
            return

        steps = 7
        state = {"step": 0}

        def tick() -> None:
            if self.hud is None:
                self._hud_fade_timer = None
                return
            state["step"] += 1
            fraction = min(1.0, state["step"] / steps)
            value = start + (target - start) * fraction
            try:
                self.hud.attributes("-alpha", value)
            except tk.TclError:
                self._hud_alpha_supported = False
                self._hud_fade_timer = None
                if on_complete is not None:
                    on_complete()
                return
            if state["step"] >= steps:
                self._hud_fade_timer = None
                if on_complete is not None:
                    on_complete()
            else:
                self._hud_fade_timer = self.root.after(16, tick)

        self._hud_fade_timer = self.root.after(16, tick)

    def _finish_hud_hide(self) -> None:
        if self.hud is not None:
            try:
                self.hud.withdraw()
            except tk.TclError:
                pass
        self._hud_pulse_active = False
        if self._hud_pulse_timer is not None:
            try:
                self.root.after_cancel(self._hud_pulse_timer)
            except tk.TclError:
                pass
            self._hud_pulse_timer = None
        self._set_orb_illumination(False)

    def _show_hud(
        self,
        *,
        question: str | None = None,
        answer: str | None = None,
        status: str = "LUMA",
    ) -> None:
        if self.hud is None:
            return
        if self._hud_hide_timer is not None:
            try:
                self.root.after_cancel(self._hud_hide_timer)
            except tk.TclError:
                pass
            self._hud_hide_timer = None
        if question is not None:
            self._hud_last_question = " ".join(question.split())[:112]
        if answer is not None:
            self._hud_last_answer = " ".join(answer.split())[:260]
            if hasattr(self, "hud_hint"):
                hint = " ".join(answer.split())
                self.hud_hint.configure(
                    text=hint[:54] + ("…" if len(hint) > 54 else "")
                )
        self._resize_hud()
        self._set_hud_status(status)
        try:
            if not self.hud.winfo_viewable():
                if self._hud_alpha_supported:
                    try:
                        self.hud.attributes("-alpha", 0.0)
                    except tk.TclError:
                        self._hud_alpha_supported = False
                self.hud.deiconify()
                self.hud.update_idletasks()
            self.hud.lift()
            self.hud.attributes("-topmost", True)
        except tk.TclError:
            pass
        self._animate_hud_alpha(0.97)

    def _schedule_hud_hide(self, delay_ms: int = 7000) -> None:
        if self.hud is None:
            return
        if self._hud_hide_timer is not None:
            try:
                self.root.after_cancel(self._hud_hide_timer)
            except tk.TclError:
                pass
        self._hud_hide_timer = self.root.after(delay_ms, self._hide_hud)

    def _hide_hud(self) -> None:
        self._hud_hide_timer = None
        if self.hud is not None:
            try:
                if self.hud.winfo_viewable():
                    self._animate_hud_alpha(0.0, self._finish_hud_hide)
                else:
                    self._finish_hud_hide()
            except tk.TclError:
                self._finish_hud_hide()

    def _open_main_window(self) -> None:
        """Opening Luma reveals the HUD; there is no separate chat window."""
        self._show_hud(status="PRONTA")
        try:
            self.entry.focus_set()
        except tk.TclError:
            pass

    def _status(self, text: str, color: str = PURPLE) -> None:
        try:
            self.status.configure(text=text.upper(), fg=color)
        except tk.TclError:
            pass

    def _ensure_model_ready(self) -> None:
        """Load the expensive language model only after a real Luma call."""
        self._cancel_model_idle_unload()
        with self._model_lock:
            if self.agent is not None and not self._model_unloading:
                return
            if self._model_unloading:
                self._reload_after_unload = True
                return
            if self._model_booting:
                return
            self._model_booting = True
        threading.Thread(target=self._boot, name="luma-model-start", daemon=True).start()

    def _boot(self) -> None:
        try:
            self.runtime.start()
            agent = SupremaAgent(self.runtime, self.memory, self.tools)
            with self._model_lock:
                self.agent = agent
                self._model_booting = False
            self.root.after(0, self._model_ready_ui)
        except Exception as exc:
            message = str(exc)
            try:
                self.runtime.stop()
            except Exception:
                pass
            with self._model_lock:
                self.agent = None
                self._model_booting = False
            self.root.after(0, lambda message=message: self._model_boot_failed(message))

    def _model_ready_ui(self) -> None:
        self._status("LOCAL • PRONTA", ACCENT)
        queued = self._queued_request
        if queued is not None:
            self._queued_request = None
            self._start_response_worker(*queued)
        else:
            self._set_hud_status("ASSISTENTE PRONTA")
            self._schedule_model_idle_unload()

    def _model_boot_failed(self, message: str) -> None:
        self.busy = False
        self._queued_request = None
        self.send_button.configure(state="normal")
        self._status("CONFIGURAÇÃO PENDENTE", RED)
        self._append("error", message)
        self._show_hud(answer=message, status="ERRO")
        self._schedule_hud_hide(12000)

    def _cancel_model_idle_unload(self) -> None:
        if self._idle_unload_timer is not None:
            try:
                self.root.after_cancel(self._idle_unload_timer)
            except tk.TclError:
                pass
            self._idle_unload_timer = None

    def _schedule_model_idle_unload(self, delay_ms: int = 120000) -> None:
        self._cancel_model_idle_unload()
        if self.agent is None:
            return
        self._idle_unload_timer = self.root.after(
            delay_ms, self._unload_model_if_idle
        )

    def _unload_model_if_idle(self) -> None:
        self._idle_unload_timer = None
        if self.busy or self.pending is not None or self._queued_request is not None:
            return
        # If the web Luma coordinator is active, the desktop HUD may own the
        # shared llama-server while the browser uses it. Keep it alive rather
        # than unloading a model still needed by the other interface.
        if self.task_client.server_ready():
            self._schedule_model_idle_unload(120000)
            return
        with self._model_lock:
            if self.agent is None or self._model_booting or self._model_unloading:
                return
            self.agent = None
            self._model_unloading = True
        threading.Thread(
            target=self._unload_model_worker,
            name="luma-model-unload",
            daemon=True,
        ).start()

    def _unload_model_worker(self) -> None:
        try:
            self.runtime.stop()
        finally:
            with self._model_lock:
                self._model_unloading = False
                restart = self._reload_after_unload
                self._reload_after_unload = False
                if restart:
                    self._model_booting = True
            if restart:
                threading.Thread(
                    target=self._boot,
                    name="luma-model-reload",
                    daemon=True,
                ).start()

    def _create_tool_executor(self) -> ToolExecutor:
        tools = ToolExecutor(self.settings, self.memory)
        # Keep the bridge callable even when the web service starts later;
        # the client fails closed with a clear message if its token/server is absent.
        tools.task_submitter = self.task_client.submit
        tools.task_reader = self.task_client.get_task
        tools.task_waiter = self.task_client.wait_for_task
        tools.task_permission_handler = self._request_agent_permission
        return tools

    def add_workspace(self) -> None:
        selected = filedialog.askdirectory(
            parent=self.hud, title="Escolha uma pasta que a Luma poderá acessar"
        )
        if not selected:
            return
        try:
            self.settings.add_root(selected)
            self.tools = self._create_tool_executor()
            if self.agent:
                self.agent.tools = self.tools
            self.roots_label.configure(text=self._roots_summary())
            self._append("system", f"Pasta autorizada: {Path(selected).resolve()}")
        except (OSError, ValueError) as exc:
            messagebox.showerror("Não foi possível autorizar", str(exc), parent=self.hud or self.root)

    def manage_workspaces(self) -> None:
        if self.busy or self.pending:
            messagebox.showinfo(
                "Ação em andamento",
                "Conclua ou recuse a ação pendente antes de alterar permissões.",
                parent=self.root,
            )
            return
        dialog = tk.Toplevel(self.root)
        dialog.title("Pastas autorizadas")
        dialog.geometry("620x360")
        dialog.minsize(480, 260)
        dialog.configure(bg=BG)
        dialog.transient(self.hud or self.root)
        dialog.grab_set()

        tk.Label(
            dialog,
            text="A IA só pode ler ou alterar arquivos dentro destas pastas.",
            bg=BG, fg=FG, anchor="w", padx=18, pady=12,
        ).pack(fill="x")
        listing = tk.Listbox(
            dialog, bg=PANEL, fg=FG, selectbackground=ACCENT,
            selectforeground=BG, relief="flat", borderwidth=0,
            font=("Noto Sans", 10), activestyle="none",
        )
        listing.pack(fill="both", expand=True, padx=18, pady=8)
        for approved in self.settings.approved_roots:
            listing.insert("end", approved)

        footer = tk.Frame(dialog, bg=BG, padx=18, pady=12)
        footer.pack(fill="x")

        def revoke_selected() -> None:
            selected = listing.curselection()
            if not selected:
                messagebox.showinfo(
                    "Selecione uma pasta", "Escolha uma pasta para revogar.",
                    parent=dialog,
                )
                return
            index = selected[0]
            folder = listing.get(index)
            confirmed = messagebox.askyesno(
                "Revogar permissão",
                f"A IA perderá o acesso a esta pasta e aos seus arquivos:\n\n{folder}",
                parent=dialog,
            )
            if not confirmed:
                return
            if self.settings.remove_root(folder):
                self.tools = self._create_tool_executor()
                if self.agent:
                    self.agent.tools = self.tools
                listing.delete(index)
                self.roots_label.configure(text=self._roots_summary())
                self._append("system", f"Acesso revogado: {folder}")
            else:
                messagebox.showwarning(
                    "Acesso não encontrado",
                    "Essa pasta já não está na lista de permissões.",
                    parent=dialog,
                )

        tk.Button(
            footer, text="Revogar acesso selecionado",
            command=revoke_selected, bg=RED, fg=BG, relief="flat",
            padx=12, pady=8,
        ).pack(side="left")
        tk.Button(
            footer, text="Fechar", command=dialog.destroy,
            bg=ALT, fg=FG, relief="flat", padx=18, pady=8,
        ).pack(side="right")

    def manage_memories(self) -> None:
        if self.busy or self.pending:
            messagebox.showinfo(
                "Ação em andamento",
                "Conclua ou recuse a ação pendente antes de gerenciar memórias.",
                parent=self.root,
            )
            return
        dialog = tk.Toplevel(self.root)
        dialog.title("Memórias duradouras")
        dialog.geometry("700x440")
        dialog.minsize(520, 340)
        dialog.configure(bg=BG)
        dialog.transient(self.root)
        dialog.grab_set()

        tk.Label(
            dialog,
            text="Fatos salvos a seu pedido. O histórico pode ser limpo sem apagar estas memórias.",
            bg=BG, fg=FG, anchor="w", padx=18, pady=12,
            wraplength=650,
        ).pack(fill="x")

        body = tk.Frame(dialog, bg=BG, padx=18, pady=8)
        body.pack(fill="both", expand=True)
        listing = tk.Listbox(
            body, bg=PANEL, fg=FG, selectbackground=ACCENT,
            selectforeground=BG, relief="flat", borderwidth=0,
            font=("Noto Sans", 10), activestyle="none", width=28,
        )
        listing.pack(side="left", fill="y", padx=(0, 12))
        detail = tk.Text(
            body, bg=PANEL, fg=FG, relief="flat", borderwidth=0,
            wrap="word", font=("Noto Sans", 10), padx=14, pady=12,
        )
        detail.pack(side="left", fill="both", expand=True)
        detail.configure(state="disabled")

        entries = self.memory.facts(limit=100)

        def refresh_detail(_event=None) -> None:
            selected = listing.curselection()
            detail.configure(state="normal")
            detail.delete("1.0", "end")
            if selected:
                item = entries[selected[0]]
                detail.insert("1.0", item["value"])
            detail.configure(state="disabled")

        for item in entries:
            listing.insert("end", item["key"])
        listing.bind("<<ListboxSelect>>", refresh_detail)
        if entries:
            listing.selection_set(0)
            refresh_detail()

        footer = tk.Frame(dialog, bg=BG, padx=18, pady=12)
        footer.pack(fill="x")

        def forget_selected() -> None:
            selected = listing.curselection()
            if not selected:
                messagebox.showinfo(
                    "Selecione uma memória", "Escolha uma memória para apagar.",
                    parent=dialog,
                )
                return
            index = selected[0]
            key = entries[index]["key"]
            confirmed = messagebox.askyesno(
                "Esquecer memória",
                f"Remover esta memória local?\n\n{key}",
                parent=dialog,
            )
            if not confirmed:
                return
            if self.memory.forget(key):
                entries.pop(index)
                listing.delete(index)
                detail.configure(state="normal")
                detail.delete("1.0", "end")
                detail.configure(state="disabled")
                if entries:
                    listing.selection_set(min(index, len(entries) - 1))
                    refresh_detail()
                self._append("system", f"Memória esquecida: {key}")
            else:
                messagebox.showwarning(
                    "Memória não encontrada",
                    "Esta memória já foi removida.",
                    parent=dialog,
                )

        tk.Button(
            footer, text="Esquecer selecionada",
            command=forget_selected, bg=RED, fg=BG, relief="flat",
            padx=12, pady=8,
        ).pack(side="left")
        tk.Button(
            footer, text="Fechar", command=dialog.destroy,
            bg=ALT, fg=FG, relief="flat", padx=18, pady=8,
        ).pack(side="right")

    def manage_microphone(self) -> None:
        try:
            import pyaudio
        except ImportError:
            messagebox.showerror(
                "Áudio indisponível",
                "PyAudio não está instalado. Execute bash scripts/install_arch.sh.",
                parent=self.root,
            )
            return

        audio = pyaudio.PyAudio()
        choices: list[tuple[int | None, str]] = []
        try:
            try:
                default_info = audio.get_default_input_device_info()
                default_index = int(default_info["index"])
                default_name = str(default_info.get("name", "microfone padrão"))
            except (OSError, ValueError, KeyError):
                default_index = None
                default_name = "não definido pelo sistema"

            choices.append((None, f"Padrão do sistema — {default_name}"))
            for index in range(audio.get_device_count()):
                try:
                    info = audio.get_device_info_by_index(index)
                    channels = int(info.get("maxInputChannels", 0))
                    if channels <= 0:
                        continue
                    name = str(info.get("name", f"Dispositivo {index}"))
                    rate = int(float(info.get("defaultSampleRate", 16000)))
                    marker = " • padrão" if index == default_index else ""
                    choices.append((
                        index,
                        f"{index} — {name} ({channels} canais, {rate} Hz){marker}",
                    ))
                except (OSError, ValueError, TypeError):
                    continue
        finally:
            audio.terminate()

        if len(choices) == 1:
            messagebox.showwarning(
                "Nenhum microfone encontrado",
                "O sistema não apresentou dispositivos de entrada. "
                "Conecte o fone ou confira as entradas de áudio do KDE.",
                parent=self.root,
            )
            return

        dialog = tk.Toplevel(self.root)
        dialog.title("Microfone da Luma")
        dialog.geometry("650x390")
        dialog.minsize(500, 300)
        dialog.configure(bg=BG)
        dialog.transient(self.root)
        dialog.grab_set()

        tk.Label(
            dialog,
            text="Escolha o microfone que a Luma deve escutar.",
            bg=BG, fg=FG, anchor="w", padx=18, pady=12,
        ).pack(fill="x")
        tk.Label(
            dialog,
            text="Recomendado: selecione o microfone do seu fone de ouvido. "
                 "A alteração será aplicada imediatamente.",
            bg=BG, fg=MUTED, anchor="w", justify="left",
            wraplength=600, padx=18,
        ).pack(fill="x")

        listing = tk.Listbox(
            dialog, bg=PANEL, fg=FG, selectbackground=ACCENT,
            selectforeground=BG, relief="flat", borderwidth=0,
            font=("Noto Sans", 9), activestyle="none",
        )
        listing.pack(fill="both", expand=True, padx=18, pady=12)
        for _device_index, label in choices:
            listing.insert("end", label)

        current = self.settings.voice_input_device_index
        selected = next(
            (i for i, (index, _label) in enumerate(choices) if index == current),
            0,
        )
        listing.selection_set(selected)
        listing.activate(selected)

        footer = tk.Frame(dialog, bg=BG, padx=18, pady=12)
        footer.pack(fill="x")

        def apply_device() -> None:
            selected_rows = listing.curselection()
            if not selected_rows:
                messagebox.showinfo(
                    "Selecione um microfone",
                    "Escolha um dispositivo da lista.",
                    parent=dialog,
                )
                return
            device_index, label = choices[selected_rows[0]]
            was_active = self.voice.active
            if was_active:
                self.voice.stop()
                self._finish_assistant_stream()
            self.settings.voice_input_device_index = device_index
            self.settings.save()
            self.voice.set_input_device(device_index)
            if was_active:
                self.voice.start()
                self.voice_button.configure(text="Desativar voz", fg=RED)
            self._append("system", f"Microfone selecionado: {label}.")
            if was_active:
                self._status("REINICIANDO MICROFONE", ACCENT)
            dialog.destroy()

        tk.Button(
            footer, text="Usar este microfone", command=apply_device,
            bg=ACCENT, fg=BG, relief="flat", padx=14, pady=8,
        ).pack(side="left")
        tk.Button(
            footer, text="Cancelar", command=dialog.destroy,
            bg=ALT, fg=FG, relief="flat", padx=14, pady=8,
        ).pack(side="right")

    def choose_image(self) -> None:
        if self.busy or self.pending:
            self._append("system", "Aguarde a tarefa atual terminar antes de anexar outra imagem.")
            return
        selected = filedialog.askopenfilename(
            parent=self.hud,
            title="Escolha uma imagem para a Luma analisar",
            filetypes=[
                ("Imagens compatíveis", "*.png *.jpg *.jpeg *.webp"),
                ("Todos os arquivos", "*"),
            ],
        )
        if not selected:
            return
        self.image_path = Path(selected)
        self.image_attachment_label.configure(text=self.image_path.name[:28])
        self.image_button.configure(text="Trocar imagem")
        self.image_clear_button.configure(state="normal")

    def clear_image(self) -> None:
        self.image_path = None
        self.image_attachment_label.configure(text="")
        self.image_button.configure(text="Anexar imagem")
        self.image_clear_button.configure(state="disabled")

    def send(self) -> None:
        text = self.entry.get().strip()
        if not text and self.image_path is None:
            return
        if not text:
            text = "Descreva a imagem anexada e me diga o que você percebe nela."
        self.entry.delete(0, "end")
        self._submit_text(text, self.image_path)

    def _submit_text(self, text: str, image_path: Path | None = None) -> None:
        if self.busy or self.pending:
            self._append("system", "Termine ou autorize a ação pendente antes de enviar outra mensagem.")
            return
        selected_image = image_path or self.image_path
        if selected_image is not None and selected_image == self.image_path:
            self.clear_image()
        display_text = text + (f" [Imagem anexada: {selected_image.name}]" if selected_image else "")
        self._append("user", display_text)
        self._show_hud(
            question=text,
            answer="Preparando a Luma…",
            status="CARREGANDO",
        )
        self.busy = True
        self.send_button.configure(state="disabled")
        self._status("PREPARANDO LUMA")
        self._cancel_model_idle_unload()
        if self.agent is None or self._model_unloading:
            self._queued_request = (text, selected_image)
            self._ensure_model_ready()
            return
        self._start_response_worker(text, selected_image)

    def _start_response_worker(
        self, text: str, image_path: Path | None = None
    ) -> None:
        self._cancel_model_idle_unload()
        threading.Thread(
            target=self._respond_worker,
            args=(text, image_path),
            name="luma-response",
            daemon=True,
        ).start()

    def set_autonomy_mode(self) -> None:
        self.settings.autonomous_mode = bool(self.autonomy_var.get())
        self.settings.save()
        if self.settings.autonomous_mode:
            self._append("system", "Autonomia contínua ativada. Vou executar automaticamente as ferramentas locais permitidas, sem confirmação por etapa.")
        else:
            self._append("system", "Autonomia contínua desativada. As próximas ações aguardarão sua aprovação.")

    def set_home_access(self) -> None:
        self.settings.full_home_access = bool(self.home_access_var.get())
        self.settings.save()
        self.roots_label.configure(text=self._roots_summary())
        if self.settings.full_home_access:
            self._append("system", "Acesso à pasta pessoal ativado. Você pode revogá-lo neste controle.")
        else:
            self._append("system", "Acesso à pasta pessoal revogado. Continuarei usando somente as pastas explicitamente autorizadas.")

    def set_desktop_access(self) -> None:
        self.settings.desktop_access_enabled = bool(self.desktop_access_var.get())
        self.settings.save()
        if self.settings.desktop_access_enabled:
            self._append(
                "system",
                "Acesso visual ativado. Posso ler nomes, funções e estados expostos pelo AT-SPI; "
                "não leio valores de campos de texto ou senhas e ainda não clico nem digito.",
            )
        else:
            self._append(
                "system",
                "Acesso visual ao desktop revogado. Não vou consultar a árvore AT-SPI.",
            )

    def set_voice_autostart(self) -> None:
        self.settings.voice_autostart = bool(self.voice_autostart_var.get())
        self.settings.voice_autostart_configured = True
        self.settings.save()
        if self.settings.voice_autostart:
            self._append("system", "A voz será ativada automaticamente quando a Luma estiver pronta nas próximas aberturas.")
        else:
            self._append("system", "A ativação automática foi desligada. O microfone continuará sob controle do botão Ativar voz.")

    def _activate_voice_on_startup(self) -> None:
        if self.settings.voice_autostart and not self.voice.active:
            self.toggle_voice()

    def toggle_voice(self) -> None:
        if self.voice.active:
            self.voice.stop()
            self._finish_assistant_stream()
            self.voice_button.configure(text="MIC OFF", fg=MUTED)
            self._append("system", "Microfone desligado.")
            self._status("MICROFONE DESATIVADO", MUTED)
            self._set_hud_status("PAUSA")
            self._schedule_model_idle_unload()
            return
        self.voice.start()
        self.voice_button.configure(text="MIC ON", fg=ACCENT)
        self._append(
            "system",
            "Escuta local ativada. Diga “Luma” e depois seu pedido.",
        )
        self._status("ESCUTA LOCAL ATIVA", ACCENT)
        self._set_hud_status("ESCUTA ATIVA")

    def _poll_voice(self) -> None:
        while True:
            try:
                event, payload = self.voice.events.get_nowait()
                if event == "command":
                    normalized = normalize_phrase(payload)
                    if normalized in {
                        "encerrar luma", "desligar luma", "desligue a luma",
                        "fechar luma", "encerrar assistente", "desligar",
                        "desliga", "desligue", "encerrar", "encerra",
                        "encerre", "fechar", "feche", "pode desligar",
                        "pode encerrar", "sair",
                    }:
                        self.close()
                    elif normalized in {"ative autonomia", "ativar autonomia", "ative o modo autonomo", "ativar o modo autonomo", "execute sem pedir confirmacao"}:
                        self.autonomy_var.set(True)
                        self.set_autonomy_mode()
                    elif normalized in {"desative autonomia", "desativar autonomia", "desligue autonomia", "desative o modo autonomo", "desativar o modo autonomo", "pare de executar automaticamente"}:
                        self.autonomy_var.set(False)
                        self.set_autonomy_mode()
                    elif normalized in {"ative acesso a pasta pessoal", "ativar acesso a pasta pessoal"}:
                        self.home_access_var.set(True)
                        self.set_home_access()
                    elif normalized in {"revogue acesso a pasta pessoal", "desative acesso a pasta pessoal", "desativar acesso a pasta pessoal"}:
                        self.home_access_var.set(False)
                        self.set_home_access()
                    elif normalized in {"ative acesso visual ao desktop", "ativar acesso visual ao desktop", "ative acesso visual", "ativar acesso visual"}:
                        self.desktop_access_var.set(True)
                        self.set_desktop_access()
                    elif normalized in {"revogue acesso visual ao desktop", "desative acesso visual ao desktop", "desativar acesso visual ao desktop", "pare de inspecionar o desktop"}:
                        self.desktop_access_var.set(False)
                        self.set_desktop_access()
                    elif normalized in {"desative a voz", "desligue o microfone", "desativar microfone", "desligar microfone", "pare de ouvir", "pare de me ouvir"}:
                        self.voice.stop()
                        self.voice_button.configure(text="Ativar voz", fg=ACCENT)
                        self._append("system", "Microfone desligado por comando de voz.")
                        self._status("LOCAL • PRONTA", ACCENT)
                    else:
                        self._submit_text(payload)
                elif event == "wake":
                    self._cancel_model_idle_unload()
                    self._show_hud(
                        question="",
                        answer="Estou ouvindo você…",
                        status="OUVINDO",
                    )
                    self._status("OUVINDO COMANDO", ACCENT)
                    self._ensure_model_ready()
                elif event == "interrupted":
                    self._cancel_assistant_stream()
                    self._status("INTERROMPIDA • MICROFONE ATIVO", ACCENT)
                elif event == "confirm":
                    if self.pending or self.agent_permission_waiting:
                        self.approve_action()
                elif event == "cancel":
                    if self.pending or self.agent_permission_waiting:
                        self.reject_action()
                elif event == "error":
                    self.voice_button.configure(text="Ativar voz", fg=ACCENT)
                    self._append("error", "Voz indisponível: " + payload)
                elif event == "listening":
                    self._status("MICROFONE ATIVO • DIGA LUMA", ACCENT)
                    self._set_hud_status("ESCUTA ATIVA • DIGA LUMA")
                elif event == "microphone_fallback":
                    self._append("system", payload)
                elif event == "speech_fallback" and not self._voice_fallback_notified:
                    self._voice_fallback_notified = True
                    self._append(
                        "system",
                        "A voz neural não pôde ser usada nesta reprodução; a Luma recorreu ao eSpeak NG. "
                        + payload[:240],
                    )
            except queue.Empty:
                break
        if self.root.winfo_exists():
            self.root.after(200, self._poll_voice)

    def _respond_worker(self, text: str, image_path: Path | None = None) -> None:
        try:
            image_data_url = None
            if image_path is not None:
                if not VISION_PROJECTOR.is_file():
                    raise RuntimeError(
                        "A visão local ainda não foi instalada. Feche a Luma, "
                        "abra ~/IA-Suprema no terminal e execute "
                        "'python scripts/download_vision_model.py'. Depois abra a IA novamente."
                    )
                if not image_path.is_file():
                    raise RuntimeError("A imagem selecionada não está mais disponível.")
                mime_type, _ = mimetypes.guess_type(image_path.name)
                if mime_type not in {"image/png", "image/jpeg", "image/webp"}:
                    raise RuntimeError("Use uma imagem PNG, JPG ou WEBP.")
                image_bytes = image_path.read_bytes()
                if len(image_bytes) > 8 * 1024 * 1024:
                    raise RuntimeError("A imagem precisa ter no máximo 8 MB.")
                image_data_url = (
                    f"data:{mime_type};base64,"
                    + base64.b64encode(image_bytes).decode("ascii")
                )
            result = self.agent.respond(
                text,
                image_data_url=image_data_url,
                image_name=image_path.name if image_path else None,
            )
            self.root.after(0, lambda: self._show(result))
        except Exception as exc:
            message = str(exc)
            self.root.after(0, lambda: self._finish_error(message))

    def _show_pending_action(self, result: dict) -> None:
        self.pending = result
        tool = result.get("tool", "")
        arguments = result.get("arguments", {})

        if tool == "analyze_memory":
            preview = (
                "Vou consultar a memória RAM do Linux.\n\n"
                "Vou separar RAM total, em uso, disponível, cache, swap e os 10 processos "
                "que mais consomem memória. A consulta é somente leitura e não precisa "
                "de acesso a arquivos."
            )
        elif tool == "analyze_storage":
            folder = arguments.get("path", "pasta autorizada")
            preview = (
                "Vou verificar o que está ocupando espaço.\n\n"
                f"Pasta: {folder}\n\n"
                "A análise é somente leitura. Vou listar os diretórios e arquivos "
                "maiores; nada será apagado ou modificado."
            )
        elif tool == "edit_text":
            old_lines = str(arguments.get("find_text", "")).splitlines(keepends=True)
            new_lines = str(arguments.get("replacement_text", "")).splitlines(keepends=True)
            diff = "".join(unified_diff(
                old_lines,
                new_lines,
                fromfile="antes",
                tofile="depois",
            ))
            preview = "\n".join([
                result.get("reason", "Alteração de arquivo solicitada."),
                "",
                "Operação: editar um trecho",
                f"Arquivo: {arguments.get('path', '(caminho ausente)')}",
                "",
                diff.rstrip() or "(sem diferenças)",
                "",
                "Um backup será criado antes da alteração.",
            ])
        elif tool in {"create_file", "replace_file"}:
            content_preview = str(arguments.get("content", ""))
            if len(content_preview) > 4000:
                content_preview = content_preview[:4000] + "\n... prévia reduzida."
            preview = "\n".join([
                result.get("reason", "Alteração de arquivo solicitada."),
                "",
                f"Operação: { 'criar arquivo' if tool == 'create_file' else 'substituir arquivo' }",
                f"Arquivo: {arguments.get('path', '(caminho ausente)')}",
                "",
                "Conteúdo proposto:",
                content_preview or "(arquivo vazio)",
                "",
                "A operação só será executada após sua autorização."
                + (" Um backup será criado." if tool == "replace_file" else ""),
            ])
        elif tool == "remember_fact":
            preview = "\n".join([
                result.get("reason", "Salvar informação duradoura."),
                "",
                "Memória a salvar:",
                str(arguments.get("key", "")),
                str(arguments.get("value", "")),
            ])
        elif tool == "apply_text_changes":
            changes = arguments.get("changes", [])
            preview_lines = [
                result.get("reason", "Alteração de código solicitada."),
                "",
                f"Operação: editar vários arquivos ({len(changes)} arquivos)",
            ]
            for index, change in enumerate(changes, 1):
                preview_lines.extend(["", f"[{index}] {change.get('path', '(caminho ausente)')}"])
                old_lines = str(change.get("find_text", "")).splitlines(keepends=True)
                new_lines = str(change.get("replacement_text", "")).splitlines(keepends=True)
                diff = "".join(unified_diff(
                    old_lines,
                    new_lines,
                    fromfile="antes",
                    tofile="depois",
                ))
                preview_lines.append(diff.rstrip() or "(sem diferenças)")
            preview = "\n".join(preview_lines)
        else:
            labels = {
                "analyze_memory": "Consultar RAM e processos (somente leitura)",
                "inspect_desktop": "Ler nomes e estados de controles do desktop (somente leitura)",
                "analyze_storage": "Analisar armazenamento (somente leitura)",
                "list_directory": "Listar pasta",
                "read_file": "Ler arquivo",
                "create_directory": "Criar pasta",
                "search_text": "Pesquisar nos arquivos",
                "create_file": "Criar arquivo",
                "edit_text": "Editar trecho de arquivo",
                "replace_file": "Substituir arquivo",
                "rename_path": "Renomear item",
                "move_path": "Mover item",
                "send_to_trash": "Enviar para a lixeira",
                "open_path": "Abrir arquivo ou pasta",
                "open_application": "Abrir aplicativo",
                "open_terminal": "Abrir terminal",
                "open_project": "Abrir projeto Godot",
                "run_safe_command": "Executar diagnóstico permitido",
                "remember_fact": "Salvar memória",
                "forget_fact": "Remover memória",
                "delegate_code_task": "Enviar tarefa a um agente auxiliar e receber a resposta pela Luma",
            }
            detail_labels = {
                "path": "Local",
                "destination": "Destino",
                "new_name": "Novo nome",
                "query": "Pesquisa",
                "mode": "Modo",
                "command": "Diagnóstico",
                "start_line": "Linha inicial",
                "end_line": "Linha final",
                "key": "Memória",
                "agent_id": "Agente auxiliar",
                "prompt": "Tarefa que será enviada",
            }
            preview_lines = [
                result.get("reason", "A Luma precisa da sua autorização."),
                "",
                f"Operação: {labels.get(tool, 'Ação solicitada')}",
            ]
            for key, value in arguments.items():
                if key in {"expected_sha256", "find_text", "replacement_text", "changes"}:
                    continue
                if key == "content":
                    preview_lines.append(f"Conteúdo proposto: {len(str(value))} caracteres")
                    continue
                label = detail_labels.get(key)
                if label:
                    shown = str(value)
                    if key == "prompt" and len(shown) > 3500:
                        shown = shown[:3500] + "\n... prévia reduzida."
                    preview_lines.append(f"{label}: {shown}")
            if tool in {"edit_text", "replace_file"}:
                preview_lines.append(
                    "O conteúdo só será alterado após sua autorização; um backup será criado."
                )
            preview = "\n".join(preview_lines)

        if len(preview) > 14000:
            preview = preview[:14000] + "\n... prévia reduzida para manter a janela responsiva."
        self._append("action", preview)
        self._show_hud(
            answer="Revise a ação e confirme ou cancele aqui no HUD.",
            status="CONFIRMAÇÃO NECESSÁRIA",
        )
        self.action_bar.pack(fill="x", before=self.composer, padx=22, pady=(0, 8))
        self.approve.pack(side="left")
        self.reject.pack(side="left", padx=8)
        self.send_button.configure(state="disabled")
        self._status("AGUARDANDO CONFIRMAÇÃO")
        self.voice.set_confirmation_pending(True)
        self.voice.speak("Ação pendente. Diga confirmar ação ou cancelar ação.")

    def _show(self, result: dict) -> None:
        self.busy = False
        if result.get("kind") == "action":
            self._show_pending_action(result)
        else:
            self.pending = None
            self.voice.set_confirmation_pending(False)
            self.action_bar.pack_forget()
            self.approve.configure(state="normal")
            self.send_button.configure(state="normal")
            answer = result.get("text", "")
            self._append_assistant_response(answer)
            self._status("LOCAL • PRONTA", ACCENT)

    def _request_agent_permission(self, permission: dict) -> bool:
        """Ask the user inside Luma before an auxiliary CLI receives a one-time approval."""
        event = threading.Event()
        decision = {"approved": False}

        def present() -> None:
            try:
                if not self.root.winfo_exists():
                    event.set()
                    return
                payload = permission.get("payload") or {}
                request = payload.get("request") or {}
                details = request.get("toolCall") or request.get("item") or request
                lines = [
                    f"Agente auxiliar: {permission.get('provider', 'agente')}",
                    f"Tipo de solicitação: {permission.get('method', 'autorização')}",
                ]
                for key, label in (
                    ("title", "Ação"), ("command", "Comando"),
                    ("cwd", "Pasta de trabalho"), ("path", "Arquivo"),
                    ("filePath", "Arquivo"), ("reason", "Motivo"),
                    ("description", "Descrição"),
                ):
                    value = details.get(key) if isinstance(details, dict) else None
                    if isinstance(value, (str, int, float)) and str(value).strip():
                        lines.append(f"{label}: {str(value)[:1800]}")
                lines.extend([
                    "",
                    "O agente está aguardando. Autorizar libera somente esta solicitação.",
                    "Recusar envia a decisão de negação ao agente.",
                ])
                self.agent_permission_waiting = {
                    "event": event,
                    "decision": decision,
                }
                self._append("action", "\n".join(lines))
                self._show_hud(
                    answer="Um agente auxiliar precisa de autorização. Revise a solicitação e decida aqui.",
                    status="AUTORIZAÇÃO DO AGENTE",
                )
                self.action_bar.pack(fill="x", before=self.composer, padx=22, pady=(0, 8))
                self.approve.configure(text="PERMITIR UMA VEZ", state="normal")
                self.reject.configure(text="RECUSAR", state="normal")
                self.send_button.configure(state="disabled")
                self._status("AGUARDANDO AUTORIZAÇÃO DO AGENTE")
                self.voice.set_confirmation_pending(True)
                self.voice.speak("O agente precisa de autorização. Diga confirmar ação ou cancelar ação.")
            except Exception:
                decision["approved"] = False
                event.set()

        try:
            self.root.after(0, present)
        except tk.TclError:
            return False
        if not event.wait(timeout=540):
            try:
                self.root.after(0, lambda: self._finish_agent_permission(False))
            except tk.TclError:
                pass
            return False
        return bool(decision["approved"])

    def _finish_agent_permission(self, approved: bool) -> None:
        waiting = self.agent_permission_waiting
        if waiting is None:
            return
        self.agent_permission_waiting = None
        waiting["decision"]["approved"] = bool(approved)
        waiting["event"].set()
        self.voice.set_confirmation_pending(False)
        self.action_bar.pack_forget()
        self.approve.configure(text="CONFIRMAR", state="normal")
        self.reject.configure(text="CANCELAR", state="normal")
        self.send_button.configure(state="disabled" if self.busy else "normal")
        if self.busy:
            self._status("AGENTE TRABALHANDO")
            self._show_hud(
                answer="Autorização enviada. A Luma continuará acompanhando a tarefa.",
                status="AGENTE TRABALHANDO",
            )
        else:
            self._status("LOCAL • PRONTA", ACCENT)

    def approve_action(self) -> None:
        if self.agent_permission_waiting is not None:
            self._finish_agent_permission(True)
            return
        if not self.pending or self.busy or not self.agent:
            return
        action, self.pending = self.pending, None
        self.voice.set_confirmation_pending(False)
        self.action_bar.pack_forget()
        self.busy = True
        self.approve.configure(state="disabled")
        if action.get("tool") == "delegate_code_task":
            self._status("AGENTE TRABALHANDO")
            self._show_hud(
                answer="Vou encaminhar a tarefa ao agente e trazer a resposta nesta conversa.",
                status="AGENTE TRABALHANDO",
            )
            self.voice.speak("Vou encaminhar a tarefa e trago o resultado aqui.")
        else:
            self._status("EXECUTANDO AÇÃO AUTORIZADA")
        threading.Thread(target=self._execute_worker, args=(action,), daemon=True).start()

    def _execute_worker(self, action: dict) -> None:
        try:
            outcome = self.agent.execute_approved(action) if self.agent else {
                "result": "Agente indisponível.",
                "next": {"kind": "message", "text": "Agente indisponível."},
            }
            outcome["tool"] = action.get("tool", "")
            self.root.after(0, lambda: self._finish_action(outcome))
        except Exception as exc:
            message = str(exc)
            self.root.after(0, lambda: self._finish_action_error(message))

    def _finish_action(self, outcome: dict) -> None:
        self.busy = False
        self.approve.configure(state="normal")
        result = outcome.get("result", "Ação processada.")
        if outcome.get("tool") != "delegate_code_task":
            self._append("result", result)
        next_step = outcome.get("next", {"kind": "message", "text": ""})
        if next_step.get("kind") == "action":
            self._show_pending_action(next_step)
            return
        self.pending = None
        self.voice.set_confirmation_pending(False)
        self.send_button.configure(state="normal")
        answer = next_step.get("text", "")
        if answer:
            self._append_assistant_response(answer)
        self._status("LOCAL • PRONTA", ACCENT)

    def _finish_action_error(self, message: str) -> None:
        self.busy = False
        self.approve.configure(state="normal")
        self.send_button.configure(state="normal")
        self.pending = None
        self.voice.set_confirmation_pending(False)
        if self.agent:
            self.agent.cancel_chain()
        self._append("error", "A ação não foi concluída: " + message)
        self._status("LOCAL • PRONTA", ACCENT)
        self.voice.speak("Não consegui concluir a ação.")

    def _finish_error(self, message: str) -> None:
        self.busy = False
        self.send_button.configure(state="normal")
        self._append("error", message)
        self._show_hud(answer=message, status="ERRO")
        self._schedule_hud_hide(12000)
        self._status("ERRO", RED)
        self.voice.speak("Ocorreu um erro.")
        self._schedule_model_idle_unload()

    def reject_action(self) -> None:
        if self.agent_permission_waiting is not None:
            self._finish_agent_permission(False)
            return
        if self.pending:
            self.pending = None
            self.voice.set_confirmation_pending(False)
            if self.agent:
                self.agent.cancel_chain()
            self.action_bar.pack_forget()
            self.send_button.configure(state="normal")
            self._append("system", "Ação recusada. Nenhuma alteração foi feita.")
            self._status("LOCAL • PRONTA", ACCENT)

    def clear_conversation(self) -> None:
        if not messagebox.askyesno("Limpar conversa", "Apagar o histórico local desta conversa?", parent=self.root):
            return
        self._cancel_assistant_stream()
        self.memory.clear()
        self.chat.configure(state="normal")
        self.chat.delete("1.0", "end")
        self.chat.configure(state="disabled")
        self._append("system", "Histórico apagado.")

    def hide_main_window(self) -> None:
        """Hide the desktop HUD but keep Luma's wake-word listener running."""
        self._hide_hud()
        if not self.busy and self.pending is None:
            self._schedule_model_idle_unload()

    def close(self) -> None:
        self._cancel_assistant_stream()
        for timer in (
            self._hud_hide_timer, self._hud_fade_timer,
            self._hud_pulse_timer, self._idle_unload_timer,
        ):
            if timer is not None:
                try:
                    self.root.after_cancel(timer)
                except tk.TclError:
                    pass
        self._hud_hide_timer = None
        self._hud_fade_timer = None
        self._hud_pulse_timer = None
        self._idle_unload_timer = None
        if self.agent_permission_waiting is not None:
            self._finish_agent_permission(False)
        self.voice.stop()
        self.runtime.stop()
        if self.hud is not None:
            try:
                self.hud.destroy()
            except tk.TclError:
                pass
        self.root.destroy()


def _notify_systemd_ready() -> None:
    """Tell a Type=notify user service that its UI and signal hooks are ready."""
    address = os.environ.get("NOTIFY_SOCKET")
    if not address:
        return
    if address.startswith("@"):
        address = "\0" + address[1:]
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as notifier:
            notifier.connect(address)
            notifier.sendall(b"READY=1\nSTATUS=Luma aguardando a palavra de ativacao")
    except OSError:
        # Running manually outside systemd is supported too.
        pass


def main() -> None:
    root = tk.Tk()
    app_holder: dict[str, LumaApp | None] = {"app": None}
    pending_open = {"value": False}

    def show_panel(_signum=None, _frame=None) -> None:
        app = app_holder["app"]
        if app is None:
            pending_open["value"] = True
            return
        try:
            root.after(0, app._open_main_window)
        except tk.TclError:
            pass

    if hasattr(signal, "SIGUSR1"):
        signal.signal(signal.SIGUSR1, show_panel)

    def shutdown(_signum=None, _frame=None) -> None:
        app = app_holder["app"]
        if app is None:
            return
        try:
            root.after(0, app.close)
        except tk.TclError:
            pass

    for termination_signal in (signal.SIGTERM, signal.SIGINT):
        signal.signal(termination_signal, shutdown)

    app = LumaApp(root)
    app_holder["app"] = app
    if pending_open["value"]:
        root.after(0, app._open_main_window)
    _notify_systemd_ready()
    root.mainloop()


if __name__ == "__main__":
    main()
