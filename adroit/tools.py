"""System tools executed by ADROIT (apps, folders, web, files, timers, screenshots, controls)."""

import ctypes
import os
import re
import subprocess
import urllib.parse
import webbrowser
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Tuple

from adroit import database as db
from adroit.config import SCREENSHOTS_DIR, ensure_dirs

# Prevent flashing console windows when invoking PowerShell or CLI tools on Windows
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

KNOWN_APPS: Dict[str, str] = {
    "chrome": "chrome.exe",
    "google chrome": "chrome.exe",
    "browser": "chrome.exe",
    "edge": "msedge.exe",
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "explorer": "explorer.exe",
    "file explorer": "explorer.exe",
    "files": "explorer.exe",
    "cmd": "cmd.exe",
    "terminal": "wt.exe",
    "powershell": "powershell.exe",
    "paint": "mspaint.exe",
    "vscode": "code",
    "vs code": "code",
    "code": "code",
    "settings": "ms-settings:",
    "task manager": "taskmgr.exe",
    "spotify": "spotify:",
    "discord": "discord:",
}

KNOWN_SITES: Dict[str, str] = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "gmail": "https://mail.google.com",
    "github": "https://github.com",
    "reddit": "https://www.reddit.com",
    "chatgpt": "https://chat.openai.com",
    "wikipedia": "https://www.wikipedia.org",
    "twitter": "https://x.com",
    "x": "https://x.com",
    "netflix": "https://www.netflix.com",
    "spotify": "https://open.spotify.com",
    "whatsapp": "https://web.whatsapp.com",
    "instagram": "https://www.instagram.com",
    "linkedin": "https://www.linkedin.com",
    "amazon": "https://www.amazon.com",
    "meet": "https://meet.google.com",
    "google meet": "https://meet.google.com",
    "drive": "https://drive.google.com",
    "google drive": "https://drive.google.com",
    "calendar": "https://calendar.google.com",
    "google calendar": "https://calendar.google.com",
    "docs": "https://docs.google.com",
    "sheets": "https://sheets.google.com",
}

KNOWN_FOLDERS: Dict[str, Path] = {
    "desktop": Path.home() / "Desktop",
    "documents": Path.home() / "Documents",
    "downloads": Path.home() / "Downloads",
    "pictures": Path.home() / "Pictures",
    "music": Path.home() / "Music",
    "videos": Path.home() / "Videos",
    "home": Path.home(),
    "screenshots": SCREENSHOTS_DIR,
}


def _open_url_in_chrome(url: str) -> None:
    try:
        subprocess.Popen(["chrome.exe", url], shell=False)
        return
    except Exception:
        pass
    chrome_paths = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    ]
    for p in chrome_paths:
        if os.path.exists(p):
            subprocess.Popen([p, url], shell=False)
            return
    webbrowser.open(url)


def open_website(site_or_url: str, search_query: str = "") -> Tuple[bool, str]:
    target = site_or_url.strip().lower()
    if search_query.strip():
        q = urllib.parse.quote_plus(search_query.strip())
        if "youtube" in target or target == "yt":
            url = f"https://www.youtube.com/results?search_query={q}"
        elif "wikipedia" in target or target == "wiki":
            url = f"https://en.wikipedia.org/wiki/Special:Search?search={q}"
        elif "github" in target or target == "gh":
            url = f"https://github.com/search?q={q}"
        else:
            url = f"https://www.google.com/search?q={q}"
        _open_url_in_chrome(url)
        return True, f"Opened search for '{search_query.strip()}' in Chrome."

    if target in KNOWN_SITES:
        url = KNOWN_SITES[target]
    elif target.startswith(("http://", "https://")):
        url = site_or_url.strip()
    elif "." in target and " " not in target:
        url = f"https://{target}"
    else:
        url = f"https://www.google.com/search?q={urllib.parse.quote_plus(site_or_url.strip())}"

    _open_url_in_chrome(url)
    return True, f"Opened {url} in Chrome."


def compose_email(to: str, subject: str = "", body: str = "") -> Tuple[bool, str]:
    params = {"view": "cm", "fs": "1"}
    if to.strip():
        params["to"] = to.strip()
    if subject.strip():
        params["su"] = subject.strip()
    if body.strip():
        params["body"] = body.strip()
    url = f"https://mail.google.com/mail/?{urllib.parse.urlencode(params)}"
    _open_url_in_chrome(url)
    return True, f"Opened Gmail compose to {to.strip() or 'new recipient'}."


def _find_start_menu_shortcut(query: str) -> Path | None:
    q = query.strip().lower()
    if not q:
        return None
    roots = [
        Path(os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs")),
        Path(os.path.expandvars(r"%PROGRAMDATA%\Microsoft\Windows\Start Menu\Programs")),
    ]
    exact: Path | None = None
    partial: Path | None = None
    for root in roots:
        if not root.exists():
            continue
        for dirpath, _, filenames in os.walk(root):
            for fname in filenames:
                low = fname.lower()
                if not low.endswith((".lnk", ".url")):
                    continue
                stem = Path(fname).stem.lower()
                if stem == q:
                    exact = Path(dirpath) / fname
                    return exact
                if q in stem and partial is None:
                    partial = Path(dirpath) / fname
    return partial


def _find_uwp_app_id(query: str) -> str | None:
    q = query.strip().lower().replace("'", "''")
    if not q:
        return None
    try:
        ps_cmd = (
            f"$a = Get-StartApps | Where-Object {{ $_.Name -like '*{q}*' }} | Select-Object -First 1; "
            "if ($a) { $a.AppID }"
        )
        res = subprocess.run(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=_NO_WINDOW,
        )
        app_id = res.stdout.strip()
        return app_id if app_id else None
    except Exception:
        return None


def open_app(name: str) -> Tuple[bool, str]:
    raw = name.strip()
    key = raw.lower()
    if not key:
        return False, "Please specify an application name."

    # 1. Known built-in aliases / executables
    cmd = KNOWN_APPS.get(key)
    if cmd:
        try:
            if cmd.endswith(":"):
                os.startfile(cmd)  # type: ignore[attr-defined]
            else:
                subprocess.Popen(cmd, shell=True)
            return True, f"Launched {raw}."
        except Exception:
            pass

    # 2. Search Windows Start Menu shortcuts (.lnk / .url)
    shortcut = _find_start_menu_shortcut(key)
    if shortcut is not None:
        try:
            os.startfile(str(shortcut))  # type: ignore[attr-defined]
            return True, f"Launched {shortcut.stem}."
        except Exception as e:
            return False, f"Found '{shortcut.stem}' but failed to launch: {e}"

    # 3. Search Microsoft Store / UWP / PWA apps via Get-StartApps
    app_id = _find_uwp_app_id(key)
    if app_id:
        shell_uri = f"shell:AppsFolder\\{app_id}"
        try:
            subprocess.Popen(f'cmd /c start "" "{shell_uri}"', shell=True)
            return True, f"Launched {raw}."
        except Exception:
            try:
                subprocess.Popen(["explorer.exe", shell_uri])
                return True, f"Launched {raw}."
            except Exception as e:
                return False, f"Found '{raw}' but failed to launch: {e}"

    # 4. Last fallback: direct shell launch (only if it's a single executable name on PATH or exists)
    import shutil
    if shutil.which(raw) or Path(raw).exists():
        try:
            subprocess.Popen(raw, shell=True)
            return True, f"Launched {raw}."
        except Exception as e:
            return False, f"Found '{raw}' but failed to launch: {e}"
    return False, f"Could not find an installed app matching '{raw}'."


def play_spotify(query: str = "") -> Tuple[bool, str]:
    q = query.strip().lower()
    if "liked" in q:
        uri = "spotify:collection:tracks"
        msg = "Opening your Liked Songs in Spotify."
    elif q:
        encoded = urllib.parse.quote(query.strip())
        uri = f"spotify:search:{encoded}"
        msg = f"Searching Spotify for '{query.strip()}'."
    else:
        uri = "spotify:"
        msg = "Opened Spotify."
    try:
        os.startfile(uri)  # type: ignore[attr-defined]
        return True, msg
    except Exception:
        web_url = (
            "https://open.spotify.com/collection/tracks"
            if "liked" in q
            else (f"https://open.spotify.com/search/{urllib.parse.quote(query.strip())}" if q else "https://open.spotify.com")
        )
        _open_url_in_chrome(web_url)
        return True, f"{msg} (opened in Chrome)"


def close_app(name: str) -> Tuple[bool, str]:
    raw = name.strip()
    key = raw.lower()
    if not key:
        return False, "Please specify an application name to close."
    exe_map = {
        "chrome": "chrome.exe",
        "google chrome": "chrome.exe",
        "browser": "chrome.exe",
        "edge": "msedge.exe",
        "notepad": "notepad.exe",
        "calculator": "CalculatorApp.exe",
        "calc": "CalculatorApp.exe",
        "spotify": "Spotify.exe",
        "discord": "Discord.exe",
        "vscode": "Code.exe",
        "vs code": "Code.exe",
        "code": "Code.exe",
        "explorer": "explorer.exe",
    }
    target = exe_map.get(key)
    if not target:
        target = key if key.endswith(".exe") else f"{key}.exe"
    try:
        res = subprocess.run(
            ["taskkill", "/IM", target, "/F"],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=_NO_WINDOW,
        )
        if res.returncode == 0:
            return True, f"Closed {raw}."
    except Exception:
        pass

    # Fallback: close any window whose title matches (handles PWAs like Gemini Notebook)
    safe = raw.replace("'", "''")
    try:
        ps_cmd = (
            f"$procs = Get-Process | Where-Object {{ $_.MainWindowTitle -like '*{safe}*' }}; "
            "if ($procs) { $procs | ForEach-Object { [void]$_.CloseMainWindow() }; 'CLOSED' }"
        )
        res = subprocess.run(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=6,
            creationflags=_NO_WINDOW,
        )
        if "CLOSED" in res.stdout:
            return True, f"Closed {raw}."
    except Exception as e:
        return False, f"Error closing '{raw}': {e}"
    return False, f"Could not close '{raw}' (not running or window title didn't match)."


def open_folder(name_or_path: str) -> Tuple[bool, str]:
    key = name_or_path.strip().lower()
    path = KNOWN_FOLDERS.get(key)
    if path is None:
        candidate = Path(name_or_path.strip())
        if candidate.exists():
            path = candidate
    if path and path.exists():
        try:
            os.startfile(str(path))  # type: ignore[attr-defined]
            return True, f"Opened folder: {path}"
        except Exception as e:
            return False, f"Could not open folder: {e}"
    return False, f"Folder not found: {name_or_path.strip()}"


def search_files(
    query: str,
    indexed_folders: List[str],
    max_results: int = 8,
    open_top: bool = False,
) -> Tuple[bool, str, List[Path]]:
    q = query.strip().lower()
    if not q:
        return False, "Please provide a file name or keyword to search.", []

    stop_words = {
        "the", "a", "an", "my", "me", "for", "in", "on", "at", "to", "of",
        "and", "or", "is", "are", "was", "which", "that", "has", "have",
        "with", "from", "file", "document", "open", "it", "find", "search",
    }
    raw_tokens = [t for t in re.split(r"\s+", q) if t]
    tokens = [t for t in raw_tokens if t not in stop_words] or raw_tokens
    matches: List[Tuple[int, Path]] = []
    text_exts = {".txt", ".md", ".py", ".json", ".csv", ".log", ".ini", ".cfg", ".yaml", ".yml"}

    for folder in indexed_folders:
        root = Path(folder)
        if not root.exists():
            continue
        try:
            for dirpath, _, filenames in os.walk(root):
                depth = len(Path(dirpath).relative_to(root).parts)
                if depth > 3:
                    continue
                for fname in filenames:
                    fpath = Path(dirpath) / fname
                    low_name = fname.lower()
                    score = sum(3 for t in tokens if t in low_name)
                    if score == 0 and fpath.suffix.lower() in text_exts:
                        try:
                            if fpath.stat().st_size <= 250_000:
                                content = fpath.read_text(encoding="utf-8", errors="ignore").lower()
                                score = sum(1 for t in tokens if t in content)
                        except Exception:
                            pass
                    if score > 0:
                        matches.append((score, fpath))
        except Exception:
            continue

    matches.sort(key=lambda x: (-x[0], str(x[1]).lower()))
    top = [p for _, p in matches[:max_results]]
    if not top:
        return False, f"No files found matching '{query}'.", []
    if open_top:
        try:
            os.startfile(str(top[0]))  # type: ignore[attr-defined]
            return True, f"Opened {top[0].name} ({top[0].parent}).", top
        except Exception as e:
            return False, f"Found {top[0].name}, but could not open it: {e}", top
    lines = [f"Found {len(top)} file(s):"] + [f"- {p.name} ({p.parent})" for p in top[:5]]
    return True, "\n".join(lines), top


def save_memory(content: str, tag: str = "note") -> Tuple[bool, str]:
    clean = content.strip()
    if not clean:
        return False, "Nothing to remember."
    mem_id = db.add_memory(clean, tag=tag)
    return True, f"Saved to Essential Space (#{mem_id}): {clean}"


def set_timer(seconds: int, label: str = "Timer") -> Tuple[bool, str]:
    if seconds <= 0:
        return False, "Timer duration must be greater than zero."
    trigger_at = (datetime.now() + timedelta(seconds=seconds)).isoformat(timespec="seconds")
    task_id = db.add_task("timer", label.strip() or "Timer", trigger_at)
    if seconds >= 3600:
        hrs = seconds // 3600
        mins = (seconds % 3600) // 60
        dur_str = f"{hrs}h {mins}m"
    elif seconds >= 60:
        mins = seconds // 60
        secs = seconds % 60
        dur_str = f"{mins}m" + (f" {secs}s" if secs else "")
    else:
        dur_str = f"{seconds}s"
    return True, f"Timer #{task_id} set for {dur_str} ({label})."


def set_reminder(label: str, when_iso: str) -> Tuple[bool, str]:
    task_id = db.add_task("reminder", label.strip() or "Reminder", when_iso)
    return True, f"Reminder #{task_id} saved: {label}"


def read_screen() -> Tuple[bool, str]:
    """Capture the primary screen and extract visible text using built-in Windows OCR."""
    ensure_dirs()
    tmp_path = SCREENSHOTS_DIR / "_ocr_temp.png"
    ps_cmd = (
        "Add-Type -AssemblyName System.Windows.Forms,System.Drawing,System.Runtime.WindowsRuntime; "
        "$b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds; "
        "$bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height; "
        "$g = [System.Drawing.Graphics]::FromImage($bmp); "
        "$g.CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size); "
        f"$bmp.Save('{str(tmp_path)}', [System.Drawing.Imaging.ImageFormat]::Png); "
        "$g.Dispose(); $bmp.Dispose(); "
        "$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]; "
        "function Await($op, $t) { $m = $asTask.MakeGenericMethod($t); $task = $m.Invoke($null, @($op)); $task.Wait(-1) | Out-Null; $task.Result }; "
        "[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime] | Out-Null; "
        "[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null; "
        "[Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null; "
        f"$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{str(tmp_path)}')) ([Windows.Storage.StorageFile]); "
        "$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream]); "
        "$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder]); "
        "$sb = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap]); "
        "$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages(); "
        "$res = Await ($engine.RecognizeAsync($sb)) ([Windows.Media.Ocr.OcrResult]); "
        "$stream.Dispose(); "
        "Write-Output $res.Text"
    )
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=_NO_WINDOW,
        )
        text = (res.stdout or "").strip()
        if not text:
            return False, "Captured screen, but couldn't read any text on it."
        snippet = text[:500] + ("..." if len(text) > 500 else "")
        return True, f"Screen text:\n{snippet}"
    except Exception as e:
        return False, f"Screen OCR failed: {e}"
    finally:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except Exception:
            pass


def take_screenshot(note: str = "") -> Tuple[bool, str]:
    ensure_dirs()
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = SCREENSHOTS_DIR / f"screenshot_{ts}.png"
    try:
        ps_cmd = (
            "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
            "$b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds; "
            "$bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height; "
            "$g = [System.Drawing.Graphics]::FromImage($bmp); "
            "$g.CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size); "
            f"$bmp.Save('{str(out_path)}', [System.Drawing.Imaging.ImageFormat]::Png); "
            "$g.Dispose(); $bmp.Dispose()"
        )
        subprocess.run(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_cmd],
            check=True,
            capture_output=True,
            timeout=10,
            creationflags=_NO_WINDOW,
        )
        db.add_screenshot(str(out_path), note=note or f"Captured {ts}")
        return True, f"Screenshot saved to Essential Space: {out_path.name}"
    except Exception as e:
        return False, f"Screenshot failed: {e}"


def _press_vk(vk_code: int, times: int = 1) -> None:
    """Send a Windows virtual key press without spawning PowerShell."""
    KEYEVENTF_KEYUP = 0x0002
    user32 = ctypes.windll.user32
    for _ in range(times):
        user32.keybd_event(vk_code, 0, 0, 0)
        user32.keybd_event(vk_code, 0, KEYEVENTF_KEYUP, 0)


def system_control(action: str, value: Any = None) -> Tuple[bool, str]:
    act = action.lower().strip()
    try:
        if act == "lock":
            subprocess.Popen(["rundll32.exe", "user32.dll,LockWorkStation"])
            return True, "Locking your PC."
        if act == "battery":
            res = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-WindowStyle",
                    "Hidden",
                    "-Command",
                    "(Get-CimInstance -ClassName Win32_Battery).EstimatedChargeRemaining",
                ],
                capture_output=True,
                text=True,
                timeout=5,
                creationflags=_NO_WINDOW,
            )
            pct = res.stdout.strip()
            return True, f"Battery is at {pct}%." if pct else "No battery detected (plugged in / desktop)."
        if act == "mute":
            _press_vk(0xAD)  # VK_VOLUME_MUTE
            return True, "Toggled mute."
        if act in ("volume_up", "volume_down"):
            vk = 0xAF if act == "volume_up" else 0xAE  # VK_VOLUME_UP / VK_VOLUME_DOWN
            _press_vk(vk, times=5)
            return True, "Adjusted volume."
        if act == "play_pause":
            _press_vk(0xB3)  # VK_MEDIA_PLAY_PAUSE
            return True, "Toggled media play/pause."
        if act == "next_track":
            _press_vk(0xB0)  # VK_MEDIA_NEXT_TRACK
            return True, "Skipped to next track."
        if act == "time":
            return True, f"It's {datetime.now().strftime('%I:%M %p')} on {datetime.now().strftime('%A, %B %d')}."
    except Exception as e:
        return False, f"System control error: {e}"
    return False, f"Unknown system control: {action}"
