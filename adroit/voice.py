"""Voice output (TTS) and optional voice input (STT) for ADROIT."""

import subprocess
import threading
from typing import Callable, Optional


def speak(text: str, rate: int = 0) -> None:
    """Speak text asynchronously using Windows built-in SAPI SpeechSynthesizer (zero extra deps)."""
    clean = text.replace("'", "''").replace("\n", " ").strip()
    if not clean:
        return

    def _run() -> None:
        try:
            ps_cmd = (
                "Add-Type -AssemblyName System.Speech; "
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                f"$s.Rate = {max(-10, min(10, int(rate)))}; "
                f"$s.Speak('{clean}')"
            )
            subprocess.run(
                ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_cmd],
                check=False,
                capture_output=True,
                timeout=30,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True).start()


def is_stt_available() -> bool:
    try:
        import speech_recognition  # noqa: F401
        return True
    except Exception:
        return False


def listen_once(on_result: Callable[[str], None], on_error: Optional[Callable[[str], None]] = None) -> None:
    """Listen for a single voice command in a background thread."""

    def _run() -> None:
        try:
            import speech_recognition as sr  # type: ignore
        except Exception:
            if on_error:
                on_error("Voice input package not installed. Run: pip install SpeechRecognition pyaudio")
            return

        r = sr.Recognizer()
        try:
            with sr.Microphone() as source:
                r.adjust_for_ambient_noise(source, duration=0.4)
                audio = r.listen(source, timeout=6, phrase_time_limit=10)
            try:
                text = r.recognize_whisper(audio, model="base")  # local if faster-whisper/openai-whisper installed
            except Exception:
                text = r.recognize_google(audio)
            if text and text.strip():
                on_result(text.strip())
            elif on_error:
                on_error("Didn't catch that. Please try again.")
        except Exception as e:
            if on_error:
                on_error(f"Mic error: {e}")

    threading.Thread(target=_run, daemon=True).start()
