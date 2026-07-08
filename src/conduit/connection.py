"""Connection class wrapping paho-mqtt with honest transport guarantees.

Honest transport:
  - connect() blocks on CONNACK rc=0 (not is_connected())
  - publish() blocks on PUBACK round-trip (not is_published())
  - listen() auto-reconnects with exponential backoff
"""
from __future__ import annotations

import json
import random
import threading
import time
import uuid
from typing import Callable

import paho.mqtt.client as mqtt

# paho v2 error code meanings
_RC_MEANINGS = {
    1: "protocol version",
    2: "client id rejected",
    3: "server unavailable",
    4: "bad username or password",
    5: "not authorized",
}

# Permanent failure codes — do not retry
_PERMANENT_RC = {4, 5}


class ConnectionError(Exception):
    """Raised when MQTT connection fails."""


class PublishError(Exception):
    """Raised when publish is not acknowledged."""


class Connection:
    """MQTT connection with honest transport guarantees.

    Usage:
        conn = Connection("broker.emqx.io", 1883)
        conn.connect(clean_session=True)
        mid = conn.publish("topic", '{"key":"val"}', qos=1)
        conn.disconnect()

    For persistent listen:
        conn = Connection("broker.emqx.io", 1883)
        conn.connect(clean_session=False)
        conn.listen("hermes/agents/+/result", callback)
    """

    def __init__(
        self,
        broker: str,
        port: int = 1883,
        keepalive: int = 30,
        tls: bool = False,
        secret_file: str | None = None,
        client_id_prefix: str = "conduit",
    ):
        self._broker = broker
        self._port = port
        self._keepalive = keepalive
        self._tls = tls
        self._secret_file = secret_file
        self._client_id = f"{client_id_prefix}-{uuid.uuid4().hex[:8]}"
        self._client: mqtt.Client | None = None
        self._connected = False

    def _make_client(self, clean_session: bool = True) -> mqtt.Client:
        client = mqtt.Client(
            client_id=self._client_id,
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            clean_session=clean_session,
        )
        # Load secret if file exists
        if self._secret_file:
            try:
                from pathlib import Path

                secret_path = Path(self._secret_file)
                if secret_path.exists():
                    raw = secret_path.read_text().strip()
                    if raw and "=" in raw:
                        secret = raw.split("=", 1)[1].strip().strip("\"'")
                    else:
                        secret = raw
                    if secret:
                        client.username_pw_set(
                            username="conduit", password=secret
                        )
            except Exception:
                pass  # Fall through to anonymous
        return client

    def connect(self, clean_session: bool = True, timeout: int = 10) -> None:
        """Connect and block until MQTT CONNACK rc=0.

        Raises ConnectionError on timeout, TCP failure, or non-zero rc.
        """
        client = self._make_client(clean_session=clean_session)
        state = {"acked": False, "rc": None, "done": False}

        def on_connect(_c, _u, _f, rc, _properties=None):
            state["rc"] = rc
            state["acked"] = rc == 0
            state["done"] = True

        client.on_connect = on_connect

        try:
            client.connect(self._broker, self._port, self._keepalive)
        except Exception as e:
            raise ConnectionError(
                f"TCP connect to {self._broker}:{self._port} failed: {e}"
            ) from e

        client.loop_start()
        try:
            deadline = time.time() + timeout
            while time.time() < deadline and not state["done"]:
                time.sleep(0.05)
            if not state["done"]:
                raise ConnectionError(
                    f"MQTT CONNACK timeout after {timeout}s "
                    f"({self._broker}:{self._port})"
                )
            if state["rc"] != 0:
                reason = _RC_MEANINGS.get(state["rc"], f"rc={state['rc']}")
                raise ConnectionError(f"MQTT CONNACK refused: {reason}")
        finally:
            if not state["acked"]:
                try:
                    client.loop_stop()
                except Exception:
                    pass
                try:
                    client.disconnect()
                except Exception:
                    pass

        self._client = client
        self._connected = True

    def publish(
        self,
        topic: str,
        payload: str | bytes,
        qos: int = 1,
        retain: bool = False,
        ack_timeout: int = 5,
    ) -> int:
        """Publish and block until PUBACK round-trip.

        Returns the mid. Raises PublishError if no PUBACK within ack_timeout.
        """
        if not self._client or not self._connected:
            raise ConnectionError("Not connected")

        if isinstance(payload, str):
            payload = payload.encode("utf-8")

        # Thread-safe pub_state via callback factory closure
        pub_state: dict = {"mid": None, "acked": False}

        def on_publish(_c, _u, mid, _reason_code=None, _properties=None):
            if mid == pub_state["mid"]:
                pub_state["acked"] = True

        self._client.on_publish = on_publish

        info = self._client.publish(topic, payload, qos=qos, retain=retain)
        pub_state["mid"] = info.mid
        info.wait_for_publish(timeout=ack_timeout)

        deadline = time.time() + ack_timeout
        while time.time() < deadline and not pub_state["acked"]:
            time.sleep(0.05)

        if not pub_state["acked"]:
            raise PublishError(
                f"No PUBACK within {ack_timeout}s for mid={pub_state['mid']} "
                f"on {topic!r}. Message NOT delivered."
            )

        return pub_state["mid"]

    def subscribe(self, topic: str, qos: int = 1) -> None:
        """Subscribe to a topic."""
        if not self._client or not self._connected:
            raise ConnectionError("Not connected")
        self._client.subscribe(topic, qos=qos)

    def listen(
        self,
        inbox_topic: str,
        callback: Callable[[str, dict], None],
        wildcard: bool = False,
        on_disconnect: Callable[[], None] | None = None,
    ) -> None:
        """Persistent listen with auto-reconnect and dedup.

        Blocks forever (until permanent failure or external loop_stop).
        Calls callback(topic, payload_dict) for each message.
        Deduplicates by request_id within a 60s window.
        """
        if not self._client or not self._connected:
            raise ConnectionError("Not connected")

        seen_request_ids: dict[str, float] = {}  # request_id -> timestamp
        message_queue: threading.Queue = threading.Queue()

        def on_message(_c, _u, msg):
            try:
                payload = json.loads(msg.payload.decode("utf-8", "replace"))
                rid = payload.get("request_id")
                now = time.time()
                # Dedup: skip if seen within 60s
                if rid and rid in seen_request_ids:
                    if now - seen_request_ids[rid] < 60:
                        return
                if rid:
                    seen_request_ids[rid] = now
                message_queue.put((msg.topic, payload))
            except (json.JSONDecodeError, AttributeError):
                pass

        self._client.on_message = on_message

        # Subscribe to topics
        self._client.subscribe(inbox_topic, qos=1)
        if wildcard:
            self._client.subscribe("hermes/agents/+/+", qos=1)

        # Reconnect handler
        backoff = 1.0

        def on_connect(_c, _u, _f, rc, _properties=None):
            nonlocal backoff
            if rc == 0:
                backoff = 1.0  # Reset on success
                self._client.subscribe(inbox_topic, qos=1)
                if wildcard:
                    self._client.subscribe("hermes/agents/+/+", qos=1)
            elif rc in _PERMANENT_RC:
                # Permanent failure — signal to stop
                message_queue.put(("__STOP__", {"rc": rc}))

        def on_disconnect(_c, _u, _flags, rc, _properties=None):
            nonlocal backoff
            if rc != 0 and rc not in _PERMANENT_RC:
                # Transient disconnect — reconnect with backoff
                wait = min(backoff, 60.0)
                backoff *= 2
                time.sleep(wait)
                try:
                    self._client.reconnect()
                except Exception:
                    pass

        self._client.on_connect = on_connect
        self._client.on_disconnect = on_disconnect

        # Drain queue in foreground
        while True:
            try:
                topic, payload = message_queue.get(timeout=1.0)
            except Exception:
                continue

            if topic == "__STOP__":
                if on_disconnect:
                    on_disconnect()
                break

            callback(topic, payload)

    def disconnect(self) -> None:
        """Cleanly disconnect."""
        if self._client:
            try:
                self._client.loop_stop()
            except Exception:
                pass
            try:
                self._client.disconnect()
            except Exception:
                pass
            self._client = None
            self._connected = False

    @property
    def is_connected(self) -> bool:
        return self._connected and self._client is not None
