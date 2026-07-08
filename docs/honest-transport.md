# Honest MQTT Transport: The Two Lies

Most MQTT client code in the wild ships with two specific failure modes that look like success and are not. Conduit's transport layer is built specifically to prevent them.

## Lie 1: TCP-up is not MQTT-up

### The lie

```python
def _connect(client, timeout=5):
    client.connect(host, port, keepalive)
    client.loop_start()
    deadline = time.time() + timeout
    while time.time() < deadline:
        if client.is_connected():
            return   # ← LIE
        time.sleep(0.1)
```

`is_connected()` flips `True` the moment the TCP socket is established. The MQTT `CONNACK` packet — the broker's actual response to "I accept your session" — arrives moments later. With network blips, broker restarts, or auth failures, `is_connected()` is `True` for a brief window before the CONNACK refuses the session.

### The consequence

If you publish in that window, you are publishing into a session the broker is about to reject. The message either gets dropped (if the broker closes the connection first) or accepted but with no session to deliver to (if the broker decides the auth was actually fine). Either way, the bookkeeping is wrong.

### The honest version

```python
def _connect(client, host, port, keepalive=30, timeout=10):
    state = {"acked": False, "rc": None, "done": False}

    def on_connect(_c, _u, _f, rc, _p=None):  # 5 args — see Lie 3
        state["rc"] = rc
        state["acked"] = (rc == 0)
        state["done"] = True

    client.on_connect = on_connect
    client.connect(host, port, keepalive)
    client.loop_start()

    deadline = time.time() + timeout
    while time.time() < deadline and not state["done"]:
        time.sleep(0.05)
    if not state["done"]:
        raise RuntimeError(f"MQTT CONNACK timeout after {timeout}s")
    if state["rc"] != 0:
        meanings = {
            1: "protocol version", 2: "client id rejected",
            3: "server unavailable", 4: "bad username or password",
            5: "not authorized",
        }
        raise RuntimeError(
            f"MQTT CONNACK refused: {meanings.get(state['rc'], f'rc={state[\"rc\"]}')}"
        )
```

The function does not return until the `on_connect` callback fires with `rc == 0`. Any other `rc` is a clear, human-readable refusal.

## Lie 2: Queue-acceptance is not broker-acceptance

### The lie

```python
info = client.publish(topic, payload, qos=1)
info.wait_for_publish(timeout=5)
if info.is_published():
    return "ok"   # ← LIE
```

`is_published()` returns `True` when the message is added to paho's internal outbound queue. The broker may never receive it (connection drops, session resets, broker unreachable, network partition). Code that returns on `is_published()` may report success on a message that will be silently dropped.

### The consequence

Your `pending.json` is full of `request_id`s for messages that never reached the broker. You poll for responses that will never come. The session eventually times out and the queued messages are lost. The phantom successes persist in your bookkeeping.

### The honest version

```python
def _publish_and_wait(client, topic, payload, qos=1, timeout=5):
    pub_state = {"mid": None, "acked": False}

    def on_publish(_c, _u, mid, _rc=None, _p=None):  # 5 args — see Lie 3
        if mid == pub_state["mid"]:
            pub_state["acked"] = True

    client.on_publish = on_publish
    info = client.publish(topic, payload, qos=qos)
    pub_state["mid"] = info.mid
    info.wait_for_publish(timeout=timeout)

    deadline = time.time() + timeout
    while time.time() < deadline and not pub_state["acked"]:
        time.sleep(0.05)

    if not pub_state["acked"]:
        raise RuntimeError(
            f"No PUBACK within {timeout}s for mid={pub_state['mid']} "
            f"on {topic!r}. Message NOT delivered."
        )
    return pub_state["mid"]
```

The function does not return until the `on_publish` callback fires for the specific `mid` of the publish. The `mid` is matched, not assumed.

## Lie 3: Paho v2 callbacks are 5-arg, not 4-arg

### The lie

```python
def on_publish(_client, _userdata, mid, _properties=None):  # 4 args
    if mid == pub_state["mid"]:
        pub_state["acked"] = True
```

This compiles cleanly. It is wrong. Paho v2's `on_publish` signature is `(client, userdata, mid, reasonCode, properties)` — **five positional arguments**. Declaring 4 means the callback throws `TypeError` *at callback time*, not at definition time.

### The consequence

The `TypeError` happens deep in paho's network thread. The error is logged but does not propagate to your publish code. The callback never sets `pub_state["acked"]`. Your publish function waits the full 5 seconds, then raises "no PUBACK" — and you spend the next hour thinking the broker is broken. It is not. Your callback signature is.

### The honest version

Always declare all five args, with sensible names. Comments are good.

```python
# paho v2 on_publish: (client, userdata, mid, reasonCode, properties)
# reasonCode is MQTT v5 ReasonCode; in v3.1.1 it is a small int.
def on_publish(_client, _userdata, mid, _reason_code=None, _properties=None):
    if mid == pub_state["mid"]:
        pub_state["acked"] = True
```

Same goes for `on_connect` — 5 args, not 4.

## Putting it together

A Conduit `send` call:

1. Calls `_connect()`. Blocks on MQTT `CONNACK rc=0`. Raises on any refusal.
2. Publishes the payload with QoS 1. Captures the `mid`.
3. Waits up to 5 seconds for the `on_publish` callback to fire for *that specific `mid`*.
4. Returns `ok: true` with the `mid` and topic, or raises with a clear reason.

No phantom successes. No false negatives. Every "ok" is real. Every "not ok" tells you what actually went wrong.

## Lessons that outlive this code

1. **`is_connected()` is not "ready."** Wait for CONNACK.
2. **`is_published()` is not "delivered."** Wait for PUBACK.
3. **5-arg paho v2 callbacks** are a real footgun. The error happens at callback time, not definition time, which makes it look like a broker problem when it is a code problem.
4. **Honest bookkeeping is downstream of honest transport.** A `pending.json` is only useful if its rows reflect reality.
5. **The first bridge you build is the wrong one.** Build the honest version, break it, fix it, ship it.
