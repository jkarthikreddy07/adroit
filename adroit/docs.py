"""ADROIT Local Notebook: on-device document extraction, FTS5 indexing, summarization & Q&A."""

import json
import re
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from adroit import database as db
from adroit.config import load_config

_PLAIN_EXTS = {
    ".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".yaml", ".yml",
    ".py", ".js", ".ts", ".html", ".htm", ".xml", ".log", ".ini", ".cfg",
}


def extract_text(file_path: str) -> str:
    """Extract clean text/markdown using markitdown when installed, with plain-text fallback."""
    p = Path(file_path)
    if not p.exists():
        raise FileNotFoundError(f"File not found: {p}")

    # Prefer markitdown for multi-format extraction (PDF, DOCX, PPTX, XLSX, etc.)
    try:
        from markitdown import MarkItDown  # type: ignore

        md = MarkItDown()
        result = md.convert(str(p))
        text = (getattr(result, "text_content", "") or "").strip()
        if text:
            return text
    except Exception:
        pass

    # Fallback: plain text read
    if p.suffix.lower() in _PLAIN_EXTS:
        return p.read_text(encoding="utf-8", errors="ignore").strip()

    raise RuntimeError(
        f"Cannot read '{p.suffix}' files without markitdown. "
        "Install with: pip install \"markitdown[pdf,docx,pptx,xlsx]\""
    )


def chunk_text(text: str, max_chars: int = 2400, overlap: int = 220) -> List[str]:
    """Recursive structure-aware chunking (paragraphs -> lines -> sentences -> slices)."""
    cleaned = text.strip()
    if not cleaned:
        return []
    if len(cleaned) <= max_chars:
        return [cleaned]

    separators = ["\n\n", "\n", ". ", " "]
    chunks: List[str] = []

    def _split(segment: str, sep_idx: int) -> None:
        seg = segment.strip()
        if not seg:
            return
        if len(seg) <= max_chars:
            chunks.append(seg)
            return
        if sep_idx >= len(separators):
            step = max(1, max_chars - overlap)
            for i in range(0, len(seg), step):
                part = seg[i : i + max_chars].strip()
                if part:
                    chunks.append(part)
            return

        sep = separators[sep_idx]
        parts = seg.split(sep)
        if len(parts) == 1:
            _split(seg, sep_idx + 1)
            return

        buf = ""
        for part in parts:
            candidate = f"{buf}{sep}{part}" if buf else part
            if len(candidate) <= max_chars:
                buf = candidate
            else:
                if buf:
                    chunks.append(buf.strip())
                if len(part) > max_chars:
                    _split(part, sep_idx + 1)
                    buf = ""
                else:
                    buf = part
        if buf.strip():
            chunks.append(buf.strip())

    _split(cleaned, 0)
    return chunks


def _ollama_chat(system_prompt: str, user_prompt: str, timeout: float = 45.0) -> Optional[str]:
    cfg = load_config()
    model_cfg = cfg.get("model", {})
    if model_cfg.get("provider") != "ollama":
        return None
    url = f"{model_cfg.get('ollama_url', 'http://localhost:11434').rstrip('/')}/api/chat"
    payload = {
        "model": model_cfg.get("model_name", "qwen2.5:3b"),
        "stream": False,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    try:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return str(data.get("message", {}).get("content", "")).strip() or None
    except Exception:
        return None


def index_document(
    file_path: str,
    on_status: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Extract, chunk, and index a file into SQLite FTS5 (cached by path + mtime)."""
    p = Path(file_path).resolve()
    if not p.exists():
        raise FileNotFoundError(f"File not found: {p}")
    mtime = p.stat().st_mtime

    existing = db.get_doc_file_by_path(str(p))
    if existing and abs(float(existing["mtime"]) - mtime) < 0.01 and existing["chunk_count"] > 0:
        if on_status:
            on_status(f"Loaded cached index for {p.name} ({existing['chunk_count']} chunk(s)).")
        return existing

    if on_status:
        on_status(f"Extracting text from {p.name}...")
    raw = extract_text(str(p))
    chunks = chunk_text(raw)
    if not chunks:
        raise ValueError(f"No readable text found in {p.name}.")

    if on_status:
        on_status(f"Indexing {len(chunks)} chunk(s) into local FTS5...")
    doc_id = db.upsert_doc_file(str(p), p.name, mtime, summary="", chunk_count=len(chunks))
    db.replace_doc_chunks(doc_id, chunks)
    doc = db.get_doc_file_by_id(doc_id)
    assert doc is not None
    return doc


def _extractive_summary(chunks: List[str], max_bullets: int = 5) -> str:
    sentences: List[str] = []
    for c in chunks[:4]:
        for s in re.split(r"(?<=[.!?])\s+", c.replace("\n", " ")):
            clean = s.strip()
            if len(clean) >= 40:
                sentences.append(clean)
            if len(sentences) >= max_bullets:
                break
        if len(sentences) >= max_bullets:
            break
    if not sentences:
        return chunks[0][:500] if chunks else "No content."
    return "Key points (extractive fallback — start Ollama for full AI summary):\n" + "\n".join(
        f"• {s}" for s in sentences
    )


def summarize_document(
    file_path: str,
    on_status: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Index a file (if needed) and generate a Map-Reduce summary via local Ollama."""
    doc = index_document(file_path, on_status=on_status)
    if doc.get("summary"):
        if on_status:
            on_status(f"Loaded cached summary for {doc['file_name']}.")
        return doc

    chunks = db.get_doc_chunks(doc["id"])
    if not chunks:
        raise ValueError("Document has no indexed chunks.")

    if len(chunks) == 1:
        if on_status:
            on_status("Summarizing document with local Ollama...")
        summary = _ollama_chat(
            "Summarize the document concisely in 4-6 bullet points. Be factual and stick strictly to the text.",
            chunks[0],
        )
    else:
        # Map step: summarize each chunk briefly (cap at 12 chunks for CPU speed)
        partials: List[str] = []
        selected = chunks[:12]
        for idx, ch in enumerate(selected, start=1):
            if on_status:
                on_status(f"Summarizing section {idx}/{len(selected)}...")
            part = _ollama_chat(
                "Summarize this excerpt in 2-3 concise bullet points. Stick strictly to the text.",
                ch,
            )
            if part:
                partials.append(part)
        if partials:
            if on_status:
                on_status("Combining section summaries...")
            summary = _ollama_chat(
                "Combine these section summaries into a single clear summary with 5-7 bullet points.",
                "\n\n".join(partials),
            )
        else:
            summary = None

    if not summary:
        summary = _extractive_summary(chunks)

    db.update_doc_summary(doc["id"], summary)
    doc["summary"] = summary
    if on_status:
        on_status(f"Summary ready for {doc['file_name']}.")
    return doc


def _fts_query(question: str) -> str:
    stop = {
        "the", "a", "an", "is", "are", "was", "were", "in", "on", "at", "of", "for",
        "to", "and", "or", "what", "who", "where", "when", "why", "how", "does",
        "do", "did", "can", "about", "this", "that", "it", "my", "me", "from",
    }
    words = [w for w in re.findall(r"[a-zA-Z0-9]+", question.lower()) if w not in stop and len(w) > 1]
    if not words:
        words = [w for w in re.findall(r"[a-zA-Z0-9]+", question.lower()) if len(w) > 1]
    return " OR ".join(words[:10])


def ask_document(question: str, doc_id: Optional[int] = None, top_k: int = 4) -> Tuple[bool, str]:
    """Answer a question grounded in indexed Local Notebook chunks via FTS5 + Ollama."""
    q = question.strip()
    if not q:
        return False, "Please enter a question."
    fts_q = _fts_query(q)
    if not fts_q:
        return False, "Could not extract search keywords from your question."

    hits = db.search_doc_chunks_fts(fts_q, doc_id=doc_id, limit=top_k)
    if not hits:
        return False, "No matching passages found in your indexed documents."

    context = "\n\n---\n\n".join(
        f"[Excerpt {i+1}, chunk {h['chunk_index']+1}]\n{h['content']}"
        for i, h in enumerate(hits)
    )
    ans = _ollama_chat(
        "Answer the user's question using ONLY the provided document excerpts. "
        "If the answer isn't in the excerpts, say so clearly. Keep it concise.",
        f"Question: {q}\n\nExcerpts:\n{context}",
    )
    if ans:
        return True, ans
    # Fallback when Ollama isn't running
    return True, f"Top matching excerpt (start Ollama for AI synthesis):\n\n{hits[0]['content'][:600]}"
