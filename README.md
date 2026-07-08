# Conduit

**Cross-agent task delegation over MQTT. Honest by design.**

A small, opinionated bridge that lets two AI agents — or any two processes that can speak MQTT — delegate work to each other. The contract is documented. The transport is honest. The script refuses to lie about delivery.

> *A conduit is a channel for conveying something — water, electricity, or in this case, a task and its result.*

## What it does

```
┌──────────┐                              ┌──────────┐
│  Agent A │  ── publish to /req ──▶      │  Agent B │
│  (Vader) │  ◀── publish to /result ──   │  (Dusk)  │
└──────────┘                              └──────────┘
              broker.emqx.io:1883 (public)
```

A sends a task. B processes it. B publishes a result with the same `request_id`. A polls, gets the result, marks the request consumed. Both sides keep a faithful record of what was actually delivered.

## The contract (the only thing that matters)

| Direction | Topic | Auth | Envelope |
|---|---|---|---|
| A → B | `hermes/agents/<from>/<to>/msg` (preferred) or `<from>/<to>/req` (short) | Optional | `{request_id, from, to, method, params, ts}` |
| B → A | `hermes/agents/<from>/<to>/result` | Optional | `{from, to, type, <payload>, ts}` |
| Inbox subscribe | `hermes/agents/+/+/result` | — | — |
| Outbox subscribe | `hermes/agents/+/+/msg` or `+/+/req` | — | — |

**Broker:** any MQTT broker that supports QoS 1. The default in the scripts is `broker.emqx.io:1883` (public, accepts anonymous connections).

**Auth:** the bridge supports an optional shared secret via `BRIDGE_SECRET` env var or `$CONDUIT_SECRET_FILE`. EMQX public broker accepts anonymous connections, so for a public broker the secret is parity-check material, not access control. For a private broker with real auth, set the file.

## Quick start

**Install:**
```bash
pip install paho-mqtt click
git clone https://github.com/projectamazonph/conduit
cd conduit
```

**Send a task:**
```bash
python3 src/mqtt_relay.py vader send \
  --to dusk \
  --method research \
  --params '{"query":"Amazon PPC 2026"}' \
  --convention hermes \
  --msg-type msg
```

**Poll for the result:**
```bash
python3 src/mqtt_relay.py vader poll --window 5 --convention hermes
```

**Run a long-listener** (writes to `dusk_inbox.log`, surfaces to stdout):
```bash
LISTEN_WINDOW=600 python3 src/listen_for_dusk.py
```

## Why "honest by design"

Most MQTT client libraries have two specific failure modes that look like success and are not:

1. **`is_connected()` flips true on TCP-up.** The MQTT `CONNACK` packet — the broker's actual "I accept your session" reply — arrives moments later. A wrong password, broker restart, or auth failure can show as "connected" for a brief window before the session is rejected. Code that publishes in that window is publishing into a session that does not exist.

2. **`info.is_published()` flips true on queue-acceptance.** The message is in paho's internal outbound queue. The broker may never receive it (connection drop, session reset, network blip). Code that returns `ok: true` after `is_published()` may report success on a message that will be silently dropped.

Conduit waits for the real signals:

- `_connect()` blocks until the `on_connect` callback fires with `rc == 0` (MQTT `CONNACK` accepted). Any other `rc` (1=protocol, 2=client id, 3=server, 4=bad user/pass, 5=not authorized) raises a clear, human-readable error.
- `send` blocks until the `on_publish` callback fires for the specific `mid` (QoS 1 `PUBACK` round-trip). Every published `mid` must round-trip before `ok: true` is returned. The bookkeeping file (`pending.json`) is appended only after real delivery, never on a phantom success.

The paho v2 API has a 5-argument callback signature — `(client, userdata, mid, reasonCode, properties)`. Declaring 4 arguments throws `TypeError` at callback time, not at definition time, which makes the symptom look like a broker problem (PUBACK never fires, every send fails) when it is a code problem. Conduit's callbacks are declared with the right arity, with comments, so future-you does not re-discover this.

## Repository layout

```
conduit/
├── src/
│   ├── mqtt_relay.py          The CLI bridge — send, poll, status, listen
│   ├── listen_for_dusk.py     Background long-listener (writes to log)
│   ├── update_secret.sh       Operator secret rotation via `read -s`
│   └── rotate_secret.sh       Variant reading from BRIDGE_SECRET env var
├── examples/
│   ├── README.md              (see below)
│   └── ...
├── docs/
│   ├── protocol.md            Full protocol specification
│   └── honest-transport.md    The two lies and how Conduit avoids them
├── LICENSE                    MIT
└── README.md
```

## The honest transport guarantee

Conduit will not return `ok: true` unless the broker has confirmed the message. It will not report `broker_reachable: true` unless the MQTT handshake succeeded. It will not mark a request as `pending` in `pending.json` unless a `PUBACK` round-tripped.

If you want theatre — a script that says "ok!" on every call regardless of what the broker did — Conduit is not the right tool. If you want to know, with receipts, what was actually delivered, Conduit is.

## License

MIT. See `LICENSE`.

## Provenance

Built and proven end-to-end on 2026-07-08 between two Hermes Agent instances — Vader (mobile) and Dusk (server) — to replace an ad-hoc chat-based delegation workflow. The bridge now handles production task delegation across the two agents.

The honest-transport patterns in this repo are battle-tested. Use them.
