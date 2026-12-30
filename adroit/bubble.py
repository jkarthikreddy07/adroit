"""Dynamic Island + iridescent glowing orb voice bubble for ADROIT.

Inspired by modern liquid-glass voice overlays:
- Top-center dark glossy pill with a subtle rim highlight
- Multi-layer animated aurora wave ribbon inside a dark glass orb
  (coral/amber -> warm gold-white -> electric cyan/blue -> violet)
- Smooth state transitions: LISTENING, TRANSCRIBING/PROCESSING, REPLY, ERROR
"""

import math
import tkinter as tk
from typing import Callable, Optional

BUBBLE_BG = "#0A0A0D"
BUBBLE_BORDER = "#3A3A44"
ORB_RIM = "#525260"
ORB_FILL = "#050507"
FG = "#F4F4F5"
MUTED = "#A1A1AA"

# Iridescent aurora palette (layered ribbons inside the orb)
_RIBBONS_LISTEN = [
    ("#FF7A3D", 4.5, 0.0, 1.0),   # warm coral-orange glow
    ("#A855F7", 4.0, 1.8, 0.85),  # soft violet wave
    ("#2563EB", 3.5, 3.1, 0.9),   # electric blue
    ("#38BDF8", 2.5, 4.2, 0.75),  # cyan shimmer
    ("#FEF3C7", 1.8, 2.5, 0.65),  # bright gold-white core
]

_RIBBONS_PROCESS = [
    ("#38BDF8", 4.5, 0.0, 1.1),
    ("#818CF8", 4.0, 1.6, 1.0),
    ("#C084FC", 3.5, 3.2, 0.95),
    ("#E0F2FE", 1.8, 2.1, 0.75),
]

_RIBBONS_REPLY = [
    ("#22C55E", 3.8, 0.0, 0.7),
    ("#34D399", 2.6, 1.8, 0.55),
    ("#ECFDF5", 1.6, 3.1, 0.45),
]


class VoiceBubble:
    """Top-center Dynamic Island floating overlay with an animated iridescent orb."""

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
        self._mode = "listening"  # "listening", "processing", "reply", "error"
        self._anim_id: str | None = None
        self._hide_id: str | None = None

    def _ensure_window(self) -> None:
        if self.win is not None and self.win.winfo_exists():
            return
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-alpha", 0.95)
        except Exception:
            pass
        win.configure(bg=BUBBLE_BG, highlightbackground=BUBBLE_BORDER, highlightthickness=1)

        w, h = 500, 96
        sw = win.winfo_screenwidth()
        x = (sw - w) // 2
        y = 18  # Top-center Dynamic Island placement
        win.geometry(f"{w}x{h}+{x}+{y}")

        row = tk.Frame(win, bg=BUBBLE_BG)
        row.pack(fill="both", expand=True, padx=16, pady=12)

        self.canvas = tk.Canvas(
            row, width=68, height=68, bg=BUBBLE_BG, highlightthickness=0, bd=0
        )
        self.canvas.pack(side="left", padx=(0, 14))

        text_col = tk.Frame(row, bg=BUBBLE_BG)
        text_col.pack(side="left", fill="both", expand=True)

        self.title_lbl = tk.Label(
            text_col,
            text="ADROIT  •  LISTENING",
            bg=BUBBLE_BG,
            fg="#38BDF8",
            font=("Segoe UI", 8, "bold"),
            anchor="w",
        )
        self.title_lbl.pack(fill="x", pady=(4, 2))

        self.text_lbl = tk.Label(
            text_col,
            text="Listening...",
            bg=BUBBLE_BG,
            fg=FG,
            font=("Segoe UI", 11),
            anchor="w",
            justify="left",
            wraplength=360,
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
        self._mode = "listening"
        if self.title_lbl:
            self.title_lbl.config(text="ADROIT  •  LISTENING", fg="#38BDF8")
        if self.text_lbl:
            self.text_lbl.config(text=initial_text, fg=FG)
        if self.win:
            self.win.deiconify()
            self.win.lift()
        self._animate()

    def update_transcript(self, text: str, state: str = "TRANSCRIBING") -> None:
        self._ensure_window()
        self._active = True
        self._mode = "processing"
        if self.title_lbl:
            self.title_lbl.config(text=f"ADROIT  •  {state}", fg="#C084FC")
        if self.text_lbl:
            self.text_lbl.config(text=text, fg=FG)
        if self.win:
            self.win.deiconify()
            self.win.lift()
        if not self._anim_id:
            self._animate()

    def show_reply(self, reply: str, transcript: str = "", auto_hide_ms: int = 4000) -> None:
        self._cancel_timers()
        self._ensure_window()
        self._active = True
        self._mode = "reply"
        if self.title_lbl:
            title = f"ADROIT  •  {transcript[:36]}" if transcript else "ADROIT"
            self.title_lbl.config(text=title.upper(), fg="#22C55E")
        if self.text_lbl:
            self.text_lbl.config(text=reply[:150], fg=FG)
        self._draw_orb()
        self._hide_id = self.root.after(auto_hide_ms, self.hide)

    def show_error(self, message: str, auto_hide_ms: int = 3500) -> None:
        self._cancel_timers()
        self._ensure_window()
        self._active = False
        self._mode = "error"
        if self.title_lbl:
            self.title_lbl.config(text="ADROIT  •  VOICE", fg="#F87171")
        if self.text_lbl:
            self.text_lbl.config(text=message[:140], fg=MUTED)
        self._draw_orb()
        self._hide_id = self.root.after(auto_hide_ms, self.hide)

    def hide(self) -> None:
        self._cancel_timers()
        self._active = False
        if self.win is not None and self.win.winfo_exists():
            self.win.destroy()
        self.win = None

    def _draw_orb(self) -> None:
        if self.canvas is None or not self.canvas.winfo_exists():
            return
        self.canvas.delete("all")
        cx, cy = 34, 34
        r = 28

        # Subtle outer ambient halo
        pulse = (math.sin(self._phase) + 1.0) / 2.0
        halo_color = (
            "#1E3A5F" if self._mode == "listening"
            else "#312E81" if self._mode == "processing"
            else "#14532D" if self._mode == "reply"
            else "#27272A"
        )
        self.canvas.create_oval(
            cx - r - 3, cy - r - 3, cx + r + 3, cy + r + 3,
            outline=halo_color, width=2, fill="",
        )

        # Dark obsidian glass sphere
        self.canvas.create_oval(
            cx - r, cy - r, cx + r, cy + r,
            fill=ORB_FILL, outline=ORB_RIM, width=1.5,
        )

        # Flowing iridescent aurora ribbons clipped inside the sphere
        ribbons = (
            _RIBBONS_LISTEN if self._mode == "listening"
            else _RIBBONS_PROCESS if self._mode == "processing"
            else _RIBBONS_REPLY if self._mode == "reply"
            else [("#71717A", 2.0, 0.0, 0.25)]
        )
        for color, width, offset, amp_scale in ribbons:
            pts: list[float] = []
            steps = 28
            for i in range(steps + 1):
                t = i / steps
                x = cx - (r - 2) + t * 2 * (r - 2)
                # Smooth envelope so ribbons taper gently into the orb's edges
                env = math.sin(t * math.pi)
                amp = 9.0 * amp_scale * env * (0.65 + 0.35 * pulse)
                y = cy + math.sin(t * 2.4 * math.pi + self._phase + offset) * amp
                pts.extend([x, y])
            if len(pts) >= 4:
                self.canvas.create_line(
                    *pts, fill=color, width=width, smooth=True, capstyle="round"
                )

        # Top glass specular highlight arc
        self.canvas.create_arc(
            cx - r + 5, cy - r + 3, cx + r - 5, cy + r - 3,
            start=40, extent=100, style="arc", outline="#3F3F46", width=1.2,
        )

        # Re-stroke crisp orb rim so ribbons appear tucked inside the glass
        self.canvas.create_oval(
            cx - r, cy - r, cx + r, cy + r,
            fill="", outline=ORB_RIM, width=1.5,
        )

    def _animate(self) -> None:
        if not self._active or self._mode not in ("listening", "processing"):
            return
        self._phase += 0.20 if self._mode == "listening" else 0.30
        self._draw_orb()
        self._anim_id = self.root.after(33, self._animate)
