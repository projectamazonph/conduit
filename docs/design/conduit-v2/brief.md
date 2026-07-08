# Conduit V2 — Brief (Decisions-First)

**For:** Ryan
**From:** Vader (orchestrator)
**Date:** 2026-07-08
**Status:** Consensus reached. Ready for your judgment.

---

## Decisions you need to make

### 1. Approve the V2 scope

The ralplan loop produced a consensus design. The scope:

- **Config file** (`~/.conduit/config.yaml`) replaces hardcoded constants. Zero-config default works without the file.
- **Persistent `listen`** with auto-reconnect replaces the separate `listen_for_dusk.py` script.
- **Hermes skill** (`~/.hermes/skills/conduit/SKILL.md`) is the primary agent interface.
- **Retry** (disabled by default) with exponential backoff, single-invocation scope.
- **Idempotency** via `request_id` dedup in outbox.json.
- **`protocol_compat_check`** verifies peer subscription before changing the outbound msg-type default.
- **Multi-peer** support via config — any agent id works, not just Vader↔Dusk.

**Not in V2:** Announce protocol (deferred to V3), SQLite queues, encrypted payloads, background daemon, A2A compliance.

**My take:** This is the right scope. The V2 design addresses every failure mode from this session (wrong topic, secret theatre, hardcoded identity, no skill). The 10 principles are all honored. The Architect and Critic both APPROVED.

### 2. Confirm the msg-type default change

V1 publishes to `hermes/agents/vader/dusk/req` by default. V2 changes this to `hermes/agents/vader/dusk/msg` (matching Dusk's actual subscription). A `protocol_compat_check` verifies the peer supports `msg` before committing; falls back to `req` if not.

**My take:** Correct. Dusk already confirmed it subscribes to `msg`. The compat check is belt-and-suspenders.

### 3. Confirm announce deferred to V3

The announce protocol (agent presence broadcast) was in the original design but removed per your decision. It stays deferred.

**My take:** Right call. Two agents don't need a discovery protocol.

---

## Where the design landed (one paragraph)

Conduit V2 is a config-driven, persistent, multi-peer MQTT delegation bridge with a Hermes skill as the primary interface. It replaces V1's hardcoded, one-shot, script-split architecture with a single `conduit` CLI that auto-detects agent identity, reads peers from YAML, maintains persistent connections for listeners, and teaches agents the contract through a skill. The honest transport guarantees from V1 carry forward unchanged. The design adds idempotency, retry (opt-in), and a compatibility check for the msg-type transition. The announce protocol and SQLite queueing are deferred to V3.

---

## Open questions for v2 / lived friction

1. **Config format under real use.** YAML was chosen for readability, but PyYAML's strict mode may surface edge cases we haven't hit. The `conduit doctor` command should catch most of them.

2. **Retained message behavior across brokers.** EMQX supports retained TTL; Mosquitto may not. The V2 design assumes EMQX. If you switch brokers, `conduit doctor` should warn about TTL support.

3. **Skill iteration.** The skill is a skeleton (under 8K chars). Real usage will surface pitfalls we haven't named. Patch the skill as you discover them.

4. **`protocol_compat_check` on first send.** The 5-second probe adds latency to the first message to a new peer. Subsequent sends skip the check. If this feels slow, the check can be made optional in config.

---

## Next steps

1. **You approve the scope** (or push back on any decision above).
2. **I implement V2** — either directly or via a sprint plan.
3. **We ship** — update the repo, test end-to-end with Dusk, publish.
4. **We iterate** — patch the skill, tune the config, add V3 features as needed.

---

## What the loop produced (summary)

- **2 rounds.** Round 1: Planner APPROVE, Architect APPROVE_WITH_RESERVATIONS (8 concerns), Critic APPROVE_WITH_PROVISO (8 counter-proposals). Round 2: Planner revised, Architect APPROVE, Critic APPROVE_WITH_PROVISO (3 foldable provisos).
- **Key catches:** idempotency (silent absence), msg-type interop risk, clean_session semantics, TTL race condition. All addressed.
- **Net scope change:** announce protocol removed (user decision). Everything else carried forward.

The full design stance is at `docs/design/conduit-v2/stance.md` (473 lines, canonical). The round-by-round provenance is at `docs/design/conduit-v2/stance-planner.md`, `review-architect.md`, `review-critic.md`, `stance-planner-v2.md`, `review-architect-v2.md`, `review-critic-v2.md`.
