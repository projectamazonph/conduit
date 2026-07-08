"""CLI commands for Conduit V2 — the primary interface."""
from __future__ import annotations

import json
import socket
import sys
import time
import uuid
from datetime import datetime, timezone

import click

from conduit.config import (
    Config,
    _config_dir,
    _config_file,
    config_doctor,
    config_get,
    config_init,
    config_set,
    config_show,
    load_config,
    save_config,
)
from conduit.connection import Connection, ConnectionError, PublishError
from conduit.outbox import (
    add_entry,
    get_pending,
    is_duplicate,
    update_status,
)
from conduit.topics import (
    hermes_topic,
    inbox_topic,
    resolve_agent_id,
    topic_for,
)


def _get_agent_id(config: Config) -> str | None:
    """Resolve agent identity from config + env + hostname."""
    env_id = os.environ.get("CONDUIT_AGENT_ID")
    hostname = socket.gethostname()
    return resolve_agent_id(
        config.agent.id if config.agent.id != "auto" else None,
        env_id,
        hostname,
    )


def _get_connection(config: Config) -> Connection:
    """Create a Connection from config."""
    secret_file = config.broker.secret_file
    if secret_file and not Path(secret_file).exists():
        secret_file = None
    return Connection(
        broker=config.broker.host,
        port=config.broker.port,
        keepalive=config.broker.keepalive,
        tls=config.broker.tls,
        secret_file=secret_file,
    )


# Need these imports at module level for type hints
import os
from pathlib import Path


@click.group()
@click.argument("agent", required=False, default=None)
@click.pass_context
def cli(ctx: click.Context, agent: str | None) -> None:
    """Conduit — cross-agent task delegation over MQTT.

    Agent id is resolved from config → env → hostname → None.
    """
    ctx.ensure_object(dict)
    config = load_config()
    resolved = _get_agent_id(config)
    ctx.obj["config"] = config
    ctx.obj["agent_id"] = resolved

    if resolved is None and ctx.invoked_subcommand not in ("config", "doctor"):
        click.echo(
            "Warning: no valid agent id resolved. "
            "Set agent.id in config or CONDUIT_AGENT_ID env var.",
            err=True,
        )


@cli.command("send")
@click.option("--to", "to_agent", required=True, help="Target agent id")
@click.option("--method", required=True, help="Task method")
@click.option("--params", "params_json", required=True, help="JSON parameters")
@click.option(
    "--convention",
    default=None,
    type=click.Choice(["hermes", "short", "both"]),
    help="Topic convention (default: from config)",
)
@click.option("--msg-type", default="msg", help="Hermes message type")
@click.option("--no-retain", is_flag=True, help="Disable retained messages")
@click.pass_context
def send_cmd(
    ctx: click.Context,
    to_agent: str,
    method: str,
    params_json: str,
    convention: str | None,
    msg_type: str,
    no_retain: bool,
) -> None:
    """Send a task request to a peer agent."""
    config = ctx.obj["config"]
    agent_id = ctx.obj["agent_id"]

    if agent_id is None:
        raise click.ClickException("No agent id resolved. Cannot send.")

    try:
        params = json.loads(params_json)
    except json.JSONDecodeError as e:
        raise click.ClickException(f"Invalid JSON in --params: {e}")

    request_id = str(uuid.uuid4())

    # Idempotency check
    if is_duplicate(request_id):
        raise click.ClickException(
            f"Duplicate request_id {request_id} — this should not happen."
        )

    # Determine convention
    conv = convention or config.behavior.default_convention
    peer_config = config.peers.get(to_agent)
    if peer_config:
        conv = peer_config.convention

    # Determine msg_type with compat fallback
    effective_msg_type = msg_type
    if conv == "hermes" and peer_config and peer_config.default_msg_type:
        effective_msg_type = peer_config.default_msg_type

    # Build topic(s)
    if conv == "hermes":
        topics = [hermes_topic(agent_id, to_agent, effective_msg_type)]
    elif conv == "short":
        topics = [topic_for(agent_id, "req", to_agent)]
    else:  # both
        topics = [
            hermes_topic(agent_id, to_agent, effective_msg_type),
            topic_for(agent_id, "req", to_agent),
        ]

    # Build envelope
    envelope = {
        "request_id": request_id,
        "from": agent_id,
        "to": to_agent,
        "method": method,
        "params": params,
        "ts": datetime.now(timezone.utc).isoformat(),
    }

    # Connect and publish
    conn = _get_connection(config)
    try:
        conn.connect(clean_session=config.behavior.connection.clean_session_send)

        for topic in topics:
            conn.publish(
                topic,
                json.dumps(envelope),
                qos=1,
                retain=not no_retain,
            )

        # Track in outbox
        add_entry(
            request_id=request_id,
            to=to_agent,
            method=method,
            topics=topics,
            status="sent",
            retained=not no_retain,
        )

        click.echo(json.dumps({
            "ok": True,
            "request_id": request_id,
            "topics": topics,
            "broker": f"{config.broker.host}:{config.broker.port}",
        }, indent=2))

    except (ConnectionError, PublishError) as e:
        raise click.ClickException(str(e))
    finally:
        conn.disconnect()


@cli.command("poll")
@click.option("--window", default=3, help="Seconds to listen")
@click.option("--convention", default=None, help="Topic convention")
@click.pass_context
def poll_cmd(ctx: click.Context, window: int, convention: str | None) -> None:
    """Poll for responses from peers."""
    config = ctx.obj["config"]
    agent_id = ctx.obj["agent_id"]

    if agent_id is None:
        raise click.ClickException("No agent id resolved.")

    conv = convention or config.behavior.default_convention
    topic = inbox_topic(agent_id, conv)

    conn = _get_connection(config)
    responses = []

    try:
        conn.connect(clean_session=config.behavior.connection.clean_session_send)
        conn.subscribe(topic, qos=1)

        def on_message(topic: str, payload: dict) -> None:
            responses.append({"_topic": topic, **payload})

        # Listen for window seconds
        start = time.time()
        while time.time() - start < window:
            # Use the connection's client directly for quick poll
            conn._client.loop(timeout=0.2)

        # Match responses to pending
        pending = get_pending()
        pending_ids = {p["request_id"] for p in pending}
        matched = [
            r for r in responses
            if r.get("request_id") in pending_ids
        ]
        for r in matched:
            update_status(r["request_id"], "responded")

        click.echo(json.dumps({
            "ok": True,
            "pending_remaining": len(pending) - len(matched),
            "responses": responses,
        }, indent=2))

    except ConnectionError as e:
        raise click.ClickException(str(e))
    finally:
        conn.disconnect()


@cli.command("listen")
@click.option("--timeout", default=0, help="Seconds to listen (0=forever)")
@click.option("--wildcard", is_flag=True, help="Also subscribe to hermes/agents/+/+")
@click.pass_context
def listen_cmd(ctx: click.Context, timeout: int, wildcard: bool) -> None:
    """Listen for messages from peers (persistent, auto-reconnect)."""
    config = ctx.obj["config"]
    agent_id = ctx.obj["agent_id"]

    if agent_id is None:
        raise click.ClickException("No agent id resolved.")

    conv = config.behavior.default_convention
    topic = inbox_topic(agent_id, conv)

    conn = _get_connection(config)
    try:
        conn.connect(
            clean_session=config.behavior.connection.clean_session_listen
        )

        def on_message(msg_topic: str, payload: dict) -> None:
            click.echo(json.dumps({"topic": msg_topic, **payload}))

        click.echo(
            f"Listening on {topic}"
            + (" + hermes/agents/+/+" if wildcard else "")
            + " ... (Ctrl-C to stop)",
            err=True,
        )

        conn.listen(topic, on_message, wildcard=wildcard)

    except KeyboardInterrupt:
        click.echo("\nStopped.", err=True)
    except ConnectionError as e:
        raise click.ClickException(str(e))
    finally:
        conn.disconnect()


@cli.command("status")
@click.pass_context
def status_cmd(ctx: click.Context) -> None:
    """Show bridge status."""
    config = ctx.obj["config"]
    agent_id = ctx.obj["agent_id"]
    pending = get_pending()

    # Check broker reachability
    reachable = False
    broker_error = None
    try:
        sock = socket.create_connection(
            (config.broker.host, config.broker.port), timeout=3
        )
        sock.close()
        reachable = True
    except (OSError, socket.timeout) as e:
        broker_error = str(e)

    # Check secret file
    secret_ok = False
    secret_msg = "no secret file"
    if config.broker.secret_file:
        sp = Path(config.broker.secret_file)
        if sp.exists():
            secret_ok = True
            secret_msg = "configured"
        else:
            secret_msg = f"missing: {sp}"

    click.echo(json.dumps({
        "broker": f"{config.broker.host}:{config.broker.port}",
        "broker_reachable": reachable,
        "broker_error": broker_error,
        "agent_id": agent_id,
        "secret": secret_msg,
        "pending_count": len(pending),
        "pending": pending,
    }, indent=2))


@cli.command("config")
@click.argument("subcommand", type=click.Choice(["init", "show", "get", "set", "doctor"]))
@click.argument("args", nargs=-1)
def config_cmd(subcommand: str, args: tuple) -> None:
    """Manage Conduit configuration."""
    if subcommand == "init":
        config_init()
        click.echo(f"Config initialized at {_config_file()}")
    elif subcommand == "show":
        config_show()
    elif subcommand == "get":
        if not args:
            raise click.ClickException("Usage: conduit config get <key>")
        value = config_get(args[0])
        click.echo(value)
    elif subcommand == "set":
        if len(args) < 2:
            raise click.ClickException("Usage: conduit config set <key> <value>")
        config_set(args[0], args[1])
        click.echo(f"Set {args[0]} = {args[1]}")
    elif subcommand == "doctor":
        config_doctor()
