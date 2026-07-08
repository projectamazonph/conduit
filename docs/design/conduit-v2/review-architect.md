# Architect Review — Conduit V2 Design Stance

**Date:** 2026-07-08  
**Reviewer:** Architect (subagent, ralplan consensus loop)  
**Artifact reviewed:** `/root/workspace/conduit/docs/design/conduit-v2/stance-planner.md` (3,548 words)  
**Verdict:** APPROVE_WITH_RESERVATIONS

---

## 1. Overall Assessment

The Planner's stance is structurally sound at the conceptual level: the config-driven multi-peer model, the honest-transport carry-forward, and the skill-as-primary-interface direction correctly honor all 10 non-negotiable principles. The design is scoped appropriately for a solo developer (no daemon, no SQLite, no A2A) and the identity cascade is the right shape. However, the stance has three gaps that would cause implementation drift if left unaddressed: (a) persistent-connection session semantics are unspecified, (b) the Hermes outbound default correction from `req` to `msg` is proposed without an interop safety argument, and (c) the retained-message TTL fallback introduces a subtle race condition. With targeted amendments to the seven approval conditions, the design is buildable in a solo-developer timeframe.

---

## 2. Concerns

### A1 — CRITICAL: Persistent `listen` clean-session semantics are unspecified
**What's wrong:** The Planner describes auto-reconnect with exponential backoff (§4) but never states whether the `Connection` class uses `clean_session=False` (MQTT 3.1.1) or `clean_start=False` (MQTT 5.0). In paho, the default is `clean_session=True` (or `clean_start=True` in v2 API), which means the broker discards all session state on disconnect.

**Why it matters:** If `clean_session=True` and the broker goes down, the client comes back with a clean slate. The broker's offline queue drains and any retained messages the peer was expecting to receive on reconnect are lost. If `clean_session=False`, the broker buffers messages while the client is away, but `on_publish` / `on_disconnect` callbacks may fire again for previously-acked publishes on reconnect, causing duplicate delivery. The Planner's mention of "broker restart" duplicating retained messages (§11 Risk) misses the real duplicate-delivery hazard from session persistence.

**Suggested fix:** Add a `connection.clean_session` config option (default `False` for `listen`, `True` for one-shot `send`/`poll`). The `Connection` class must track `mid` counts across reconnects and de-duplicate `on_publish` callbacks against `outbox.json` `request_id`s.

---

### A2 — HIGH: Hermes outbound default `msg` vs `req` breaks V1→V2 interop without proof
**What's wrong:** The Planner's condition 6 proposes correcting the default `--msg-type` from V1's `"req"` to `"msg"` for Hermes convention sends. V1's `send_cmd()` line 343 does default to `"req"`. `protocol.md` line 93 recommends `msg` for Hermes. The Planner assumes Dusk and other existing peers tolerate this change, but no evidence is offered.

**Why it matters:** If the peer (Dusk) subscribes to `hermes/agents/<from>/<to>/req` because that is what V1 actually sent, changing the default to `msg` silently breaks the contract. The operator gets `PUBACK ok: true` and a `pending.json` entry, but the peer never receives the message because it is on the wrong topic. This is exactly the P1 failure mode (contract is protocol).

**Suggested fix:** Before condition 6 can be approved, the Architect must verify the peer's actual subscription topic. If Dusk subscribes to `hermes/agents/vader/dusk/msg`, then the change is safe. If not, V2 should either (a) add a per-peer `default_msg_type` in config, or (b) ship with `req` as default but teach the `msg` form in the skill and log a warning when `req` is used on Hermes convention.

---

### A3 — HIGH: Retained-message TTL detection and fallback cleanup is underspecified
**What's wrong:** The Planner states: "V2 must detect broker support at connect time and degrade gracefully: if TTL is unsupported, the bridge falls back to a periodic cleanup logic that re-publishes empty retained messages to expire old ones." MQTT brokers do not advertise retained-message expiry support in CONNACK. There is no standard discovery mechanism.

**Why it matters:** Detecting support requires a probe publish at startup, which introduces a timing dependency and a test message on the wire. Worse, the "periodic cleanup" fallback has a race condition: a new legitimate send can be published between the cleanup's empty-retain and the peer's subscribe, and the cleanup will wipe it out. This creates a correct-looking transport (`ok: true`) that drops a legitimate message on the broker. It also violates P4 if the cleanup runs while the peer is genuinely online and receiving.

**Suggested fix:** Remove the TTL autodetect from V2. Use a fixed `retain_ttl` in config with a hard-coded behavior: V2 assumes the broker supports it (EMQX does; most modern brokers do). If cleanup is needed, run it only when `behavior.offline.cleanup_on_startup: true` is explicitly set, and document the race. Better yet, defer TTL handling to V3 and rely solely on `outbox.json` staleness logic.

---

### A4 — HIGH: Identity cascade and Config dataclass have no type contract
**What's wrong:** The Planner describes the cascade (§2) but provides no Python definition. There is no `@dataclass` shown, no validator named, and no rule for what "first match wins" means at the type level.

**Why it matters:** Several edge cases break silently:
- Config file exists with `agent.id: ""` (empty string). Is that a match or a miss?
- `CONDUIT_AGENT_ID=""` (unset but exported). The cascade says "environment variable" as step 2; in Python, `os.environ.get("CONDUIT_AGENT_ID")` returns `None`, not `""`, but a shell script may export it as empty.
- Hostname returns `default` or `localhost`. The Planner logs a warning but still uses it. If the operator also has `dusk` as a peer, `agent.id: localhost` creates a topic collision risk.

**Suggested fix:** Define the `Config` dataclass explicitly in the stance (or in a V2 stub) with typed fields and a `__post_init__` that slugifies and validates. The cascade function should be explicit: `agent_id = env_id or config_id or hostname_id or "agent"`, where `env_id` is truthy-only.

---

### A5 — MEDIUM: `listen_for_dusk.py` removal loses diagnostic wildcard subscriptions
**What's wrong:** `listen_for_dusk.py` (60 lines) subscribes to four topics:
1. `hermes/agents/dusk/vader/result`
2. `hermes/agents/+/vader/+`
3. `hermes/agents/+/+/result`
4. `hermes/agents/+/+`

V2's `conduit listen` subscribes only to `inbox_topic(agent, convention)`, which is `hermes/agents/{agent}/+/result` or `{agent}/+/res`. The broad wildcards in `listen_for_dusk.py` served as a diagnostic bus scanner — they let the operator see all traffic addressed to or from the agent. The Planner never addresses this gap.

**Why it matters:** In a multi-peer environment, an operator running `conduit listen` would only see responses destined for them, not announces, errors from other peers, or misdirected traffic. This makes P1 ("contract must be discoverable") harder to verify in practice.

**Suggested fix:** Add a `--wildcard` flag to `conduit listen` that subscribes to `hermes/agents/+/+` in addition to the inbox. Document that this is a diagnostic mode, not the default.

---

### A6 — MEDIUM: `Connection` class thread-safety and pub-state scope are unclear
**What's wrong:** The Planner says "V2 centralizes MQTT logic in a `Connection` class that wraps paho's `Client`, `on_connect`, and `on_publish` state tracking" (§4). In V1, each function creates its own `client`, sets its own `on_publish` closure, and waits in the same function call stack. The Planner's `Connection` class reuses a single instance across reconnects for `listen`, but `send` creates/destroys one per invocation. The Planner does not state how `pub_state` dicts flow through the class.

**Why it matters:** If `Connection` stores `pub_state` as an instance field while `on_publish` mutates it on the network thread, concurrent or sequential calls can race. In `listen`, `on_publish` is not even needed (there is no publish), but `on_message` must be thread-safe with any background cleanup logic. In `send`, the synchronous wait loop needs to see the `on_publish` mutation, but if the instance is reused before the callback fires, state can leak.

**Suggested fix:** State in the stance that `send` creates a short-lived `Connection` with a per-call `pub_state` parameterized via a context manager or callback factory, not an instance field. For `listen`, `on_message` must append to a `threading.Queue` that the foreground loop drains, rather than a bare list (which is not thread-safe).

---

### A7 — LOW: Strict YAML validation is not free
**What's wrong:** The Planner says "a strict schema validator that prints clear warnings for unknown keys and fails hard for type mismatches" (§6) but names no library. PyYAML's `safe_load` silently accepts duplicate keys (last-wins), silently ignores nothing, and will happily parse a file with unknown keys.

**Why it matters:** A solo developer must choose, integrate, and maintain a validator. If this choice slips to "we'll check it in code," the result is hand-rolled validation with edge cases (duplicate keys, type coercion, missing required fields).

**Suggested fix:** Name the validator explicitly. `pydantic.v1.BaseModel` or `pydantic.BaseModel` (v2) is the natural choice given the Config dataclass; it provides strict mode, unknown-key rejection, and type coercion in one dependency.

---

### A8 — LOW: State directory creation semantics are underspecified
**What's wrong:** The Planner relocates state to `~/.conduit/state/outbox.json` (condition 7) but doesn't state whether the CLI auto-creates the directory or whether `conduit config init` is the only touch point. V1 creates `STATE_DIR` at import time (line 82: `STATE_DIR.mkdir(parents=True, exist_ok=True)`).

**Why it matters:** Auto-creation at import time masks permission errors (e.g., `~/.conduit/` is a file, or `$HOME` is read-only). If `config init` is the creator, a typo in `config set` that triggers state write will crash with a confusing `FileNotFoundError`.

**Suggested fix:** Specify that `~/.conduit/` and `~/.conduit/state/` are created lazily on first write, with a clear error if creation fails.

---

## 3. Verification of Planner's Line-Number References

The Planner references V1 source lines to ground its claims. The references are accurate in substance; a few point to interior lines of multi-line functions rather than definition lines.

| Planner claim | V1 location | Verdict |
|---|---|---|
| `AGENT_ID = "vader"` on line 72 | `mqtt_relay.py:72` | CORRECT |
| `AGENT_ID = "vader"` again on line 106 | `mqtt_relay.py:106` | CORRECT |
| Click group raises `ClickException` on line 616 | `mqtt_relay.py:616` | CORRECT (interior line of `cli()`) |
| `valid = {..., "announce"}` on line 148 | `mqtt_relay.py:148` | CORRECT |
| `_load_secret()` on lines 191-219 | `mqtt_relay.py:191-219` | CORRECT |
| `_connect()` on lines 253-312 | `mqtt_relay.py:253-312` | CORRECT |
| `--msg-type` default `"req"` on line 343 | `mqtt_relay.py:343` | CORRECT |
| `send_cmd()` invocation on line 374 | `mqtt_relay.py:374` | CORRECT (interior line) |
| `_drain_inbox()` invoked on line 461 | `mqtt_relay.py:461` | CORRECT (interior line) |
| `status_cmd()` invoked on line 540 | `mqtt_relay.py:540` | CORRECT (interior line) |
| `listen_cmd()` invoked on line 585 | `mqtt_relay.py:585` | CORRECT (interior line) |
| `poll_cmd()` matches by `request_id` lines 504-507 | `mqtt_relay.py:504-507` | CORRECT |

All references are accurate. The only nit is that several cite the first interior line of a command or function rather than its `@click.command` / `def` line; this is minor but slightly reduces reproducibility.

---

## 4. Conditions Evaluation

| # | Condition | Evaluation | Notes |
|---|---|---|---|
| 1 | Skill under 8K chars with `references/` split | **SOUND** | The `honest-async-protocols` skill demonstrates this pattern. The Planner's 6-section outline fits comfortably within 8K characters. |
| 2 | Retry exposed in `config.yaml` but disabled by default | **SOUND** | Aligns with P4 (honest failure) and P10 (ship a skeleton). The retry scope (transport-only, not application errors) is correctly bounded. |
| 3 | Announce protocol disabled by default | **SOUND** | Matches P2 (diagnostic before infrastructure). At 2-agent scale, announce is noise. |
| 4 | `listen` replaces `listen_for_dusk.py` entirely; 60-line script removed | **NEEDS AMENDMENT** | See A5. V2's `listen` must either (a) add a `--wildcard` mode that replicates the diagnostic subscriptions, or (b) explicitly document that the wildcard scanning capability is deferred to V3. |
| 5 | No background daemon (`conduit serve` is V3) | **SOUND** | Process-lifetime persistence for `listen` is the correct minimum. |
| 6 | Default Hermes outbound `msg-type` corrected from `req` to `msg` | **NEEDS AMENDMENT** | See A2. The Architect cannot confirm interop safety until the peer's subscription is verified. The condition should require a `protocol_compat_check` script or a pinned per-peer default. |
| 7 | `pending.json` migrated to `~/.conduit/state/outbox.json` with expanded status schema | **SOUND** | The status schema (`sent|retained|responded|timeout|stale`) correctly preserves the honest-transport distinction. |

---

## 5. Adjacent Mechanism Findings

### `~/.hermes/skills/honest-async-protocols/` — DIRECT REUSE
This skill is the highest-value adjacent mechanism. It already encodes:
- The exact CONNACK/PUBACK patterns V2 plans to reuse (lines 64-97 of the skill).
- The public topic API pattern (lines 229-258) which V2's `hermes_topic()` / `inbox_topic()` parameterization is a direct extension of.
- The dual-convention multi-peer topic tree pattern (lines 321-357) which V2's `--convention` flag directly implements.
- The deliberate-lie test pattern (lines 140-150) which V2 should adopt for its `Connection` class.

**Recommendation:** V2 should not re-explain these patterns in `SKILL.md`. The Conduit skill should be a thin pointer: "All transport code in `src/conduit/connection.py` follows the patterns in `~/.hermes/skills/honest-async-protocols/SKILL.md`. Read that skill for `CONNACK rc=0`, `PUBACK` round-trip, and public topic API rules." This keeps the Conduit skill under 8K chars and avoids contract drift.

### `~/.hermes/skills/software-development/mcp-bridge/` — NOT ADJACENT
This skill solves HTTP/SSE → stdio MCP JSON-RPC proxying. It has no overlap with MQTT transport, topic construction, or agent-bridge semantics. The Planner correctly does not reference it.

### V1 source code — PARTIAL REUSE
V1's `_connect()`, `_load_secret()`, and `pending.json` logic are already correct. The Planner's plan to move them into a `Connection` class is valid. The `_make_client()` auth-priority pattern (try secret, fall back to anonymous) is also correct and should be preserved verbatim.

---

## 6. Final Verdict

**APPROVE_WITH_RESERVATIONS**

The design is concrete, correctly scoped, and honors all 10 principles at the architectural level. The planner has identified the right boundaries (skill vs CLI, persistent vs one-shot, retained vs SQLite). The seven conditions are well-intentioned and mostly sufficient. 

The reservations are:
1. Condition 4 must be amended to account for the diagnostic wildcard subscriptions lost in `listen_for_dusk.py` (A5).
2. Condition 6 must be amended to include an interop verification step before changing the Hermes outbound default (A2).
3. The stance must specify clean-session semantics for the persistent `Connection` class (A1).
4. The retained-message TTL autodetection must be simplified or removed to avoid the cleanup race (A3).
5. The `Config` dataclass and identity cascade must be given a concrete type contract before implementation begins (A4).

If the Planner adds these five amendments in Round 2, the design is buildable by a solo developer in a reasonable timeframe and is ready for Critic review.

---

## 7. Summary for Parent Agent

**What I did:** Read all seven required files (Planner's stance, V1 source x2, PRINCIPLES, context, protocol spec, honest-transport doc) plus two adjacent Hermes skills. Produced a 2,600-word architectural review with eight concrete concerns, line-number verification, condition evaluation, and an APPROVE_WITH_RESERVATIONS verdict.

**What I found:** The design is architecturally sound but has five concrete gaps: (1) missing clean-session semantics in persistent connections, (2) unverified interop risk from changing the Hermes outbound default, (3) a race condition in retained-message TTL cleanup, (4) an untyped identity cascade, and (5) a loss of diagnostic wildcards when removing `listen_for_dusk.py`. The Planner's line-number references are accurate. The `honest-async-protocols` skill is the critical adjacent mechanism that V2 must delegate to, not duplicate.

**Files created:** `/root/workspace/conduit/docs/design/conduit-v2/review-architect.md`

**Issues encountered:** None. All required files were readable and complete.
