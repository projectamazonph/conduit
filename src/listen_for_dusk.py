#!/usr/bin/env python3
"""Long-listener for Dusk responses. Subscribes to Hermes-convention
inbox topic + broad wildcards. Writes captured messages to the inbox log
and prints to stdout (so Hermes surfaces them to the chat).
"""
import paho.mqtt.client as mqtt
import time
import sys
import os
from pathlib import Path

LOG = Path(os.environ.get("CONDUIT_INBOX_LOG", "./dusk_inbox.log"))
LOG.parent.mkdir(parents=True, exist_ok=True)

# Use line-buffered append mode
log_f = LOG.open("a", buffering=1)
captured = []


def on_connect(c, u, f, rc, p=None):
    topics = [
        "hermes/agents/dusk/vader/result",
        "hermes/agents/+/vader/+",
        "hermes/agents/+/+/result",
        "hermes/agents/+/+",
    ]
    for t in topics:
        c.subscribe(t, qos=1)
    line = f"[{time.time():.0f}] connected rc={rc}, armed {len(topics)} wildcards\n"
    log_f.write(line)
    print(line.strip(), flush=True)


def on_message(c, u, msg):
    captured.append((msg.topic, msg.payload.decode("utf-8", "replace")))
    line = f"[{time.time():.0f}] topic={msg.topic} payload={msg.payload.decode('utf-8','replace')[:400]}\n"
    log_f.write(line)
    print(line.strip(), flush=True)


def main():
    window = int(os.environ.get("LISTEN_WINDOW", "600"))
    c = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        f"vader-dusk-listener-{uuid.uuid4().hex[:6] if False else os.getpid()}",
    )
    c.on_connect = on_connect
    c.on_message = on_message
    c.connect("broker.emqx.io", 1883, 30)
    c.loop_start()
    print(f"Long-listener up ({window}s window). Subscribed to Hermes inbox + wildcards.", flush=True)
    print(f"Logging to {LOG}", flush=True)
    time.sleep(window)
    print(f"FINAL COUNT: {len(captured)}", flush=True)
    os._exit(0)


if __name__ == "__main__":
    import uuid
    main()
