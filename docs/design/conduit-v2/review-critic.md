# Conduit V2 — Critic Review

**Date:** 2026-07-08  
**Reviewer:** Critic (subagent, ralplan consensus loop)  
**Artifacts reviewed:** Planner stance (3,548w), Architect review (2,600w), PRINCIPLES.md, context.md, V1 source (629 lines), protocol.md, honest-transport.md  
**Verdict:** APPROVE_WITH_PROVISO

---

## 1. Framing Verdict — The META Question

The decomposition is correct. V2 should not be smaller. The seven sub-dimensions the Planner chose — agent identity, peer discovery, connection lifecycle, offline handling, config model, Hermes skill, retry — are not arbitrary; they map directly to V1's three structural failure modes (hardcoded identity, operator-heavy setup, no agent interface). Multi-peer is **not** a separate sub-dimension; it is a cross-cutting property that emerges when identity, topic construction, and peer declaration are all parameterized. Treating it as a separate dimension would have produced a "multi-peer module" that merely stitches together the other seven — that is not a sub-dimension, that is a consequence. The config file solves a **real** problem: V1 distributes configuration across hardcoded constants, a mandatory secret file, and `pending.json`, making it impossible to rebind without source edits. The skill is core, not projected: P5 declares it the primary interface, and the context package's design question makes it a mandatory criterion. The user's hedge ("maybe a skill") was casual; the design problem requires it. One thing the Planner **over-built** is the announce protocol skeleton: shipping concrete topic formats, payload schemas, and publish frequency for a feature that remains disabled adds code mass without solving an immediate problem. Defer to V3.

---

## 2. Principle Audit

| Principle | Honored? | Notes |
|---|---|---|
| **P1 — Contract is protocol** | PARTIAL | The skill encodes the topic tree as a discoverable contract, satisfying the spirit. However, the proposed default `--msg-type` shift from `req` to `msg` is presented without verifying the peer's (Dusk's) actual subscription. This is the exact failure mode P1 was written to prevent: one token on the wrong topic, transport proven, contract broken. Condition 6 must include a `protocol_compat_check` before the default changes. |
| **P2 — Diagnostic before infrastructure** | YES | Zero-config anonymous default works first. Peers, config overrides, and announce are additive. The skill points to `honest-async-protocols` rather than duplicating it. |
| **P3 — Easy setup is not optional** | PARTIAL | `pip install conduit && conduit config init` is the stated bootstrap, but the Planner also requires `conduit install` for the skill. If `conduit install` is a separate step after `pip install`, setup is two commands, not one. The skill must be installed by `pip install` or `conduit config init` must invoke it. |
| **P4 — Honest transport** | PARTIAL | CONNACK `rc=0` and PUBACK round-trip carry forward unchanged. But the Planner never specifies `clean_session` semantics for the persistent `Connection` class. Paho's default (`clean_session=True`) destroys broker session state on disconnect, which means a broker restart silently drops the broker's offline queue. Honest transport that reports `broker_accepted` when the broker later lost the message is a P4 violation in disguise. |
| **P5 — Skill is interface** | YES | One skill under 8K chars with reference split. The skill is the primary interface; CLI is for operators. The Planner's peer-matched structure (Overview, When to Use, Quick Start, Contract Reference, Common Pitfalls, Verification Checklist) is the right shape. |
| **P6 — Defaults work** | YES | Anonymous public broker, hostname auto-detect, zero peers, zero secret. Every value has a runtime default. Config is additive. |
| **P7 — Multi-peer** | YES | Every topic function parameterizes `agent_id` and `to_agent`. Peers are YAML entries, not source edits. Adding a peer is a config operation. |
| **P8 — Persistent connections** | PARTIAL | `listen` is persistent with auto-reconnect; `send`/`poll` remain one-shot. This is the correct minimum. But the persistent `listen` introduces session semantics (clean_session, duplicate delivery on reconnect) that are not addressed, undermining the "beats one-shot" claim. |
| **P9 — Offline queue** | PARTIAL | Retained messages handle the common case. `outbox.json` tracks `sent|retained|responded|timeout|stale`. But the TTL cleanup fallback (§11 Risk) has a race condition where a cleanup cycle can wipe a legitimate retained message that arrived between cleanup and peer subscribe. This creates a silent drop masquerading as successful transport — a direct P9 violation. |
| **P10 — Ship a skeleton** | YES | No daemon, no SQLite, no A2A, no encrypted payloads. Retry is exposed but disabled. The scope is correct. |

**Unmentioned principle that should apply:** **P11 — Durability across restarts.** Neither the Planner, Architect, nor context package addresses what happens when the agent process crashes and restarts with in-flight requests in `outbox.json`. The file survives, but there is no startup-time recovery logic: no scan for `sent`/`retained` requests older than the last known run, no orphan-response handler, no identity-continuity check. P1-P10 all assume the process is immortal. It is not.

---

## 3. Silent Absence

**The design has no application-layer idempotency contract.**

MQTT QoS 1 is "at least once." V2's retry mechanism makes it "at least twice" on timeout. The Planner's retry section (§8) states that each retry waits for PUBACK on the specific `mid`, but does not address the case where the first publish succeeded, the PUBACK was lost, and the retry creates a **duplicate delivery** on the wire. The peer receives the same request twice. The Hermes convention has no idempotency key. The `request_id` is a UUID, but a manual re-invocation of `conduit send` (or a retry that the operator interprets as failure) generates a new `request_id`. The peer cannot deduplicate.

This is the silence everyone lives in: the honest transport layer proves the broker accepted the message, but "broker accepted" does not mean "peer received exactly once." When the broker restarts mid-session, it may redeliver in-flight QoS 1 messages. When `clean_session=False` (the correct setting for persistent listen, per A1), the broker buffers messages during disconnect and flushes them on reconnect — potentially delivering duplicates the sender has already marked as `responded` in `outbox.json`.

The `outbox.json` dedup in `listen` (Planner §11 Risk) only deduplicates by `request_id` for messages the **local agent sent**. It does not protect against duplicate responses arriving from the peer, nor against duplicate outbound requests arriving at the peer.

This matters because P4 (Honest transport) and P9 (Offline queue, not silent drops) both collapse if the application layer cannot distinguish "first delivery" from "second delivery." The transport is honest; the application protocol is not.

---

## 4. Concerns with Counter-Proposals

**C1 [CRITICAL]: `req` → `msg` default change is unverified interop.**  
**Counter-proposal:** Do not change the default until a `protocol_compat_check` script verifies the peer's subscription topic. The script publishes a test message to `hermes/agents/<from>/<to>/msg` and waits for a `protocol_compat` response on the result topic. If Dusk subscribes to `msg`, the default changes. If Dusk subscribes to `req`, V2 ships with `req` as the Hermes default but logs a `P1_VIOLATION` warning and teaches `msg` in the skill. Adding a per-peer `default_msg_type` in `peers:` config is the concrete alternative: `peers: dusk: { convention: hermes, default_msg_type: req }`.

**C2 [CRITICAL]: Retry duplicates requests because `request_id` regenerates on manual re-invocation.**  
**Counter-proposal:** Scope retry to the **single command invocation**. Within one `conduit send` call, all retries reuse the **same** `request_id` and the same envelope. The retry summary JSON must include `request_id`. For manual re-invocation (operator re-runs the command), document that a new `request_id` is created and the peer may receive duplicates — the operator is responsible. At the peer, add a 60-second idempotency window: if a peer receives two messages with the same `request_id`, it processes only the first and returns the cached result for the second. This is a small state dict (`{request_id: response, ts}`) in the peer's state directory.

**C3 [CRITICAL]: Persistent `listen` clean-session semantics are unspecified, causing silent offline-queue loss and duplicate delivery.**  
**Counter-proposal:** Default `clean_session=False` for `listen`, `True` for one-shot `send`/`poll`. Expose `connection.clean_session` in `config.yaml` so the operator can override. In the `Connection` class, maintain a `seen_mids` set and a `seen_request_ids` set across reconnects. In `on_message`, skip any message whose `request_id` is already in `seen_request_ids`. This handles both broker-redelivered QoS 1 messages and retained-message duplicates.

**C4 [HIGH]: Retained-message TTL autodetect + periodic cleanup is a race-condition factory.**  
**Counter-proposal:** Remove TTL autodetect from V2. Use a fixed `retain_ttl` in config with a hard-coded broker assumption: "V2 assumes your broker supports retained-message TTL (EMQX does; Mosquitto may not). If yours does not, set `retain_ttl: 0` and rely on `outbox.json` staleness." If cleanup is truly needed, gate it behind `behavior.offline.cleanup_on_startup: true` (opt-in, not automatic), and run it **once** at startup before subscribing, not periodically during operation. Document the race explicitly.

**C5 [HIGH]: Identity cascade handles empty strings and hostname collisions silently.**  
**Counter-proposal:** Define the cascade as a pure typed function in the stance:

```python
def resolve_agent_id(config_id: str | None, env_id: str | None, hostname: str) -> str:
    # Truthy-only env var: empty string is treated as unset
    env = env_id.strip() if env_id and env_id.strip() else None
    cfg = config_id.strip() if config_id and config_id.strip() else None
    host = hostname.split(".")[0].lower().strip()
    if host in {"localhost", "default", "agent"}:
        host = None
    return cfg or env or host or "agent"
```

Log the resolved identity at startup with the source (`config`, `env`, `hostname`, `fallback`). Fatal error if the resolved identity is `localhost` or `default` and peers are configured — collision risk.

**C6 [MEDIUM]: Config file corruption has no atomicity or recovery path.**  
**Counter-proposal:** Use a write-to-temp-then-rename pattern for all config and state mutations (`conduit config set`, `_save_outbox`). On startup, validate `config.yaml` with the same strict schema used at write time; if validation fails, fall back to `config.yaml.bak` (last-good copy created by the rename). The `conduit config init` command must create a `.bak` file on every successful `config set`.

**C7 [MEDIUM]: `listen_for_dusk.py` removal loses diagnostic wildcard subscriptions that operators rely on for P1 verification.**  
**Counter-proposal:** Add `conduit listen --wildcard` that subscribes to `hermes/agents/+/+` in addition to the inbox. Document it as diagnostic mode. Do not make it the default (P2: diagnostic before infrastructure, not the other way around).

**C8 [LOW]: `Connection` class thread-safety and pub-state ownership are unspecified.**  
**Counter-proposal:** State explicitly that `send` creates a short-lived `Connection` whose `pub_state` is scoped to the call via a callback factory (closure), not an instance field. For `listen`, `on_message` appends to a `threading.Queue`; the foreground loop drains the queue. No shared mutable lists across threads.

---

## 5. Architect Concern Evaluation

| Concern | Valid? | Load-bearing? | Block consensus? |
|---|---|---|---|
| **A1 — clean_session semantics** | YES | YES | YES — amend condition 4 |
| **A2 — `msg` vs `req` interop** | YES | YES | YES — amend condition 6 |
| **A3 — TTL autodetect race** | YES | PARTIAL | PARTIAL — remove autodetect, keep TTL if documented |
| **A4 — Config type contract** | YES | YES | PARTIAL — must specify before coding, but not architectural |
| **A5 — diagnostic wildcard loss** | YES | PARTIAL | NO — address with `--wildcard` flag |
| **A6 — Connection thread-safety** | YES | PARTIAL | NO for V2 (send is one-shot, listen is single-threaded); PARTIAL for future daemon |
| **A7 — YAML validator choice** | YES | NO | NO — tooling, not architecture |
| **A8 — State dir creation semantics** | YES | NO | NO — implementation detail |

**Assessment:** The Architect raised 5 concerns that are valid and load-bearing (A1-A4, A6 partial). A1 and A2 are hard blockers for Round 2 consensus — the design cannot proceed to implementation without specifying clean_session semantics and verifying interop. A3, A4, and A6 are amendment-grade: they must be resolved in the stance before coding but don't require re-architecture. A5, A7, and A8 are nice-to-have.

The Architect's claim that the Planner's line-number references are accurate is correct. The Planner's citations of V1 source lines (72, 106, 148, 191-219, 253-312, 343, 374, etc.) all resolve correctly in the source code. The one nit — citing interior lines rather than definition lines — is minor.

---

## 6. User-Settled Commitments Check

The user said: "A more robust Conduit, easier setup, maybe a skill as well."

The orchestrator escalated the skill from "maybe" to **core** without confirming with the user. The Planner accepted this escalation and built the entire stance around the skill as the primary interface (P5). The Architect reinforced it.

**Did the Planner re-open any question the user already settled?** No. The user explicitly asked for "more robust" and "easier setup." The Planner delivered both. The user did not ask for multi-peer, retry, or persistent listen — but these are principled extensions (P7, P8, P9) that follow from "more robust" and "easier setup."

**Did the Planner add scope the user didn't ask for?** Yes, two items:

1. **The announce protocol skeleton.** The user did not ask for peer discovery infrastructure. The context package's contested questions list broadcast/registry/explicit as options, and the Planner chose explicit (correct). But the announce protocol — with concrete topic format, payload schema, and 60s publish frequency — is broadcast infrastructure the user never requested. It ships disabled, but it is still concrete scope that a solo developer must understand, test, and maintain.

2. **The retry mechanism.** The user asked for "more robust." Retry is a reasonable interpretation. But the retry design (§8) includes backoff schedules, retryable/non-retryable error classification, and a retry summary JSON — this is scope that grows the codebase and the skill's Common Pitfalls section. Disabled-by-default is the right call (P10), but the feature exists.

The skill escalation is defensible: P5 makes it core regardless of the user's hedge. The announce skeleton and retry mechanism are the two scope items that should have been flagged back to the user as "Do you want this in V2, or defer to V3?"

---

## 7. Verdict: APPROVE_WITH_PROVISO

**Conditions for Round 2 consensus:**

1. **Hard requirement:** The `req` → `msg` default change (condition 6) must be gated on a `protocol_compat_check` or replaced with a per-peer `default_msg_type` config. Do not ship a default that breaks interop.

2. **Hard requirement:** The `Connection` class must specify `clean_session=False` for persistent `listen` and `True` for one-shot `send`/`poll`. Add a `seen_request_ids` dedup set in `on_message` to handle broker-redelivered duplicates.

3. **Hard requirement:** Retry must reuse the same `request_id` across all retries within a single command invocation. The retry summary JSON must surface the `request_id`. The skill must teach that manual re-invocation creates a new request.

4. **Amendment:** Remove retained-message TTL autodetect. Use fixed TTL with explicit broker-support documentation. Gate cleanup behind opt-in config, not automatic periodic execution.

5. **Amendment:** Define the Config dataclass and identity cascade as a pure typed function with explicit truthiness rules. Reject empty strings and generic hostnames (`localhost`, `default`) when peers are configured.

6. **Amendment:** Add `conduit listen --wildcard` to recover the diagnostic subscription capability lost in `listen_for_dusk.py` removal.

7. **Amendment:** Add atomic write (temp-then-rename) for `config.yaml` and `outbox.json` mutations, with `.bak` fallback on validation failure.

8. **Scope question for the user:** The announce protocol skeleton and the retry mechanism are both additive scope the user did not request. I recommend a crisp question: *"V2 as scoped includes an announce protocol skeleton (disabled by default) and a retry mechanism (also disabled by default). Do you want both in V2, or should we defer announce to V3 and keep retry as the only new robustness feature?"*

If conditions 1-7 are addressed and the user's answer to condition 8 is "both in V2," the design is buildable by a solo developer in a reasonable timeframe and is ready for implementation.
