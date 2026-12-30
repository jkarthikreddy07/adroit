"""Web-assisted rule distillation for ADROIT (Learn Once, Remember Forever)."""

import json
import urllib.request
from typing import Any, Dict, List, Optional

from adroit.config import load_config

ALLOWED_ACTIONS = {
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
}

DISTILL_SYSTEM_PROMPT = """You are a command-to-action distiller for ADROIT (a local Windows assistant).
Given a user command and brief web search snippets, map the command to ONE safe ADROIT action.
Respond ONLY with a single JSON object:
{"action": "<allowed_action>", "target": "<string target>", "reply": "<short confirmation>"}

Allowed actions:
- open_website (target: URL or domain like "https://leetcode.com")
- open_app (target: Windows app name like "notepad" or "discord")
- close_app (target: app name)
- play_spotify (target: song or playlist query)
- open_folder (target: folder name like "downloads")
- search_files (target: search query)
- set_timer (target: duration like "5 minutes" or seconds)
- save_memory (target: note text)
- take_screenshot (target: optional note)
- focus_mode (target: "study" or "coding")
- system_control (target: "lock|battery|mute|volume_up|volume_down|play_pause|next_track|time")

If the command cannot be safely mapped to one of those actions, return:
{"action": "none", "target": "", "reply": ""}
"""


def _search_web_snippets(query: str, max_results: int = 4) -> List[str]:
    """Fetch brief web snippets using duckduckgo-search (no API key required)."""
    try:
        from duckduckgo_search import DDGS  # type: ignore

        snippets: List[str] = []
        with DDGS() as ddgs:
            for r in ddgs.text(query, max_results=max_results):
                title = str(r.get("title", "")).strip()
                body = str(r.get("body", "")).strip()
                href = str(r.get("href", "")).strip()
                if title or body:
                    snippets.append(f"- {title}: {body} ({href})")
        return snippets
    except Exception:
        return []


def propose_rule(user_command: str) -> Optional[Dict[str, str]]:
    """Search the web for an unknown command and distill a safe rule via Ollama.

    Returns {"phrase": ..., "action": ..., "target": ..., "reply": ...} or None.
    """
    cfg = load_config()
    if cfg.get("model", {}).get("provider") != "ollama":
        return None

    snippets = _search_web_snippets(user_command, max_results=4)
    if not snippets:
        return None

    model_cfg = cfg.get("model", {})
    url = f"{model_cfg.get('ollama_url', 'http://localhost:11434').rstrip('/')}/api/chat"
    user_msg = (
        f'User command: "{user_command.strip()}"\n'
        "Web search snippets:\n"
        + "\n".join(snippets)
    )
    payload = {
        "model": model_cfg.get("model_name", "qwen2.5:3b"),
        "stream": False,
        "format": "json",
        "messages": [
            {"role": "system", "content": DISTILL_SYSTEM_PROMPT},
            {"role": "user", "content": user_msg},
        ],
    }

    try:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            raw = data.get("message", {}).get("content", "")
            parsed: Dict[str, Any] = json.loads(raw)
    except Exception:
        return None

    action = str(parsed.get("action", "")).strip()
    target = str(parsed.get("target", "")).strip()
    reply = str(parsed.get("reply", "")).strip() or f"Running learned command: {action}."

    if action not in ALLOWED_ACTIONS or (not target and action != "take_screenshot"):
        return None

    return {
        "phrase": user_command.strip(),
        "action": action,
        "target": target,
        "reply": reply,
    }
