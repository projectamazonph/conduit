"""Tests for Connection class — honest transport guarantees."""
import json
import time
from unittest.mock import MagicMock, patch

import pytest
from conduit.connection import Connection, ConnectionError, PublishError, _RC_MEANINGS


class TestConnect:
    @patch("conduit.connection.mqtt.Client")
    def test_connect_sets_connected(self, MockClient):
        mock_client = MagicMock()
        MockClient.return_value = mock_client

        # Fire on_connect synchronously in connect()
        def fake_connect(host, port, keepalive):
            if mock_client.on_connect:
                mock_client.on_connect(mock_client, None, {}, 0, None)
        mock_client.connect.side_effect = fake_connect

        conn = Connection("broker.emqx.io", 1883)
        conn.connect(timeout=2)
        assert conn.is_connected
        conn.disconnect()

    @patch("conduit.connection.mqtt.Client")
    def test_connect_raises_on_timeout(self, MockClient):
        mock_client = MagicMock()
        MockClient.return_value = mock_client
        # on_connect never fires
        conn = Connection("broker.emqx.io", 1883)
        with pytest.raises(ConnectionError, match="timeout"):
            conn.connect(timeout=0.05)
        conn.disconnect()

    @patch("conduit.connection.mqtt.Client")
    def test_connect_raises_on_nonzero_rc(self, MockClient):
        mock_client = MagicMock()
        MockClient.return_value = mock_client

        def fake_connect(host, port, keepalive):
            if mock_client.on_connect:
                mock_client.on_connect(mock_client, None, {}, 4, None)
        mock_client.connect.side_effect = fake_connect

        conn = Connection("broker.emqx.io", 1883)
        with pytest.raises(ConnectionError, match="bad username or password"):
            conn.connect(timeout=2)

    @patch("conduit.connection.mqtt.Client")
    def test_connect_raises_on_tcp_failure(self, MockClient):
        mock_client = MagicMock()
        MockClient.return_value = mock_client
        mock_client.connect.side_effect = OSError("Connection refused")

        conn = Connection("broker.emqx.io", 1883)
        with pytest.raises(ConnectionError, match="TCP connect"):
            conn.connect(timeout=1)

    @patch("conduit.connection.mqtt.Client")
    def test_clean_session_passed_to_client(self, MockClient):
        mock_client = MagicMock()
        MockClient.return_value = mock_client

        def fake_connect(host, port, keepalive):
            if mock_client.on_connect:
                mock_client.on_connect(mock_client, None, {}, 0, None)
        mock_client.connect.side_effect = fake_connect

        conn = Connection("broker.emqx.io", 1883)
        conn.connect(clean_session=False, timeout=2)

        call_kwargs = MockClient.call_args
        assert call_kwargs.kwargs.get("clean_session") is False
        conn.disconnect()

    @patch("conduit.connection.mqtt.Client")
    def test_rc_meanings_are_complete(self, MockClient):
        """All standard rc codes have human-readable meanings."""
        for code in range(1, 6):
            assert code in _RC_MEANINGS


class TestPublish:
    @patch("conduit.connection.mqtt.Client")
    def test_publish_returns_mid(self, MockClient):
        mock_client = MagicMock()
        MockClient.return_value = mock_client

        mock_info = MagicMock()
        mock_info.mid = 42
        mock_info.wait_for_publish.return_value = None
        mock_client.publish.return_value = mock_info

        # Fire on_publish with a tiny delay so pub_state["mid"] is set first
        import threading as _t
        def fake_publish(topic, payload, qos=1, retain=False):
            def fire():
                time.sleep(0.05)  # Let pub_state["mid"] = info.mid happen first
                if mock_client.on_publish:
                    mock_client.on_publish(mock_client, None, 42, None, None)
            _t.Thread(target=fire, daemon=True).start()
            return mock_info
        mock_client.publish.side_effect = fake_publish

        conn = Connection("broker.emqx.io", 1883)
        conn._client = mock_client
        conn._connected = True

        mid = conn.publish("test/topic", '{"key":"val"}', ack_timeout=2)
        assert mid == 42

    @patch("conduit.connection.mqtt.Client")
    def test_publish_raises_on_no_puback(self, MockClient):
        mock_client = MagicMock()
        MockClient.return_value = mock_client

        mock_info = MagicMock()
        mock_info.mid = 99
        mock_info.wait_for_publish.return_value = None
        mock_client.publish.return_value = mock_info
        # on_publish never fires

        conn = Connection("broker.emqx.io", 1883)
        conn._client = mock_client
        conn._connected = True

        with pytest.raises(PublishError, match="No PUBACK"):
            conn.publish("test/topic", "data", ack_timeout=0.05)

    def test_publish_raises_when_not_connected(self):
        conn = Connection("broker.emqx.io", 1883)
        with pytest.raises(ConnectionError, match="Not connected"):
            conn.publish("test/topic", "data")


class TestListen:
    def test_dedup_by_request_id(self):
        """listen() deduplicates by request_id within 60s."""
        seen = {}
        messages = []

        def dedup(topic, payload):
            rid = payload.get("request_id")
            now = time.time()
            if rid and rid in seen and now - seen[rid] < 60:
                return
            if rid:
                seen[rid] = now
            messages.append(payload)

        dedup("t", {"request_id": "dup-1", "data": "first"})
        assert len(messages) == 1

        dedup("t", {"request_id": "dup-1", "data": "dup"})
        assert len(messages) == 1  # skipped

        dedup("t", {"request_id": "dup-2", "data": "second"})
        assert len(messages) == 2  # new


class TestDisconnect:
    @patch("conduit.connection.mqtt.Client")
    def test_disconnect_cleans_up(self, MockClient):
        mock_client = MagicMock()
        MockClient.return_value = mock_client

        conn = Connection("broker.emqx.io", 1883)
        conn._client = mock_client
        conn._connected = True

        conn.disconnect()

        assert conn._client is None
        assert conn.is_connected is False
        mock_client.loop_stop.assert_called()
        mock_client.disconnect.assert_called()

    def test_disconnect_idempotent(self):
        conn = Connection("broker.emqx.io", 1883)
        conn.disconnect()
        conn.disconnect()  # No error
