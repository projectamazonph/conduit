"""Pydantic-based configuration for Conduit V2.

Config file: ~/.conduit/config.yaml
"""
from __future__ import annotations

import copy
import os
import tempfile
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

def _config_dir() -> Path:
    return Path.home() / ".conduit"

def _config_file() -> Path:
    return _config_dir() / "config.yaml"


# ---------------------------------------------------------------------------
# Config sub-models
# ---------------------------------------------------------------------------
class PeerConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    convention: str = "hermes"
    methods: list[str] = []
    default_msg_type: str = "msg"


class OfflineConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    retain: bool = True
    retain_ttl: int = 3600
    cleanup_on_startup: bool = False


class RetryConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    max_attempts: int = 0
    backoff: str = "exponential"
    base_seconds: float = 1.0
    max_seconds: float = 30.0


class ConnectionConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    clean_session_listen: bool = False
    clean_session_send: bool = True


class BehaviorConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    default_convention: str = "hermes"
    offline: OfflineConfig = Field(default_factory=OfflineConfig)
    retry: RetryConfig = Field(default_factory=RetryConfig)
    connection: ConnectionConfig = Field(default_factory=ConnectionConfig)


class AgentConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    id: str = "auto"
    name: str = ""


class BrokerConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    host: str = "broker.emqx.io"
    port: int = 1883
    tls: bool = False
    keepalive: int = 30
    secret_file: str | None = None


class Config(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    agent: AgentConfig = Field(default_factory=AgentConfig)
    broker: BrokerConfig = Field(default_factory=BrokerConfig)
    peers: dict[str, PeerConfig] = Field(default_factory=dict)
    behavior: BehaviorConfig = Field(default_factory=BehaviorConfig)


# ---------------------------------------------------------------------------
# Defaults (zero-config)
# ---------------------------------------------------------------------------
def _default_config() -> Config:
    return Config()


# ---------------------------------------------------------------------------
# Load / save
# ---------------------------------------------------------------------------
def load_config() -> Config:
    """Read ~/.conduit/config.yaml and validate with Pydantic strict mode.

    If the file does not exist, return defaults.
    """
    if not _config_file().exists():
        return _default_config()
    try:
        raw = yaml.safe_load(_config_file().read_text()) or {}
    except Exception:
        return _default_config()
    try:
        return Config.model_validate(raw)
    except ValidationError:
        raise


def save_config(config: Config) -> None:
    """Atomic write: temp file + rename, with .bak backup."""
    _config_dir().mkdir(parents=True, exist_ok=True)

    # Backup
    cfg = _config_file()
    if cfg.exists():
        cfg.replace(cfg.with_suffix(".yaml.bak"))

    # Write to temp in the same directory (required for atomic rename on same filesystem)
    fd, tmp_path = tempfile.mkstemp(dir=_config_dir(), suffix=".yaml.tmp")
    try:
        with os.fdopen(fd, "w") as f:
            yaml.dump(
                config.model_dump(mode="python"),
                f,
                default_flow_style=False,
                sort_keys=False,
            )
        os.replace(tmp_path, _config_file())
    except BaseException:
        # Clean up temp file on failure; original (or backup) is untouched
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------------------
# CLI helpers
# ---------------------------------------------------------------------------
def config_init() -> None:
    """Create ~/.conduit/config.yaml with defaults if it does not exist."""
    _config_dir().mkdir(parents=True, exist_ok=True)
    if _config_file().exists():
        return
    config = _default_config()
    save_config(config)


def config_show() -> None:
    """Print current config as YAML to stdout."""
    config = load_config()
    print(yaml.dump(config.model_dump(mode="python"), default_flow_style=False))


def _get_nested(obj: object, key_path: str) -> object:
    """Traverse dot-notation path and return the leaf value."""
    parts = key_path.split(".")
    current = obj
    for part in parts:
        if hasattr(current, part):
            current = getattr(current, part)
        elif isinstance(current, dict) and part in current:
            current = current[part]
        else:
            raise AttributeError(f"Config has no key {key_path!r} (failed at {part!r})")
    return current


def _set_nested(obj: object, key_path: str, value: object) -> None:
    """Traverse dot-notation path and set the leaf value on a Pydantic model."""
    parts = key_path.split(".")
    current = obj
    for part in parts[:-1]:
        if hasattr(current, part):
            current = getattr(current, part)
        else:
            raise AttributeError(f"Config has no key {key_path!r} (failed at {part!r})")
    leaf = parts[-1]
    if hasattr(current, leaf):
        setattr(current, leaf, value)
    else:
        raise AttributeError(f"Config has no key {leaf!r}")


def _coerce_value(current_value: object, raw: str) -> object:
    """Best-effort type coercion of a CLI string to the target field type."""
    # Handle Pydantic models (traverse to the leaf if raw is a dot-path)
    from pydantic import BaseModel as _BM
    if isinstance(current_value, _BM):
        # current_value is a model, not a scalar — caller should have traversed further
        raise ValueError(f"Cannot coerce to model; use a more specific key path")
    if isinstance(current_value, bool):
        low = raw.lower() if isinstance(raw, str) else str(raw).lower()
        if low in ("true", "yes", "1"):
            return True
        if low in ("false", "no", "0"):
            return False
        raise ValueError(f"Cannot coerce {raw!r} to bool")
    if isinstance(current_value, int):
        return int(raw)
    if isinstance(current_value, float):
        return float(raw)
    return raw


def config_get(key: str) -> object:
    """Return the value at dot-notation key, e.g. 'broker.host'."""
    config = load_config()
    return _get_nested(config, key)


def config_set(key: str, value: str) -> None:
    """Set the value at dot-notation key and save the config file."""
    config = load_config()
    try:
        current = _get_nested(config, key)
    except AttributeError:
        raise
    coerced = _coerce_value(current, value)
    _set_nested(config, key, coerced)
    save_config(config)


def config_doctor() -> None:
    """Validate config and check broker reachability, reporting issues."""
    config = load_config()
    issues: list[str] = []

    # Validate against Pydantic strict mode
    try:
        Config.model_validate(config.model_dump(mode="python"))
    except ValidationError as e:
        issues.append(f"Config validation failed: {e}")

    # Check broker reachability
    broker = config.broker
    try:
        import socket

        sock = socket.create_connection((broker.host, broker.port), timeout=5)
        sock.close()
    except (OSError, socket.timeout) as e:
        issues.append(f"Broker {broker.host}:{broker.port} unreachable: {e}")

    if issues:
        raise SystemExit("\n".join(issues))
    print("OK")
