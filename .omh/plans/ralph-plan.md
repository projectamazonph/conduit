# Conduit V2 — Ralph Execution Plan

**Source:** `docs/design/conduit-v2/stance.md` (ralplan consensus, 2 rounds)
**Date:** 2026-07-08
**Instance:** conduit-v2

---

## Task 1: Project scaffold + config model + identity + topic helpers

**Priority:** 1
**Dependencies:** none
**Files to create:**
- `pyproject.toml` — package definition, `conduit` CLI entry point
- `src/conduit/__init__.py` — package init
- `src/conduit/config.py` — Pydantic Config model, `resolve_agent_id()`, atomic read/write
- `src/conduit/topics.py` — `topic_for()`, `hermes_topic()`, `inbox_topic()`, `outbox_topic()`
- `tests/test_config.py` — config validation, init, show, get/set, doctor
- `tests/test_topics.py` — identity resolution, topic construction

**Description:**
Build the foundation. Create the Python package with a `conduit` CLI entry point via Click. Implement the Pydantic config model at `~/.conduit/config.yaml` with the schema from stance §2.6. Implement `resolve_agent_id()` as a typed pure function with the cascade: config → env → hostname → "agent" (stance §2.2). Implement the topic helpers from V1's `topic_for()`, `hermes_topic()`, `inbox_topic()`, `outbox_topic()` — but parameterized on `agent_id` instead of hardcoded `AGENT_ID`. Config writes use atomic temp-then-rename.

**Acceptance criteria:**
1. `conduit config init` creates `~/.conduit/config.yaml` with all defaults
2. `conduit config show` prints current config as YAML
3. `conduit config get broker.host` returns `broker.emqx.io`
4. `conduit config set agent.id vader` updates the config
5. `conduit doctor` validates config and reports OK or lists errors
6. `resolve_agent_id(config_id=None, env_id=None, hostname="vader-phone")` returns `"vader-phone"`
7. `resolve_agent_id(config_id="vader", env_id=None, hostname="localhost")` returns `"vader"` (config wins)
8. `resolve_agent_id(config_id=None, env_id=None, hostname="localhost")` returns `"agent"` (generic rejected)
9. `hermes_topic("vader", "dusk", "msg")` returns `"hermes/agents/vader/dusk/msg"`
10. `inbox_topic("vader", "hermes")` returns `"hermes/agents/vader/+/result"`
11. All config writes are atomic (write to .tmp, then rename)
12. Pydantic rejects unknown top-level keys with clear error messages
13. All tests in `tests/test_config.py` and `tests/test_topics.py` pass

**DO NOT modify:** `src/mqtt_relay.py`, `src/listen_for_dusk.py` (V1 reference, read-only)

---

## Task 2: Connection class + honest transport

**Priority:** 2
**Dependencies:** Task 1
**Files to create:**
- `src/conduit/connection.py` — Connection class wrapping paho
- `tests/test_connection.py` — connection lifecycle, PUBACK, clean_session

**Description:**
Implement the `Connection` class that centralizes MQTT logic. Wraps paho's `Client` with honest transport: `_connect()` blocks on CONNACK rc=0 (from V1 lines 253-312), `publish_and_wait()` blocks on PUBACK round-trip (from V1 lines 376-409). Clean-session semantics: `clean_session=False` for persistent listen, `clean_session=True` for one-shot send/poll (stance §2.4). Thread safety: `pub_state` scoped via callback factory closure for send, `threading.Queue` for listen's `on_message`. Auto-reconnect with exponential backoff for listen mode. Dedup via `seen_mids` and `seen_request_ids` across reconnects.

**Acceptance criteria:**
1. `Connection(broker="broker.emqx.io", port=1883).connect()` blocks until CONNACK rc=0
2. `conn.publish(topic, payload, qos=1)` returns mid after PUBACK round-trip
3. `conn.publish(topic, payload, qos=1)` raises RuntimeError if no PUBACK within 5s
4. Persistent connection uses `clean_session=False`
5. One-shot connection uses `clean_session=True`
6. `conn.listen(inbox_topic, callback)` subscribes and calls callback on messages
7. `conn.listen` auto-reconnects on disconnect with exponential backoff (1s → 2s → 4s → 60s cap)
8. `conn.listen` deduplicates messages via `seen_request_ids`
9. `conn.disconnect()` cleanly closes the connection
10. Thread safety: no shared mutable state between publish and listen callbacks
11. All tests in `tests/test_connection.py` pass

**DO NOT modify:** `src/conduit/config.py`, `src/conduit/topics.py` (import only)

---

## Task 3: Send + Poll + Listen + Status commands

**Priority:** 3
**Dependencies:** Task 1, Task 2
**Files to create:**
- `src/conduit/commands.py` — Click command implementations
- `src/conduit/outbox.py` — outbox.json management (atomic writes, status tracking, idempotency)
- `tests/test_commands.py` — end-to-end CLI tests
- `tests/test_outbox.py` — outbox CRUD, idempotency, atomicity

**Description:**
Implement the four CLI commands and the outbox state manager. `conduit send --to <peer> --method <method> --params <json>` publishes to the peer's topic with retained messages, tracks in outbox.json, includes protocol compat check on first send to new peer (stance §2.8). `conduit poll --window N --convention <c>` drains inbox for N seconds, matches responses by request_id. `conduit listen --wildcard` enters persistent loop with auto-reconnect, prints messages to stdout. `conduit status` shows broker reachability, pending requests, agent identity. Outbox uses atomic writes, tracks status (sent/retained/responded/timeout/stale), deduplicates by request_id.

**Acceptance criteria:**
1. `conduit send --to dusk --method research --params '{"query":"test"}'` publishes to `hermes/agents/<agent>/dusk/msg`
2. Send output includes `ok: true`, `request_id`, `topics`, `broker`
3. Send with `--convention short` publishes to `<agent>/dusk/req`
4. Send stores request in `~/.conduit/state/outbox.json` with status "sent"
5. `conduit poll --window 3` subscribes to inbox and prints any received responses
6. `conduit poll` matches responses to pending requests by request_id
7. `conduit listen` stays running until Ctrl-C, prints messages as they arrive
8. `conduit listen --wildcard` additionally subscribes to `hermes/agents/+/+`
9. `conduit status` shows broker, agent_id, pending count, secret status
10. Outbox writes are atomic (temp-then-rename)
11. Outbox deduplicates by request_id
12. Retry logic works when `retry.max_attempts > 0` in config
13. Retry reuses the same request_id across attempts
14. `conduit send` with `--no-retain` disables retained messages
15. All tests in `tests/test_commands.py` and `tests/test_outbox.py` pass

**DO NOT modify:** `src/conduit/connection.py`, `src/conduit/config.py`, `src/conduit/topics.py` (import only)

---

## Task 4: Hermes skill

**Priority:** 4
**Dependencies:** none (documentation only)
**Files to create:**
- `~/.hermes/skills/conduit/SKILL.md` — main skill (<8K chars)
- `~/.hermes/skills/conduit/references/topics.md` — topic tree reference
- `~/.hermes/skills/conduit/references/envelope.md` — envelope schema reference

**Description:**
Create the Hermes skill that teaches agents when/how to use Conduit. Follow `hermes-agent-skill-authoring` conventions: frontmatter with name/description/version/author/license/metadata, peer-matched structure (Overview → When to Use → Quick Start → Contract Reference → Common Pitfalls → Verification Checklist). Main SKILL.md under 8K chars. Heavy reference material in `references/`. The skill encodes the topic tree, envelope schema, valid message types, common pitfalls (including idempotency and protocol_compat_check), and the verification checklist. Reference `honest-async-protocols` as a related skill.

**Acceptance criteria:**
1. `~/.hermes/skills/conduit/SKILL.md` exists
2. Frontmatter has `name: conduit`, `description` starting with "Use when", `version`, `author`, `license`, `metadata.hermes.tags`
3. SKILL.md is under 8,192 characters (8K limit)
4. SKILL.md has sections: Overview, When to Use, Quick Start, Contract Reference, Common Pitfalls, Verification Checklist
5. `references/topics.md` contains the full topic tree table
6. `references/envelope.md` contains the request and response envelope schemas
7. Common Pitfalls includes at least 6 numbered items (idempotency, compat check, clean_session, retry scope, atomic writes, config validation)
8. Quick Start section has copy-paste commands for first use
9. Skill references `honest-async-protocols` in `related_skills`

**DO NOT modify:** `src/conduit/*`, `src/mqtt_relay.py`

---

## Task 5: Cleanup + docs + README update

**Priority:** 5
**Dependencies:** Task 1, Task 2, Task 3
**Files to modify:**
- `README.md` — update for V2 (setup, usage, config)
- `CHANGELOG.md` — add V2 entry
- `docs/protocol.md` — update for V2 contract
- `examples/README.md` — update examples for V2 CLI

**Files to remove:**
- `src/listen_for_dusk.py` — replaced by `conduit listen`
- `src/update_secret.sh` — replaced by `conduit config` + `~/.conduit/.secret`
- `src/rotate_secret.sh` — replaced by `conduit config` + manual secret

**Description:**
Clean up V1 artifacts that V2 replaces. Remove `listen_for_dusk.py` (replaced by `conduit listen`), `update_secret.sh` and `rotate_secret.sh` (replaced by config-driven secret at `~/.conduit/.secret`). Update README for V2 setup flow (`pip install conduit && conduit config init`). Update CHANGELOG with V2 changes. Update protocol.md for V2 contract (hermes convention as default, msg-type default). Update examples for V2 CLI syntax.

**Acceptance criteria:**
1. `src/listen_for_dusk.py` does not exist
2. `src/update_secret.sh` does not exist
3. `src/rotate_secret.sh` does not exist
4. `README.md` describes V2 setup: `pip install conduit && conduit config init`
5. `README.md` shows V2 CLI examples (`conduit send --to dusk ...`)
6. `CHANGELOG.md` has a V2 entry with key changes
7. `docs/protocol.md` reflects V2 contract (hermes default, msg-type)
8. `examples/README.md` uses V2 CLI syntax
9. `src/mqtt_relay.py` is preserved as V1 reference (not removed)

**DO NOT modify:** `src/conduit/*` (implementation is done)

---

## Task 6: End-to-end integration test

**Priority:** 6
**Dependencies:** Task 1, Task 2, Task 3, Task 4
**Files to create:**
- `tests/test_integration.py` — full pipeline test against EMQX public broker

**Description:**
Write an end-to-end integration test that exercises the full Conduit V2 pipeline against the live EMQX public broker. The test: (1) creates a temp config, (2) resolves agent identity, (3) connects to broker, (4) sends a message to a test topic, (5) subscribes and receives it, (6) verifies outbox tracking, (7) cleans up. This is the "someone can actually use this tonight" test from the architect's gate.

**Acceptance criteria:**
1. Test creates a temp config with `agent.id: test-agent`, `broker.host: broker.emqx.io`
2. Test resolves agent identity to "test-agent"
3. Test connects to EMQX and gets CONNACK rc=0
4. Test publishes to `hermes/agents/test-agent/test-echo/msg` with QoS 1
5. Test receives the published message (round-trip)
6. Test verifies outbox.json was written with correct status
7. Test cleans up temp config and state
8. Test does NOT require any secret file (anonymous connection)
9. All tests in `tests/test_integration.py` pass
10. Full test suite (`pytest tests/`) passes with 0 failures

**DO NOT modify:** `src/conduit/*` (read-only; test against the implementation)
