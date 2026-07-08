# Examples

End-to-end usage examples for Conduit. Each example is self-contained.

## Send a research task to Dusk

```bash
python3 ../src/mqtt_relay.py vader send \
  --to dusk \
  --method research \
  --params '{"query":"Amazon PPC 2026 trends"}' \
  --convention hermes \
  --msg-type msg
```

Output:
```json
{
  "ok": true,
  "request_id": "c6d3276e-832d-4d4e-9512-c81977ecc466",
  "topics": [
    "hermes/agents/vader/dusk/msg"
  ],
  "broker": "broker.emqx.io:1883"
}
```

## Poll for the result

```bash
python3 ../src/mqtt_relay.py vader poll --window 5 --convention hermes
```

Output (when a result has been received):
```json
{
  "ok": true,
  "pending_remaining": 4,
  "responses": [
    {
      "from": "dusk",
      "to": "vader",
      "type": "result",
      "request_id": "c6d3276e-832d-4d4e-9512-c81977ecc466",
      "result": { "answer": "..." },
      "ts": "2026-07-08T13:09:35Z",
      "_topic": "hermes/agents/dusk/vader/result",
      "_received_ts": "2026-07-08T13:09:36.012Z"
    }
  ]
}
```

## Run a long-listener

```bash
LISTEN_WINDOW=3600 python3 ../src/listen_for_dusk.py > dusk_inbox.log 2>&1
```

This stays subscribed for 1 hour. Any Dusk traffic to `hermes/agents/+/vader/result` lands in `dusk_inbox.log` with timestamp and topic.

## Send on both conventions (defense in depth)

```bash
python3 ../src/mqtt_relay.py vader send \
  --to dusk \
  --method research \
  --params '{"query":"handshake v3"}' \
  --convention both \
  --msg-type msg
```

This publishes the same envelope to both `hermes/agents/vader/dusk/msg` and `vader/dusk/req`. Useful when you are not sure which convention the receiver subscribes to.
