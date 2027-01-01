"""ADROIT Agent Engine: Ollama local LLM integration + fast built-in intent fallback."""

import json
import re
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from adroit import database as db
from adroit import docs
from adroit import learner
from adroit import tools
from adroit.config import load_config

SYSTEM_PROMPT = """You are ADROIT, a concise local desktop voice assistant on Windows.
You understand English, Indian English, Telugu (తెలుగు), and Tenglish (mixed Telugu + English).
Respond ONLY with a single JSON object:
{"action": "<action_name>", "args": {...}, "reply": "<short confirmation>"}

STRICT RULES:
- If the user says "open ...", "launch ...", "start ...", or Telugu/Tenglish "open cheyyi" / "open chey" / "తెరువు" followed by an app name, use "open_app". NEVER use "save_memory" for open/launch commands.
- Use "save_memory" ONLY when the user explicitly says "remember", "save note", "note down", or "gurthu pettu" / "గుర్తు పెట్టు".
- If the user says "close ...", "quit ...", "exit ...", or "close cheyyi" / "మూసివేయి", use "close_app".
- If the user asks to find a file AND open it, use "search_files" with "open_top": true.
- If the user asks to play songs on Spotify (including "play cheyyi" / "paata pettu"), use "play_spotify".

Available actions:
- open_app: {"name": "gemini notebook"}
- close_app: {"name": "chrome"}
- open_website: {"site": "youtube", "query": ""}
- play_spotify: {"query": "liked songs"}
- open_folder: {"name": "downloads"}
- search_files: {"query": "10th mark sheet", "open_top": false}
- save_memory: {"content": "...", "tag": "note"}
- set_timer: {"seconds": 300, "label": "Tea"}
- take_screenshot: {"note": ""}
- system_control: {"action": "lock|battery|mute|volume_up|volume_down|play_pause|next_track|time"}
- focus_mode: {"mode": "study|coding"}
- chat: {}  (for general Q&A, math, conversions, or writing drafts; put the answer in "reply")

Examples:
User: "open gemini notebook" -> {"action": "open_app", "args": {"name": "gemini notebook"}, "reply": "Opening Gemini Notebook."}
User: "youtube open cheyyi" -> {"action": "open_website", "args": {"site": "youtube", "query": ""}, "reply": "Opening YouTube."}
User: "5 minutes timer pettu" -> {"action": "set_timer", "args": {"seconds": 300, "label": "Timer"}, "reply": "Setting a 5 minute timer."}
User: "screenshot teesko" -> {"action": "take_screenshot", "args": {"note": ""}, "reply": "Taking a screenshot."}
User: "spotify lo liked songs play cheyyi" -> {"action": "play_spotify", "args": {"query": "liked songs"}, "reply": "Opening Liked Songs in Spotify."}
User: "close chrome" -> {"action": "close_app", "args": {"name": "chrome"}, "reply": "Closing Chrome."}
User: "remember buy milk" -> {"action": "save_memory", "args": {"content": "buy milk", "tag": "note"}, "reply": "Saved."}
User: "find my 10th mark sheet and open it" -> {"action": "search_files", "args": {"query": "10th mark sheet", "open_top": true}, "reply": "Searching and opening your file."}
"""


def check_ollama(ollama_url: str = "http://localhost:11434") -> Tuple[bool, List[str]]:
    """Return (is_running, list_of_model_names)."""
    try:
        req = urllib.request.Request(f"{ollama_url.rstrip('/')}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            models = [m.get("name", "") for m in data.get("models", []) if m.get("name")]
            return True, models
    except Exception:
        return False, []


def _apply_voice_corrections(text: str) -> str:
    result = text
    try:
        for row in db.list_voice_corrections():
            heard = row["heard"].strip()
            correct = row["correct"].strip()
            if heard and correct:
                result = re.sub(re.escape(heard), correct, result, flags=re.IGNORECASE)
    except Exception:
        pass
    return result


def _match_trained_example(text: str) -> Optional[Dict[str, Any]]:
    low = text.strip().lower().rstrip(".!?")
    try:
        for row in db.list_training_examples():
            phrase = row["phrase"].strip().lower().rstrip(".!?")
            if not phrase:
                continue
            if low == phrase or phrase in low:
                action = row["action"].strip()
                target = row["target"].strip()
                reply = row["reply"].strip() or f"Running trained action: {action}."
                if action == "open_app":
                    return {"action": "open_app", "args": {"name": target}, "reply": reply}
                if action == "close_app":
                    return {"action": "close_app", "args": {"name": target}, "reply": reply}
                if action == "open_website":
                    return {"action": "open_website", "args": {"site": target, "query": ""}, "reply": reply}
                if action == "play_spotify":
                    return {"action": "play_spotify", "args": {"query": target or "liked songs"}, "reply": reply}
                if action == "open_folder":
                    return {"action": "open_folder", "args": {"name": target}, "reply": reply}
                if action == "search_files":
                    return {"action": "search_files", "args": {"query": target, "open_top": True}, "reply": reply}
                if action == "set_timer":
                    secs = _parse_duration_seconds(target) or (int(target) if target.isdigit() else 300)
                    return {"action": "set_timer", "args": {"seconds": secs, "label": row["phrase"]}, "reply": reply}
                if action == "save_memory":
                    return {"action": "save_memory", "args": {"content": target or text, "tag": "trained"}, "reply": reply}
                if action == "take_screenshot":
                    return {"action": "take_screenshot", "args": {"note": target}, "reply": reply}
                if action == "focus_mode":
                    return {"action": "focus_mode", "args": {"mode": target or "study"}, "reply": reply}
                if action == "system_control":
                    return {"action": "system_control", "args": {"action": target}, "reply": reply}
                if action == "chat":
                    return {"action": "chat", "args": {}, "reply": reply or target}
    except Exception:
        pass
    return None


def _format_training_args(action: str, target: str, phrase: str) -> Dict[str, Any]:
    """Map a stored training example's target string to the exact schema used by SYSTEM_PROMPT."""
    if action in ("open_app", "close_app", "open_folder"):
        return {"name": target}
    if action == "open_website":
        return {"site": target, "query": ""}
    if action == "play_spotify":
        return {"query": target or "liked songs"}
    if action == "search_files":
        return {"query": target, "open_top": True}
    if action == "set_timer":
        secs = _parse_duration_seconds(target) or (int(target) if target.isdigit() else 300)
        return {"seconds": secs, "label": phrase}
    if action == "save_memory":
        return {"content": target or phrase, "tag": "trained"}
    if action == "take_screenshot":
        return {"note": target}
    if action == "focus_mode":
        return {"mode": target or "study"}
    if action == "system_control":
        return {"action": target}
    return {}


def _build_dynamic_system_prompt() -> str:
    extra_lines: List[str] = []
    try:
        for row in db.list_training_examples(limit=20):
            action = row["action"].strip()
            target = row["target"].strip()
            phrase = row["phrase"].strip()
            reply = row["reply"].strip() or "Done."
            payload = {
                "action": action,
                "args": _format_training_args(action, target, phrase),
                "reply": reply,
            }
            extra_lines.append(f'User: "{phrase}" -> {json.dumps(payload, ensure_ascii=False)}')
    except Exception:
        pass
    if not extra_lines:
        return SYSTEM_PROMPT
    return SYSTEM_PROMPT + "\nUser-trained offline examples:\n" + "\n".join(extra_lines) + "\n"


def _call_ollama(user_text: str, cfg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    model_cfg = cfg.get("model", {})
    url = f"{model_cfg.get('ollama_url', 'http://localhost:11434').rstrip('/')}/api/chat"
    payload = {
        "model": model_cfg.get("model_name", "qwen2.5:3b"),
        "stream": False,
        "format": "json",
        "messages": [
            {"role": "system", "content": _build_dynamic_system_prompt()},
            {"role": "user", "content": user_text},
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
            content = data.get("message", {}).get("content", "")
            return json.loads(content)
    except Exception:
        return None


def _parse_duration_seconds(text: str) -> Optional[int]:
    total = 0
    for val, unit in re.findall(r"(\d+)\s*(hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)\b", text.lower()):
        n = int(val)
        if unit.startswith("h"):
            total += n * 3600
        elif unit.startswith("m"):
            total += n * 60
        else:
            total += n
    return total if total > 0 else None


def _normalize_tenglish(text: str) -> str:
    """Normalize common Telugu / Tenglish voice commands into clean English intents."""
    s = text.strip()
    low = s.lower()
    if any(k in low for k in ("screenshot teesko", "screenshot tisko", "screen shot teesko", "స్క్రీన్ షాట్")):
        return "take a screenshot"
    m = re.match(r"^(.+?)\s+open\s+(?:cheyyi|chey|cheyyandi|cheyi)\.?$", s, re.I)
    if m:
        return f"open {m.group(1).strip()}"
    m = re.match(r"^(.+?)\s+close\s+(?:cheyyi|chey|cheyyandi|cheyi)\.?$", s, re.I)
    if m:
        return f"close {m.group(1).strip()}"
    m = re.match(r"^(.+?)\s+(?:gurthu\s*pettu|gurthupettu|remember\s+cheyyi)\.?$", s, re.I)
    if m:
        return f"remember {m.group(1).strip()}"
    if "timer pettu" in low or "timer pettandi" in low:
        return f"set {s}"
    return s


def classify_input(text: str) -> str:
    """Classify user input for UI badge: 'WEB', 'CMD', or 'CHAT'."""
    raw = text.strip()
    if not raw:
        return "CMD"
    low = raw.lower()
    if re.match(r"^(?:google|yt|youtube|wiki|wikipedia|gh|github|look\s+up|search\s+(?:youtube|yt|wikipedia|wiki|github|gh|google|web))\b", low):
        return "WEB"
    if re.match(r"^(?:chat|ask)\s+", low):
        return "CHAT"
    if _match_trained_example(_apply_voice_corrections(raw)):
        return "CMD"
    intent = _fallback_intent(raw)
    action = intent.get("action", "chat")
    if action == "open_website":
        return "WEB"
    if action == "chat":
        return "CHAT"
    return "CMD"


def _fallback_intent(text: str) -> Dict[str, Any]:
    raw = _normalize_tenglish(text)
    low = raw.lower()

    # Explicit web search prefixes (yt, wiki, gh, google, look up)
    m = re.match(r"^(?:search\s+)?(youtube|yt|wikipedia|wiki|github|gh|google|web)\s+(?:for\s+)?(.+)$", raw, re.I)
    if m and not re.match(r"^(?:youtube|yt|wikipedia|wiki|github|gh|google|web)\s+open\b", low):
        site_key = m.group(1).lower()
        query = m.group(2).strip()
        if query:
            return {"action": "open_website", "args": {"site": site_key, "query": query}, "reply": f"Searching {site_key}."}

    m = re.match(r"^look\s+up\s+(.+)$", raw, re.I)
    if m:
        return {"action": "open_website", "args": {"site": "google", "query": m.group(1).strip()}, "reply": "Searching Google."}

    # Summarize a file via Local Notebook
    m = re.match(r"^(?:summarize|summarise|summary\s+of)\s+(?:the\s+|my\s+)?(?:file\s+|document\s+|pdf\s+)?(.+)$", raw, re.I)
    if m:
        return {"action": "summarize_file", "args": {"query": m.group(1).strip().rstrip(".")}, "reply": "Summarizing document..."}

    # Ask a question against indexed Local Notebook documents
    m = re.match(r"^(?:ask\s+(?:my\s+|the\s+)?(?:doc|document|notebook|pdf)\s+(?:about\s+)?|from\s+(?:my\s+|the\s+)?(?:doc|document|notebook|pdf)\s+)(.+)$", raw, re.I)
    if m:
        return {"action": "ask_document", "args": {"question": m.group(1).strip()}, "reply": "Checking your documents..."}

    # Read screen text via Windows OCR
    if any(k in low for k in ("what is on screen", "what's on screen", "what is on my screen", "what's on my screen", "read screen", "read my screen", "check what is on screen", "check my screen")):
        return {"action": "read_screen", "args": {}, "reply": "Reading text on your screen."}

    # Screenshots
    if any(k in low for k in ("screenshot", "screen shot", "capture screen")):
        return {"action": "take_screenshot", "args": {"note": ""}, "reply": "Taking a screenshot."}

    # Remember / Save note
    m = re.match(r"^(?:remember(?: that| to)?|save(?: note| this)?|note(?: down)?)\s+(.+)$", raw, re.I)
    if m:
        return {"action": "save_memory", "args": {"content": m.group(1), "tag": "note"}, "reply": "Saved."}

    # Timers
    if "timer" in low:
        secs = _parse_duration_seconds(low)
        if secs:
            label_match = re.search(r"(?:for|named|called)\s+([a-zA-Z ]+)$", raw, re.I)
            label = label_match.group(1).strip() if label_match and not _parse_duration_seconds(label_match.group(1)) else "Timer"
            return {"action": "set_timer", "args": {"seconds": secs, "label": label}, "reply": "Setting timer."}

    # Focus modes
    if "study mode" in low:
        return {"action": "focus_mode", "args": {"mode": "study"}, "reply": "Starting Study Mode."}
    if "coding mode" in low or "start coding" in low:
        return {"action": "focus_mode", "args": {"mode": "coding"}, "reply": "Starting Coding Mode."}

    # Spotify play / liked songs commands (including "open like songs in my spotify")
    if "spotify" in low and ("play" in low or "liked" in low or "like song" in low):
        if "liked" in low or "like song" in low:
            return {"action": "play_spotify", "args": {"query": "liked songs"}, "reply": "Opening Liked Songs in Spotify."}
        sm = re.search(r"play\s+(?:the\s+)?(.+?)(?:\s+(?:on|in)\s+(?:my\s+)?spotify)?\.?$", raw, re.I)
        sq = sm.group(1).strip() if sm else ""
        return {"action": "play_spotify", "args": {"query": sq}, "reply": f"Playing {sq} on Spotify."}

    # Compose / send email via Gmail
    email_m = re.search(r"([a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,})", raw)
    if email_m and any(k in low for k in ("mail", "email", "gmail")):
        to_addr = email_m.group(1)
        subj_m = re.search(r"\b(?:regarding|about|subject|for)\s+(.+)$", raw, re.I)
        subject = subj_m.group(1).strip().rstrip(".") if subj_m else ""
        body = f"Hi,\n\nI'm writing regarding {subject}.\n" if subject else ""
        return {
            "action": "compose_email",
            "args": {"to": to_addr, "subject": subject.title() if subject else "", "body": body},
            "reply": f"Opening Gmail compose to {to_addr}.",
        }

    # Create a new Word document
    if re.search(r"\b(?:create|new|start)\s+(?:a\s+)?(?:new\s+)?word\s+doc(?:ument)?\b", low):
        return {"action": "open_app", "args": {"name": "Word"}, "reply": "Opening Microsoft Word."}

    # Instagram messages / DMs
    if "instagram" in low and ("message" in low or "dm" in low or "inbox" in low):
        return {
            "action": "open_website",
            "args": {"site": "https://www.instagram.com/direct/inbox/", "query": ""},
            "reply": "Opening Instagram messages.",
        }

    # WhatsApp chat requests (open WhatsApp cleanly)
    if "whatsapp" in low and ("chat" in low or "group" in low or "message" in low):
        return {
            "action": "open_app",
            "args": {"name": "WhatsApp"},
            "reply": "Opening WhatsApp (select the chat inside the app).",
        }

    # Close app
    m = re.match(r"^(?:close|quit|exit|kill)\s+(?:the\s+)?(.+?)(?:\s+app)?\.?$", raw, re.I)
    if m and "all other" not in low:
        return {"action": "close_app", "args": {"name": m.group(1).strip()}, "reply": f"Closing {m.group(1).strip()}."}

    # Search YouTube / Google
    m = re.match(r"^search\s+(youtube|google)\s+for\s+(.+)$", raw, re.I)
    if m:
        return {"action": "open_website", "args": {"site": m.group(1), "query": m.group(2)}, "reply": f"Searching {m.group(1)}."}

    # "open the file which has ..." / "open my <file>" -> file search + open top hit
    m = re.match(r"^open\s+(?:the\s+)?(?:file|document|pdf|photo|image)\s+(?:which\s+has|containing|named|called|about|for)?\s*(.+)$", raw, re.I)
    if m:
        fq = re.sub(r"^(?:my|the)\s+", "", m.group(1).strip().rstrip("."), flags=re.I).strip()
        return {"action": "search_files", "args": {"query": fq, "open_top": True}, "reply": f"Searching and opening {fq}."}

    # Open folder / website / app
    m = re.match(r"^(?:open|launch|start)\s+(?:the\s+)?(.+)$", raw, re.I)
    if m:
        target = m.group(1).strip().rstrip(".")
        # Strip trailing multi-step clause like "open gemini and start a new task"
        if re.search(r"\s+and\s+(?:open|go\s+to|search|find|play|start|create|write|send|ask|type|check|click)\b", target, re.I):
            target = re.split(
                r"\s+and\s+(?:open|go\s+to|search|find|play|start|create|write|send|ask|type|check|click)\b",
                target,
                maxsplit=1,
                flags=re.I,
            )[0].strip()
        target = re.sub(r"\s+(?:app|application)\b.*$", "", target, flags=re.I).strip()
        target = re.sub(r"\s+on\s+my\s+(?:task\s*bar|desktop|laptop|computer|pc).*$", "", target, flags=re.I).strip()
        tlow = target.lower()
        if tlow in ("my email", "email", "mail", "my mail", "inbox"):
            return {"action": "open_website", "args": {"site": "gmail", "query": ""}, "reply": "Opening Gmail."}
        if tlow in ("notebooklm", "notebook lm"):
            return {"action": "open_app", "args": {"name": "gemini notebook"}, "reply": "Opening Gemini Notebook."}
        if tlow.endswith("folder"):
            folder_name = tlow.replace("folder", "").strip()
            return {"action": "open_folder", "args": {"name": folder_name}, "reply": f"Opening {folder_name}."}
        if tlow in tools.KNOWN_FOLDERS:
            return {"action": "open_folder", "args": {"name": tlow}, "reply": f"Opening {target}."}
        if tlow in tools.KNOWN_SITES or tlow.startswith(("http://", "https://")) or ("." in tlow and " " not in tlow):
            return {"action": "open_website", "args": {"site": target, "query": ""}, "reply": f"Opening {target}."}
        return {"action": "open_app", "args": {"name": target}, "reply": f"Opening {target}."}

    # File search
    m = re.match(r"^(?:find|search)(?: for)?(?: the)?(?: file| document)?(?: which has| containing| named| called)?\s+(.+)$", raw, re.I)
    if m:
        q = m.group(1).strip()
        open_top = bool(re.search(r"\band\s+open(?:\s+it)?\b", q, re.I))
        q = re.sub(r"\s+and\s+open(?:\s+it)?\b.*$", "", q, flags=re.I).strip()
        q = re.sub(r"^(?:my|the)\s+", "", q, flags=re.I).strip()
        return {"action": "search_files", "args": {"query": q, "open_top": open_top}, "reply": "Searching your files."}

    # System controls
    if "battery" in low:
        return {"action": "system_control", "args": {"action": "battery"}, "reply": ""}
    if "lock" in low and ("pc" in low or "computer" in low or "screen" in low):
        return {"action": "system_control", "args": {"action": "lock"}, "reply": ""}
    if "mute" in low:
        return {"action": "system_control", "args": {"action": "mute"}, "reply": ""}
    if "volume up" in low or "louder" in low:
        return {"action": "system_control", "args": {"action": "volume_up"}, "reply": ""}
    if "volume down" in low or "quieter" in low:
        return {"action": "system_control", "args": {"action": "volume_down"}, "reply": ""}
    if "pause" in low or "play music" in low or "resume music" in low:
        return {"action": "system_control", "args": {"action": "play_pause"}, "reply": ""}
    if "next track" in low or "next song" in low or "skip song" in low:
        return {"action": "system_control", "args": {"action": "next_track"}, "reply": ""}
    if "what time" in low or "current time" in low:
        return {"action": "system_control", "args": {"action": "time"}, "reply": ""}

    # Percentage calculation (e.g., "15% of 40000")
    pct_m = re.match(r"^(?:what is\s+|calculate\s+)?(\d+(?:\.\d+)?)\s*%\s+of\s+(\d+(?:\.\d+)?)\??$", raw, re.I)
    if pct_m:
        p = float(pct_m.group(1))
        total = float(pct_m.group(2))
        ans = (p / 100.0) * total
        ans_str = f"{int(ans):,}" if ans.is_integer() else f"{ans:,.2f}"
        return {"action": "chat", "args": {}, "reply": f"{pct_m.group(1)}% of {pct_m.group(2)} = {ans_str}"}

    # Simple math fallback
    math_m = re.match(r"^(?:what is|calculate|calc)\s+([0-9\s\+\-\*/\.\(\)]+)$", raw, re.I)
    if math_m:
        try:
            expr = math_m.group(1).strip()
            val = eval(expr, {"__builtins__": {}}, {})  # safe numeric-only regex
            return {"action": "chat", "args": {}, "reply": f"{expr} = {val}"}
        except Exception:
            pass

    return {
        "action": "chat",
        "args": {},
        "reply": (
            "I didn't recognize that command yet. Try: 'open youtube', 'remember buy milk', "
            "'set a timer for 5 minutes', 'take a screenshot', or start Ollama with qwen2.5:3b for full AI chat."
        ),
    }


def process_command(user_text: str) -> Dict[str, Any]:
    """Execute a natural-language command and record it in SQLite history."""
    cfg = load_config()
    perms = cfg.get("permissions", {})
    text = user_text.strip()
    if not text:
        return {"ok": False, "action": "none", "reply": "Empty command."}

    # 1. Apply user's offline voice vocabulary corrections
    corrected_text = _apply_voice_corrections(text)

    # 2. Check user-trained custom rules first (instant 100% offline adaptation)
    intent = _match_trained_example(corrected_text)

    # 3. Fast deterministic routing for clear commands so small local LLMs never misroute
    # (e.g. qwen2.5:3b confusing "open gemini notebook" with "save_memory").
    if not intent:
        intent = _fallback_intent(corrected_text)
    if intent.get("action") == "chat" and cfg.get("model", {}).get("provider") == "ollama":
        llm_intent = _call_ollama(corrected_text, cfg)
        if llm_intent:
            intent = llm_intent

    action = str(intent.get("action", "chat")).strip()
    args = intent.get("args", {}) or {}
    reply = str(intent.get("reply", "")).strip()
    ok = True

    if action == "open_website":
        if not perms.get("allow_web", True):
            ok, reply = False, "Web browsing is disabled in Permissions."
        else:
            ok, reply = tools.open_website(args.get("site", ""), args.get("query", ""))
    elif action == "compose_email":
        if not perms.get("allow_web", True):
            ok, reply = False, "Web browsing is disabled in Permissions."
        else:
            ok, reply = tools.compose_email(args.get("to", ""), args.get("subject", ""), args.get("body", ""))
    elif action == "open_app":
        if not perms.get("allow_apps", True):
            ok, reply = False, "App launching is disabled in Permissions."
        else:
            ok, reply = tools.open_app(args.get("name", ""))
    elif action == "play_spotify":
        if not perms.get("allow_apps", True):
            ok, reply = False, "App control is disabled in Permissions."
        else:
            ok, reply = tools.play_spotify(args.get("query", ""))
    elif action == "close_app":
        if not perms.get("allow_apps", True):
            ok, reply = False, "App control is disabled in Permissions."
        else:
            ok, reply = tools.close_app(args.get("name", ""))
    elif action == "open_folder":
        if not perms.get("allow_folders", True):
            ok, reply = False, "Opening folders is disabled in Permissions."
        else:
            ok, reply = tools.open_folder(args.get("name", ""))
    elif action == "search_files":
        if not perms.get("allow_file_search", True):
            ok, reply = False, "File search is disabled in Permissions."
        else:
            ok, reply, _ = tools.search_files(
                args.get("query", ""),
                cfg.get("indexed_folders", []),
                open_top=bool(args.get("open_top", False)),
            )
    elif action == "save_memory":
        if not perms.get("allow_memory", True):
            ok, reply = False, "Saving memories is disabled in Permissions."
        else:
            ok, reply = tools.save_memory(args.get("content", ""), args.get("tag", "note"))
    elif action == "set_timer":
        if not perms.get("allow_timers", True):
            ok, reply = False, "Timers are disabled in Permissions."
        else:
            ok, reply = tools.set_timer(int(args.get("seconds", 60)), args.get("label", "Timer"))
    elif action == "summarize_file":
        if not perms.get("allow_file_search", True):
            ok, reply = False, "File access is disabled in Permissions."
        else:
            q = str(args.get("query", "")).strip()
            ok_s, msg_s, matches = tools.search_files(q, cfg.get("indexed_folders", []), open_top=False)
            if not ok_s or not matches:
                ok, reply = False, msg_s
            else:
                try:
                    doc = docs.summarize_document(str(matches[0]))
                    ok = True
                    reply = f"Summary of {doc['file_name']}:\n{doc['summary']}"
                except Exception as e:
                    ok, reply = False, f"Could not summarize {matches[0].name}: {e}"
    elif action == "ask_document":
        ok, reply = docs.ask_document(str(args.get("question", "")))
    elif action == "read_screen":
        if not perms.get("allow_screenshots", True):
            ok, reply = False, "Screen reading is disabled in Permissions."
        else:
            ok, reply = tools.read_screen()
    elif action == "take_screenshot":
        if not perms.get("allow_screenshots", True):
            ok, reply = False, "Screenshots are disabled in Permissions."
        else:
            ok, reply = tools.take_screenshot(args.get("note", ""))
    elif action == "system_control":
        if not perms.get("allow_system_controls", True):
            ok, reply = False, "System controls are disabled in Permissions."
        else:
            ok, reply = tools.system_control(args.get("action", ""), args.get("value"))
    elif action == "focus_mode":
        mode_name = str(args.get("mode", "study")).lower()
        mode_cfg = cfg.get("focus_modes", {}).get(mode_name)
        if not mode_cfg:
            ok, reply = False, f"Unknown focus mode: {mode_name}"
        else:
            for app in mode_cfg.get("apps", []):
                tools.open_app(app)
            mins = int(mode_cfg.get("timer_minutes", 25))
            tools.set_timer(mins * 60, mode_cfg.get("timer_label", f"{mode_name.title()} Timer"))
            ok, reply = True, f"Started {mode_name.title()} Mode with a {mins}-minute timer."

    pending_rule: Optional[Dict[str, str]] = None
    if action == "chat" and reply.startswith("I didn't recognize that command"):
        pending_rule = learner.propose_rule(corrected_text)
        if pending_rule:
            reply = (
                f"I looked this up online and can learn it:\n"
                f"'{pending_rule['phrase']}' -> {pending_rule['action']}({pending_rule['target']})"
            )

    db.add_history(text, action, reply, status="ok" if ok else "error")
    return {"ok": ok, "action": action, "reply": reply, "pending_rule": pending_rule}
