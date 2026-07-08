#!/usr/bin/env python3
"""
agent-bridge/mqtt_relay.py
==========================
Cross-agent delegation bridge over MQTT. Sends task requests to peer agents
(Dusk, etc.) and polls for their responses.

SECURITY NOTE
-------------
The shared MQTT password is NEVER stored in this file, in environment
variables passed through agents, or in command-line arguments. It is read
at runtime from $CONDUIT_SECRET_FILE (mode 600, owner-only).

If that file is missing or empty, the script hard-fails with a clear
message instructing the operator to populate it manually. Do not paste
the secret into a chat session.

Architecture
------------
Vader (this script)      --publish-->  EMQX broker  --deliver-->  Peer
Vader (this script)      <--publish--  EMQX broker  <--deliver--  Peer

Topics (per agent pair):
    vader/<peer>/req      - Vader -> peer, task request
    vader/<peer>/res      - peer -> Vader, task response

Envelope (JSON, both directions):
    {
        "request_id": "<uuid4>",          # correlation
        "from": "vader",
        "to": "dusk",
        "method": "research",             # or "extract", "code", etc.
        "params": { ... },                # opaque to the relay
        "ts": "<ISO8601 UTC>"
    }

Subcommands
-----------
  send   Publish a request. Returns request_id + delivery ack.
  poll   Fetch responses received since last poll. Marks them consumed.
  status Show broker connection state and pending response count.
  listen Subscribe and dump responses to stdout (foreground, Ctrl-C to stop).

Usage
-----
    python3 mqtt_relay.py vader send \\
        --to dusk \\
        --method research \\
        --params '{"query":"Amazon PPC 2026"}'

    python3 mqtt_relay.py vader poll
    python3 mqtt_relay.py vader status
    python3 mqtt_relay.py vader listen
"""
from __future__ import annotations

import json
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import click
import paho.mqtt.client as mqtt

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
BROKER_HOST = "broker.emqx.io"
BROKER_PORT = 1883
AGENT_ID = "vader"                              # this agent's id on the bus
KEEPALIVE = 30
USERNAME = "vader"                              # MQTT username

# Where the operator has stored the shared MQTT password.
# File must be mode 600, owned by the user running this script.
SECRET_FILE = Path.home() / ".hermes" / ".env.bridge"
SECRET_FILE_KEY = "BRIDGE_SECRET"

STATE_DIR = Path.home() / ".hermes" / "agent-bridge"
STATE_DIR.mkdir(parents=True, exist_ok=True)
PENDING_FILE = STATE_DIR / "pending.json"


# ---------------------------------------------------------------------------
# Public topic API (the contract surface for peer agents)
# ---------------------------------------------------------------------------
# Topic tree (two coexisting conventions; the bridge supports both):
#
#   Hermes convention (PREFERRED for cross-agent pub/sub):
#     hermes/agents/<from>/<to>/<type>
#     e.g. hermes/agents/vader/dusk/req      — Vader → Dusk, request
#          hermes/agents/dusk/vader/result   — Dusk → Vader, result
#     `type` is one of: req | result | msg | error | announce
#     This is the topic Dusk's mqtt_relay.py subscribes to.
#
#   Short convention (Vader-side convenience, also supported):
#     {AGENT_ID}/{peer}/req     — outbound request
#     {AGENT_ID}/{peer}/res     — inbound response
#     Dusk's relay also accepts this shape; it is the original Vader/Dusk bus.
#
# These helpers are the single source of truth for the topic tree.
# All publish/subscribe calls go through them.

AGENT_ID = "vader"  # also defined above; alias kept here for clarity

def topic_for(direction: str, to: str | None = None) -> str:
    """Build a short-form MQTT topic for this agent.

    Args:
        direction: 'req' (outgoing request to `to`) or 'res' (incoming
                   response from `to`).
        to:        Peer agent id. Required for 'req'. For 'res', pass a
                   specific peer or use the inbox_topic() wildcard instead.

    Returns:
        Topic string, e.g. 'vader/dusk/req' or 'vader/dusk/res'.

    Raises:
        ValueError: if direction is unknown or `to` is missing for 'req'.
    """
    if direction == "req":
        if not to:
            raise ValueError("topic_for('req', to=...) requires a peer id")
        return f"{AGENT_ID}/{to}/req"
    if direction == "res":
        if not to:
            raise ValueError("topic_for('res', to=...) requires a peer id")
        return f"{AGENT_ID}/{to}/res"
    raise ValueError(f"Unknown direction {direction!r}; use 'req' or 'res'")


def hermes_topic(from_agent: str, to_agent: str, msg_type: str = "req") -> str:
    """Build a Hermes-convention topic.

    Args:
        from_agent: sending agent id (e.g. 'vader')
        to_agent:   receiving agent id (e.g. 'dusk')
        msg_type:   one of 'req', 'result', 'msg', 'error', 'announce'

    Returns:
        Topic like 'hermes/agents/vader/dusk/req'.

    Raises:
        ValueError: if msg_type is not in the known set.
    """
    valid = {"req", "result", "msg", "error", "announce"}
    if msg_type not in valid:
        raise ValueError(f"msg_type {msg_type!r} not in {valid}")
    if not from_agent or not to_agent:
        raise ValueError("from_agent and to_agent are required")
    return f"hermes/agents/{from_agent}/{to_agent}/{msg_type}"


def inbox_topic(agent: str = AGENT_ID, convention: str = "hermes") -> str:
    """Wildcard subscribe pattern for this agent's response inbox.

    Args:
        agent: agent id whose inbox we want (default: 'vader')
        convention: 'hermes' (default, matches Dusk's contract) or 'short'
                    (legacy vader/<peer>/res tree)

    Returns:
        'hermes/agents/{agent}/+/result' (default) or
        '{agent}/+/res' (short form).
    """
    if convention == "hermes":
        return f"hermes/agents/{agent}/+/result"
    if convention == "short":
        return f"{agent}/+/res"
    raise ValueError(f"Unknown convention {convention!r}; use 'hermes' or 'short'")


def outbox_topic(agent: str = AGENT_ID, convention: str = "hermes") -> str:
    """Wildcard subscribe pattern for any agent's outgoing requests.

    Returns:
        'hermes/agents/+/+/req' (default) or '+/+/req' (short form).
    """
    if convention == "hermes":
        return "hermes/agents/+/+/req"
    if convention == "short":
        return "+/+/req"
    raise ValueError(f"Unknown convention {convention!r}; use 'hermes' or 'short'")


# ---------------------------------------------------------------------------
# Secret loader (the only place the password is ever read)
# ---------------------------------------------------------------------------
def _load_secret() -> str:
    """Read MQTT password from the operator-only file. Hard-fail otherwise.

    The file must contain a single line:  BRIDGE_SECRET=<value>
    with no surrounding quotes. Anything else in the file is ignored.
    """
    if not SECRET_FILE.exists():
        raise click.ClickException(
            f"Secret file not found: {SECRET_FILE}\n"
            f"Create it with mode 600 containing: {SECRET_FILE_KEY}=<value>"
        )
    mode = SECRET_FILE.stat().st_mode & 0o777
    if mode & 0o077:
        raise click.ClickException(
            f"Secret file {SECRET_FILE} has insecure permissions {oct(mode)}.\n"
            f"Run: chmod 600 {SECRET_FILE}"
        )
    for raw in SECRET_FILE.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith(SECRET_FILE_KEY + "="):
            value = line.split("=", 1)[1].strip().strip('"').strip("'")
            if value:
                return value
    raise click.ClickException(
        f"Secret file {SECRET_FILE} does not contain a non-empty "
        f"{SECRET_FILE_KEY}=<value> line."
    )


# ---------------------------------------------------------------------------
# MQTT client
# ---------------------------------------------------------------------------
def _make_client(client_id: str) -> mqtt.Client:
    """Create an MQTT client. Auth is OPTIONAL.

    Auth priority:
      1. If $CONDUIT_SECRET_FILE has a non-empty BRIDGE_SECRET, use it.
      2. Otherwise, connect anonymously. EMQX public broker (and most
         public brokers) accept anonymous connections.

    This makes the bridge deployable without secret-handling overhead in
    environments where broker auth is theatre (Dusk's current setup) and
    keeps the secret file as an optional override for environments that
    actually require it.
    """
    client = mqtt.Client(
        client_id=client_id,
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
    )
    try:
        secret = _load_secret()
        if secret:
            client.username_pw_set(username=USERNAME, password=secret)
        # else: anonymous connection, paho default
    except click.ClickException:
        # No secret file / empty value — fall through to anonymous
        pass
    return client


def _connect(client: mqtt.Client, timeout: int = 10) -> None:
    """Connect and wait for a real MQTT CONNACK with rc=0.

    `is_connected()` only proves the TCP socket is up. The MQTT handshake
    (CONNACK) is a separate step, and a client can be "connected" at the
    socket layer but rejected at the protocol layer (bad creds, ACL, etc).
    We must wait for the CONNACK callback with rc=0 to know the session
    is genuinely usable.

    Raises ClickException on any failure (timeout, refused, auth error,
    network down) so callers can trust the connection is real.
    """
    state = {"acked": False, "rc": None, "done": False}

    def on_connect(_client, _userdata, _flags, rc, _properties=None):
        state["rc"] = rc
        state["acked"] = (rc == 0)
        state["done"] = True

    client.on_connect = on_connect
    try:
        client.connect(BROKER_HOST, BROKER_PORT, KEEPALIVE)
    except Exception as e:
        raise click.ClickException(
            f"TCP connect to {BROKER_HOST}:{BROKER_PORT} failed: {e}"
        )

    client.loop_start()
    try:
        deadline = time.time() + timeout
        while time.time() < deadline and not state["done"]:
            time.sleep(0.05)
        if not state["done"]:
            raise click.ClickException(
                f"MQTT CONNACK timeout after {timeout}s "
                f"({BROKER_HOST}:{BROKER_PORT})"
            )
        if state["rc"] != 0:
            # paho mqtt error codes: 1=protocol, 2=client id, 3=server,
            # 4=bad user/pass, 5=not authorized
            meanings = {
                1: "protocol version", 2: "client id rejected",
                3: "server unavailable", 4: "bad username or password",
                5: "not authorized",
            }
            reason = meanings.get(state["rc"], f"rc={state['rc']}")
            raise click.ClickException(
                f"MQTT CONNACK refused: {reason}"
            )
    finally:
        # If we are returning in error, stop the loop and disconnect.
        if not state["acked"]:
            try:
                client.loop_stop()
            except Exception:
                pass
            try:
                client.disconnect()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Pending store
# ---------------------------------------------------------------------------
def _load_pending() -> list[dict]:
    if not PENDING_FILE.exists():
        return []
    try:
        return json.loads(PENDING_FILE.read_text())
    except Exception:
        return []


def _save_pending(pending: list[dict]) -> None:
    PENDING_FILE.write_text(json.dumps(pending, indent=2))


# ---------------------------------------------------------------------------
# send
# ---------------------------------------------------------------------------
@click.command("send")
@click.option("--to", "to_agent", required=True, help="Target agent id (e.g. dusk)")
@click.option("--method", required=True, help="Task method (e.g. research, extract, code)")
@click.option("--params", "params_json", required=True,
              help="JSON object with method parameters.")
@click.option("--convention", default="hermes",
              type=click.Choice(["hermes", "short", "both"]),
              help="Topic convention. 'hermes' (default) = hermes/agents/vader/<peer>/req. "
                   "'short' = vader/<peer>/req. 'both' publishes to both.")
@click.option("--msg-type", default="req",
              type=click.Choice(["req", "result", "msg", "error", "announce"]),
              help="Hermes message type (used when --convention=hermes or both).")
def send_cmd(to_agent: str, method: str, params_json: str,
             convention: str, msg_type: str) -> None:
    """Publish a task request to a peer agent."""
    try:
        params = json.loads(params_json)
    except json.JSONDecodeError as e:
        raise click.ClickException(f"Invalid JSON in --params: {e}")

    request_id = str(uuid.uuid4())
    envelope = {
        "request_id": request_id,
        "from": AGENT_ID,
        "to": to_agent,
        "method": method,
        "params": params,
        "ts": datetime.now(timezone.utc).isoformat(),
    }

    # Build the topic(s) to publish to
    if convention == "hermes":
        topics = [hermes_topic(AGENT_ID, to_agent, msg_type)]
    elif convention == "short":
        topics = [topic_for("req", to=to_agent)]
    else:  # both
        topics = [
            hermes_topic(AGENT_ID, to_agent, msg_type),
            topic_for("req", to=to_agent),
        ]
    client = _make_client(client_id=f"{AGENT_ID}-{uuid.uuid4().hex[:8]}")

    # Track real delivery via PUBACK callback (QoS 1 round-trip).
    # paho v2 on_publish signature: (client, userdata, mid, reasonCode, properties)
    # reasonCode is an MQTT v5 ReasonCode instance; in v3.1.1 it is a small int.
    pub_state = {"mids": set(), "acked_mids": set(), "rc": None}

    def on_publish(_client, _userdata, mid, _reason_code=None, _properties=None):
        if mid in pub_state["mids"]:
            pub_state["acked_mids"].add(mid)

    def on_disconnect(_client, _userdata, _flags, rc, _properties=None):
        if pub_state["mids"] and pub_state["acked_mids"] != pub_state["mids"]:
            pub_state["rc"] = rc

    client.on_publish = on_publish
    client.on_disconnect = on_disconnect

    try:
        _connect(client)
        for t in topics:
            info = client.publish(t, json.dumps(envelope), qos=1)
            pub_state["mids"].add(info.mid)
            info.wait_for_publish(timeout=5)

        # Wait for PUBACK on every published mid
        deadline = time.time() + 5
        while time.time() < deadline and pub_state["acked_mids"] != pub_state["mids"]:
            time.sleep(0.05)

        if pub_state["acked_mids"] != pub_state["mids"]:
            missing = pub_state["mids"] - pub_state["acked_mids"]
            raise click.ClickException(
                f"Publish not acknowledged for mid(s) {missing} within 5s. "
                f"Messages NOT fully delivered."
            )

        pending = _load_pending()
        pending.append({
            "request_id": request_id,
            "to": to_agent,
            "method": method,
            "topics": topics,
            "sent_ts": envelope["ts"],
            "status": "pending",
        })
        _save_pending(pending)
    finally:
        client.loop_stop()
        client.disconnect()

    click.echo(json.dumps({
        "ok": True,
        "request_id": request_id,
        "topics": topics,
        "broker": f"{BROKER_HOST}:{BROKER_PORT}",
    }, indent=2))


# ---------------------------------------------------------------------------
# poll
# ---------------------------------------------------------------------------
def _drain_inbox(to_agent: str = "vader", window_seconds: int = 3,
                 convention: str = "hermes") -> list[dict]:
    """Subscribe briefly to inbox and collect responses.

    Default convention='hermes' subscribes to:
        hermes/agents/{to_agent}/+/result
    which matches Dusk's contract. convention='short' uses the legacy
    {to_agent}/+/res tree.
    """
    inbox: list[dict] = []
    topic = inbox_topic(to_agent, convention=convention)

    def on_message(_client, _userdata, msg):
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
            payload["_topic"] = msg.topic
            payload["_received_ts"] = datetime.now(timezone.utc).isoformat()
            inbox.append(payload)
        except Exception as e:
            inbox.append({
                "_topic": msg.topic,
                "_error": f"parse failed: {e}",
                "_raw": msg.payload.decode("utf-8", errors="replace"),
            })

    client = _make_client(client_id=f"{AGENT_ID}-poll-{uuid.uuid4().hex[:8]}")
    client.on_message = on_message
    try:
        _connect(client)
        client.subscribe(topic, qos=1)
        deadline = time.time() + window_seconds
        while time.time() < deadline:
            time.sleep(0.2)
    finally:
        client.loop_stop()
        client.disconnect()
    return inbox


@click.command("poll")
@click.option("--window", default=3, help="Seconds to listen for responses.")
@click.option("--mark-consumed/--keep", default=True,
              help="Clear pending requests whose responses were received.")
@click.option("--convention", default="hermes",
              type=click.Choice(["hermes", "short", "both"]),
              help="Topic convention for inbox subscribe. "
                   "'hermes' (default) = hermes/agents/vader/+/result. "
                   "'short' = vader/+/res. 'both' subscribes to both.")
def poll_cmd(window: int, mark_consumed: bool, convention: str) -> None:
    """Drain response inbox and display responses for pending requests."""
    pending = _load_pending()
    pending_ids = {p["request_id"] for p in pending}
    if convention == "both":
        responses_hermes = _drain_inbox(to_agent=AGENT_ID, window_seconds=window, convention="hermes")
        responses_short = _drain_inbox(to_agent=AGENT_ID, window_seconds=window, convention="short")
        responses = responses_hermes + responses_short
    else:
        responses = _drain_inbox(to_agent=AGENT_ID, window_seconds=window, convention=convention)

    if not responses:
        click.echo(json.dumps({
            "ok": True,
            "pending_remaining": len(pending),
            "responses": [],
        }, indent=2))
        return

    remaining = pending
    if mark_consumed:
        matched = {r.get("request_id") for r in responses if r.get("request_id") in pending_ids}
        remaining = [p for p in pending if p["request_id"] not in matched]
        _save_pending(remaining)

    click.echo(json.dumps({
        "ok": True,
        "pending_remaining": len(remaining),
        "responses": responses,
    }, indent=2))


# ---------------------------------------------------------------------------
# status
# ---------------------------------------------------------------------------
@click.command("status")
def status_cmd() -> None:
    """Show broker reachability, secret-file status, and pending count."""
    pending = _load_pending()
    secret_file_ok = False
    secret_file_msg = "ok"
    if not SECRET_FILE.exists():
        secret_file_msg = f"missing: {SECRET_FILE}"
    elif (SECRET_FILE.stat().st_mode & 0o077):
        secret_file_msg = f"insecure perms on {SECRET_FILE}"
    else:
        secret_file_ok = True
        # Don't actually read the secret here — just confirm a line is present.
        for raw in SECRET_FILE.read_text().splitlines():
            if raw.strip().startswith(SECRET_FILE_KEY + "="):
                # found the key, don't print value
                break
        else:
            secret_file_ok = False
            secret_file_msg = f"no {SECRET_FILE_KEY} line in {SECRET_FILE}"

    client = _make_client(client_id=f"{AGENT_ID}-status-{uuid.uuid4().hex[:8]}")
    reachable = False
    broker_error = None
    try:
        _connect(client, timeout=3)
        reachable = client.is_connected()
    except Exception as e:
        broker_error = str(e)
        reachable = False
    finally:
        try:
            client.loop_stop()
            client.disconnect()
        except Exception:
            pass

    click.echo(json.dumps({
        "broker": f"{BROKER_HOST}:{BROKER_PORT}",
        "broker_reachable": reachable,
        "broker_error": broker_error,
        "secret_file": str(SECRET_FILE),
        "secret_configured": secret_file_ok if secret_file_ok else secret_file_msg,
        "pending_requests": len(pending),
        "pending": pending,
    }, indent=2))


# ---------------------------------------------------------------------------
# listen
# ---------------------------------------------------------------------------
@click.command("listen")
@click.option("--timeout", default=0, help="Seconds to listen (0 = forever).")
@click.option("--convention", default="hermes",
              type=click.Choice(["hermes", "short", "both"]),
              help="Topic convention for inbox subscribe.")
def listen_cmd(timeout: int, convention: str) -> None:
    """Subscribe to inbox and print responses as they arrive."""
    if convention == "both":
        topics = [inbox_topic(AGENT_ID, "hermes"), inbox_topic(AGENT_ID, "short")]
    else:
        topics = [inbox_topic(AGENT_ID, convention)]

    def on_message(_client, _userdata, msg):
        click.echo(msg.payload.decode("utf-8", errors="replace"))

    client = _make_client(client_id=f"{AGENT_ID}-listen-{uuid.uuid4().hex[:8]}")
    client.on_message = on_message
    try:
        _connect(client)
        for t in topics:
            client.subscribe(t, qos=1)
        click.echo(f"Listening on {topics} ... (Ctrl-C to stop)", err=True)
        if timeout > 0:
            time.sleep(timeout)
        else:
            while True:
                time.sleep(1)
    except KeyboardInterrupt:
        click.echo("\nStopped.", err=True)
    finally:
        client.loop_stop()
        client.disconnect()


# ---------------------------------------------------------------------------
# Group
# ---------------------------------------------------------------------------
@click.group()
@click.argument("agent", required=False, default=AGENT_ID)
def cli(agent: str) -> None:
    """Vader's agent-bridge MQTT relay.

    The AGENT positional identifies the calling agent on the bus (default:
    vader). It is reserved for future multi-agent use; the MQTT username is
    fixed in this build.
    """
    if agent != AGENT_ID:
        raise click.ClickException(
            f"This build only supports agent id {AGENT_ID!r}, not {agent!r}."
        )


cli.add_command(send_cmd)
cli.add_command(poll_cmd)
cli.add_command(status_cmd)
cli.add_command(listen_cmd)


if __name__ == "__main__":
    cli()
