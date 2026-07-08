# Conduit Protocol Specification

The contract that two Conduit-speaking agents must agree on. If either side deviates, messages will be silently dropped — there is no auto-discovery layer, and there shouldn't be.

## Layer 1: Topics

### Hermes convention (preferred)

```
hermes/agents/<from>/<to>/<type>
```

Where:
- `<from>` is the sending agent's identifier (e.g. `vader`, `dusk`)
- `<to>` is the receiving agent's identifier
- `<type>` is one of: `req`, `result`, `msg`, `error`, `announce`

**Standard usages:**

| Direction | Topic example |
|---|---|
| A → B, task request | `hermes/agents/vader/dusk/msg` |
| B → A, task result | `hermes/agents/dusk/vader/result` |
| A → B, error | `hermes/agents/vader/dusk/error` |
| A → B, presence announce | `hermes/agents/vader/dusk/announce` |
| A inbox subscribe (catch any peer) | `hermes/agents/vader/+/result` |
| Universal inbox | `hermes/agents/+/+/result` |
| Universal outbox | `hermes/agents/+/+/msg` |

### Short convention (legacy, also supported)

```
<from>/<to>/req       # request
<from>/<to>/res       # response (deprecated; use result)
<from>/+/res          # inbox
+/+/req               # universal outbox
```

This is the original Vader/Dusk bus. The Hermes convention supersedes it but the short form remains implemented for backward compatibility.

## Layer 2: Envelope

### Outbound request (A → B)

```json
{
  "request_id": "<uuid4>",
  "from": "vader",
  "to": "dusk",
  "method": "research",
  "params": { ... },
  "ts": "2026-07-08T13:09:35Z"
}
```

`request_id` MUST be unique per request. `method` is the operation the receiver should perform. `params` is method-specific and opaque to the bridge. `ts` is ISO 8601 UTC.

### Inbound result (B → A)

```json
{
  "from": "dusk",
  "to": "vader",
  "type": "result",
  "request_id": "<the id A sent>",
  "result": { ... },
  "ts": "2026-07-08T13:09:35Z"
}
```

`request_id` MUST match the one A sent. `result` is method-specific. The bridge is permissive about extra fields (`type`, `proof`, etc.) — it does not reject envelopes with non-standard fields, but it cannot route based on them.

## Layer 3: Transport

- **MQTT 3.1.1 or 5.0** over TCP, default port 1883 (TLS 8883 also supported)
- **QoS 1** for all agent-to-agent messages. Lower QoS = fire-and-forget = Conduit will reject the publish.
- **Auth:** optional, controlled by `BRIDGE_SECRET` env var or `$CONDUIT_SECRET_FILE`. Public brokers typically accept anonymous; private brokers may require auth.
- **CONNACK must be rc=0** before any publish is allowed. Conduit's `_connect()` blocks on this.
- **PUBACK must round-trip** before `ok: true` is returned. Conduit's `send` blocks on this.

## Compliance

A Conduit-speaking agent MUST:

1. Subscribe to its own inbox topic (`hermes/agents/<its_id>/+/result`) before publishing any requests.
2. Honor the `request_id` in responses — pair each inbound result with the outbound request by `request_id`.
3. Wait for actual delivery (`PUBACK`) before claiming a message was sent.
4. Not block forever on a single request. Apply a reasonable timeout (recommended: 30s for synchronous patterns, longer for async).

A Conduit-speaking agent SHOULD:

1. Use the Hermes topic convention, not the short convention, for new integrations.
2. Use `msg` for outbound (not `req`) when publishing to a Hermes-style inbox — the `req` token is reserved for the short convention.
3. Include `ts` on every message. Receivers can drop messages older than their freshness window.
4. Subscribe to `+/+/error` to catch error reports from any peer.
