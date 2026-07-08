# Architect Review — Conduit V2 Design Stance (Round 2)

**Date:** 2026-07-08  
**Reviewer:** Architect (subagent, ralplan consensus loop)  
**Artifact reviewed:** `stance-planner-v2.md`  
**Verdict:** APPROVE

---

## 1. CRITICAL / HIGH Concern Re-evaluation

### A1 — CRITICAL: Persistent `listen` clean-session semantics
**Was it addressed?** YES.  
The stance now explicitly states `clean_session=False` for `listen` and `clean_session=True` for `send`/`poll` (Section 2.4, config schema). The `Connection` class tracks `seen_mids` and `seen_request_ids` across reconnects and de-duplicates `on_message`. Both MQTT 3.1.1 (`clean_session`) and 5.0 (`clean_start`) terminology is used correctly.  
**Is the fix architecturally sound?** YES. The persistent/one-shot split is the right boundary. Dedup state scoped to the `Connection` instance is testable and does not leak across invocations.  
**New issues introduced?** None. The residual risk (some cloud brokers silently ignore persistent-session flags) is documented in Section 4 with a mitigation (detect at connect time and warn).

### A2 — HIGH: Hermes outbound default `msg` vs `req` interop risk
**Was it addressed?** YES.  
The `req`→`msg` default change is now gated on a `protocol_compat_check`. Before committing to `msg`, V2 publishes a probe to `hermes/agents/<from>/<to>/msg` and waits for a `protocol_compat` response. If the peer does not confirm, V2 falls back to a per-peer `default_msg_type` config (Section 2.3, 2.8).  
**Is the fix architecturally sound?** YES. It converts an assumed interop into a verified contract with a safe fallback. The per-peer override is additive and does not disrupt existing peers.  
**New issues introduced?** A timing/false-negative risk exists if the peer is offline during the check, but this is documented in Section 4 and is a safe fallback (legacy `req`).

### A3 — HIGH: Retained-message TTL race condition
**Was it addressed?** YES.  
TTL autodetect is removed. V2 uses a fixed `retain_ttl` in config with an explicit broker-support assumption. Cleanup is gated behind `behavior.offline.cleanup_on_startup: true` and runs exactly once at startup, before subscribing (Section 2.5).  
**Is the fix architecturally sound?** YES. Fixed TTL with documented assumptions is simpler and safer than speculative autodetect. Startup-only cleanup eliminates the periodic race.  
**New issues introduced?** None beyond the documented assumption that the broker supports retained-message TTL.

---

## 2. Quick Checks

### clean_session=False for listen / True for send/poll (paho v2)
**Correct.** In paho v2, `clean_start=False` (MQTT 5) preserves session state across disconnects for the persistent listener; `clean_start=True` is appropriate for one-shot commands that have no state to preserve. The stance covers both protocol versions.

### protocol_compat_check verifies peer subscription before changing msg-type?
**Yes.** Section 2.8 describes a probe-and-response handshake: V2 publishes a probe to the new default topic and waits for an explicit `protocol_compat` response. If the peer does not confirm, fallback to per-peer `default_msg_type` is automatic.

### Retained-message TTL simplification sound?
**Yes.** Fixed interval + explicit broker assumption + startup-only cleanup is sound. It removes the autodetect race and the periodic cleanup hazard with no loss of correctness for the target workload (5–10 messages/day).

---

## 3. Additional CRITICAL/HIGH Concern Status

| ID | Severity | Status |
|----|----------|--------|
| A4 | HIGH | ADDRESSED — Typed `resolve_agent_id()` with truthy-only rules and fatal error on generic hostname collision (Section 2.2). |
| A5 | MEDIUM | ADDRESSED — `conduit listen --wildcard` restores diagnostic subscriptions (Section 2.4, condition 4). |
| A6 | MEDIUM | ADDRESSED — `send` uses callback-factory closure for `pub_state`; `listen` uses `threading.Queue` (Section 2.4). |
| A7 | LOW | ADDRESSED — Pydantic named explicitly in strict mode (Section 2.6, A7). |
| A8 | LOW | ADDRESSED — Lazy directory creation with clear error on failure (Section 2.6, A8). |

All eight concerns (A1–A8) are addressed. The Critic's counter-proposals (C1–C8) and principle gaps (P1, P4, P8, P9) are also addressed.

---

## 4. Residual Risks

The stance reserves Section 4 for open questions and risks. None are showstoppers:
- `protocol_compat_check` may false-negative if the peer is offline; safe fallback applies.
- `clean_session=False` with broker restart may trigger duplicate delivery; `seen_request_ids` and the peer's 60-second idempotency window mitigate this.
- Retry (now included per user decision, disabled by default) could mask credential errors; the skill must warn against enabling it before `conduit doctor` reports clean.

---

## 5. Final Verdict

**APPROVE**

All Round 1 CRITICAL and HIGH concerns are closed with architecturally sound fixes. No new critical issues are introduced. The design remains concrete, testable, and scoped appropriately for a solo developer. The approval conditions from Round 1 are met or overtaken by the revision.
