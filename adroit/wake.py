"""Polished local voice activation & transcription for ADROIT.

Primary engine: sounddevice + numpy VAD + faster-whisper (multilingual, int8 CPU)
  - Strong accuracy for Indian English (en-IN) and Telugu (te) / Tenglish
  - Fuzzy wake-word matching for "Hey Adroit" (handles phonetic variants)
  - Supports one-breath commands: "Hey Adroit, open YouTube"
  - 100% local and offline once model weights are downloaded

Global hotkey: Ctrl+Alt+A via Windows user32 RegisterHotKey (zero extra deps)
"""

import ctypes
import ctypes.wintypes
import re
import threading
import time
from collections import deque
from typing import Callable, Optional, Tuple

import numpy as np
from adroit.config import load_config

SAMPLE_RATE = 16000
BLOCK_MS = 100
BLOCK_SIZE = int(SAMPLE_RATE * BLOCK_MS / 1000)

# Phonetic variations Whisper commonly produces for "Adroit"
_WAKE_PATTERNS = [
    r"\b(?:hey|he|hi|hay|ok|okay|oy|oi)?\s*(?:adroit|adroid|a\s*droid|adroyt|add\s*right|ad\s*right|edroit|udroit|ad\s*write|at\s*droid)\b",
]
_WAKE_RE = re.compile("|".join(_WAKE_PATTERNS), re.IGNORECASE)

_MODEL_LOCK = threading.Lock()
_WHISPER_MODEL = None
_WHISPER_MODEL_NAME = "base"


def _configured_stt_model() -> str:
    return str(load_config().get("voice", {}).get("stt_model", "base")).strip() or "base"


_VAD_MODEL = None
_VAD_LOCK = threading.Lock()


def _load_silero_vad():
    """Lazy-load Silero VAD (returns None if not installed)."""
    global _VAD_MODEL
    with _VAD_LOCK:
        if _VAD_MODEL is not None:
            return _VAD_MODEL
        try:
            from silero_vad import load_silero_vad  # type: ignore

            _VAD_MODEL = load_silero_vad()
            return _VAD_MODEL
        except Exception:
            return None


def _is_human_speech(audio_f32: np.ndarray, threshold: float = 0.5) -> bool:
    """Return True if audio likely contains human speech (fails open if VAD unavailable)."""
    vad = _load_silero_vad()
    if vad is None:
        return True
    try:
        import torch  # type: ignore

        tensor = torch.from_numpy(audio_f32)
        chunk_size = 512  # Silero VAD requires 512 samples at 16 kHz
        for i in range(0, len(tensor) - chunk_size + 1, chunk_size):
            prob = vad(tensor[i : i + chunk_size], SAMPLE_RATE).item()
            if prob >= threshold:
                return True
        return False
    except Exception:
        return True


def _load_whisper(
    model_name: Optional[str] = None,
    on_status: Optional[Callable[[str], None]] = None,
):
    resolved = model_name or _configured_stt_model()
    global _WHISPER_MODEL, _WHISPER_MODEL_NAME
    with _MODEL_LOCK:
        if _WHISPER_MODEL is not None and _WHISPER_MODEL_NAME == resolved:
            return _WHISPER_MODEL
        if on_status:
            on_status(f"Loading Whisper '{resolved}'...")
        from faster_whisper import WhisperModel  # type: ignore

        model = WhisperModel(resolved, device="cpu", compute_type="int8")
        _WHISPER_MODEL = model
        _WHISPER_MODEL_NAME = resolved
        if on_status:
            on_status(f"Whisper '{resolved}' ready (Indian English + Telugu).")
        return model


def _rms(chunk: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(chunk, dtype=np.float32))))


def _transcribe_audio(
    audio_f32: np.ndarray,
    model_name: Optional[str] = None,
    on_status: Optional[Callable[[str], None]] = None,
) -> Tuple[str, str]:
    """Return (text, detected_language)."""
    model = _load_whisper(model_name=model_name, on_status=on_status)
    # Initial prompt biases Whisper toward Indian English + Telugu + ADROIT wake word
    prompt = (
        "Hey Adroit. Open YouTube, open Gemini Notebook, open Spotify, play liked songs, "
        "set a timer for 5 minutes, take a screenshot, remember this note. "
        "Telugu and English commands: YouTube open cheyyi, timer pettu, screenshot teesko."
    )
    segments, info = model.transcribe(
        audio_f32,
        beam_size=1,
        vad_filter=True,
        initial_prompt=prompt,
        condition_on_previous_text=False,
    )
    text = " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()
    lang = getattr(info, "language", "en") or "en"
    return text, lang


def _record_utterance(
    max_seconds: float = 8.0,
    silence_seconds: float = 0.85,
    start_timeout: float = 5.0,
    threshold: float = 0.014,
) -> Optional[np.ndarray]:
    """Record a single spoken phrase using sounddevice energy VAD."""
    import sounddevice as sd  # type: ignore

    frames: list[np.ndarray] = []
    pre_roll: deque[np.ndarray] = deque(maxlen=4)
    started = False
    silence_blocks = 0
    max_silence_blocks = max(1, int(silence_seconds * 1000 / BLOCK_MS))
    max_blocks = int(max_seconds * 1000 / BLOCK_MS)
    start_max_blocks = int(start_timeout * 1000 / BLOCK_MS)
    heard_blocks = 0

    with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", blocksize=BLOCK_SIZE) as stream:
        for i in range(max_blocks + start_max_blocks):
            data, _ = stream.read(BLOCK_SIZE)
            chunk = data[:, 0].copy()
            energy = _rms(chunk)
            if not started:
                pre_roll.append(chunk)
                if energy >= threshold:
                    started = True
                    frames.extend(pre_roll)
                    frames.append(chunk)
                    heard_blocks = 1
                elif i >= start_max_blocks:
                    return None
            else:
                frames.append(chunk)
                heard_blocks += 1
                if energy < threshold * 0.75:
                    silence_blocks += 1
                    if silence_blocks >= max_silence_blocks and heard_blocks >= 4:
                        break
                else:
                    silence_blocks = 0
                if heard_blocks >= max_blocks:
                    break

    if not frames:
        return None
    return np.concatenate(frames).astype(np.float32)


def listen_once_offline(
    on_result: Callable[[str], None],
    on_error: Optional[Callable[[str], None]] = None,
    on_status: Optional[Callable[[str], None]] = None,
    model_name: Optional[str] = None,
) -> None:
    """Capture one spoken command with sounddevice + faster-whisper (Indian English + Telugu)."""

    def _run() -> None:
        try:
            audio = _record_utterance(max_seconds=9.0, silence_seconds=0.9, start_timeout=6.0)
            if audio is None or len(audio) < int(SAMPLE_RATE * 0.3):
                if on_error:
                    on_error("Didn't hear a command. Try speaking a bit closer.")
                return
            if on_status:
                on_status("Transcribing...")
            text, _lang = _transcribe_audio(audio, model_name=model_name, on_status=on_status)
            if text:
                on_result(text)
            elif on_error:
                on_error("Couldn't transcribe that. Try again.")
        except Exception as e:
            if on_error:
                on_error(f"Voice error: {e}")

    threading.Thread(target=_run, daemon=True).start()


def _split_wake_and_command(transcript: str) -> Tuple[bool, str]:
    """Return (wake_detected, trailing_command)."""
    m = _WAKE_RE.search(transcript)
    if not m:
        return False, ""
    trailing = transcript[m.end():].strip(" ,.!?:;-")
    return True, trailing


class WakeWordService:
    """Continuous local wake-word listener using sounddevice + faster-whisper."""

    def __init__(
        self,
        on_wake: Callable[[], None],
        on_command: Callable[[str], None],
        on_empty: Optional[Callable[[], None]] = None,
        on_status: Optional[Callable[[str], None]] = None,
        model_name: Optional[str] = None,
    ) -> None:
        self._on_wake = on_wake
        self._on_command = on_command
        self._on_empty = on_empty
        self._on_status = on_status
        self._model_name = model_name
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
        try:
            _load_whisper(self._model_name, on_status=self._on_status)
        except Exception as e:
            if self._on_status:
                self._on_status(f"Whisper unavailable: {e}")
            return

        if self._on_status:
            self._on_status('Wake word active: say "Hey Adroit" (Indian English + Telugu)')

        while not self._stop.is_set():
            try:
                audio = _record_utterance(
                    max_seconds=5.5,
                    silence_seconds=0.7,
                    start_timeout=1.5,
                    threshold=0.02,  # slightly higher floor cuts desk/fan noise
                )
                if self._stop.is_set() or audio is None or len(audio) < int(SAMPLE_RATE * 0.45):
                    continue

                # Gate 1: skip Whisper completely if Silero VAD says it's not human speech
                if not _is_human_speech(audio, threshold=0.5):
                    continue

                text, _lang = _transcribe_audio(audio, model_name=self._model_name)
                if not text:
                    continue

                woke, trailing = _split_wake_and_command(text)
                if not woke:
                    continue

                self._on_wake()
                if trailing and len(trailing) >= 3:
                    # One-breath command: "Hey Adroit, open YouTube"
                    self._on_command(trailing)
                else:
                    # Wait for the follow-up command
                    cmd_audio = _record_utterance(
                        max_seconds=8.0,
                        silence_seconds=0.85,
                        start_timeout=6.0,
                        threshold=0.014,
                    )
                    if cmd_audio is None or len(cmd_audio) < int(SAMPLE_RATE * 0.3):
                        if self._on_empty:
                            self._on_empty()
                        continue
                    cmd_text, _ = _transcribe_audio(cmd_audio, model_name=self._model_name)
                    if cmd_text:
                        self._on_command(cmd_text)
                    elif self._on_empty:
                        self._on_empty()
            except Exception as e:
                if self._on_status:
                    self._on_status(f"Wake listener error: {e}")
                time.sleep(1.5)


class GlobalHotkeyListener:
    """Listens for Ctrl+Alt+A globally on Windows via user32 RegisterHotKey."""

    MOD_ALT = 0x0001
    MOD_CONTROL = 0x0002
    MOD_NOREPEAT = 0x4000
    VK_A = 0x41
    WM_HOTKEY = 0x0312
    HOTKEY_ID = 1

    def __init__(self, on_trigger: Callable[[], None]) -> None:
        self._on_trigger = on_trigger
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
        try:
            user32 = ctypes.windll.user32
            mods = self.MOD_CONTROL | self.MOD_ALT | self.MOD_NOREPEAT
            if not user32.RegisterHotKey(None, self.HOTKEY_ID, mods, self.VK_A):
                return
            msg = ctypes.wintypes.MSG()
            while not self._stop.is_set():
                if user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                    if msg.message == self.WM_HOTKEY and msg.wParam == self.HOTKEY_ID:
                        self._on_trigger()
                else:
                    time.sleep(0.08)
            user32.UnregisterHotKey(None, self.HOTKEY_ID)
        except Exception:
            pass
