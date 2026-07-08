"""Outbox state manager — atomic writes, status tracking, idempotency."""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any


def _state_dir() -> Path:
    return Path.home() / ".conduit" / "state"


def _outbox_file() -> Path:
    return _state_dir() / "outbox.json"


def _ensure_state_dir() -> None:
    _state_dir().mkdir(parents=True, exist_ok=True)


def load_outbox() -> list[dict[str, Any]]:
    """Load outbox from disk. Returns empty list if file doesn't exist."""
    path = _outbox_file()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, list) else []
    except (json.JSONDecodeError, OSError):
        return []


def save_outbox(entries: list[dict[str, Any]]) -> None:
    """Atomic write: temp file + rename."""
    _ensure_state_dir()
    path = _outbox_file()
    fd, tmp = tempfile.mkstemp(dir=_state_dir(), suffix=".json.tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(entries, f, indent=2)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def add_entry(
    request_id: str,
    to: str,
    method: str,
    topics: list[str],
    status: str = "sent",
    retained: bool = False,
) -> dict[str, Any]:
    """Add a new entry to the outbox. Returns the entry."""
    entry = {
        "request_id": request_id,
        "to": to,
        "method": method,
        "topics": topics,
        "sent_ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "status": status,
        "retained": retained,
    }
    entries = load_outbox()
    entries.append(entry)
    save_outbox(entries)
    return entry


def update_status(request_id: str, status: str) -> bool:
    """Update status of an entry by request_id. Returns True if found."""
    entries = load_outbox()
    found = False
    for entry in entries:
        if entry.get("request_id") == request_id:
            entry["status"] = status
            found = True
    if found:
        save_outbox(entries)
    return found


def find_by_request_id(request_id: str) -> dict[str, Any] | None:
    """Find an entry by request_id."""
    for entry in load_outbox():
        if entry.get("request_id") == request_id:
            return entry
    return None


def is_duplicate(request_id: str) -> bool:
    """Check if a request_id already exists in the outbox."""
    return find_by_request_id(request_id) is not None


def get_pending() -> list[dict[str, Any]]:
    """Get all entries with status 'sent' or 'retained'."""
    return [
        e for e in load_outbox()
        if e.get("status") in ("sent", "retained")
    ]


def get_responded() -> list[dict[str, Any]]:
    """Get all entries with status 'responded'."""
    return [e for e in load_outbox() if e.get("status") == "responded"]
