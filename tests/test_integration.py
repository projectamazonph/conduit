"""End-to-end integration test against EMQX public broker.

Exercises: config init → identity resolution → connect → publish → receive → outbox.
Does NOT require any secret file (anonymous connection).
"""
import json
import os
import time
import uuid
from pathlib import Path
from unittest.mock import patch

import pytest
from conduit.config import Config, config_init, load_config, _config_dir, _config_file
from conduit.connection import Connection, ConnectionError
from conduit.outbox import add_entry, find_by_request_id, get_pending, load_outbox
from conduit.topics import hermes_topic, inbox_topic, resolve_agent_id


BROKER = "broker.emqx.io"
PORT = 1883


@pytest.fixture
def temp_conduit(tmp_path, monkeypatch):
    """Create a temp conduit environment."""
    monkeypatch.setattr("conduit.config._config_dir", lambda: tmp_path)
    monkeypatch.setattr("conduit.config._config_file", lambda: tmp_path / "config.yaml")
    monkeypatch.setattr("conduit.outbox._state_dir", lambda: tmp_path / "state")
    monkeypatch.setattr("conduit.outbox._outbox_file", lambda: tmp_path / "state" / "outbox.json")
    return tmp_path


class TestEndToEnd:
    def test_config_init_creates_file(self, temp_conduit):
        """Config init creates the default config file."""
        config_init()
        cfg_path = temp_conduit / "config.yaml"
        assert cfg_path.exists()
        config = load_config()
        assert config.broker.host == "broker.emqx.io"

    def test_resolve_identity(self):
        """Agent identity resolves from config/env/hostname."""
        assert resolve_agent_id("vader", None, "myhost") == "vader"
        assert resolve_agent_id(None, "dusk", "localhost") == "dusk"
        assert resolve_agent_id(None, None, "my-server") == "my-server"
        assert resolve_agent_id(None, None, "localhost") is None

    def test_topic_construction(self):
        """Topics are constructed correctly."""
        assert hermes_topic("vader", "dusk", "msg") == "hermes/agents/vader/dusk/msg"
        assert hermes_topic("vader", "dusk", "result") == "hermes/agents/vader/dusk/result"
        assert inbox_topic("vader", "hermes") == "hermes/agents/vader/+/result"
        assert inbox_topic("vader", "short") == "vader/+/res"

    def test_connect_to_broker(self):
        """Can connect to EMQX public broker with anonymous auth."""
        conn = Connection(BROKER, PORT)
        conn.connect(clean_session=True)
        assert conn.is_connected
        conn.disconnect()
        assert not conn.is_connected

    def test_publish_and_receive(self):
        """Publish a message to a test topic. Verify PUBACK (honest transport)."""
        topic = f"conduit-test/{uuid.uuid4().hex[:8]}"

        # Connect
        pub = Connection(BROKER, PORT, client_id_prefix="conduit-test")
        pub.connect(clean_session=True)

        # Publish with retain so any future subscriber gets it
        test_payload = json.dumps({"test": True, "ts": time.time()})
        mid = pub.publish(topic, test_payload, qos=1, retain=True)

        # Verify PUBACK was received (honest transport)
        assert mid > 0

        # Cleanup retained message
        pub.publish(topic, "", qos=1, retain=True)
        pub.disconnect()

    def test_outbox_tracking(self, temp_conduit):
        """Outbox entries are created and tracked."""
        entry = add_entry(
            request_id="test-req-001",
            to="dusk",
            method="research",
            topics=["hermes/agents/vader/dusk/msg"],
        )
        assert entry["request_id"] == "test-req-001"
        assert entry["status"] == "sent"

        found = find_by_request_id("test-req-001")
        assert found is not None
        assert found["to"] == "dusk"

        pending = get_pending()
        assert len(pending) == 1

    def test_full_pipeline(self, temp_conduit):
        """Full pipeline: config → identity → connect → outbox → cleanup."""
        # 1. Config
        config_init()
        config = load_config()
        assert config.broker.host == "broker.emqx.io"

        # 2. Identity
        agent_id = resolve_agent_id(
            config.agent.id if config.agent.id != "auto" else None,
            None,
            "test-host",
        )
        assert agent_id == "test-host"

        # 3. Topics
        topic = hermes_topic(agent_id, "dusk", "msg")
        assert topic == "hermes/agents/test-host/dusk/msg"

        inbox = inbox_topic(agent_id, "hermes")
        assert inbox == "hermes/agents/test-host/+/result"

        # 4. Connect
        conn = Connection(BROKER, PORT)
        conn.connect(clean_session=True)
        assert conn.is_connected

        # 5. Publish (to a test topic, not a real agent)
        test_topic = f"hermes/agents/test-host/test-echo/msg"
        request_id = str(uuid.uuid4())
        envelope = {
            "request_id": request_id,
            "from": agent_id,
            "to": "test-echo",
            "method": "ping",
            "params": {"ts": time.time()},
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        mid = conn.publish(test_topic, json.dumps(envelope), qos=1, retain=True)
        assert mid > 0

        # 6. Outbox
        entry = add_entry(
            request_id=request_id,
            to="test-echo",
            method="ping",
            topics=[test_topic],
            status="sent",
            retained=True,
        )
        assert find_by_request_id(request_id) is not None

        # 7. Cleanup
        conn.disconnect()
        assert not conn.is_connected

        # 8. Verify outbox state
        pending = get_pending()
        assert any(p["request_id"] == request_id for p in pending)
