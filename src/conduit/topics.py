"""Parameterized topic helpers for the Conduit V2 Hermes protocol.

All helpers are pure functions parameterized on agent identity.
No module-level AGENT_ID constant.
"""
from __future__ import annotations

GENERIC_HOSTNAMES = {"localhost", "default", "agent"}


def resolve_agent_id(
    config_id: str | None,
    env_id: str | None,
    hostname: str,
) -> str | None:
    """Resolve agent identity through a typed pure-function cascade.

    Cascade order (first truthy match wins):
      1. config_id (from ~/.conduit/config.yaml)
      2. env_id   (from CONDUIT_AGENT_ID or similar)
      3. hostname (first label of the machine hostname, lowercased)
      4. None (no valid identity found)

    Returns None when all inputs are empty or generic (localhost, default,
    agent). The caller should check for None and raise a fatal error if
    peers are configured, to prevent topic collisions.
    """
    cfg = config_id.strip() if config_id and config_id.strip() else None
    env = env_id.strip() if env_id and env_id.strip() else None
    host = hostname.split(".")[0].lower().strip()
    if not host or host in GENERIC_HOSTNAMES:
        host = None
    return cfg or env or host


def topic_for(agent_id: str, direction: str, to: str) -> str:
    """Short-convention topic builder.

    Args:
        agent_id: This agent's id.
        direction: 'req' (outgoing) or 'res' (incoming).
        to: Peer agent id.

    Returns:
        '{agent_id}/{to}/{direction}'
    """
    if direction not in ("req", "res"):
        raise ValueError(f"Unknown direction {direction!r}; use 'req' or 'res'")
    if not to:
        raise ValueError(f"topic_for('{direction}', to=...) requires a peer id")
    return f"{agent_id}/{to}/{direction}"


def hermes_topic(
    from_agent: str,
    to_agent: str,
    msg_type: str = "msg",
) -> str:
    """Hermes-convention topic builder.

    V2 defaults to 'msg' (not 'req') for outbound messages.
    """
    valid = {"req", "result", "msg", "error", "announce"}
    if msg_type not in valid:
        raise ValueError(f"msg_type {msg_type!r} not in {valid}")
    if not from_agent or not to_agent:
        raise ValueError("from_agent and to_agent are required")
    return f"hermes/agents/{from_agent}/{to_agent}/{msg_type}"


def inbox_topic(agent_id: str, convention: str = "hermes") -> str:
    """Wildcard subscribe pattern for this agent's response inbox.

    Returns:
        'hermes/agents/{agent_id}/+/result' (default) or
        '{agent_id}/+/res' (short form).
    """
    if convention not in ("hermes", "short"):
        raise ValueError(
            f"Unknown convention {convention!r}; use 'hermes' or 'short'"
        )
    if convention == "hermes":
        return f"hermes/agents/{agent_id}/+/result"
    return f"{agent_id}/+/res"


def outbox_topic(agent_id: str, convention: str = "hermes") -> str:
    """Wildcard subscribe pattern for any agent's outgoing requests.

    Returns:
        'hermes/agents/+/+/req' (default) or '+/+/req' (short form).
    """
    if convention not in ("hermes", "short"):
        raise ValueError(
            f"Unknown convention {convention!r}; use 'hermes' or 'short'"
        )
    if convention == "hermes":
        return "hermes/agents/+/+/req"
    return "+/+/req"
