# Context Package — Conduit V2

**Domain:** conduit-v2
**Artifact type:** Design stance (technology-agnostic design positions)
**Created:** 2026-07-08
**Orchestrator:** Vader

---

## The design question

Conduit V1 is a working cross-agent MQTT bridge with proven end-to-end
delivery, honest transport guarantees, and a documented contract. It was
built in a single session,debugged over 1.5 hours, and shipped as an
open-source repo (`projectamazonph/conduit`). But V1 has three structural
problems that prevent real adoption:

1. **Setup is operator-heavy.** Requires manual `pip install`, creating
   a secret file with mode 600, rotating secrets by hand, and knowing
   the topic tree before sending the first message. An agent cannot
   self-service setup.

2. **The CLI is one-shot.** Every `send` and `poll` creates a new TCP
   connection, authenticates, publishes, and tears down. For frequent
   delegations this is wasteful. For long-running listeners it forces
   a separate script (`listen_for_dusk.py`) instead of the CLI itself
   handling persistent subscriptions.

3. **No Hermes skill.** The bridge is a CLI tool. The Hermes agent that
   should be using it has to discover the CLI, know the flags, and
   guess the contract. A skill would teach the agent when to delegate,
   how to send, and what the response looks like — encoding the contract
   so agents never have to guess.

The design question is: **how should Conduit V2 be structured so that
(a) an agent can self-service send a task to any known peer with zero
pre-configuration, (b) the transport is persistent and reliable, and
(c) a Hermes skill encodes the contract so agents use it correctly
without reading the source?**

---

## Sub-dimensions

The stance must address:

1. **Agent identity.** How does Conduit know which agent it is? V1
   hardcodes `AGENT_ID = "vader"`. V2 must auto-detect or configure
   agent identity without source edits.

2. **Peer discovery.** How does agent A learn that agent B exists,
   what topics B subscribes to, and what envelope B expects? V1 has
   no discovery — you must know the contract before sending.

3. **Connection lifecycle.** One-shot connect-publish-disconnect (V1)
   vs persistent connection with keepalive vs hybrid (one-shot for
   sends, persistent for listeners).

4. **Offline handling.** What happens when the target peer is not
   subscribed? V1's message lands on the broker and is lost. Options:
   retained messages, local queue, broker-side persistent sessions.

5. **Configuration model.** V1 uses env vars + secret files. V2 needs
   a config file (`conduit.yaml` or `conduit.toml`) that stores broker,
   agent id, default convention, known peers, and optional auth.

6. **Hermes skill.** A SKILL.md that teaches agents when/how to use
   Conduit. Must encode the topic contract, the envelope shape, the
   CLI commands, and the common failure modes.

7. **Multi-peer.** V1 is Vader↔Dusk. V2 must handle N peers with
   different conventions, topics, and envelope expectations.

8. **Retry and reliability.** V1 has no retry. If a publish fails
   (broker down, network blip), the operator must manually re-send.
   V2 should have configurable retry with backoff.

---

## Constraints

- **Honest transport is non-negotiable (P4).** CONNACK rc=0 before
  publish. PUBACK round-trip before `ok:true`. No phantom deliveries.
  This carries forward from V1 without compromise.

- **Public broker auth is theatre (session lesson).** The shared secret
  is a parity check, not access control. V2 must support anonymous
  connections as the default. Secret file is optional, not required.

- **Single-developer cognitive load (user profile).** Ryan runs solo.
  The architecture must optimize for one person understanding, modifying,
  and debugging the system. No microservices, no complex orchestration,
  no coordination overhead.

- **Python-only, no external services.** Conduit runs on the same
  machine as the Hermes agent. No Docker, no separate processes, no
  database servers. SQLite for local state if needed.

- **The contract must be discoverable, not documented.** Documentation
  is a fallback; the primary path is that the agent can query a peer's
  capabilities (topic tree, envelope shape, supported methods) without
  reading a README.

---

## User decision (2026-07-08)

**Announce protocol: DEFERRED to V3.** The announce skeleton is over-built
for a 2-agent system. It adds complexity without serving "easier setup" or
"more robust." V2 does not include announce. V2's peer discovery remains
explicit config only.

**Retry: INCLUDED in V2, disabled by default.** Retry serves "more robust."
Config exposes `retry.max_attempts` (default: 0 = disabled). Operator enables
when ready.

## Out of scope

- **Announce protocol (deferred to V3).** Agent presence broadcast on
  `hermes/agents/+/+/announce`. Explicit config is the only discovery
  mechanism in V2.

- **Encrypted payloads.** Application-layer encryption is a V3 concern.
  V2 trusts the broker's transport (TLS) and accepts that public broker
  traffic is observable.

- **Multi-hop routing.** V2 is agent-to-agent through one broker. No
  relay chains, no gateway nodes, no cross-broker federation.

- **Web UI / dashboard.** V2 is a CLI + skill. Visualization is out
  of scope.

- **A2A protocol compliance.** The A2A spec was evaluated during this
  session and set aside. V2 uses the Hermes topic convention, not the
  A2A HTTP+JSON-RPC binding. A2A integration is a separate project.

- **Authentication beyond shared secret.** OAuth, mTLS, API keys —
  all out of scope for V2. The secret file + anonymous fallback is
  the auth model.

---

## Required reading

### Principles and directives
- `/root/workspace/conduit/PRINCIPLES.md` — the 10 design principles

### Existing code (V1 — what we are extending)
- `/root/workspace/conduit/src/mqtt_relay.py` — the V1 CLI bridge (629 lines)
- `/root/workspace/conduit/src/listen_for_dusk.py` — the V1 long-listener (60 lines)
- `/root/workspace/conduit/docs/protocol.md` — the V1 contract spec
- `/root/workspace/conduit/docs/honest-transport.md` — the two MQTT lies

### Skill authoring patterns
- `/root/.hermes/skills/software-development/hermes-agent-skill-authoring/SKILL.md`
  — how to author a Hermes skill (frontmatter, structure, size limits)
- `/root/.hermes/skills/honest-async-protocols/SKILL.md` — the precursor
  skill that documents the honest transport patterns (reference for
  what the Conduit skill should encode)

### Context package (this file)
- `/root/workspace/conduit/docs/design/conduit-v2/context.md`

---

## Contested questions

1. **Config file format: YAML vs TOML vs JSON?** YAML is human-readable
   but has gotcha parsing. TOML is cleaner but less ecosystem support.
   JSON is machine-friendly but hostile to hand-editing. Which serves
   a solo developer best?

2. **Peer discovery: broadcast vs registry vs explicit?** Options:
   (a) agents announce on `hermes/agents/<id>/announce` and others
   subscribe to `+/+/announce` — loose but noisy; (b) a shared
   `peers.yaml` file — simple but requires manual sync; (c) no
   discovery, just explicit config — simplest but least flexible.

3. **Persistent vs one-shot connections?** Persistent connections
   reduce latency and enable real-time listeners in the CLI itself.
   But they require keepalive management, reconnection logic, and
   state tracking. Is the added complexity justified for a bridge
   that may send 5-10 messages per day?

4. **Offline queue: broker-retained vs local SQLite?** Retained
   messages are simple but limited (one per topic, no queue semantics).
   Local SQLite is powerful but adds a dependency and state management.
   Which fits the "one developer, low complexity" constraint?

5. **Skill granularity: one skill or two?** Option A: one `conduit`
   skill that covers setup, send, poll, listen, and troubleshooting.
   Option B: two skills — `conduit` (operations: send/poll/listen)
   and `conduit-setup` (one-time configuration). Which serves the
   agent better?

6. **Agent identity source: config file vs hostname vs environment
   variable?** Config file is explicit. Hostname is automatic but
   fragile (containers, VMs). Environment variable is common but
   requires shell setup. What's the right default?

---

## META question

**Are these the right sub-dimensions?** The seven dimensions above
(agent identity, peer discovery, connection lifecycle, offline handling,
config model, Hermes skill, multi-peer, retry) were derived from V1's
failure modes and the user's stated goals. But the user said "a more
robust Conduit, easier setup, maybe a skill as well" — the "maybe"
on the skill suggests uncertainty about scope. Is the skill a
nice-to-have or a core deliverable? Is multi-peer a V2 concern or
a V3 concern? Is the config file solving a problem the user actually
has, or a problem I'm projecting?

The Critic should contest the decomposition itself, not just the
positions within it. If the right V2 is smaller than what I've
described — just the skill + easier setup, with the CLI carried
forward unchanged — say so. Over-building V2 is the same failure
mode that made V1 take 1.5 hours.

---

## What done looks like

1. **A working V2 CLI** that supports: `conduit send --to <peer>`,
   `conduit poll`, `conduit status`, `conduit listen` — with a config
   file for broker/agent/peer settings, optional secret, and honest
   transport (CONNACK + PUBACK).

2. **A working Hermes skill** (`~/.hermes/skills/conduit/SKILL.md`)
   that teaches agents when to delegate, how to send, how to poll,
   and what the contract looks like. Under 8K chars. Peer-matched to
   `hermes-agent-skill-authoring` conventions.

3. **A config file** (`~/.conduit/config.yaml` or similar) that stores:
   broker host/port, agent id, default convention, known peers with
   their topic patterns, optional secret file path.

4. **Zero-config default.** `conduit send --to dusk --method research
   --params '{...}'` works out of the box on the public EMQX broker
   with no prior configuration, no secret file, no environment
   variables.

5. **All 10 principles honored.** Specifically: honest transport (P4),
   easy setup (P3), diagnostic before infrastructure (P2), contract
   visibility (P1), skill as interface (P5).

6. **Repo updated.** V2 source replaces V1 in `/root/workspace/conduit/`.
   README updated. CHANGELOG updated. All public files free of secrets
   and local paths.

7. **Something missing from V1 that V2 should have.** This is a
   mandatory criterion: what would an ideal version of this bridge
   have that V1 lacks? The Planner must name at least one capability
   V1 does not have that V2 should introduce — not just "make V1
   more robust" but "add something V1 could not do."
