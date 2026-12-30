"""Siri-style floating voice activation bubble for ADROIT."""

import math
import tkinter as tk
from typing import Callable, Optional

BUBBLE_BG = "#111115"
BUBBLE_BORDER = "#2F2F38"
FG = "#F4F4F5"
MUTED = "#A1A1AA"
ACCENT = "#E53935"
ACCENT_GLOW = "#FF6B6B"


class VoiceBubble:
    """Floating bottom-center pill overlay inspired by Hey Siri."""

    def __init__(
        self,
        root: tk.Tk,
        on_submit_text: Optional[Callable[[str], None]] = None,
    ) -> None:
        self.root = root
        self.on_submit_text = on_submit_text
        self.win: tk.Toplevel | None = None
        self.canvas: tk.Canvas | None = None
        self.title_lbl: tk.Label | None = None
        self.text_lbl: tk.Label | None = None
        self._phase = 0.0
        self._active = False
        self._listening = False
        self._anim_id: str | None = None
        self._hide_id: str | None = None

    def _ensure_window(self) -> None:
        if self.win is not None and self.win.winfo_exists():
            return
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-alpha", 0.96)
        except Exception:
            pass
        win.configure(bg=BUBBLE_BG, highlightbackground=BUBBLE_BORDER, highlightthickness=1)

        w, h = 480, 92
        sw = win.winfo_screenwidth()
        sh = win.winfo_screenheight()
        x = (sw - w) // 2
        y = sh - h - 76
        win.geometry(f"{w}x{h}+{x}+{y}")

        row = tk.Frame(win, bg=BUBBLE_BG)
        row.pack(fill="both", expand=True, padx=16, pady=12)

        self.canvas = tk.Canvas(
            row, width=56, height=56, bg=BUBBLE_BG, highlightthickness=0, bd=0
        )
        self.canvas.pack(side="left", padx=(0, 14))

        text_col = tk.Frame(row, bg=BUBBLE_BG)
        text_col.pack(side="left", fill="both", expand=True)

        self.title_lbl = tk.Label(
            text_col,
            text="ADROIT • LISTENING",
            bg=BUBBLE_BG,
            fg=ACCENT,
            font=("Segoe UI", 8, "bold"),
            anchor="w",
        )
        self.title_lbl.pack(fill="x", pady=(2, 2))

        self.text_lbl = tk.Label(
            text_col,
            text="Speak now...",
            bg=BUBBLE_BG,
            fg=FG,
            font=("Segoe UI", 12),
            anchor="w",
            justify="left",
            wraplength=350,
        )
        self.text_lbl.pack(fill="x")

        close_btn = tk.Label(
            row,
            text="✕",
            bg=BUBBLE_BG,
            fg=MUTED,
            font=("Segoe UI", 10, "bold"),
            cursor="hand2",
            padx=4,
        )
        close_btn.pack(side="right", anchor="n")
        close_btn.bind("<Button-1>", lambda _e: self.hide())

        self.win = win

    def _cancel_timers(self) -> None:
        if self._hide_id:
            try:
                self.root.after_cancel(self._hide_id)
            except Exception:
                pass
            self._hide_id = None
        if self._anim_id:
            try:
                self.root.after_cancel(self._anim_id)
            except Exception:
                pass
            self._anim_id = None

    def show_listening(self, initial_text: str = "Listening...") -> None:
        self._cancel_timers()
        self._ensure_window()
        self._active = True
        self._listening = True
        if self.title_lbl:
            self.title_lbl.config(text="ADROIT  •  LISTENING", fg=ACCENT)
        if self.text_lbl:
            self.text_lbl.config(text=initial_text, fg=FG)
        if self.win:
            self.win.deiconify()
            self.win.lift()
        self._animate()

    def update_transcript(self, text: str, state: str = "TRANSCRIBING") -> None:
        self._ensure_window()
        if self.title_lbl:
            self.title_lbl.config(text=f"ADROIT  •  {state}", fg=ACCENT_GLOW)
        if self.text_lbl:
            self.text_lbl.config(text=text, fg=FG)
        if self.win:
            self.win.deiconify()
            self.win.lift()

    def show_reply(self, reply: str, transcript: str = "", auto_hide_ms: int = 3800) -> None:
        self._cancel_timers()
        self._ensure_window()
        self._listening = False
        if self.title_lbl:
            title = f"ADROIT  •  {transcript[:36]}" if transcript else "ADROIT"
            self.title_lbl.config(text=title.upper(), fg="#22C55E")
        if self.text_lbl:
            self.text_lbl.config(text=reply[:140], fg=FG)
        self._draw_orb(pulse=0.0, color="#22C55E")
        self._hide_id = self.root.after(auto_hide_ms, self.hide)

    def show_error(self, message: str, auto_hide_ms: int = 3500) -> None:
        self._cancel_timers()
        self._ensure_window()
        self._listening = False
        if self.title_lbl:
            self.title_lbl.config(text="ADROIT  •  VOICE", fg=ACCENT)
        if self.text_lbl:
            self.text_lbl.config(text=message[:140], fg=MUTED)
        self._draw_orb(pulse=0.0, color=MUTED)
        self._hide_id = self.root.after(auto_hide_ms, self.hide)

    def hide(self) -> None:
        self._cancel_timers()
        self._active = False
        self._listening = False
        if self.win is not None and self.win.winfo_exists():
            self.win.destroy()
        self.win = None

    def _draw_orb(self, pulse: float, color: str = ACCENT) -> None:
        if self.canvas is None or not self.canvas.winfo_exists():
            return
        self.canvas.delete("all")
        cx, cy = 28, 28
        # Outer pulsing glow ring
        r_outer = 18 + pulse * 8
        self.canvas.create_oval(
            cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer,
            outline=color, width=2, fill="",
        )
        # Middle ring
        r_mid = 13 + pulse * 4
        self.canvas.create_oval(
            cx - r_mid, cy - r_mid, cx + r_mid, cy + r_mid,
            outline=ACCENT_GLOW if color == ACCENT else color, width=1.5, fill="",
        )
        # Solid core dot
        r_core = 8 + pulse * 1.5
        self.canvas.create_oval(
            cx - r_core, cy - r_core, cx + r_core, cy + r_core,
            fill=color, outline="",
        )

    def _animate(self) -> None:
        if not self._active or not self._listening:
            return
        self._phase += 0.22
        pulse = (math.sin(self._phase) + 1.0) / 2.0
        self._draw_orb(pulse, ACCENT)
        self._anim_id = self.root.after(45, self._animate)
