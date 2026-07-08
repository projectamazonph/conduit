# Conduit V2 — Design Stance (Planner, Round 2)

**Date:** 2026-07-08  
**Orchestrator:** Vader  
**Role:** Planner  
**Status:** Draft for Architect / Critic review (consensus revision)

---

## 1. Response Map

| ID | Status | Reasoning |
|---|---|---|
| **A1 (CRITICAL)** | ADOPT | Persistent `listen` specifies `clean_session=False`; one-shot `send`/`poll` specify `clean_session=True`. Closes silent offline-queue loss and duplicate-delivery gap (P4, P8). |
| **A2 (HIGH)** | AMEND | The `req` → `msg` default change is retained but gated on a `protocol_compat_check`. If the peer does not confirm subscription to `msg`, V2 falls back to a per-peer `default_msg_type` config. Turns assumed interop into a verified contract (P1). |
| **A3 (HIGH)** | ADOPT | Remove TTL autodetect entirely. Use a fixed `retain_ttl` with explicit broker-support documentation. Cleanup is gated behind `behavior.offline.cleanup_on_startup: true` and runs only once at startup, not periodically. Eliminates the race condition (P9). |
| **A4 (MEDIUM)** | ADOPT | Specify Pydantic as the strict schema validator. Add `conduit doctor` for pre-flight config validation with human-readable error messages. |
| **A5 (MEDIUM)** | ADOPT | Add `conduit listen --wildcard` that subscribes to `hermes/agents/+/+` alongside the inbox, restoring the diagnostic bus-scanning capability lost with `listen_for_dusk.py`. |
| **A6 (MEDIUM)** | ADOPT | `send` creates a short-lived `Connection` with `pub_state` scoped via a callback factory (closure), not an instance field. `listen` uses a `threading.Queue` drained by the foreground loop. No shared mutable state. |
| **A7 (LOW)** | ADOPT | Pydantic is named explicitly as the validator library, consistent with A4. |
| **A8 (LOW)** | ADOPT | `~/.conduit/` and `~/.conduit/state/` are created lazily on first write with a clear error if creation fails. |
| **C1 (CRITICAL)** | ADOPT | Add `request_id` dedup at the outbox level (`outbox.json`). At the peer, add a 60-second idempotency window keyed on `request_id`. Within a single invocation, all retries reuse the same `request_id`. |
| **C2 (CRITICAL)** | ADOPT | Retry is scoped to a single CLI invocation. Manual re-invocation generates a new `request_id`; the skill documents that the operator is responsible for dedup in that case. |
| **C3 (CRITICAL)** | ADOPT | Same fix as A1. |
| **C4 (HIGH)** | ADOPT | Same fix as A3. |
| **C5 (HIGH)** | ADOPT | All config and state mutations use write-to-temp-then-rename. On startup, validation failure falls back to `config.yaml.bak`. |
| **C6 (MEDIUM)** | ADOPT | Identity cascade is defined as a pure typed function (`resolve_agent_id`) with explicit truthiness rules. Empty strings and generic hostnames (`localhost`, `default`) are rejected or nulled. |
| **C7 (MEDIUM)** | ADOPT | Add `conduit doctor` subcommand that runs schema validation and reports human-readable errors. |
| **C8 (LOW)** | ADOPT | Same fix as A2. |
| **P1 gap** | ADOPT | `protocol_compat_check` makes the contract discoverable before it is assumed. |
| **P4 gap** | ADOPT | `clean_session` semantics are now explicit for both persistent and one-shot modes. |
| **P8 gap** | ADOPT | Reconnection behavior, session semantics, and duplicate-delivery handling are specified. |
| **P9 gap** | ADOPT | TTL autodetect and periodic cleanup are removed; no silent drops from cleanup races. |

**Non-negotiable user decisions applied:**
- Announce protocol removed from V2 scope. Deferred to V3. All announce-related design, code references, and config keys are deleted.
- Retry included in V2, disabled by default (`retry.max_attempts: 0`).

---

## 2. Revised Stance

### 2.1 Executive Summary

Conduit V2 is a parameterized, persistent, and self-documenting replacement for V1's one-shot MQTT bridge. It preserves V1's honest transport guarantees — `_connect()` blocks on MQTT CONNACK `rc=0`; `send()` blocks on a PUBACK round-trip for each published `mid` — while removing the structural blockages that prevented real adoption: operator-heavy setup, a hardcoded agent identity, and the absence of a Hermes skill. V2 introduces a single YAML config file (`~/.conduit/config.yaml`) for broker, agent, peer, and behavior settings; a persistent CLI connection with auto-reconnect that subsumes the separate `listen_for_dusk.py` script; retained-message offline handling; and a Hermes skill that encodes the contract as a first-class interface. Multi-peer is the default: every topic construction call (`hermes_topic()`, `inbox_topic()`) is parameterized at runtime, and the `AGENT_ID` constant from V1's `src/mqtt_relay.py` becomes a config value.

In Round 2, the design addresses all Architect and Critic feedback. The announce protocol is removed from V2 scope per user decision. Retry is included but disabled by default. Eight concerns and eight counter-proposals are addressed: clean-session semantics are specified for persistent connections, a `protocol_compat_check` protects the Hermes outbound default transition, the retained-message TTL race is eliminated, the identity cascade is given a concrete type contract, the `listen` command recovers diagnostic wildcard subscriptions, config validation uses Pydantic with atomic writes, idempotency is enforced via `request_id` deduplication, and retry is strictly scoped to a single invocation. Complexity that does not serve the solo-developer cognitive budget — background daemons, SQLite queues, A2A compliance, encrypted payloads — remains deferred to V3.

---

### 2.2 Agent Identity

**Position:** V2 resolves agent identity through a typed pure function with an automatic fallback cascade. Identity is never hardcoded in source.

V1 hardcodes `AGENT_ID = "vader"` in `src/mqtt_relay.py` and raises `ClickException` if the CLI `agent` argument differs. V2 eliminates this coupling.

**Typed cascade (first match wins, truthy-only):**

```python
def resolve_agent_id(config_id: str | None, env_id: str | None, hostname: str) -> str:
    env = env_id.strip() if env_id and env_id.strip() else None
    cfg = config_id.strip() if config_id and config_id.strip() else None
    host = hostname.split(".")[0].lower().strip()
    if host in {"localhost", "default", "agent"}:
        host = None
    return cfg or env or host or "agent"
```

Empty strings from environment or config are treated as unset. Generic hostnames are nulled unless the operator explicitly wants them. If the resolved identity is generic and peers are configured, the bridge logs a fatal error to prevent topic collisions. The resolved identity and its source (`config`, `env`, `hostname`, `fallback`) are logged at startup so the operator can verify.

The identity value flows into every topic construction call. V1 already exposes four public helpers — `topic_for(direction, to)`, `hermes_topic(from_agent, to_agent, msg_type)`, `inbox_topic(agent, convention)`, and `outbox_topic(agent, convention)` — and V2 keeps this exact surface. The only change is that `AGENT_ID` is no longer a module constant; it is passed as an argument at call sites:

```python
# V1
return f"hermes/agents/{AGENT_ID}/{to_agent}/{msg_type}"

# V2
return f"hermes/agents/{agent_id}/{to_agent}/{msg_type}"
```

This satisfies P7 ("Multi-peer, not just Vader↔Dusk") automatically: any valid agent id works without source edits. The Click group's positional `agent` argument is removed; the CLI becomes `conduit send --to dusk ...`.

**Concrete path:** `~/.conduit/config.yaml`, read at CLI startup, cached in a `Config` dataclass for the process lifetime.

---

### 2.3 Peer Discovery

**Position:** Explicit config is the only discovery mechanism in V2. The announce protocol is removed from scope, deferred to V3 per user decision. Peers are declared in `~/.conduit/config.yaml` under `peers:`. Each entry stores the peer's id, preferred topic convention (`hermes`, `short`, or `both`), optional method hints, and optional `default_msg_type`. Topic strings are generated deterministically from `agent.id + peer.id + convention`, so adding a peer is a single YAML key:

```yaml
peers:
  dusk:
    convention: hermes
    default_msg_type: msg  # optional; overrides global default if present
  echo:
    convention: short
    methods: [ping, status]
```

This is the right default for a solo developer: fewer moving parts, no noisy wildcard subscriptions. It satisfies P2 ("Diagnostic before infrastructure"): the bridge works without any peer config, and peers are additive. A `protocol_compat_check` (see §8) verifies the peer's subscription before V2 commits to a new Hermes outbound default. If the peer does not confirm, the per-peer `default_msg_type` takes precedence.

---

### 2.4 Connection Lifecycle

**Position:** Process-lifetime persistence for `listen`; fast one-shot `send`/`poll`/`status`. A `conduit serve` daemon is deferred to V3.

V1 tears down a fresh TCP connection for every subcommand. `listen_for_dusk.py` exists because V1's `listen` is foreground-only and exits on disconnect. For a 5-10 messages/day workload, one-shot `send`/`poll` overhead is negligible (~200ms on LAN), so V2 keeps them one-shot.

**`listen` is persistent:**
V2's `conduit listen` enters `loop_start()`, subscribes to the inbox wildcard, and prints messages to stdout. On unexpected disconnect, it reconnects with exponential backoff: 1s → 2s → 4s → ... → 60s cap. Backoff resets on success. Permanent failures (`rc=4`/`rc=5`) break the loop immediately. This makes the separate `listen_for_dusk.py` script obsolete; it is removed from V2.

**Clean-session semantics (A1, C3):** The persistent `listen` session uses `clean_session=False` (MQTT 3.1.1) or `clean_start=False` (MQTT 5.0). One-shot `send`/`poll` use `clean_session=True`. This distinction is non-negotiable: with `clean_session=True` (the paho default) and a broker restart, the broker's offline queue drains silently, violating P4 and P9. With `clean_session=False`, the broker buffers messages during disconnect, but `on_publish` / `on_disconnect` callbacks may fire again for previously-acked publishes on reconnect. The `Connection` class tracks `seen_mids` and `seen_request_ids` across reconnects and de-duplicates in `on_message`.

**Connection manager:**
V2 centralizes MQTT logic in a `Connection` class that wraps paho's `Client`, `on_connect`, and `on_publish` state tracking. V1's `_connect()` (lines 253-312) and PUBACK round-trip (lines 376-409) move unchanged into this class. `listen` reuses a single `Connection` instance across reconnects; `send`/`poll` create and destroy one per invocation.

**Thread safety (A6):** The `Connection` class prevents shared mutable state across threads. For `send`, `pub_state` is scoped to the invocation via a callback factory closure passed at call time, not an instance field. For `listen`, `on_message` appends to a `threading.Queue` that the foreground loop drains. No bare lists are shared across threads.

**Diagnostic mode (A5):** The separate `listen_for_dusk.py` script subscribed to broad wildcards (`hermes/agents/+/+`) that served as a diagnostic bus scanner. V2 recovers this with `conduit listen --wildcard`, which adds `hermes/agents/+/+` to the subscription list alongside the inbox. Documented as diagnostic mode, not the default.

**`--one-shot` flag:** For scripts that need V1 behavior, `conduit send --one-shot` (or `CONDUIT_ONE_SHOT=1`) forces connect-publish-disconnect. This preserves testability.

---

### 2.5 Offline Handling

**Position:** Retained messages as the primary mechanism, with enhanced `outbox.json` bookkeeping and application-layer idempotency. SQLite local queueing is V3.

V1's `send` publishes with QoS 1 but without `retain=True`. If the peer is offline, the message is silently dropped. V1's `pending.json` tracks what was sent but cannot distinguish "broker accepted" from "peer received."

**Retained messages (V2 default):**
V2's `send` sets `retain=True` on the MQTT publish call. The broker stores the last retained payload on the agent's outbound topic. When the peer reconnects and subscribes, the broker delivers it immediately. This satisfies P9 ("Offline queue, not silent drops") for the common case. Limitation: MQTT retained messages are one-per-topic. If the sender publishes three requests while the peer is offline, only the most recent survives. For a 5-10 messages/day workload this is acceptable; the skill teaches agents to check `conduit status` before sending if they suspect the peer is offline.

**TTL simplification (A3, C4):** V2 removes the TTL autodetect probe from Round 1. Instead, V2 uses a fixed `retain_ttl` in config with an explicit assumption: "V2 assumes your broker supports retained-message TTL (EMQX does; Mosquitto may not)." If cleanup is needed, it is gated behind `behavior.offline.cleanup_on_startup: true` and runs exactly once at startup before subscribing, not periodically. This eliminates the race condition where a periodic cleanup could wipe a legitimate retained message between send and peer subscribe.

**Idempotency (C1):** MQTT QoS 1 is "at least once." V2 enforces application-layer idempotency through `request_id`. Within a single `conduit send` invocation, all retries reuse the same `request_id`, `from`, `to`, and envelope. The `outbox.json` tracks sent requests and deduplicates inbound responses by `request_id`. At the peer, a 60-second idempotency window caches responses: if a peer receives two messages with the same `request_id`, it processes only the first and returns the cached result for the second. Manual re-invocation generates a new `request_id`; the skill documents that the operator is responsible for dedup in that case.

**Enhanced `outbox.json`:**
V2 relocates local state from V1's `~/.hermes/agent-bridge/pending.json` to `~/.conduit/state/outbox.json`. The schema adds explicit status fields:

```json
{
  "request_id": "a1b2c3...",
  "to": "dusk",
  "method": "research",
  "topics": ["hermes/agents/vader/dusk/msg"],
  "sent_ts": "2026-07-08T14:00:00Z",
  "status": "sent|retained|responded|timeout|stale",
  "retained": true
}
```

- `sent` — PUBACK received; peer may or may not be online.
- `retained` — PUBACK received; at send time the peer was not known to be online, or the user passed `--no-retain`.
- `responded` — inbound response matched by `request_id`.
- `timeout` — no response within poll window.
- `stale` — older than `behavior.offline.retain_ttl` seconds.

The honest transport distinction is preserved: `status` output reports `broker_accepted` (PUBACK `rc=0`) separately from `peer_received` (response matched or peer confirmed online).

**Atomic writes (C5):** All mutations to `outbox.json` use write-to-temp-then-rename. This prevents corruption from partial writes if the process is killed mid-save.

**Why not SQLite?** SQLite is allowed by the constraints but adds a schema, migration path, and query surface that a solo dev cannot justify for 5-10 messages/day. Retained messages + `outbox.json` is sufficient. SQLite queueing is a V3 addition.

---

### 2.6 Configuration Model

**Position:** YAML config file, additive by design, zero-config anonymous default, strict Pydantic validation, atomic writes.

V1 distributes configuration across hardcoded constants, a mandatory secret file, and a state directory. The operator must manually create the secret file before running the script. This violates P3 ("Easy setup is not optional").

V2 replaces this with a single config file and additive defaults:

**File:** `~/.conduit/config.yaml`  
**CLI:** `conduit config init`, `conduit config show`, `conduit config get <key>`, `conduit config set <key> <value>`, `conduit doctor`

**Schema validation (A4, A7):** V2 uses Pydantic `BaseModel` in strict mode. Unknown keys raise a `ValidationError` with a clear message naming the offending key. Type mismatches raise with the field path and expected type. The validator runs at load time and at `conduit doctor`.

**Atomic writes (C5):** `conduit config set` writes to `config.yaml.tmp`, validates, then renames to `config.yaml`. A `.bak` copy is maintained. On startup, if validation fails, V2 falls back to `config.yaml.bak`. If the disk is full or the rename fails, the original file is untouched.

**Lazy directory creation (A8):** `~/.conduit/` and `~/.conduit/state/` are created only on first write. If creation fails, the bridge raises a clear `click.ClickException` rather than crashing with a bare `FileNotFoundError`.

**Default config (zero-config behavior):**

```yaml
# ~/.conduit/config.yaml
# If this file does not exist, the bridge works without it:
# anonymous public broker, auto-detected agent id, no peers, no retry.
agent:
  id: auto           # hostname fallback, then "agent"
  name: ""

broker:
  host: broker.emqx.io
  port: 1883
  tls: false
  keepalive: 30
  # secret_file: ~/.conduit/.secret   # optional; anonymous if missing

peers: {}            # add peers with `conduit peer add <id>`

behavior:
  default_convention: hermes
  offline:
    retain: true
    retain_ttl: 3600
    cleanup_on_startup: false
  retry:
    max_attempts: 0   # 0 = disabled (opt-in)
    backoff: exponential
    base_seconds: 1.0
    max_seconds: 30.0
  connection:
    clean_session_listen: false  # persistent listen
    clean_session_send: true     # one-shot send/poll
```

**Why YAML over TOML and JSON?** JSON is hostile to hand-editing. TOML lacks a stdlib parser before Python 3.11. YAML supports comments and nested maps, making it the most readable format for a solo developer. Pydantic's strict mode enforces `yaml.safe_load()`, rejects unknown top-level keys with a clear error, and strips document markers.

**Additive principle (P6):** The file may be completely absent. Every value has a runtime default. Config is additive — you only set what differs from the default.

**Secret handling:** V2 preserves V1's secure secret loader logic (`_load_secret()` from `src/mqtt_relay.py` lines 191-219) but moves the default path to `~/.conduit/.secret`. If the file is missing or empty, the bridge connects anonymously. The secret file is never created by `conduit config init`; the operator creates it manually with `chmod 600`.

---

### 2.7 Hermes Skill

**Position:** One skill, under 8K chars in the main `SKILL.md`, with reference files for contract details.

V1 had no skill. The bridge was a CLI tool; agents had to discover it via chat, read source, or guess the contract. V2 ships a Hermes skill at `~/.hermes/skills/conduit/SKILL.md` (installed by `conduit install`). The skill is the primary interface (P5); the CLI is for operators and debugging.

**Frontmatter (validated against `hermes-agent-skill-authoring`):**

```yaml
---
name: conduit
description: Use when delegating tasks to peer Hermes agents over MQTT, or when checking for responses from peers on the Conduit bridge.
version: 1.0.0
author: Ryan
license: MIT
metadata:
  hermes:
    tags: [mqtt, delegation, cross-agent, bridge]
    related_skills: [honest-async-protocols]
---
```

**Peer-matched structure:**

1. **`## Overview`** — What Conduit is, why it exists, and why the skill matters.
2. **`## When to Use`** — Triggers and counter-triggers.
3. **`## Quick Start`** — Copy-paste commands for first use within 60 seconds.
4. **`## Contract Reference`** — Topic tree table, envelope schema, valid message types. Points to `references/topics.md` and `references/envelope.md` for exhaustive detail.
5. **`## Common Pitfalls`** — 6 numbered mistakes, including idempotency and `protocol_compat_check`.
6. **`## Verification Checklist`** — Broker reachable, PUBACK confirmed, `request_id` in outbox, clean_session semantics correct.

**Skill granularity:** One skill. Splitting into `conduit` and `conduit-setup` creates unnecessary cognitive load. The single skill covers setup, send, poll, listen, and troubleshooting. Heavy reference material goes in `skills/conduit/references/`, not in the main `SKILL.md`.

**Skill vs. CLI interface:** The skill encodes the contract (topic tree, envelope, triggers). For exhaustive flag lists, the skill points to `conduit <cmd> --help`. The contract is the skill's responsibility; the CLI surface is the CLI's responsibility.

---

### 2.8 Retry and Reliability

**Position:** Configurable retry with exponential backoff and full jitter, exposed in config but disabled by default. Retry is scoped to a single CLI invocation, not a persistent background loop.

V1 has no retry. If `_connect()` times out or PUBACK is not received within 5s (lines 400-409), the CLI raises `ClickException` and the operator must manually re-send.

**Config:**

```yaml
behavior:
  retry:
    max_attempts: 0        # 0 = disabled (V2 default)
    backoff: exponential   # exponential | fixed
    base_seconds: 1.0
    max_seconds: 30.0
```

**Single-invocation scope (C2):** Retry is bounded to one `conduit send` CLI invocation. All retries reuse the same `request_id`, `from`, `to`, and envelope. If the invocation ultimately fails, the CLI returns a summary with `request_id` so the operator can manually re-invoke (which generates a new `request_id`). There is no background daemon, no persistent retry loop, and no auto-resurrection across reboots. This is the correct scope for a solo developer: automatic recovery within the command, manual accountability across commands.

**When to retry:** TCP connect timeout, CONNACK timeout, transient CONNACK refusals (`rc=1`, `rc=3`), PUBACK timeout, `OSError`, `ConnectionResetError`.

**When NOT to retry:** `rc=4` (bad credentials), `rc=5` (not authorized), `json.JSONDecodeError`, `ValueError` in topic construction, peer-reported errors (`type: "error"`).

**Backoff schedule:** Exponential with full jitter: `wait = random(0, min(base_seconds * 2^attempt, max_seconds))`. Example trace (max 3 attempts, base=1.0, max=30.0): 0.4s → 1.2s → 4.1s (jittered). Total worst-case wait: ~12s.

**Honest transport preserved:** Each retry re-validates CONNACK `rc=0` and waits for PUBACK on the specific `mid`. No phantom successes. The CLI returns a summary on final failure:

```json
{
  "ok": false,
  "attempts": 3,
  "request_id": "a1b2c3...",
  "last_error": "PUBACK timeout after 5s",
  "last_mid": 42,
  "retryable": false
}
```

**Protocol compat check (A2, C8):** Before committing to a new Hermes outbound default (`msg`), V2 verifies the peer's subscription. The check publishes a probe to `hermes/agents/<from>/<to>/msg` and waits for a `protocol_compat` response on the result topic. If Dusk (or any peer) confirms the subscription, the default changes. If not, V2 falls back to a per-peer `default_msg_type` in `peers:` config (`peers: dusk: { convention: hermes, default_msg_type: req }`). The skill teaches the `msg` form as preferred, and a `P1_VIOLATION` warning is logged if `req` is used on the Hermes convention.

**Why disabled by default:** Retry masks configuration errors. V2 prioritizes honest failure signals over automatic recovery. Retry becomes opt-in once the operator has verified the config is correct.

---

### 2.9 What V2 Adds That V1 Cannot Do

**The criterion:** V2 must have something V1 structurally cannot do — not just "more robust" but "a new capability."

V1 is a single-purpose, hardcoded Vader→Dusk bridge. Three V1 constraints make it impossible for an agent to self-service:

1. **Identity is hardcoded in source.** V1's `AGENT_ID = "vader"` (line 72/106) means any other agent requires a source edit and a reinstall. V2 reads identity from `~/.conduit/config.yaml`. No source edits.
2. **The contract is not accessible to agents.** V1's topic helpers live inside a CLI script. The skill and config-driven parameterization make the contract usable by a Hermes agent that has never seen the source.
3. **No persistent listener in the CLI.** V1 requires a 60-line separate script (`listen_for_dusk.py`). V2's `conduit listen` is a first-class, auto-reconnecting command.

**The single defining addition:** **The Hermes skill as primary interface, backed by a config-driven, multi-peer, persistent bridge with verified interop and application-layer idempotency.** V1 cannot teach an agent how to use itself, cannot be re-bound without a source edit, and cannot multi-peer without manual parameter changes in three different places.

For the solo developer, the practical result is: install Conduit on a new machine, run `conduit config init && conduit install`, and within 60 seconds have a working, persistent, multi-peer delegation bridge — to any known peer, without reading source or editing Python files. The `protocol_compat_check` ensures the bridge does not silently misaddress its first message.

---

### 2.10 Configuration Model Comparison

| Aspect | V1 | V2 |
|---|---|---|
| Identity | Hardcoded `AGENT_ID = "vader"` | Config `agent.id` + typed hostname fallback |
| Broker | `BROKER_HOST = "broker.emqx.io"` constant | `broker.host` in config; defaults to public broker |
| Auth | `~/.hermes/.env.bridge` mandatory | `~/.conduit/.secret` optional; anonymous fallback |
| Validation | None | Pydantic strict mode; `conduit doctor` |
| Writes | `pending.json` direct write | Atomic temp-then-rename for `config.yaml` and `outbox.json` |
| Topics | `topic_for("req", to=...)` baked with `AGENT_ID` | Same helpers, `AGENT_ID` passed at runtime |
| Peers | Implicitly `dusk` only | `peers:` section; any id works |
| State | `~/.hermes/agent-bridge/pending.json` | `~/.conduit/state/outbox.json` |
| Secret path | `~/.hermes/.env.bridge` | `~/.conduit/.secret` (configurable) |
| CLI entry | `python3 src/mqtt_relay.py vader send ...` | `conduit send --to dusk ...` |
| Setup | Manual `pip install` + manual secret creation | `pip install conduit && conduit config init` |
| Multi-peer | Source edit required | Config entry + deterministic topic generation |
| Listen | Separate 60-line script (`listen_for_dusk.py`) | `conduit listen --wildcard` built-in |
| Session semantics | Unspecified (paho default `clean_session=True`) | Explicit: `False` for listen, `True` for send/poll |
| Retry | None | Exponential backoff, disabled by default, single-invocation scope |
| Idempotency | None | `request_id` dedup in outbox; 60s peer-side window |

---

### 2.11 Verdict: APPROVE

V2 as revised honors all 10 non-negotiable principles and closes the four principle gaps identified by the Critic:

- **P1 (Contract is protocol):** The `protocol_compat_check` verifies the peer's subscription before V2 changes the Hermes outbound default. The skill encodes the topic tree as a discoverable contract.
- **P2 (Diagnostic before infrastructure):** Zero-config anonymous default works first; config and peers are additive. `conduit listen --wildcard` is opt-in diagnostic mode.
- **P3 (Easy setup):** `pip install conduit && conduit config init` is the bootstrap path. `conduit doctor` validates the result.
- **P4 (Honest transport):** CONNACK `rc=0` and PUBACK round-trip carry forward unchanged from V1. `clean_session` semantics are now explicit.
- **P5 (Skill is interface):** `~/.hermes/skills/conduit/SKILL.md` is the primary user-facing artifact.
- **P6 (Defaults work):** Anonymous public broker, auto-detected agent id, zero peers required.
- **P7 (Multi-peer):** Every topic function is parameterized on `agent_id` and `to_agent`.
- **P8 (Persistent connections):** `listen` is persistent with auto-reconnect, explicit `clean_session=False`, and duplicate-delivery dedup.
- **P9 (Offline queue):** Retained messages plus `outbox.json` status tracking with application-layer idempotency. TTL autodetect removed.
- **P10 (Ship a skeleton):** No daemon, no SQLite, no A2A, no encrypted payloads. Retry is exposed but disabled.

**Conditions for implementation:**
1. The Hermes skill stays under 8K characters, with reference material split into `references/` under `skills/conduit/`.
2. Retry logic is exposed in `config.yaml` but remains disabled by default (`max_attempts: 0`) and is strictly scoped to a single CLI invocation.
3. The announce protocol is removed from V2 source; peer discovery is explicit config only.
4. The `listen` command replaces `listen_for_dusk.py` entirely; `--wildcard` provides diagnostic access.
5. V2 does not introduce a background daemon (`conduit serve` is V3).
6. The Hermes outbound `msg-type` default is gated on `protocol_compat_check`; fallback is per-peer `default_msg_type`.
7. `outbox.json` is the local state file with the expanded status schema, written atomically.
8. Config schema validation uses Pydantic strict mode; `conduit doctor` ships with the CLI.
9. Identity cascade is the typed `resolve_agent_id` function; fatal error on generic hostname collision when peers are configured.

If these conditions hold, the design is concrete, testable, and sized correctly for a solo developer.

---

## 3. Changes from Round 1

```diff
+ Added: protocol_compat_check mechanism verifying peer subscription before
  changing Hermes outbound default from req to msg; per-peer default_msg_type
  fallback in config (A2, C8).

+ Added: clean_session semantics (False for listen, True for send/poll) in
  Connection class and config schema (A1, C3).

+ Added: Thread-safety contract for Connection class — send uses callback factory
  closure for pub_state; listen uses threading.Queue for on_message (A6).

+ Added: conduit listen --wildcard flag restoring diagnostic subscriptions lost
  from listen_for_dusk.py removal (A5).

+ Added: conduit doctor subcommand for config validation and pre-flight checks
  (C7).

+ Added: Pydantic as config schema validator in strict mode; unknown keys
  produce clear error messages (A4, A7).

+ Added: Atomic writes (write-to-temp-then-rename) for config.yaml and
  outbox.json, with .bak fallback on validation failure (C5).

+ Added: Lazy state directory creation (~/.conduit/, ~/.conduit/state/) with
  clear error on failure (A8).

+ Added: Application-layer idempotency via request_id dedup in outbox.json and
  60-second peer-side caching window; retries within one invocation reuse
  the same request_id (C1).

+ Added: Retry bounded to single CLI invocation; summary JSON surfaces
  request_id (C2).

+ Added: Typed resolve_agent_id() function with truthy-only rules; fatal error
  on hostname collisions when peers are configured (C6).

+ Added: Retained-message TTL simplification — fixed retain_ttl, no autodetect,
  cleanup gated behind cleanup_on_startup flag, runs once at startup only
  (A3, C4).

- Removed: Announce protocol skeleton (all topic formats, payload schemas,
  publish frequencies, and behavior.announce config keys) per user decision.

~ Changed: Offline handling includes idempotency mechanics and fixed TTL;
  TTL autodetect and periodic cleanup deleted.

~ Changed: Retry section specifies single-invocation scope and
  protocol_compat_check gating; persistent retry loops rejected.

~ Changed: Config Model specifies Pydantic, atomic writes, and doctor command.

~ Changed: Agent Identity includes typed resolve_agent_id() with truthy-only
  rules and collision fatal error.

~ Changed: Retry INCLUDED in V2 per user decision, disabled by default.
```

---

## 4. Risks and Open Questions

**Risks:**

- **`protocol_compat_check` timing.** If the peer is offline during the check, V2 falls back to the legacy default or per-peer config. Safe but adds latency on first send to a new peer and may create a false-negative if the peer's subscription is intermittent.
- **`clean_session=False` with broker restart.** The broker may redeliver QoS 1 messages in-flight at disconnect. `seen_request_ids` dedup and the peer's 60-second idempotency window mitigate this, but some cloud-managed brokers silently ignore persistent-session flags. V2 must detect session support at connect time and warn if unavailable.
- **Retry masking config errors.** Although disabled by default, an operator who enables `max_attempts: 3` during a credential outage waits ~12s before seeing the real `rc=4` error. The skill must emphasize that retry should not be enabled until `conduit doctor` reports clean.
- **Atomic writes on full disk.** The temp-then-rename pattern requires enough disk space for a second copy of the file. The error message must clearly state "disk full or read-only filesystem" rather than a generic validation failure.
- **Typed identity cascade fatal error.** Rejecting `localhost` when peers are configured is correct but creates a poor first-run experience in containers or VMs. The error message must explain the collision risk and suggest setting `agent.id` explicitly.
- **Pydantic dependency.** V1 had no Pydantic dependency. Adding it increases install size and introduces a version-consistency requirement. `pyproject.toml` must pin the major version.
- **Peer-side idempotency requires cooperation.** The 60-second caching window assumes the peer implements `request_id` caching. If the peer does not cache, duplicates are still possible. V2 cannot enforce this; the skill must teach it.

**Open Questions:**

- **Does Dusk support the `protocol_compat_check` response format?** If not, V2 ships with `req` as default and pins `msg` in the skill. The Architect must confirm this fallback is acceptable before implementation.
- **What is the exact peer-side idempotency window duration?** The stance assumes 60 seconds. The Architect and peer agent developer should confirm this aligns with the peer's typical response latency.
- **Should V2 include startup-time orphan recovery for `outbox.json`?** The Critic noted a durability gap (P11). V2 does not add recovery logic; `outbox.json` survives but is not scanned on startup. Deferred to V3 unless a real queue-depth pain point emerges.
- **Should `conduit doctor` make its own MQTT connection, or reuse the `Connection` class?** Making its own connection is simpler and avoids side effects; reusing the class is more DRY. The implementation team should choose based on testability.
- **Can the `protocol_compat_check` be cached per-peer?** Caching in `config.yaml` or a sidecar file is a reasonable optimization, but it introduces invalidation logic if the peer upgrades. The stance leaves this to the implementation team.

---

## 5. Verdict

**APPROVE**

All 16 feedback items (A1–A8, C1–C8) and the four principle gaps identified by the Critic (P1, P4, P8, P9) are addressed. The announce protocol is removed per user decision. Retry is kept per user decision with clear single-invocation scope. The design is concrete, testable, and sized correctly for a solo developer.
