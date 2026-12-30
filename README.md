# ADROIT — Local Voice-Controlled Computer Agent

A lightweight, local-first desktop assistant designed for Windows laptops (e.g., 16GB RAM, Intel i7, Iris Xe).

## What's Included
- **Essential Space UI** (minimal dark desktop app):
  - **Saved** — notes and memories you ask ADROIT to remember
  - **Tasks** — active timers and reminders with live countdown
  - **History** — log of commands you gave ADROIT
  - **Screenshots** — gallery of captured screenshots with Open / Delete
- **Top-bar Settings & Model Manager**:
  - Local LLM configuration (Ollama `qwen2.5:3b` recommended, with built-in fast fallback parser)
  - Switchable output mode (**Subtle HUD** vs **TTS Voice**)
  - Wake word toggle & granular permissions
- **Zero-dependency core:** Runs out of the box with Python's standard library (`tkinter` + `sqlite3` + Windows SAPI TTS).

## Quick Start
```powershell
python main.py
```

## Optional Upgrades
1. **Local LLM (recommended for full natural language & chat):**
   Install [Ollama](https://ollama.com) and run:
   ```powershell
   ollama pull qwen2.5:3b
   ```
2. **Microphone Voice Input (STT):**
   ```powershell
   pip install SpeechRecognition pyaudio faster-whisper
   ```
