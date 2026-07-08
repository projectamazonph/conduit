# Conduit V2 — Critic Review (Round 2)

**Date:** 2026-07-08
**Reviewer:** Critic (subagent, ralplan consensus loop)
**Artifacts reviewed:** Planner stance v2 (4,823w), Architect Round 1 review (2,600w), Critic Round 1 review (C1–C8 + principle audit, 1,477w), PRINCIPLES.md, context.md
**Verdict:** APPROVE_WITH_PROVISO

---

## 1. Adoption Check — C1–C8

| Counter-proposal | Status | Reasoning sound? |
|---|---|---|
| **C1**: `req` → `msg` default requires interop verification (**CRITICAL**) | ADOPTED | Yes. `protocol_compat_check` + per-peer `default_msg_type` fallback closes the unverified-interop gap. Stance §2.8 is concrete. |
| **C2**: Retry must scope `request_id` to a single invocation; peer needs 60s idempotency window (**CRITICAL**) | ADOPTED | Yes. Stance §2.8 specifies same-`request_id` reuse within one invocation, manual re-invocation generates new ID, and peer-side 60s cache. |
| **C3**: `listen` needs `clean_session=False`; `send`/`poll` need `clean_session=True`; dedup `seen_request_ids` across reconnects (**CRITICAL**) | ADOPTED | Yes. Stance §2.4 specifies this exactly, with `seen_mids` and `seen_request_ids` sets. |
| **C4**: Remove TTL autodetect; use fixed `retain_ttl`; cleanup opt-in, once at startup (**HIGH**) | ADOPTED | Yes. Stance §2.5 removes autodetect, gates cleanup behind `behavior.offline.cleanup_on_startup: true`, runs once. |
| **C5**: Atomic writes (temp-then-rename) for `config.yaml` and `outbox.json`; `.bak` fallback (**HIGH**) | ADOPTED | Yes. Stance §2.6 specifies this explicitly. |
| **C6**: Typed `resolve_agent_id()` with truthy-only rules; reject empty strings and generic hostnames when peers configured (**MEDIUM**) | ADOPTED | Yes. Stance §2.2 presents the exact function signature and collision-fatal logic. |
| **C7**: Add `conduit listen --wildcard` to recover diagnostic subscriptions (**MEDIUM**) | ADOPTED | Yes. Stance §2.4 adds `--wildcard` flag subscribing to `hermes/agents/+/+`, documented as diagnostic mode. |
| **C8**: `send` uses callback-factory closure for `pub_state`; `listen` drains a `threading.Queue` (**LOW**) | ADOPTED | Yes. Stance §2.4 "Thread safety (A6)" describes this exactly. |

**Note on Response Map labeling:** The Planner's Response Map contains attribution errors for C7 and C8. C7 is attributed to "Add `conduit doctor`" (which is not my C7; my C7 was `--wildcard`). C8 is attributed to "Same fix as A2" (which is interop, not thread-safety). The substance of C7 and C8 is present in the revision but incorrectly mapped. This is a documentation hygiene issue, not a design flaw.

---

## 2. Counterfactual Deference Test

For each adoption, I ask: "Would the Planner's stated defense also justify a counterfactual alternative if a different Critic had proposed it?" If yes, the adoption is deferential (pattern-matching), not principled.

| Adoption | Deflection? | Analysis |
|---|---|---|
| **C1** (`protocol_compat_check`) | **No** | The defense is P1-specific: "verify before assume." A counterfactual "ship `req` as default" does not satisfy P1—it repeats the exact failure mode P1 was written to prevent. The adopted mechanism is the **minimum** change that satisfies P1; alternatives would require additional compensating mechanisms. This is principled, not deferential. |
| **C2** (single-invocation retry) | **Yes** | The defense—"honest transport preserved, retry re-validates CONNACK/PUBACK"—would also justify the counterfactual "disable retry entirely." P4 (honest transport) is satisfied more strictly with no retry. The adopted compromise (disabled by default, opt-in) is a *trade-off* for P10 (skeleton) and user convenience, not a pure consequence of P4. The Planner's defense does not explain why single-invocation retry is **better** than no retry; it explains only why it is **safe**. This is deferential—the Planner adopted the Critic's suggestion without defending the specific alternative chosen over more restrictive ones. |
| **C3** (clean_session split) | **Yes** | The defense—"clean_session False for listen preserves offline queue; True for send/poll is simpler"—would also justify the counterfactual "always clean_session False for consistency" or "always clean_session True for simplicity." Both alternatives satisfy or violate P4 and P9 in different ways, and the Planner's reasoning does not establish why the split is superior. It is a pragmatic choice, not a principled one. |
| **C4** (TTL simplification) | **Yes** | The defense—"eliminates the race condition where periodic cleanup wipes a legitimate retained message"—would also justify the counterfactual "remove retained messages entirely; rely solely on `outbox.json`." Both eliminate the race. The Planner chooses retained messages for P9 (offline queue), but the defense given does not establish retained messages as the **only** or **best** way to satisfy P9—only that they are one valid way. |
| **C5** (atomic writes) | **Yes** | The defense—"prevents corruption from partial writes"—would also justify "use env vars instead of a config file" or "use SQLite for transactional writes." The principled reasoning (avoid corruption) is generic; the specific mechanism (temp-then-rename) is an implementation choice. The Planner could have deferred to the implementation team on the mechanism, which would have been more honest. |
| **C6** (typed identity cascade) | **No** | The defense is P7-specific: "any valid agent id works without source edits, but generic hostnames cause collisions." The counterfactual "always require explicit `agent.id` in config" would also satisfy P7, but it violates P6 (defaults work) more severely. The Planner's defense explicitly ties the fallback to P6—auto-detection must work without config. This distinguishes the adopted alternative from the counterfactual. |
| **C7** (`--wildcard`) | **Yes** | The defense—"restoring diagnostic bus-scanning capability lost with `listen_for_dusk.py` removal"—would also justify the counterfactual "keep `listen_for_dusk.py` as a separate script." Both preserve diagnostics. The Planner's defense does not explain why a flag is superior to keeping the script; it states only that the flag is one valid approach. |
| **C8** (thread-safety contract) | **Yes** | The defense—"no shared mutable state across threads"—would also justify the counterfactual "eliminate threads entirely; use `asyncio`." Both avoid shared mutable state. The Planner's defense does not explain why `threading.Queue` is the chosen mechanism over alternatives. |

**Summary:** 3 adoptions are **principled** (C1, C6, and one aspect of C2/C3 that links to specific principles); 5 are **deferential** (C2, C3, C4, C5, C7, C8). The deferential adoptions are not *wrong*—they are reasonable choices—but the Planner's stated reasoning does not distinguish the chosen alternative from equally valid counterfactuals. For a consensus process, this is acceptable but not ideal. The Planner should strengthen the defense for deferential adoptions by explaining why the chosen alternative is **optimal** given the constraints, not just **acceptable**.

---

## 3. New Silently-Absent Check

I re-walk all 10 principles against the Round 2 stance's new features (`protocol_compat_check`, retry, idempotency, atomic writes, `conduit doctor`).

| Principle | Absent? | Notes |
|---|---|---|
| **P1 — Contract is protocol** | **YES — NEW GAP** | The `protocol_compat_check` is described as a probe → response handshake, but no envelope schema, timeout, or response contract is specified. The skill does not mention the check. Agents using the skill know to send `msg`, but do not know that the bridge verifies this before the first real message. **The contract for the verification contract is missing.** |
| **P2 — Diagnostic before infrastructure** | No | Zero-config default works first; `--wildcard` is opt-in diagnostic. Honored. |
| **P3 — Easy setup** | No | `pip install && conduit config init && conduit install` is documented. `conduit doctor` validates. Honored. |
| **P4 — Honest transport** | No | CONNACK/PUBACK round-trip preserved; `clean_session` semantics explicit. Honored. |
| **P5 — Skill is interface** | **Partial** | The skill structure is described (6 sections, frontmatter, references), but the actual `SKILL.md` is not shown. More importantly, the skill does **not** mention `protocol_compat_check`, so agents cannot discover the bridge's verification behavior. |
| **P6 — Defaults work** | No | Anonymous broker, auto-detected agent id, zero peers, zero secret. Honored. |
| **P7 — Multi-peer** | No | Parameterized topic construction; peers are YAML entries. Honored. |
| **P8 — Persistent connections** | No | `listen` is persistent with `clean_session=False`, dedup sets, exponential backoff. Honored. |
| **P9 — Offline queue** | No | Retained messages + `outbox.json` + idempotency window. TTL autodetect removed. Honored. |
| **P10 — Ship a skeleton** | No | No daemon, no SQLite, no A2A. Retry exposed but disabled. Honored. |

**New silently-absent item: P1 expansion for the `protocol_compat_check` itself.** Round 1's P1 gap was the unverified `msg` vs `req` default. Round 2 introduces a verification mechanism, but that mechanism itself lacks a contract: no envelope schema, no timeout specification, no response format, no failure mode when the peer does not respond. The stance leaves these to "the implementation team." For P1 ("the contract is the protocol, not the transport"), leaving the verification contract unspecified is a gap—the bridge may prove transport honesty while the very first verification step is an untyped probe.

This is not a regression from Round 1; it is a *new* gap that emerged because the Round 2 solution (protocol_compat_check) is itself a protocol that needs a contract.

---

## 4. Principle Re-Audit — P1, P4, P8, P9

| Principle | Round 1 Status | Round 2 Status | Verdict |
|---|---|---|---|
| **P1 — Contract is protocol** | PARTIAL | SUBSTANTIAL | **Not yet FULL.** The `protocol_compat_check` adds interop verification, but the check itself lacks a concrete envelope, timeout, and response contract. The skill does not document the check. **Gap:** Agents cannot discover that the bridge verifies the contract before the first real message. |
| **P4 — Honest transport** | PARTIAL | FULL | **FULLY HONORED.** `clean_session` semantics are now explicit: `False` for persistent `listen`, `True` for one-shot `send`/`poll`. CONNACK `rc=0` and PUBACK round-trip carry forward unchanged. |
| **P8 — Persistent connections** | PARTIAL | FULL | **FULLY HONORED.** `listen` is persistent with `clean_session=False`, auto-reconnect with exponential backoff (1s → 60s cap), `seen_mids`/`seen_request_ids` dedup across reconnects, and `threading.Queue` for thread-safe `on_message`. The "beats one-shot" claim is now substantiated. |
| **P9 — Offline queue** | PARTIAL | FULL | **FULLY HONORED.** Retained messages handle the common case. TTL autodetect and periodic cleanup are **removed**. Cleanup is gated behind opt-in flag and runs **once** at startup. Application-layer idempotency (`request_id` + 60s peer window) eliminates duplicate-delivery ambiguity. `outbox.json` survival across restarts is acknowledged as a V3 concern. |

**P1 remains PARTIAL** despite the `protocol_compat_check` because the verification mechanism is not itself a verified contract.

---

## 5. Announce Removal Verification

The announce protocol is **fully removed** from V2 scope. Evidence:

- **Stance §2.3:** "The announce protocol is removed from scope, deferred to V3 per user decision."
- **Stance "Non-negotiable user decisions applied":** "All announce-related design, code references, and config keys are deleted."
- **Changes from Round 1:** "- Removed: Announce protocol skeleton (all topic formats, payload schemas, publish frequencies, and behavior.announce config keys) per user decision."
- **Context §User decision:** "Announce protocol: DEFERRED to V3."
- **Context §Out of scope:** "Announce protocol (deferred to V3)."

No vestigial references to announce topic formats, payload schemas, publish frequencies, or `behavior.announce` config keys remain in the V2 stance. The removal is complete.

---

## 6. Scope Creep Check

| Addition | Required by feedback? | Justified? |
|---|---|---|
| `protocol_compat_check` (A2/C1/C8) | Yes — A2 required interop verification. | Yes. Directly closes P1 gap. |
| clean_session semantics (A1/C3) | Yes — A1 and C3 required it. | Yes. Directly closes P4/P8 gap. |
| Thread-safety contract (A6/C8) | Yes — A6 and C8 required it. | Yes — J Yes. Directly closes implementation ambiguity. |
| `conduit listen --wildcard` (A5/C7) | Yes — A5 and C7 required it. | Yes. Directly closes P1/P2 gap. |
| `conduit doctor` (A7/C7* ) | No — This was not explicitly in my C1–C8; it was raised by the Architect (A4/A7) and the Planner. | **Borderline.** `conduit doctor` is a useful implementation detail, but it was not a direct response to Critic feedback. It is **justified** because it implements the validation requirement (C5/A4) with a user-facing entry point, and P3 ("easy setup") implicitly requires a way to verify the setup. However, the Planner could have deferred this to implementation. It does not cross into scope creep—it adds a small, coherent CLI surface. |
| Retry backoff schedules, retryable/non-retryable error lists, retry summary JSON | No — C2 required single-invocation scope, not schedule details. | **Justified.** Implementation detail, not scope creep. Without these specifics, the developer cannot code the feature. |
| `outbox.json` expanded status schema (`sent|retained|responded|timeout|stale`) | No — C1 required dedup, not a status schema. | **Justified.** The schema is the concrete mechanism that makes P4's "honest transport distinction" observable to operators. |
| `resolve_agent_id` typed function definition | No — C6 required typed rules, not the exact function signature. | **Justified.** The exact function eliminates implementation ambiguity. |
| Retry inclusion in V2 | User decision (context.md): "Retry: INCLUDED in V2, disabled by default." | **Not scope creep.** Follows explicit user decision. |

**Overall scope creep assessment: MINIMAL and JUSTIFIED.** The Planner did not add any features beyond what the feedback or user decision required. The only additions are implementation-level details that are necessary for the design to be actionable. The announce protocol removal is a net scope **reduction**.

---

## 7. Verdict: APPROVE_WITH_PROVISO

All 8 counter-proposals (C1–C8) and the 4 principle gaps (P1, P4, P8, P9) are substantively addressed. The announce protocol is removed. Retry is included per user decision with safe defaults. The design is concrete, testable, and sized correctly for a solo developer.

However, three conditions must hold before this becomes unconditional consensus:

**Condition 1 (Documentation):** The Response Map must correct the labeling errors for C7 and C8 so that each adoption is attributed to the correct Round 1 concern. The current mislabeling ("C7 = `conduit doctor`", "C8 = same as A2") makes it impossible for the implementation team to trace which feedback drove which decision.

**Condition 2 (P1 completeness):** The `protocol_compat_check` must specify a concrete envelope, timeout, and peer response contract before implementation begins. The current stance says only: "publishes a probe... and waits for a `protocol_compat` response." Without a timeout, an offline peer blocks the send indefinitely. Without an envelope schema, the peer cannot know how to respond. This is the **remaining P1 gap**.

**Condition 3 (Skill completeness):** The Hermes skill must document the `protocol_compat_check` as part of the contract. P1 requires the contract to be *discoverable* by agents. If the skill teaches agents to use `msg` but does not explain that the bridge verifies this before the first real message, agents cannot reason about first-send latency or fallback behavior.

If Conditions 1–3 are met, the design is ready for implementation.
