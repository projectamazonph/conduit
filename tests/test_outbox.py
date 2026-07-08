"""Tests for outbox state manager."""
import json
import pytest
from pathlib import Path
from conduit.outbox import (
    add_entry,
    find_by_request_id,
    get_pending,
    get_responded,
    is_duplicate,
    load_outbox,
    save_outbox,
    update_status,
    _outbox_file,
)


@pytest.fixture
def fake_state(tmp_path, monkeypatch):
    """Redirect state dir to temp."""
    monkeypatch.setattr("conduit.outbox._state_dir", lambda: tmp_path)
    return tmp_path


class TestAddEntry:
    def test_adds_entry(self, fake_state):
        entry = add_entry("req-1", "dusk", "research", ["topic/1"])
        assert entry["request_id"] == "req-1"
        assert entry["to"] == "dusk"
        assert entry["status"] == "sent"

    def test_entry_persists(self, fake_state):
        add_entry("req-2", "dusk", "research", ["topic/1"])
        entries = load_outbox()
        assert len(entries) == 1
        assert entries[0]["request_id"] == "req-2"

    def test_multiple_entries(self, fake_state):
        add_entry("req-1", "dusk", "research", ["t1"])
        add_entry("req-2", "echo", "ping", ["t2"])
        assert len(load_outbox()) == 2


class TestUpdateStatus:
    def test_updates_status(self, fake_state):
        add_entry("req-1", "dusk", "research", ["t1"])
        assert update_status("req-1", "responded") is True
        entry = find_by_request_id("req-1")
        assert entry["status"] == "responded"

    def test_returns_false_for_unknown(self, fake_state):
        assert update_status("nonexistent", "responded") is False


class TestIdempotency:
    def test_is_duplicate(self, fake_state):
        add_entry("req-1", "dusk", "research", ["t1"])
        assert is_duplicate("req-1") is True
        assert is_duplicate("req-2") is False


class TestGetPending:
    def test_returns_sent_and_retained(self, fake_state):
        add_entry("req-1", "dusk", "research", ["t1"], status="sent")
        add_entry("req-2", "dusk", "research", ["t1"], status="retained")
        add_entry("req-3", "dusk", "research", ["t1"], status="responded")
        pending = get_pending()
        assert len(pending) == 2
        assert {p["request_id"] for p in pending} == {"req-1", "req-2"}


class TestAtomicWrite:
    def test_save_load_roundtrip(self, fake_state):
        data = [{"request_id": "x", "status": "sent"}]
        save_outbox(data)
        assert load_outbox() == data
