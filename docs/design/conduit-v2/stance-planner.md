# Conduit V2 — Design Stance (Planner)

**Date:** 2026-07-08  
**Orchestrator:** Vader  
**Role:** Planner  
**Status:** Draft for Architect / Critic review

---

## 1. Executive Summary

Conduit V2 is a parameterized, persistent, and self-documenting replacement for V1's one-shot MQTT bridge. It preserves V1's honest transport guarantees — `_connect()` blocks on MQTT CONNACK `rc=0`; `send()` blocks on a PUBACK round-trip for each published `mid` — while removing the structural blockages that prevented real adoption: operator-heavy setup, a hardcoded agent identity, and the absence of a Hermes skill. V2 introduces a single YAML config file (`~/.conduit/config.yaml`) for broker, agent, peer, and behavior settings; a persistent CLI connection with auto-reconnect that subsumes the separate `listen_for_dusk.py` script; retained-message offline handling; and a Hermes skill that encodes the contract as a first-class interface. Multi-peer is the default: every topic construction call (`hermes_topic()`, `inbox_topic()`) is parameterized at runtime, and the `AGENT_ID` constant from V1's `src/mqtt_relay.py` becomes a config value. V2 ships a skeleton. Complexity that does not serve the solo-developer cognitive budget — background daemons, SQLite queues, A2A compliance, encrypted payloads — is explicitly deferred to V3. The design is concrete: specific file paths, CLI commands, config structures, and code patterns are named throughout.

---

## 2. Agent Identity

**Position:** V2 reads agent identity from config with an automatic fallback cascade. Identity is never hardcoded in source.

V1's `src/mqtt_relay.py` hardcodes `AGENT_ID = "vader"` on line 72 and again on line 106, and the Click group on line 616 raises `ClickException` if the positional `agent` argument differs from `"vader"`. Re-binding the bridge to a new identity requires a source edit. V2 eliminates this coupling.

**Cascade (first match wins):**
1. `~/.conduit/config.yaml` → `agent.id: <slug>` (explicit, operator-set)
2. Environment variable `CONDUIT_AGENT_ID` (shell override)
3. Hostname auto-detect: `socket.gethostname().split('.')[0].lower()` (slugified, max 32 chars, allowed characters `[a-z0-9-]`)
4. Literal fallback `"agent"`, emitted with a `stderr` warning on first run

The identity value flows into every topic construction call. V1 already exposes four public helpers — `topic_for(direction, to)`, `hermes_topic(from_agent, to_agent, msg_type)`, `inbox_topic(agent, convention)`, and `outbox_topic(agent, convention)` — and V2 keeps this exact surface. The only change is that `AGENT_ID` is no longer a module constant; it is passed as an argument at call sites:

```python
# V1
return f"hermes/agents/{AGENT_ID}/{to_agent}/{msg_type}"

# V2
return f"hermes/agents/{agent_id}/{to_agent}/{msg_type}"
```

This satisfies P7 ("Multi-peer, not just Vader↔Dusk") automatically: any valid agent id works without source edits. The Click group's positional `agent` argument is removed; the CLI becomes `conduit send --to dusk ...` instead of `python3 mqtt_relay.py vader send ...`.

**Concrete path:** `~/.conduit/config.yaml`, read at CLI startup, cached in a `Config` dataclass for the process lifetime.

---

## 3. Peer Discovery

**Position:** Explicit config is the primary discovery mechanism. An optional `announce` protocol is shipped as a skeleton but disabled by default.

V1 had zero discovery: the operator knew the peer's topic tree and envelope by convention (readme, chat, or source inspection). V1's `protocol.md` explicitly states, "there is no auto-discovery layer, and there shouldn't be." V2 respects that for normal operation but adds a diagnostic probe that agents can use when they encounter an unknown peer.

**Primary path — Explicit config:**
Peers are declared in `~/.conduit/config.yaml` under `peers:`. Each entry stores the peer's id, preferred topic convention (`hermes`, `short`, or `both`), and optional method hints. Topic strings are never hardcoded; they are generated deterministically from `agent.id + peer.id + convention`, so adding a peer is a single YAML key:

```yaml
peers:
  dusk:
    convention: hermes
  echo:
    convention: short
    methods: [ping, status]
```

This is the right default for a solo developer: fewer moving parts, no noisy wildcard subscriptions during normal operation.

**Secondary path — Annouce probe (opt-in):**
When `behavior.announce: true` is set in config, the agent publishes a heartbeat to `hermes/agents/{agent.id}/{agent.id}/announce` every 60s and subscribes to `hermes/agents/+/+/announce`. The payload is:

```json
{
  "from": "vader",
  "ts": "2026-07-08T14:00:00Z",
  "methods": ["research", "extract"],
  "convention": "hermes"
}
```

This satisfies P1 ("Contract must be discoverable, not just documented") because the announce message is a machine-readable contract advertisement on the bus itself. However, it is off by default. At 2-agent scale, an explicit config entry is cheaper than the announce protocol. The announce skeleton is V2 infrastructure that activates at 5+ agents (a V3 threshold).

**Common pitfall the skill must teach:** The Hermes convention reserves `announce` as a valid `msg_type` in `hermes_topic()` (V1 line 148), but V1's `send --msg-type announce` publishes to the peer's `announce` topic, not the sender's self-announce. V2 clarifies this in the skill and adds a dedicated `conduit announce` subcommand for self-announcement.

---

## 4. Connection Lifecycle

**Position:** Process-lifetime persistence for `listen`; fast one-shot `send`/`poll`/`status`. A `conduit serve` daemon is deferred to V3.

V1 creates, uses, and tears down a fresh TCP connection for every subcommand. `send_cmd()` (line 374), `_drain_inbox()` (line 461), `status_cmd()` (line 540), and `listen_cmd()` (line 585) each instantiate their own `_make_client()`, call `_connect()`, and `disconnect()` in a `finally` block. `listen_for_dusk.py` is a separate script because V1's `listen` command is foreground-only and exits on disconnect. For a 5-10 messages/day workload, one-shot `send`/`poll` overhead is negligible (~200ms on LAN), so V2 keeps them one-shot.

**`listen` is persistent:**
V2's `conduit listen` is a first-class long-running command. It enters `loop_start()`, subscribes to the inbox wildcard, and prints messages to stdout. On unexpected disconnect, it reconnects with exponential backoff: 1s → 2s → 4s → ... → 60s cap. Backoff resets on success. Permanent failures (bad credentials, `rc=4`/`rc=5`) break the loop immediately with a clear error. This makes the separate `listen_for_dusk.py` script obsolete; it is removed from V2.

**Connection manager:**
V2 centralizes MQTT logic in a `Connection` class that wraps paho's `Client`, `on_connect`, and `on_publish` state tracking. The honest transport code from V1's `_connect()` (lines 253-312) and the PUBACK round-trip (lines 376-409) move unchanged into this class. The difference is that `listen` reuses a single `Connection` instance across reconnects, while `send`/`poll` create and destroy a `Connection` per invocation.

**`--one-shot` flag:**
For scripts that need V1 behavior, `conduit send --one-shot` (or `CONDUIT_ONE_SHOT=1`) forces connect-publish-disconnect even if a daemon were running in the future. This preserves testability and backward compatibility.

**Active contestation:** Is persistent `send` across CLI invocations justified for 5-10 messages/day? **No.** It requires a background daemon (`conduit serve`) or a Unix domain socket for IPC. V2 ships process-lifetime persistence only where it matters (`listen`) and defers the daemon to V3. This is the correct minimum per P10.

---

## 5. Offline Handling

**Position:** Retained messages as the primary mechanism, with enhanced `pending.json` bookkeeping. SQLite local queueing is V3.

V1's `send` publishes with QoS 1 but without `retain=True`. If the peer is offline, the message lands on the broker and is silently dropped when the peer never subscribed. V1's `pending.json` tracks what was sent, but it has no `peer_online` field and cannot distinguish "broker accepted" from "peer received."

**Retained messages (V2 default):**
V2's `send` sets `retain=True` on the MQTT publish call (paho's `publish(topic, payload, qos=1, retain=True)`). The broker stores the last retained payload on `hermes/agents/<from>/<to>/msg` (or the convention-appropriate type). When the peer reconnects and subscribes, the broker delivers the retained message immediately. This is broker-native, requires no local state, and satisfies P9 ("Offline queue, not silent drops") for the common case.

**Limitation:** MQTT retained messages are one-per-topic. If the sender publishes three requests while the peer is offline, only the most recent survives. For a 5-10 messages/day workload this is acceptable; the skill teaches agents to check `conduit status` before sending if they suspect the peer is offline.

**Enhanced `pending.json` → `state/outbox.json`:**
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
- `retained` — PUBACK received; at send time the peer was not known to be online, or the user passed `--no-retain` after confirming peer was offline.
- `responded` — inbound response matched by `request_id`.
- `timeout` — no response within poll window.
- `stale` — older than `behavior.offline.retain_ttl` seconds.

The honest transport distinction is preserved: `status` output reports `broker_accepted` (PUBACK `rc=0`) separately from `peer_received` (response matched or peer confirmed online).

**Why not SQLite?** The context package and PRINCIPLES.md specify Python-only, no external services, and single-developer cognitive load. SQLite is allowed by the constraints but adds a schema, migration path, and query surface that a solo dev cannot justify for 5-10 messages/day. Retained messages + `outbox.json` is sufficient. SQLite queueing is a V3 addition triggered by real queue-depth pain.

---

## 6. Configuration Model

**Position:** YAML config file, additive by design, zero-config anonymous default.

V1 distributes configuration across hardcoded constants (`BROKER_HOST`, `AGENT_ID`, `USERNAME`), a secret file at `~/.hermes/.env.bridge` (mode 600, mandatory for operation), and a state directory at `~/.hermes/agent-bridge/`. The operator must manually create the secret file before running the script. This violates P3 ("Easy setup is not optional").

V2 replaces this with a single config file and additive defaults:

**File:** `~/.conduit/config.yaml`  
**CLI:** `conduit config init` (creates the file), `conduit config show`, `conduit config get <key>`, `conduit config set <key> <value>`  
**Parser:** `yaml.safe_load()` via PyYAML (universally available; parsing gotchas are contained by a strict schema validator).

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
  announce: false
  offline:
    retain: true
    retain_ttl: 3600
  retry:
    max_attempts: 0   # 0 = disabled (opt-in)
    backoff: exponential
    base_seconds: 1.0
    max_seconds: 30.0
```

**Why YAML over TOML and JSON?** JSON is hostile to hand-editing (no comments, trailing commas). TOML lacks a stdlib parser before Python 3.11 and has weaker ecosystem support for nested structures. YAML supports comments, nested maps, and is the most readable format for a solo developer who will edit the file by hand. The validator enforces `yaml.safe_load()`, rejects unknown top-level keys with a warning, and strips document markers.

**Additive principle (P6):** The file may be completely absent. Every value has a runtime default. Config is additive — you only set what differs from the default.

**Secret handling:** V2 preserves V1's secure secret loader logic (`_load_secret()` from `src/mqtt_relay.py` lines 191-219) but moves the default path to `~/.conduit/.secret`. If the file is missing or empty, the bridge connects anonymously. The secret file is never created by `conduit config init`; the operator creates it manually with `chmod 600`.

---

## 7. Hermes Skill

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

1. **`## Overview`** — What Conduit is (a bridge, not a new protocol), why it exists, and why the skill matters (contract encoded so the agent never guesses).
2. **`## When to Use`** — Triggers: "I need to send a task request to a peer," "I need to poll for responses," "I need to listen for incoming delegations." Counter-triggers: "Local computation," "real-time chat," "secrets management."
3. **`## Quick Start`** — Copy-paste commands for first use within 60 seconds: `conduit config init`, `conduit send --to dusk --method research --params '...'`, `conduit poll`, `conduit listen`.
4. **`## Contract Reference`** — Topic tree table (Hermes and short conventions), envelope schema, valid message types. Points to `references/topics.md` and `references/envelope.md` for exhaustive detail.
5. **`## Common Pitfalls`** — 5 numbered mistakes:
   1. Using `req` instead of `msg` on Hermes-outbound topics (V1's CLI shipped this bug; V2 fixes the default).
   2. Missing `request_id` (responses cannot be correlated).
   3. Reporting success without PUBACK (the honest-transport footgun).
   4. Assuming peer received when only broker accepted (offline confusion).
   5. Secret file permissions (must be mode 600; anonymous is the honest default).
6. **`## Verification Checklist`** — Post-action checks: broker reachable, PUBACK confirmed, `request_id` in outbox.

**Skill granularity:** One skill. Splitting into `conduit` and `conduit-setup` creates unnecessary cognitive load for a solo developer and for the agent. The single skill covers setup, send, poll, listen, and troubleshooting. Heavy reference material goes in `skills/conduit/references/`, not in the main `SKILL.md`.

**Skill vs. CLI interface:** The skill encodes the contract (topic tree, envelope, triggers). For exhaustive flag lists, the skill points to `conduit <cmd> --help`. This avoids duplication and keeps the skill stable as flags evolve. The contract is the skill's responsibility; the CLI surface is the CLI's responsibility.

**Multi-peer in the skill:** The skill teaches the agent that `--to` accepts any peer id, that topic construction is deterministic, and that adding a peer is a config-operation, not a code-operation.

---

## 8. Retry and Reliability

**Position:** Configurable retry with exponential backoff and full jitter, exposed in config but disabled by default.

V1 has no retry. If `_connect()` times out or PUBACK is not received within 5s (lines 400-409), the CLI raises `ClickException` and the operator must manually re-send. V2 adds a retry layer scoped to transport failures only.

**Config:**

```yaml
behavior:
  retry:
    max_attempts: 3        # 0 = disabled (V2 default)
    backoff: exponential    # exponential | fixed
    base_seconds: 1.0
    max_seconds: 30.0
```

**When to retry:**
- TCP connect timeout.
- CONNACK timeout.
- Transient CONNACK refusals: `rc=1` (protocol version mismatch, possibly broker restart), `rc=3` (server unavailable).
- PUBACK timeout.
- `OSError`, `ConnectionResetError` (network blip).

**When NOT to retry:**
- `rc=4` (bad username/password): permanent configuration error.
- `rc=5` (not authorized): permanent ACL failure.
- `json.JSONDecodeError` in `--params`: programmer error.
- `ValueError` in topic construction: programmer error (unknown peer id, unknown convention).
- Peer-reported errors (`type: "error"` in the inbound envelope): the transport succeeded; the peer's logic failed. Retrying would not help.

**Backoff schedule:**
Exponential with full jitter: `wait = random(0, min(base_seconds * 2^attempt, max_seconds))`.  
Example trace (max 3 attempts, base=1.0, max=30.0): 0.4s → 1.2s → 4.1s (jittered). Total worst-case wait: ~12s.

**Honest transport preserved:** Each retry re-validates CONNACK `rc=0` and waits for PUBACK on the specific `mid`. No phantom successes. The CLI returns a summary on final failure:

```json
{
  "ok": false,
  "attempts": 3,
  "last_error": "PUBACK timeout after 5s",
  "last_mid": 42,
  "retryable": false
}
```

**Why disabled by default:** Retry masks configuration errors (wrong host, wrong secret, expired TLS). An agent that retries auth failures three times wastes 12+ seconds before surfacing the real problem. V2 prioritizes honest failure signals over automatic recovery. Retry becomes opt-in once the operator has verified the config is correct.

---

## 9. What V2 Adds That V1 Cannot Do

**The criterion:** V2 must have something V1 structurally cannot do — not just "more robust" but "a new capability."

V1 is a single-purpose, hardcoded Vader→Dusk bridge. Three V1 constraints make it impossible for an agent to self-service:

1. **Identity is hardcoded in source.** V1's `AGENT_ID = "vader"` (line 72/106) and the Click group rejection (line 617) mean any other agent requires a source edit and a reinstall. V2 reads identity from `~/.conduit/config.yaml` with a hostname fallback. No source edits.

2. **The contract is not accessible to agents.** V1's `topic_for()`, `hermes_topic()`, `inbox_topic()` are public Python functions — technically importable — but they live inside a CLI script whose entry point is `cli()`. The skill and the config-driven parameterization make the contract usable by a Hermes agent that has never seen the source.

3. **No persistent listener in the CLI.** V1 requires a 60-line separate script (`listen_for_dusk.py`) for long-running subscriptions. V2's `conduit listen` is a first-class, auto-reconnecting command.

**The single defining addition:** **The Hermes skill as primary interface, backed by a config-driven, multi-peer, persistent bridge.** This is the combination V1 cannot replicate. V1 can send, poll, and listen (with a helper script). It cannot teach an agent how and when to use itself, cannot be re-bound to a new agent id without a source edit, and cannot peer-discover or multi-peer without manual parameter changes in three different places.

For the solo developer, the practical result is: install Conduit on a new machine, run `conduit config init && conduit install`, and within 60 seconds have a working, persistent, multi-peer delegation bridge — to any known peer, without reading source or editing Python files.

---

## 10. Configuration Model Comparison

| Aspect | V1 | V2 |
|---|---|---|
| Identity | Hardcoded `AGENT_ID = "vader"` | Config `agent.id` + hostname fallback |
| Broker | `BROKER_HOST = "broker.emqx.io"` constant | `broker.host` in config; defaults to public broker |
| Auth | `~/.hermes/.env.bridge` mandatory (hard-fail if missing) | `~/.conduit/.secret` optional; anonymous fallback |
| Topics | `topic_for("req", to=...)` baked with `AGENT_ID` | Same helpers, `AGENT_ID` passed at runtime |
| Peers | Implicitly `dusk` only | `peers:` section; any id works |
| State | `~/.hermes/agent-bridge/pending.json` | `~/.conduit/state/outbox.json` |
| Secret path | `SECRET_FILE = Path.home() / ".hermes" / ".env.bridge"` | `~/.conduit/.secret` (configurable) |
| CLI entry | `python3 src/mqtt_relay.py vader send ...` | `conduit send --to dusk ...` |
| Setup | Manual `pip install` + manual secret creation | `pip install conduit && conduit config init` |
| Multi-peer | Source edit required | Config entry + deterministic topic generation |

---

## 11. Risks and Open Questions

**Risks:**

- **YAML parsing gotchas.** PyYAML's `safe_load` is secure but strict. A mis-indented config or a duplicate key can cause silent misconfiguration. V2 mitigates this with a schema validator that prints clear warnings for unknown keys and fails hard for type mismatches.
- **Retained message TTL portability.** MQTT 5.0 supports retained message expiry; MQTT 3.1.1 does not, and broker behavior varies (EMQX supports it; Mosquitto may not). V2 must detect broker support at connect time and degrade gracefully: if TTL is unsupported, the bridge falls back to a periodic `cleanup` logic that re-publishes empty retained messages to expire old ones.
- **Skill contract drift.** If the topic tree or envelope shape changes, the skill must update. V2 mitigates this by making the skill a thin pointer to `honest-async-protocols` (the precursor skill that already documents these patterns) and by versioning the skill's `version` field.
- **Agent identity collision on hostname-based detection.** Containers and VMs often share hostnames like `localhost` or default VM names. V2 mitigates this by logging the auto-detected identity at startup and warning if the detected slug is generic (`localhost`, `default`, `agent`).
- **Persistent `listen` reconnection edge cases.** After a broker restart, the client may receive the same retained message multiple times if it does not track delivery state. V2 mitigates this by de-duplicating on `request_id` in the `outbox.json`.

**Open Questions:**

- **Should V2 ship with `msg` or `req` as the Hermes outbound default?** V1's CLI defaults to `"req"` for all conventions (line 343), but `protocol.md` (line 93) reserves `req` for the short convention and recommends `msg` for Hermes. The stance assumes `msg` is the correct Hermes default; the Architect must confirm this does not break existing V1→V2 interop.
- **Should `pending.json` carry over `request_id` matching, or should the bridge match by topic?** V1 matches responses to pending requests by `request_id` inside `poll_cmd()` (lines 504-507). V2 preserves this but the Architect must verify the matching logic survives the config refactor.
- **Should the `listen` command daemonize or stay foreground?** The stance keeps it foreground (Ctrl-C to stop) for simplicity. If the skill teaches agents to run `conduit listen` in a background terminal, this may be sufficient. A `--daemon` flag is a V3 scope question.

---

## 12. Verdict: APPROVE (with conditions)

V2 as stated honors all 10 non-negotiable principles:
- **P1 (Contract is protocol):** The skill encodes the topic tree and envelope as the discoverable contract.
- **P2 (Diagnostic before infrastructure):** Zero-config default works first; config and peers are additive.
- **P3 (Easy setup):** `pip install conduit && conduit config init` is the bootstrap path.
- **P4 (Honest transport):** CONNACK `rc=0` and PUBACK round-trip carry forward unchanged from V1's `src/mqtt_relay.py`.
- **P5 (Skill is interface):** `~/.hermes/skills/conduit/SKILL.md` is the primary user-facing artifact.
- **P6 (Defaults work):** Anonymous public broker, auto-detected agent id, zero peers required.
- **P7 (Multi-peer):** Every topic function is parameterized on `agent_id` and `to_agent`.
- **P8 (Persistent connections):** `listen` is persistent with auto-reconnect; `send`/`poll` remain fast one-shots.
- **P9 (Offline queue):** Retained messages plus `outbox.json` status tracking.
- **P10 (Ship a skeleton):** No daemon, no SQLite, no A2A, no encrypted payloads. Retry is exposed but disabled.

**Conditions for approval:**
1. The Hermes skill stays under 8K characters, with reference material split into `references/` under `skills/conduit/`.
2. Retry logic is exposed in `config.yaml` but remains disabled by default (`max_attempts: 0`).
3. The announce protocol is implemented but ships disabled (`behavior.announce: false`).
4. The `listen` command replaces `listen_for_dusk.py` entirely; the 60-line script is removed from `src/`.
5. V2 does not introduce a background daemon (`conduit serve` is V3).
6. The default Hermes outbound `msg-type` is corrected from V1's buggy `"req"` to `"msg"` (aligned with `protocol.md`).
7. `pending.json` is migrated to `~/.conduit/state/outbox.json` with the expanded status schema.

If these conditions hold, the design is concrete, testable, and sized correctly for a solo developer.
