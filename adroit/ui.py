"""ADROIT Essential Space - Simple, minimal Nothing-OS-inspired desktop UI."""

import os
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Dict

from adroit import database as db
from adroit import docs
from adroit.agent import check_ollama, classify_input, process_command
from adroit.bubble import VoiceBubble
from adroit.config import load_config, save_config
from adroit.scheduler import TaskScheduler
from adroit.voice import speak
from adroit.wake import GlobalHotkeyListener, WakeWordService, listen_once_offline

# Minimal Nothing-inspired dark palette
BG = "#0D0D0F"
CARD = "#16161A"
CARD_HOVER = "#1E1E24"
BORDER = "#2A2A32"
FG = "#F4F4F5"
MUTED = "#A1A1AA"
ACCENT = "#E53935"
ACCENT_SOFT = "#2D1618"
GREEN = "#22C55E"


class HudToast:
    """Subtle top-right floating HUD notification."""

    def __init__(self, root: tk.Tk):
        self.root = root
        self.win: tk.Toplevel | None = None
        self._after_id: str | None = None

    def show(self, title: str, message: str, duration_ms: int = 4200) -> None:
        if self.win is not None and self.win.winfo_exists():
            self.win.destroy()
        if self._after_id:
            try:
                self.root.after_cancel(self._after_id)
            except Exception:
                pass

        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=CARD, highlightbackground=BORDER, highlightthickness=1)

        sw = win.winfo_screenwidth()
        w, h = 340, 88
        win.geometry(f"{w}x{h}+{sw - w - 24}+28")

        tk.Label(
            win, text=title.upper(), bg=CARD, fg=ACCENT, font=("Segoe UI", 8, "bold")
        ).pack(anchor="w", padx=14, pady=(12, 2))
        tk.Label(
            win,
            text=message[:120],
            bg=CARD,
            fg=FG,
            font=("Segoe UI", 10),
            wraplength=310,
            justify="left",
        ).pack(anchor="w", padx=14, pady=(0, 12))

        self.win = win
        self._after_id = self.root.after(duration_ms, self.hide)

    def hide(self) -> None:
        if self.win is not None and self.win.winfo_exists():
            self.win.destroy()
        self.win = None


class AdroitApp:
    def __init__(self) -> None:
        db.init_db()
        self.cfg = load_config()
        self.root = tk.Tk()
        self.root.title("ADROIT — Essential Space")
        self.root.geometry("920x660")
        self.root.minsize(760, 520)
        self.root.configure(bg=BG)
        ico_path = Path(__file__).resolve().parent.parent / "assets" / "adroit.ico"
        if ico_path.exists():
            try:
                self.root.iconbitmap(str(ico_path))
            except Exception:
                pass

        self.hud = HudToast(self.root)
        self.bubble = VoiceBubble(self.root)
        self.active_tab = "saved"
        self.status_var = tk.StringVar(value="Ready.")
        self.cmd_var = tk.StringVar()
        self.search_var = tk.StringVar()

        self._setup_styles()
        self._build_header()
        self._build_command_bar()
        self._build_tabs()
        self._build_content_area()
        self._build_status_bar()

        self.scheduler = TaskScheduler(self._on_task_due)
        self.scheduler.start()

        # Background voice activation ("Hey Adroit") + global hotkey (Ctrl+Alt+A)
        self.wake_service = WakeWordService(
            on_wake=lambda: self.root.after(0, self._on_wake_triggered),
            on_command=lambda txt: self.root.after(0, lambda t=txt: self._on_voice_transcript(t)),
            on_empty=lambda: self.root.after(0, lambda: self.bubble.show_error("Didn't catch a command.")),
            on_status=lambda msg: self.root.after(0, lambda m=msg: self.status_var.set(m)),
        )
        self.hotkey_listener = GlobalHotkeyListener(
            on_trigger=lambda: self.root.after(0, self.run_voice)
        )
        self.hotkey_listener.start()
        if self.cfg.get("voice", {}).get("wake_word_enabled", False):
            self.wake_service.start()

        self.refresh_view()
        self.root.after(1000, self._tick_tasks)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _setup_styles(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TScrollbar", background=CARD, troughcolor=BG, bordercolor=BG)

    def _build_header(self) -> None:
        header = tk.Frame(self.root, bg=BG, height=62)
        header.pack(fill="x", padx=22, pady=(16, 8))

        left = tk.Frame(header, bg=BG)
        left.pack(side="left")
        tk.Label(
            left, text="ADROIT", bg=BG, fg=FG, font=("Segoe UI", 18, "bold")
        ).pack(side="left")
        tk.Label(
            left, text="  •  ESSENTIAL SPACE", bg=BG, fg=MUTED, font=("Segoe UI", 9, "bold")
        ).pack(side="left", pady=(4, 0))

        right = tk.Frame(header, bg=BG)
        right.pack(side="right")

        self.wake_btn = tk.Button(
            right,
            text=self._wake_label(),
            command=self._toggle_wake_word,
            bg=ACCENT_SOFT if self.cfg.get("voice", {}).get("wake_word_enabled", False) else CARD,
            fg=ACCENT if self.cfg.get("voice", {}).get("wake_word_enabled", False) else MUTED,
            activebackground=CARD_HOVER,
            activeforeground=FG,
            relief="flat",
            bd=0,
            padx=12,
            pady=7,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
        )
        self.wake_btn.pack(side="left", padx=(0, 8))

        self.mode_btn = tk.Button(
            right,
            text=self._mode_label(),
            command=self._toggle_output_mode,
            bg=CARD,
            fg=FG,
            activebackground=CARD_HOVER,
            activeforeground=FG,
            relief="flat",
            bd=0,
            padx=12,
            pady=7,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
        )
        self.mode_btn.pack(side="left", padx=(0, 8))

        tk.Button(
            right,
            text="⚙  Models & Settings",
            command=self.open_settings,
            bg=CARD,
            fg=FG,
            activebackground=CARD_HOVER,
            activeforeground=FG,
            relief="flat",
            bd=0,
            padx=14,
            pady=7,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
        ).pack(side="left")

    def _wake_label(self) -> str:
        on = self.cfg.get("voice", {}).get("wake_word_enabled", False)
        return "🎙 Wake: ON" if on else "🎙 Wake: OFF"

    def _toggle_wake_word(self) -> None:
        cur = bool(self.cfg.get("voice", {}).get("wake_word_enabled", False))
        new_val = not cur
        self.cfg.setdefault("voice", {})["wake_word_enabled"] = new_val
        save_config(self.cfg)
        self.wake_btn.config(
            text=self._wake_label(),
            bg=ACCENT_SOFT if new_val else CARD,
            fg=ACCENT if new_val else MUTED,
        )
        if new_val:
            self.wake_service.start()
            self._notify("Voice Wake", 'Listening for "Hey Adroit" in the background (or press Ctrl+Alt+A).')
        else:
            self.wake_service.stop()
            self._notify("Voice Wake", "Wake word paused. Hotkey Ctrl+Alt+A still active.")

    def _mode_label(self) -> str:
        mode = self.cfg.get("voice", {}).get("output_mode", "hud")
        return "🔊 TTS" if mode == "tts" else "💬 HUD"

    def _toggle_output_mode(self) -> None:
        cur = self.cfg.get("voice", {}).get("output_mode", "hud")
        new_mode = "tts" if cur == "hud" else "hud"
        self.cfg.setdefault("voice", {})["output_mode"] = new_mode
        save_config(self.cfg)
        self.mode_btn.config(text=self._mode_label())
        self._notify("Output Mode", f"Switched to {new_mode.upper()} mode.")

    def _build_command_bar(self) -> None:
        self._cmd_placeholder = "Type a command or prompt (e.g., open youtube, remember buy milk, set timer 5m)..."
        wrap = tk.Frame(self.root, bg=BG)
        wrap.pack(fill="x", padx=22, pady=(4, 14))

        tk.Label(
            wrap,
            text="PROMPT / COMMAND",
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 8, "bold"),
        ).pack(anchor="w", pady=(0, 4))

        bar = tk.Frame(wrap, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        bar.pack(fill="x")

        self.mode_badge = tk.Label(
            bar,
            text="CMD",
            bg=CARD_HOVER,
            fg=MUTED,
            font=("Segoe UI", 8, "bold"),
            padx=8,
            pady=3,
        )
        self.mode_badge.pack(side="left", padx=(10, 0))

        self.cmd_entry = tk.Entry(
            bar,
            textvariable=self.cmd_var,
            bg=CARD,
            fg=MUTED,
            insertbackground=FG,
            relief="flat",
            font=("Segoe UI", 11),
        )
        self.cmd_entry.pack(side="left", fill="x", expand=True, padx=10, pady=12)
        self.cmd_var.set(self._cmd_placeholder)
        self._placeholder_active = True

        def _update_badge(_e: Any = None) -> None:
            if self._placeholder_active:
                self.mode_badge.config(text="CMD", fg=MUTED, bg=CARD_HOVER)
                return
            kind = classify_input(self.cmd_var.get())
            colors = {
                "CMD": (FG, CARD_HOVER),
                "WEB": ("#38BDF8", "#0C2D3D"),
                "CHAT": (GREEN, "#112E1D"),
            }
            fg_c, bg_c = colors.get(kind, (MUTED, CARD_HOVER))
            self.mode_badge.config(text=kind, fg=fg_c, bg=bg_c)

        def _on_focus_in(_e: Any) -> None:
            if self._placeholder_active:
                self.cmd_var.set("")
                self.cmd_entry.config(fg=FG)
                self._placeholder_active = False
            _update_badge()

        def _on_focus_out(_e: Any) -> None:
            if not self.cmd_var.get().strip():
                self.cmd_var.set(self._cmd_placeholder)
                self.cmd_entry.config(fg=MUTED)
                self._placeholder_active = True
            _update_badge()

        self.cmd_entry.bind("<FocusIn>", _on_focus_in)
        self.cmd_entry.bind("<FocusOut>", _on_focus_out)
        self.cmd_entry.bind("<KeyRelease>", _update_badge)
        self.cmd_entry.bind("<Return>", lambda e: self.run_command())

        tk.Button(
            bar,
            text="Run",
            command=self.run_command,
            bg=CARD_HOVER,
            fg=FG,
            activebackground=BORDER,
            activeforeground=FG,
            relief="flat",
            bd=0,
            padx=14,
            pady=8,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
        ).pack(side="right", padx=(0, 8), pady=6)

        tk.Button(
            bar,
            text="🎤 Speak",
            command=self.run_voice,
            bg=ACCENT,
            fg="#FFFFFF",
            activebackground="#C62828",
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            padx=14,
            pady=8,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
        ).pack(side="right", padx=(0, 6), pady=6)

    def _build_tabs(self) -> None:
        tabs_frame = tk.Frame(self.root, bg=BG)
        tabs_frame.pack(fill="x", padx=22, pady=(0, 10))

        self.tab_buttons: Dict[str, tk.Button] = {}
        for key, label in [
            ("saved", "Saved"),
            ("tasks", "Tasks"),
            ("history", "History"),
            ("screenshots", "Screenshots"),
            ("notebook", "Notebook"),
            ("train", "Train"),
        ]:
            btn = tk.Button(
                tabs_frame,
                text=label,
                command=lambda k=key: self.switch_tab(k),
                bg=BG,
                fg=MUTED,
                activebackground=CARD,
                activeforeground=FG,
                relief="flat",
                bd=0,
                padx=16,
                pady=7,
                font=("Segoe UI", 10, "bold"),
                cursor="hand2",
            )
            btn.pack(side="left", padx=(0, 6))
            self.tab_buttons[key] = btn

        self.search_entry = tk.Entry(
            tabs_frame,
            textvariable=self.search_var,
            bg=CARD,
            fg=FG,
            insertbackground=FG,
            relief="flat",
            font=("Segoe UI", 9),
            width=22,
        )
        self.search_entry.pack(side="right", ipady=5)
        self.search_entry.bind("<KeyRelease>", lambda e: self.refresh_view())
        tk.Label(tabs_frame, text="Search:", bg=BG, fg=MUTED, font=("Segoe UI", 9)).pack(
            side="right", padx=(0, 6)
        )

    def _build_content_area(self) -> None:
        wrap = tk.Frame(self.root, bg=BG)
        wrap.pack(fill="both", expand=True, padx=22, pady=(0, 8))

        self.canvas = tk.Canvas(wrap, bg=BG, highlightthickness=0, bd=0)
        scrollbar = ttk.Scrollbar(wrap, orient="vertical", command=self.canvas.yview)
        self.list_frame = tk.Frame(self.canvas, bg=BG)

        self.list_frame.bind(
            "<Configure>",
            lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")),
        )
        self.canvas_win = self.canvas.create_window((0, 0), window=self.list_frame, anchor="nw")
        self.canvas.bind(
            "<Configure>",
            lambda e: self.canvas.itemconfig(self.canvas_win, width=e.width),
        )
        self.canvas.configure(yscrollcommand=scrollbar.set)

        self.canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

    def _build_status_bar(self) -> None:
        bar = tk.Frame(self.root, bg=CARD, height=28)
        bar.pack(fill="x", side="bottom")
        tk.Label(
            bar, textvariable=self.status_var, bg=CARD, fg=MUTED, font=("Segoe UI", 9)
        ).pack(side="left", padx=16, pady=4)

        self.model_pill = tk.Label(
            bar,
            text=f"Model: {self.cfg.get('model', {}).get('model_name', 'qwen2.5:3b')}",
            bg=CARD,
            fg=MUTED,
            font=("Segoe UI", 9),
        )
        self.model_pill.pack(side="right", padx=16, pady=4)

    def switch_tab(self, tab: str) -> None:
        self.active_tab = tab
        self.refresh_view()

    def _style_tabs(self) -> None:
        for key, btn in self.tab_buttons.items():
            if key == self.active_tab:
                btn.config(bg=CARD, fg=FG)
            else:
                btn.config(bg=BG, fg=MUTED)

    def _clear_list(self) -> None:
        for w in self.list_frame.winfo_children():
            w.destroy()

    def _empty_state(self, title: str, hint: str) -> None:
        box = tk.Frame(self.list_frame, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        box.pack(fill="x", pady=12, ipady=24)
        tk.Label(box, text=title, bg=CARD, fg=FG, font=("Segoe UI", 12, "bold")).pack(pady=(8, 4))
        tk.Label(box, text=hint, bg=CARD, fg=MUTED, font=("Segoe UI", 9)).pack()

    def refresh_view(self) -> None:
        self._style_tabs()
        self._clear_list()
        q = self.search_var.get().strip()

        if self.active_tab == "saved":
            rows = db.list_memories(query=q)
            if not rows:
                self._empty_state(
                    "Nothing saved yet",
                    "Try typing or saying:  remember buy milk tomorrow",
                )
                return
            for r in rows:
                self._render_memory_card(r)
        elif self.active_tab == "tasks":
            rows = db.list_tasks()
            if not rows:
                self._empty_state(
                    "No timers or tasks",
                    "Try typing or saying:  set a timer for 5 minutes",
                )
                return
            for r in rows:
                self._render_task_card(r)
        elif self.active_tab == "history":
            rows = db.list_history()
            if q:
                ql = q.lower()
                rows = [r for r in rows if ql in r["command"].lower() or ql in r["result"].lower()]
            if not rows:
                self._empty_state(
                    "No command history yet",
                    "Every command you give ADROIT will appear here.",
                )
                return
            for r in rows:
                self._render_history_card(r)
        elif self.active_tab == "screenshots":
            rows = db.list_screenshots()
            if not rows:
                self._empty_state(
                    "No screenshots yet",
                    "Try typing or saying:  take a screenshot",
                )
                return
            for r in rows:
                self._render_screenshot_card(r)
        elif self.active_tab == "notebook":
            self._render_notebook_view()
        elif self.active_tab == "train":
            self._render_train_view()

    def _render_memory_card(self, r: Dict[str, Any]) -> None:
        card = tk.Frame(self.list_frame, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        card.pack(fill="x", pady=5)
        left = tk.Frame(card, bg=CARD)
        left.pack(side="left", fill="x", expand=True, padx=14, pady=10)
        tk.Label(
            left, text=r["content"], bg=CARD, fg=FG, font=("Segoe UI", 10), wraplength=680, justify="left"
        ).pack(anchor="w")
        tk.Label(
            left,
            text=f"{r['tag'].upper()}  •  {r['created_at'].replace('T', ' ')}",
            bg=CARD,
            fg=MUTED,
            font=("Segoe UI", 8),
        ).pack(anchor="w", pady=(3, 0))
        tk.Button(
            card,
            text="Delete",
            command=lambda i=r["id"]: (db.delete_memory(i), self.refresh_view()),
            bg=CARD_HOVER,
            fg=MUTED,
            relief="flat",
            bd=0,
            padx=10,
            pady=4,
            cursor="hand2",
        ).pack(side="right", padx=12)

    def _render_task_card(self, r: Dict[str, Any]) -> None:
        card = tk.Frame(self.list_frame, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        card.pack(fill="x", pady=5)
        left = tk.Frame(card, bg=CARD)
        left.pack(side="left", fill="x", expand=True, padx=14, pady=10)
        badge_color = ACCENT if r["status"] == "active" else GREEN
        tk.Label(
            left, text=f"{r['label']}  ({r['kind']})", bg=CARD, fg=FG, font=("Segoe UI", 10, "bold")
        ).pack(anchor="w")
        sub = f"Status: {r['status'].upper()}  •  Due: {r['trigger_at'].replace('T', ' ')}"
        if r["status"] == "active":
            try:
                rem = int((datetime.fromisoformat(r["trigger_at"]) - datetime.now()).total_seconds())
                if rem > 0:
                    m, s = divmod(rem, 60)
                    h, m = divmod(m, 60)
                    rem_str = f"{h}h {m}m {s}s" if h else (f"{m}m {s}s" if m else f"{s}s")
                    sub = f"ACTIVE  •  {rem_str} left"
            except Exception:
                pass
        tk.Label(left, text=sub, bg=CARD, fg=badge_color, font=("Segoe UI", 8, "bold")).pack(
            anchor="w", pady=(3, 0)
        )
        tk.Button(
            card,
            text="Delete",
            command=lambda i=r["id"]: (db.delete_task(i), self.refresh_view()),
            bg=CARD_HOVER,
            fg=MUTED,
            relief="flat",
            bd=0,
            padx=10,
            pady=4,
            cursor="hand2",
        ).pack(side="right", padx=12)

    def _render_history_card(self, r: Dict[str, Any]) -> None:
        card = tk.Frame(self.list_frame, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        card.pack(fill="x", pady=4)
        body = tk.Frame(card, bg=CARD)
        body.pack(fill="x", padx=14, pady=9)
        tk.Label(
            body, text=f"You: {r['command']}", bg=CARD, fg=FG, font=("Segoe UI", 10, "bold"), anchor="w"
        ).pack(fill="x")
        tk.Label(
            body,
            text=f"ADROIT [{r['action']}]: {r['result']}",
            bg=CARD,
            fg=MUTED,
            font=("Segoe UI", 9),
            wraplength=760,
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(2, 0))
        tk.Label(
            body, text=r["created_at"].replace("T", " "), bg=CARD, fg="#71717A", font=("Segoe UI", 8)
        ).pack(anchor="w", pady=(2, 0))

    def _render_notebook_view(self) -> None:
        selected_doc_id = getattr(self, "_active_doc_id", None)
        all_docs = db.list_doc_files()
        active_doc = None
        if selected_doc_id is not None:
            active_doc = next((d for d in all_docs if d["id"] == selected_doc_id), None)
        if active_doc is None and all_docs:
            active_doc = all_docs[0]
            self._active_doc_id = active_doc["id"]

        # Header + Upload button
        intro = tk.Frame(self.list_frame, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        intro.pack(fill="x", pady=(4, 10))
        top_row = tk.Frame(intro, bg=CARD)
        top_row.pack(fill="x", padx=14, pady=(10, 4))
        tk.Label(
            top_row, text="LOCAL NOTEBOOK", bg=CARD, fg=ACCENT, font=("Segoe UI", 8, "bold")
        ).pack(side="left")

        nb_status_var = tk.StringVar(value=getattr(self, "_nb_status", "Ready — upload a PDF, DOCX, PPTX, XLSX, TXT, or MD file."))

        def _upload_and_summarize() -> None:
            path = filedialog.askopenfilename(
                parent=self.root,
                title="Select a document to summarize",
                filetypes=[
                    ("Documents", "*.pdf *.docx *.pptx *.xlsx *.txt *.md *.csv *.json *.html"),
                    ("All files", "*.*"),
                ],
            )
            if not path:
                return
            self._nb_status = f"Processing {Path(path).name}..."
            nb_status_var.set(self._nb_status)

            def _status_cb(msg: str) -> None:
                self._nb_status = msg
                self.root.after(0, lambda m=msg: (nb_status_var.set(m), self.status_var.set(m)))

            def _worker() -> None:
                try:
                    doc = docs.summarize_document(path, on_status=_status_cb)
                    self._active_doc_id = doc["id"]
                    self._nb_status = f"Ready: {doc['file_name']} ({doc['chunk_count']} chunk(s))"
                    self.root.after(0, self.refresh_view)
                except Exception as e:
                    err = f"Error: {e}"
                    self._nb_status = err
                    self.root.after(0, lambda m=err: (nb_status_var.set(m), self.status_var.set(m)))

            threading.Thread(target=_worker, daemon=True).start()

        tk.Button(
            top_row,
            text="+ Upload File",
            command=_upload_and_summarize,
            bg=ACCENT,
            fg="#FFFFFF",
            activebackground="#C62828",
            relief="flat",
            bd=0,
            padx=12,
            pady=5,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
        ).pack(side="right")

        tk.Label(
            intro,
            textvariable=nb_status_var,
            bg=CARD,
            fg=MUTED,
            font=("Segoe UI", 9),
            wraplength=760,
            justify="left",
        ).pack(anchor="w", padx=14, pady=(0, 10))

        # Summary card
        if active_doc:
            scard = tk.Frame(self.list_frame, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
            scard.pack(fill="x", pady=(0, 10))
            shead = tk.Frame(scard, bg=CARD)
            shead.pack(fill="x", padx=14, pady=(10, 4))
            tk.Label(
                shead,
                text=f"SUMMARY  •  {active_doc['file_name']}",
                bg=CARD,
                fg=FG,
                font=("Segoe UI", 10, "bold"),
            ).pack(side="left")

            def _save_summary() -> None:
                text = (active_doc.get("summary") or "").strip()
                if text:
                    db.add_memory(f"[{active_doc['file_name']}]\n{text}", tag="summary")
                    self.status_var.set(f"Saved summary of {active_doc['file_name']} to Essential Space.")
                    self._notify("Saved", f"Summary saved to Essential Space.")

            tk.Button(
                shead,
                text="Save to Essential Space",
                command=_save_summary,
                bg=CARD_HOVER,
                fg=FG,
                relief="flat",
                bd=0,
                padx=10,
                pady=4,
                font=("Segoe UI", 8, "bold"),
                cursor="hand2",
            ).pack(side="right")

            tk.Label(
                scard,
                text=active_doc.get("summary") or "No summary yet.",
                bg=CARD,
                fg=FG,
                font=("Segoe UI", 9),
                wraplength=780,
                justify="left",
                anchor="w",
            ).pack(fill="x", padx=14, pady=(4, 12))

        # Q&A Box
        qa_card = tk.Frame(self.list_frame, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        qa_card.pack(fill="x", pady=(0, 10))
        tk.Label(
            qa_card, text="ASK YOUR DOCUMENTS (OFFLINE FTS5 + OLLAMA)", bg=CARD, fg=MUTED, font=("Segoe UI", 8, "bold")
        ).pack(anchor="w", padx=14, pady=(10, 4))
        qa_row = tk.Frame(qa_card, bg=CARD)
        qa_row.pack(fill="x", padx=14, pady=(0, 8))

        q_var = tk.StringVar()
        ans_var = tk.StringVar(value=getattr(self, "_nb_last_answer", ""))
        q_entry = tk.Entry(
            qa_row, textvariable=q_var, bg=BG, fg=FG, insertbackground=FG, relief="flat", font=("Segoe UI", 10)
        )
        q_entry.pack(side="left", fill="x", expand=True, padx=(0, 8), ipady=5)

        def _ask_now() -> None:
            q = q_var.get().strip()
            if not q:
                return
            ans_var.set("Searching indexed passages...")
            target_id = active_doc["id"] if active_doc else None

            def _worker() -> None:
                _ok, ans = docs.ask_document(q, doc_id=target_id)
                self._nb_last_answer = ans
                self.root.after(0, lambda a=ans: ans_var.set(a))

            threading.Thread(target=_worker, daemon=True).start()

        q_entry.bind("<Return>", lambda _e: _ask_now())
        tk.Button(
            qa_row,
            text="Ask",
            command=_ask_now,
            bg=CARD_HOVER,
            fg=FG,
            relief="flat",
            bd=0,
            padx=14,
            pady=6,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
        ).pack(side="right")

        tk.Label(
            qa_card,
            textvariable=ans_var,
            bg=CARD,
            fg=FG,
            font=("Segoe UI", 9),
            wraplength=780,
            justify="left",
            anchor="w",
        ).pack(fill="x", padx=14, pady=(0, 10))

        # Indexed Documents List
        tk.Label(
            self.list_frame,
            text=f"INDEXED DOCUMENTS ({len(all_docs)})",
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 8, "bold"),
        ).pack(anchor="w", pady=(2, 4))
        for d in all_docs:
            row = tk.Frame(self.list_frame, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
            row.pack(fill="x", pady=3)
            is_sel = active_doc and d["id"] == active_doc["id"]
            tk.Label(
                row,
                text=f"{'● ' if is_sel else ''}{d['file_name']}  ({d['chunk_count']} chunks)",
                bg=CARD,
                fg=ACCENT if is_sel else FG,
                font=("Segoe UI", 9, "bold" if is_sel else "normal"),
                anchor="w",
            ).pack(side="left", padx=14, pady=8, fill="x", expand=True)
            tk.Button(
                row,
                text="Delete",
                command=lambda i=d["id"]: (db.delete_doc_file(i), self.refresh_view()),
                bg=CARD_HOVER,
                fg=MUTED,
                relief="flat",
                bd=0,
                padx=10,
                pady=4,
                cursor="hand2",
            ).pack(side="right", padx=(0, 12))
            tk.Button(
                row,
                text="View",
                command=lambda i=d["id"]: (setattr(self, "_active_doc_id", i), self.refresh_view()),
                bg=CARD_HOVER,
                fg=FG,
                relief="flat",
                bd=0,
                padx=10,
                pady=4,
                cursor="hand2",
            ).pack(side="right", padx=(0, 6))

    def _render_train_view(self) -> None:
        # Header intro
        intro = tk.Frame(self.list_frame, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        intro.pack(fill="x", pady=(4, 10))
        tk.Label(
            intro,
            text="OFFLINE TRAINING STUDIO",
            bg=CARD,
            fg=ACCENT,
            font=("Segoe UI", 8, "bold"),
        ).pack(anchor="w", padx=14, pady=(10, 2))
        tk.Label(
            intro,
            text="Teach ADROIT custom phrases (English, Telugu, Tenglish) and fix misheard words. Takes effect instantly offline — no GPU or internet needed.",
            bg=CARD,
            fg=MUTED,
            font=("Segoe UI", 9),
            wraplength=780,
            justify="left",
        ).pack(anchor="w", padx=14, pady=(0, 10))

        # --- Section 1: Phrase -> Action Rule ---
        form1 = tk.Frame(self.list_frame, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        form1.pack(fill="x", pady=(0, 10))
        tk.Label(
            form1, text="1. Teach a Custom Command", bg=CARD, fg=FG, font=("Segoe UI", 10, "bold")
        ).pack(anchor="w", padx=14, pady=(10, 6))

        row1 = tk.Frame(form1, bg=CARD)
        row1.pack(fill="x", padx=14, pady=(0, 6))

        tk.Label(row1, text="When I say:", bg=CARD, fg=MUTED, font=("Segoe UI", 8)).grid(row=0, column=0, sticky="w")
        phrase_var = tk.StringVar()
        tk.Entry(
            row1, textvariable=phrase_var, bg=BG, fg=FG, insertbackground=FG, relief="flat", font=("Segoe UI", 9), width=28
        ).grid(row=1, column=0, sticky="we", padx=(0, 8), ipady=5)

        tk.Label(row1, text="Action:", bg=CARD, fg=MUTED, font=("Segoe UI", 8)).grid(row=0, column=1, sticky="w")
        action_var = tk.StringVar(value="open_app")
        action_menu = ttk.Combobox(
            row1,
            textvariable=action_var,
            state="readonly",
            width=16,
            values=[
                "open_app",
                "close_app",
                "open_website",
                "play_spotify",
                "open_folder",
                "search_files",
                "set_timer",
                "save_memory",
                "take_screenshot",
                "focus_mode",
                "system_control",
                "chat",
            ],
        )
        action_menu.grid(row=1, column=1, sticky="w", padx=(0, 8), ipady=3)

        tk.Label(row1, text="Target (app / url / query):", bg=CARD, fg=MUTED, font=("Segoe UI", 8)).grid(row=0, column=2, sticky="w")
        target_var = tk.StringVar()
        tk.Entry(
            row1, textvariable=target_var, bg=BG, fg=FG, insertbackground=FG, relief="flat", font=("Segoe UI", 9), width=24
        ).grid(row=1, column=2, sticky="we", padx=(0, 8), ipady=5)

        row1.columnconfigure(0, weight=2)
        row1.columnconfigure(2, weight=2)

        def _save_rule() -> None:
            p = phrase_var.get().strip()
            a = action_var.get().strip()
            t = target_var.get().strip()
            if not p:
                return
            db.add_training_example(p, a, t, f"Executed trained command: {a}")
            self.status_var.set(f"Learned offline rule: '{p}' -> {a} ({t})")
            self.refresh_view()

        tk.Button(
            form1,
            text="+ Save Trained Rule",
            command=_save_rule,
            bg=ACCENT,
            fg="#FFFFFF",
            activebackground="#C62828",
            relief="flat",
            bd=0,
            padx=14,
            pady=6,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
        ).pack(anchor="w", padx=14, pady=(2, 12))

        # --- Section 2: Voice Vocabulary Corrections ---
        form2 = tk.Frame(self.list_frame, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        form2.pack(fill="x", pady=(0, 12))
        tk.Label(
            form2, text="2. Fix Misheard Words (Indian English / Telugu)", bg=CARD, fg=FG, font=("Segoe UI", 10, "bold")
        ).pack(anchor="w", padx=14, pady=(10, 6))

        row2 = tk.Frame(form2, bg=CARD)
        row2.pack(fill="x", padx=14, pady=(0, 10))
        tk.Label(row2, text="Misheard:", bg=CARD, fg=MUTED, font=("Segoe UI", 8)).pack(side="left", padx=(0, 6))
        heard_var = tk.StringVar()
        tk.Entry(
            row2, textvariable=heard_var, bg=BG, fg=FG, insertbackground=FG, relief="flat", font=("Segoe UI", 9), width=22
        ).pack(side="left", padx=(0, 12), ipady=5)

        tk.Label(row2, text="Should be:", bg=CARD, fg=MUTED, font=("Segoe UI", 8)).pack(side="left", padx=(0, 6))
        correct_var = tk.StringVar()
        tk.Entry(
            row2, textvariable=correct_var, bg=BG, fg=FG, insertbackground=FG, relief="flat", font=("Segoe UI", 9), width=22
        ).pack(side="left", padx=(0, 12), ipady=5)

        def _save_corr() -> None:
            h = heard_var.get().strip()
            c = correct_var.get().strip()
            if not h or not c:
                return
            db.add_voice_correction(h, c)
            self.status_var.set(f"Learned word fix: '{h}' -> '{c}'")
            self.refresh_view()

        tk.Button(
            row2,
            text="+ Add Fix",
            command=_save_corr,
            bg=CARD_HOVER,
            fg=FG,
            activebackground=BORDER,
            relief="flat",
            bd=0,
            padx=12,
            pady=6,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
        ).pack(side="left")

        # --- Saved Rules List ---
        rules = db.list_training_examples()
        tk.Label(
            self.list_frame,
            text=f"TRAINED RULES ({len(rules)})",
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 8, "bold"),
        ).pack(anchor="w", pady=(2, 4))
        for r in rules:
            c = tk.Frame(self.list_frame, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
            c.pack(fill="x", pady=3)
            tk.Label(
                c,
                text=f'"{r["phrase"]}"  →  {r["action"]}({r["target"]})',
                bg=CARD,
                fg=FG,
                font=("Segoe UI", 9),
                anchor="w",
            ).pack(side="left", padx=14, pady=8, fill="x", expand=True)
            tk.Button(
                c,
                text="Delete",
                command=lambda i=r["id"]: (db.delete_training_example(i), self.refresh_view()),
                bg=CARD_HOVER,
                fg=MUTED,
                relief="flat",
                bd=0,
                padx=10,
                pady=4,
                cursor="hand2",
            ).pack(side="right", padx=12)

        # --- Saved Voice Corrections List ---
        corrs = db.list_voice_corrections()
        tk.Label(
            self.list_frame,
            text=f"VOICE WORD CORRECTIONS ({len(corrs)})",
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 8, "bold"),
        ).pack(anchor="w", pady=(10, 4))
        for r in corrs:
            c = tk.Frame(self.list_frame, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
            c.pack(fill="x", pady=3)
            tk.Label(
                c,
                text=f'"{r["heard"]}"  →  "{r["correct"]}"',
                bg=CARD,
                fg=FG,
                font=("Segoe UI", 9),
                anchor="w",
            ).pack(side="left", padx=14, pady=8, fill="x", expand=True)
            tk.Button(
                c,
                text="Delete",
                command=lambda i=r["id"]: (db.delete_voice_correction(i), self.refresh_view()),
                bg=CARD_HOVER,
                fg=MUTED,
                relief="flat",
                bd=0,
                padx=10,
                pady=4,
                cursor="hand2",
            ).pack(side="right", padx=12)

    def _render_screenshot_card(self, r: Dict[str, Any]) -> None:
        card = tk.Frame(self.list_frame, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        card.pack(fill="x", pady=5)
        p = Path(r["file_path"])
        left = tk.Frame(card, bg=CARD)
        left.pack(side="left", fill="x", expand=True, padx=14, pady=10)
        tk.Label(left, text=p.name, bg=CARD, fg=FG, font=("Segoe UI", 10, "bold")).pack(anchor="w")
        tk.Label(
            left,
            text=f"{r['note']}  •  {r['created_at'].replace('T', ' ')}",
            bg=CARD,
            fg=MUTED,
            font=("Segoe UI", 8),
        ).pack(anchor="w", pady=(2, 0))
        btns = tk.Frame(card, bg=CARD)
        btns.pack(side="right", padx=12)
        tk.Button(
            btns,
            text="Open",
            command=lambda path=str(p): os.startfile(path) if os.path.exists(path) else messagebox.showwarning("Missing", "Screenshot file not found."),
            bg=CARD_HOVER,
            fg=FG,
            relief="flat",
            bd=0,
            padx=10,
            pady=4,
            cursor="hand2",
        ).pack(side="left", padx=(0, 6))
        tk.Button(
            btns,
            text="Delete",
            command=lambda i=r["id"]: (db.delete_screenshot(i), self.refresh_view()),
            bg=CARD_HOVER,
            fg=MUTED,
            relief="flat",
            bd=0,
            padx=10,
            pady=4,
            cursor="hand2",
        ).pack(side="left")

    def run_command(self) -> None:
        if getattr(self, "_placeholder_active", False):
            return
        text = self.cmd_var.get().strip()
        if not text:
            return
        self.cmd_var.set("")
        self.status_var.set(f"Processing: {text}...")

        def _worker() -> None:
            res = process_command(text)
            self.root.after(0, lambda: self._on_command_done(res))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_wake_triggered(self) -> None:
        self.bubble.show_listening("Listening... say your command")
        self.status_var.set("Wake word detected — listening...")

    def _on_voice_transcript(self, text: str) -> None:
        # Instantly display transcribed text inside the Siri-style bubble
        self.bubble.update_transcript(text, state="PROCESSING")
        self.status_var.set(f"Heard: {text}")

        def _worker() -> None:
            res = process_command(text)
            self.root.after(0, lambda: self._on_voice_command_done(text, res))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_voice_command_done(self, transcript: str, res: Dict[str, Any]) -> None:
        reply = res.get("reply", "Done.")
        self.status_var.set(reply.replace("\n", " "))
        self.bubble.show_reply(reply, transcript=transcript)
        if self.cfg.get("voice", {}).get("output_mode", "hud") == "tts":
            speak(reply)
        self.refresh_view()
        self._maybe_prompt_learned_rule(res)

    def run_voice(self) -> None:
        self.bubble.show_listening("Listening... speak in English or Telugu")
        self.status_var.set("Listening... speak now.")
        listen_once_offline(
            on_result=lambda txt: self.root.after(0, lambda t=txt: self._on_voice_transcript(t)),
            on_error=lambda err: self.root.after(0, lambda e=err: (self.bubble.show_error(e), self.status_var.set(e))),
            on_status=lambda msg: self.root.after(0, lambda m=msg: (self.bubble.update_transcript(m, state="WHISPER"), self.status_var.set(m))),
        )

    def _on_command_done(self, res: Dict[str, Any]) -> None:
        reply = res.get("reply", "Done.")
        self.status_var.set(reply.replace("\n", " "))
        self._notify("ADROIT", reply)
        self.refresh_view()
        self._maybe_prompt_learned_rule(res)

    def _maybe_prompt_learned_rule(self, res: Dict[str, Any]) -> None:
        rule = res.get("pending_rule")
        if not rule:
            return
        msg = (
            f"ADROIT found a new rule from the web:\n\n"
            f"When you say: \"{rule['phrase']}\"\n"
            f"Action: {rule['action']}\n"
            f"Target: {rule['target']}\n\n"
            f"Save this to your offline rules and run it now?"
        )
        if messagebox.askyesno("Learn New Command?", msg, parent=self.root):
            db.add_training_example(
                rule["phrase"], rule["action"], rule["target"], rule["reply"]
            )
            self.status_var.set(f"Learned offline: '{rule['phrase']}' -> {rule['action']}")

            def _run_saved() -> None:
                rerun = process_command(rule["phrase"])
                self.root.after(0, lambda: self._on_command_done(rerun))

            threading.Thread(target=_run_saved, daemon=True).start()

    def _notify(self, title: str, message: str) -> None:
        mode = self.cfg.get("voice", {}).get("output_mode", "hud")
        if mode == "tts":
            speak(message)
        self.hud.show(title, message)

    def _on_task_due(self, task: Dict[str, Any]) -> None:
        msg = f"{task.get('label', 'Timer')} is done!"
        self.root.after(0, lambda: (self._notify("Timer / Alarm", msg), self.refresh_view()))

    def _tick_tasks(self) -> None:
        if self.active_tab == "tasks":
            self.refresh_view()
        self.root.after(1000, self._tick_tasks)

    def open_settings(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("ADROIT — Models, Voice & Permissions")
        win.geometry("520x650")
        win.configure(bg=BG)
        win.grab_set()

        tk.Label(win, text="Models & Settings", bg=BG, fg=FG, font=("Segoe UI", 14, "bold")).pack(
            anchor="w", padx=20, pady=(16, 10)
        )

        # Ollama status
        running, models = check_ollama(self.cfg.get("model", {}).get("ollama_url", "http://localhost:11434"))
        status_text = (
            f"Ollama: CONNECTED ({len(models)} model(s) found)"
            if running
            else "Ollama: NOT RUNNING (using built-in fast fallback parser)"
        )
        tk.Label(
            win, text=status_text, bg=BG, fg=GREEN if running else ACCENT, font=("Segoe UI", 9, "bold")
        ).pack(anchor="w", padx=20, pady=(0, 8))

        tk.Label(win, text="Local LLM Model Name:", bg=BG, fg=MUTED, font=("Segoe UI", 9)).pack(
            anchor="w", padx=20
        )
        model_var = tk.StringVar(value=self.cfg.get("model", {}).get("model_name", "qwen2.5:3b"))
        tk.Entry(
            win, textvariable=model_var, bg=CARD, fg=FG, insertbackground=FG, relief="flat", font=("Segoe UI", 10)
        ).pack(fill="x", padx=20, pady=(4, 12), ipady=5)

        tk.Label(win, text="Voice & Output:", bg=BG, fg=FG, font=("Segoe UI", 10, "bold")).pack(
            anchor="w", padx=20, pady=(4, 4)
        )
        tk.Label(win, text="Whisper STT Model:", bg=BG, fg=MUTED, font=("Segoe UI", 9)).pack(
            anchor="w", padx=20, pady=(2, 2)
        )
        stt_var = tk.StringVar(value=self.cfg.get("voice", {}).get("stt_model", "base"))
        stt_menu = ttk.Combobox(
            win,
            textvariable=stt_var,
            state="readonly",
            values=["tiny", "base", "small"],
            width=14,
        )
        stt_menu.pack(anchor="w", padx=20, pady=(0, 8))
        out_var = tk.StringVar(value=self.cfg.get("voice", {}).get("output_mode", "hud"))
        out_row = tk.Frame(win, bg=BG)
        out_row.pack(anchor="w", padx=20, pady=(0, 8))
        for val, lbl in [("hud", "Subtle HUD Notification"), ("tts", "TTS Voice Reply")]:
            tk.Radiobutton(
                out_row,
                text=lbl,
                variable=out_var,
                value=val,
                bg=BG,
                fg=FG,
                selectcolor=CARD,
                activebackground=BG,
                activeforeground=FG,
            ).pack(side="left", padx=(0, 12))

        wake_var = tk.BooleanVar(value=bool(self.cfg.get("voice", {}).get("wake_word_enabled", False)))
        tk.Checkbutton(
            win,
            text='Enable wake word ("Hey Adroit")',
            variable=wake_var,
            bg=BG,
            fg=FG,
            selectcolor=CARD,
            activebackground=BG,
            activeforeground=FG,
        ).pack(anchor="w", padx=20, pady=(0, 10))

        tk.Label(win, text="Permissions:", bg=BG, fg=FG, font=("Segoe UI", 10, "bold")).pack(
            anchor="w", padx=20, pady=(6, 4)
        )
        perm_vars: Dict[str, tk.BooleanVar] = {}
        perm_labels = [
            ("allow_apps", "Allow launching apps"),
            ("allow_folders", "Allow opening folders"),
            ("allow_web", "Allow web browsing (Chrome)"),
            ("allow_file_search", "Allow local file search"),
            ("allow_timers", "Allow timers & reminders"),
            ("allow_memory", "Allow saving notes to Essential Space"),
            ("allow_screenshots", "Allow taking screenshots"),
            ("allow_system_controls", "Allow system controls (volume, lock, battery)"),
        ]
        for key, label in perm_labels:
            v = tk.BooleanVar(value=bool(self.cfg.get("permissions", {}).get(key, True)))
            perm_vars[key] = v
            tk.Checkbutton(
                win,
                text=label,
                variable=v,
                bg=BG,
                fg=FG,
                selectcolor=CARD,
                activebackground=BG,
                activeforeground=FG,
            ).pack(anchor="w", padx=20)

        def _save() -> None:
            self.cfg.setdefault("model", {})["model_name"] = model_var.get().strip() or "qwen2.5:3b"
            self.cfg.setdefault("voice", {})["stt_model"] = stt_var.get().strip() or "base"
            self.cfg.setdefault("voice", {})["output_mode"] = out_var.get()
            self.cfg.setdefault("voice", {})["wake_word_enabled"] = wake_var.get()
            for k, v in perm_vars.items():
                self.cfg.setdefault("permissions", {})[k] = v.get()
            save_config(self.cfg)
            self.mode_btn.config(text=self._mode_label())
            self.model_pill.config(text=f"Model: {self.cfg['model']['model_name']}")
            self.status_var.set("Settings saved.")
            win.destroy()

        tk.Button(
            win,
            text="Save Settings",
            command=_save,
            bg=ACCENT,
            fg="#FFFFFF",
            activebackground="#C62828",
            relief="flat",
            bd=0,
            padx=18,
            pady=9,
            font=("Segoe UI", 10, "bold"),
            cursor="hand2",
        ).pack(pady=18)

    def _on_close(self) -> None:
        self.hotkey_listener.stop()
        self.wake_service.stop()
        self.scheduler.stop()
        self.bubble.hide()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()
