"""SQLite storage layer for ADROIT Essential Space."""

import sqlite3
import threading
from datetime import datetime
from typing import Any, Dict, List, Optional

from adroit.config import DB_PATH, ensure_dirs

_LOCK = threading.Lock()


def _connect() -> sqlite3.Connection:
    ensure_dirs()
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.cursor()
            cur.executescript(
                """
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    content TEXT NOT NULL,
                    tag TEXT DEFAULT 'note',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL, -- 'timer', 'alarm', 'reminder'
                    label TEXT NOT NULL,
                    trigger_at TEXT NOT NULL, -- ISO timestamp
                    status TEXT DEFAULT 'active', -- 'active', 'done', 'cancelled'
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    command TEXT NOT NULL,
                    action TEXT DEFAULT '',
                    result TEXT DEFAULT '',
                    status TEXT DEFAULT 'ok',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS screenshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_path TEXT NOT NULL,
                    note TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS training_examples (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    phrase TEXT NOT NULL,
                    action TEXT NOT NULL,
                    target TEXT DEFAULT '',
                    reply TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS voice_corrections (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    heard TEXT NOT NULL,
                    correct TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
            conn.commit()
        finally:
            conn.close()


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


# --- Memories ---
def add_memory(content: str, tag: str = "note") -> int:
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                "INSERT INTO memories (content, tag, created_at) VALUES (?, ?, ?)",
                (content.strip(), tag.strip() or "note", _now_iso()),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()


def list_memories(query: str = "", limit: int = 100) -> List[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            if query.strip():
                like = f"%{query.strip()}%"
                rows = conn.execute(
                    "SELECT * FROM memories WHERE content LIKE ? OR tag LIKE ? ORDER BY id DESC LIMIT ?",
                    (like, like, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM memories ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def delete_memory(memory_id: int) -> None:
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            conn.commit()
        finally:
            conn.close()


# --- Tasks (Timers / Alarms / Reminders) ---
def add_task(kind: str, label: str, trigger_at: str) -> int:
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                "INSERT INTO tasks (kind, label, trigger_at, status, created_at) VALUES (?, ?, ?, 'active', ?)",
                (kind, label.strip(), trigger_at, _now_iso()),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()


def list_tasks(status: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            if status:
                rows = conn.execute(
                    "SELECT * FROM tasks WHERE status = ? ORDER BY trigger_at ASC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM tasks ORDER BY CASE status WHEN 'active' THEN 0 ELSE 1 END, trigger_at ASC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def update_task_status(task_id: int, status: str) -> None:
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("UPDATE tasks SET status = ? WHERE id = ?", (status, task_id))
            conn.commit()
        finally:
            conn.close()


def delete_task(task_id: int) -> None:
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
            conn.commit()
        finally:
            conn.close()


# --- History ---
def add_history(command: str, action: str, result: str, status: str = "ok") -> int:
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                "INSERT INTO history (command, action, result, status, created_at) VALUES (?, ?, ?, ?, ?)",
                (command, action, result, status, _now_iso()),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()


def list_history(limit: int = 150) -> List[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT * FROM history ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def clear_history() -> None:
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("DELETE FROM history")
            conn.commit()
        finally:
            conn.close()


# --- Screenshots ---
def add_screenshot(file_path: str, note: str = "") -> int:
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                "INSERT INTO screenshots (file_path, note, created_at) VALUES (?, ?, ?)",
                (file_path, note, _now_iso()),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()


def list_screenshots(limit: int = 100) -> List[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT * FROM screenshots ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def delete_screenshot(screenshot_id: int) -> None:
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("DELETE FROM screenshots WHERE id = ?", (screenshot_id,))
            conn.commit()
        finally:
            conn.close()


# --- Offline Training Examples (Phrase -> Action/Target) ---
def add_training_example(phrase: str, action: str, target: str = "", reply: str = "") -> int:
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                "INSERT INTO training_examples (phrase, action, target, reply, created_at) VALUES (?, ?, ?, ?, ?)",
                (phrase.strip(), action.strip(), target.strip(), reply.strip(), _now_iso()),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()


def list_training_examples(limit: int = 200) -> List[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT * FROM training_examples ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def delete_training_example(example_id: int) -> None:
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("DELETE FROM training_examples WHERE id = ?", (example_id,))
            conn.commit()
        finally:
            conn.close()


# --- Voice Vocabulary Corrections (Misheard -> Correct) ---
def add_voice_correction(heard: str, correct: str) -> int:
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                "INSERT INTO voice_corrections (heard, correct, created_at) VALUES (?, ?, ?)",
                (heard.strip(), correct.strip(), _now_iso()),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()


def list_voice_corrections(limit: int = 200) -> List[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT * FROM voice_corrections ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def delete_voice_correction(correction_id: int) -> None:
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("DELETE FROM voice_corrections WHERE id = ?", (correction_id,))
            conn.commit()
        finally:
            conn.close()
