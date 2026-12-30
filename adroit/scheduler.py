"""Background timer/alarm/reminder watcher for ADROIT."""

import threading
import time
from datetime import datetime
from typing import Callable, Dict, Any

from adroit import database as db


class TaskScheduler:
    def __init__(self, on_trigger: Callable[[Dict[str, Any]], None], poll_seconds: float = 1.0):
        self._on_trigger = on_trigger
        self._poll_seconds = poll_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            now = datetime.now()
            try:
                for task in db.list_tasks(status="active"):
                    try:
                        due = datetime.fromisoformat(task["trigger_at"])
                    except Exception:
                        continue
                    if due <= now:
                        db.update_task_status(task["id"], "done")
                        self._on_trigger(task)
            except Exception:
                pass
            time.sleep(self._poll_seconds)
