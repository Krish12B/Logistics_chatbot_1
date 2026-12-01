
"""Lightweight persistent monitoring counters for KB retrieval and Groq requests."""
from __future__ import annotations
import json, threading, time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from logistics_chatbot.core import config

_LOCK = threading.Lock()
_FILE = config.PROJECT_ROOT / "data" / "monitoring" / "metrics.json"
_DEFAULT = {
    "kb": {"retrievals": 0, "successful_retrievals": 0, "failed_retrievals": 0,
           "total_retrieval_ms": 0.0, "recent": []},
    "llm": {"requests": 0, "successful_requests": 0, "failed_requests": 0,
            "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0,
            "total_response_ms": 0.0, "recent": []}
}

def _load():
    try:
        data = json.loads(_FILE.read_text(encoding="utf-8"))
        for section in ("kb", "llm"):
            data.setdefault(section, _DEFAULT[section].copy())
        return data
    except Exception:
        return json.loads(json.dumps(_DEFAULT))

def _save(data):
    _FILE.parent.mkdir(parents=True, exist_ok=True)
    temp = _FILE.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    temp.replace(_FILE)

def record_kb(success: bool, elapsed_ms: float, detail: str = ""):
    with _LOCK:
        data = _load(); kb = data["kb"]
        kb["retrievals"] += 1
        kb["successful_retrievals" if success else "failed_retrievals"] += 1
        kb["total_retrieval_ms"] += round(elapsed_ms, 3)
        kb["recent"] = ([{"time": datetime.now(timezone.utc).isoformat(),
                          "success": success, "duration_ms": round(elapsed_ms, 2),
                          "detail": detail[:120]}] + kb.get("recent", []))[:30]
        _save(data)

def record_llm(success: bool, elapsed_ms: float, usage=None, detail: str = ""):
    usage = usage or {}
    def val(key):
        try: return int(getattr(usage, key, 0) or 0)
        except Exception: return 0
    with _LOCK:
        data = _load(); llm = data["llm"]
        llm["requests"] += 1
        llm["successful_requests" if success else "failed_requests"] += 1
        llm["total_response_ms"] += round(elapsed_ms, 3)
        llm["prompt_tokens"] += val("prompt_tokens")
        llm["completion_tokens"] += val("completion_tokens")
        llm["total_tokens"] += val("total_tokens")
        llm["recent"] = ([{"time": datetime.now(timezone.utc).isoformat(),
                           "success": success, "duration_ms": round(elapsed_ms, 2),
                           "tokens": val("total_tokens"), "detail": detail[:120]}]
                         + llm.get("recent", []))[:30]
        _save(data)

def _count_documents():
    candidates = [config.KB_DATA_DIR, config.PROJECT_ROOT / "knowledge_base"]
    files = set()
    for folder in candidates:
        if folder.exists():
            files.update(p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in
                         {".txt", ".md", ".pdf", ".csv", ".json", ".docx"})
    return len(files)

def _shipment_count():
    import csv, sqlite3
    db = config.DB_PATH
    if db.exists():
        try:
            with sqlite3.connect(str(db)) as conn:
                row = conn.execute("SELECT COUNT(*) FROM shipments").fetchone()
                if row: return int(row[0])
        except Exception: pass
    path = config.SHIPMENTS_CSV_PATH
    if path.exists():
        try:
            with path.open(encoding="utf-8-sig", newline="") as f:
                return max(0, sum(1 for _ in csv.DictReader(f)))
        except Exception: pass
    return 0

def snapshot():
    from logistics_chatbot.vectorstores import chroma_db
    with _LOCK: data = _load()
    try:
        health = chroma_db.check_chroma_health()
        chunks = int(health.get("record_count", 0))
        vector_status = health.get("status", "unavailable")
    except Exception:
        chunks, vector_status = 0, "unavailable"
    kb = data["kb"]; llm = data["llm"]
    return {
      "updated_at": datetime.now(timezone.utc).isoformat(),
      "knowledge_base": {
        "documents": _count_documents(), "stored_chunks": chunks,
        "shipment_records": _shipment_count(), "vector_store_status": vector_status,
        "total_retrievals": kb["retrievals"], "successful_retrievals": kb["successful_retrievals"],
        "failed_retrievals": kb["failed_retrievals"],
        "average_retrieval_ms": round(kb["total_retrieval_ms"] / kb["retrievals"], 2) if kb["retrievals"] else 0,
        "recent": kb.get("recent", [])
      },
      "llm": {
        "model": config.GROQ_MODEL, "total_requests": llm["requests"],
        "successful_requests": llm["successful_requests"], "failed_requests": llm["failed_requests"],
        "prompt_tokens": llm["prompt_tokens"], "completion_tokens": llm["completion_tokens"],
        "total_tokens": llm["total_tokens"],
        "average_response_ms": round(llm["total_response_ms"] / llm["requests"], 2) if llm["requests"] else 0,
        "recent": llm.get("recent", [])
      }
    }
