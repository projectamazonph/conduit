# Changelog

All notable changes to Conduit are documented here. The format is based on [Keep a Changelog](https://keepachangelog.com/), and this project adheres to [Semantic Versioning](https://semver.org/).

## [0.1.0] - 2026-07-08

### Added

- Initial release. Honest cross-agent MQTT bridge.
- CLI: `send`, `poll`, `status`, `listen` subcommands.
- Public topic API: `topic_for`, `hermes_topic`, `inbox_topic`, `outbox_topic`.
- Two topic conventions: Hermes (preferred) and short (legacy).
- Optional shared-secret auth via env var or file.
- Honest transport: blocks on `CONNACK rc=0` and `PUBACK` round-trip.
- Background long-listener (`listen_for_dusk.py`) with log file output.
- Operator secret-rotation scripts: `update_secret.sh` (interactive) and `rotate_secret.sh` (env var).
- Full documentation: `README.md`, `docs/protocol.md`, `docs/honest-transport.md`, `examples/README.md`.

### Lessons encoded

- The two MQTT lies (`is_connected` and `is_published`) and how Conduit avoids them.
- The paho v2 5-arg callback footgun, with a documented fix.
- The "diagnostic before infrastructure" principle — the contract is the protocol, not the transport.
