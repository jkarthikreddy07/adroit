"""ADROIT configuration and settings management."""

import json
import os
from pathlib import Path
from typing import Any, Dict

APP_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = APP_DIR / "data"
SCREENSHOTS_DIR = DATA_DIR / "screenshots"
DB_PATH = DATA_DIR / "adroit.db"
CONFIG_PATH = DATA_DIR / "config.json"

DEFAULT_CONFIG: Dict[str, Any] = {
    "assistant_name": "ADROIT",
    "model": {
        "provider": "ollama",
        "ollama_url": "http://localhost:11434",
        "model_name": "qwen2.5:3b",
        "fallback_parser": True,
    },
    "voice": {
        "wake_word_enabled": False,
        "wake_word": "hey adroit",
        "hotkey": "ctrl+alt+a",
        "stt_model": "base",
        "output_mode": "hud",  # "hud" or "tts"
        "tts_rate": 180,
    },
    "permissions": {
        "allow_apps": True,
        "allow_folders": True,
        "allow_web": True,
        "allow_file_search": True,
        "allow_timers": True,
        "allow_memory": True,
        "allow_screenshots": True,
        "allow_system_controls": True,
        "allow_clipboard": True,
    },
    "indexed_folders": [
        str(Path.home() / "Desktop"),
        str(Path.home() / "Documents"),
        str(Path.home() / "Downloads"),
    ],
    "focus_modes": {
        "study": {
            "apps": ["chrome.exe"],
            "urls": [],
            "timer_minutes": 25,
            "timer_label": "Study Pomodoro",
        },
        "coding": {
            "apps": ["code", "cmd.exe"],
            "urls": [],
            "timer_minutes": 45,
            "timer_label": "Coding Sprint",
        },
    },
}


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    result = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(result.get(k), dict):
            result[k] = _deep_merge(result[k], v)
        else:
            result[k] = v
    return result


def load_config() -> Dict[str, Any]:
    ensure_dirs()
    if not CONFIG_PATH.exists():
        save_config(DEFAULT_CONFIG)
        return json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            user_cfg = json.load(f)
        return _deep_merge(DEFAULT_CONFIG, user_cfg)
    except Exception:
        return json.loads(json.dumps(DEFAULT_CONFIG))


def save_config(cfg: Dict[str, Any]) -> None:
    ensure_dirs()
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
