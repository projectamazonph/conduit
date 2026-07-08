# Conduit V2 — Ralplan Consensus Summary

**Instance:** conduit-v2
**Date:** 2026-07-08
**Rounds:** 2
**Final verdict:** APPROVE (APPROVE + APPROVE_WITH_PROVISO, provisos folded)

## Round 1 verdicts
- Planner: APPROVE (7 conditions)
- Architect: APPROVE_WITH_RESERVATIONS (8 concerns: A1-A8)
- Critic: APPROVE_WITH_PROVISO (8 counter-proposals: C1-C8, principle audit, silent absence)

## Round 2 verdicts
- Planner: Revised stance (all feedback addressed, announce removed per user decision)
- Architect: APPROVE (all CRITICAL/HIGH concerns addressed)
- Critic: APPROVE_WITH_PROVISO (3 provisos: response map relabeling, protocol_compat_check contract, skill verification docs)

## What the Critic caught that mattered
1. **Silent absence: idempotency.** MQTT QoS 1 is "at least once." V2 retry makes it "at least twice." Added request_id dedup in outbox.json + 60s peer-side caching window.
2. **P1 violation: msg-type default change.** Changing `req` → `msg` without verifying peer subscription would break Dusk. Added `protocol_compat_check` that probes peer before committing.
3. **P4/P8 violation: clean_session unspecified.** Persistent listen with clean_session=True loses offline messages. Specified `clean_session=False` for listen, `True` for send/poll.
4. **P9 violation: TTL race condition.** Periodic cleanup could wipe legitimate retained messages. Removed TTL autodetect; fixed interval, startup-only cleanup.

## User decisions folded
- Announce protocol: DEFERRED to V3
- Retry: INCLUDED in V2, disabled by default

## Key design positions
1. Config: YAML at ~/.conduit/config.yaml, additive, zero-config default
2. Identity: typed cascade (config → env → hostname → "agent"), never hardcoded
3. Connection: persistent listen (auto-reconnect, clean_session=False), one-shot send/poll
4. Offline: retained messages + outbox.json + idempotency
5. Skill: one skill, <8K chars, references/ for detail
6. Retry: exponential backoff, disabled by default, single-invocation scope
7. Contract: hermes/agents/<from>/<to>/<type>, verified by protocol_compat_check

## Files
- Context: docs/design/conduit-v2/context.md
- Round 1: stance-planner.md, review-architect.md, review-critic.md
- Round 2: stance-planner-v2.md, review-architect-v2.md, review-critic-v2.md
- Canonical: stance.md
- This summary: .omh/plans/ralplan-conduit-v2.md
