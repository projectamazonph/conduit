#!/usr/bin/env bash
# rotate_secret.sh — operator-driven rotation with hash output.
# Reads BRIDGE_SECRET from environment (set in the calling shell, never
# passed as a CLI argument that would land in shell history or session
# logs). Writes the file, prints SHA-256 for parity check.
set -euo pipefail
SECRET_FILE="/roo...[ -f "$SECRET_FILE" ]; then
  TS=$(date +%Y%m%dT%H%M%S)
  cp -p "$SECRET_FILE" "${SECRET_FILE}.bak.${TS}"
  echo "[rotate] Backed up previous file to ${SECRET_FILE}.bak.${TS}"
fi
if [ -z "${BRIDGE_SECRET:-}" ]; then
  echo "[rotate] ERROR: BRIDGE_SECRET is not set in the environment." >&2
  echo "[rotate] Set it before invoking: export BRIDGE_SECRET=***  bash rotate_secret.sh" >&2
  exit 1
fi
umask 077
TMP_FILE="${SECRET_FILE}.tmp.$$"
{
  echo "# MQTT bridge shared secret. ONE line, no quotes."
  echo "# BRIDGE_SECRET=***  echo "# Operator-only. mqtt_relay.py reads this at runtime."
  echo "# DO NOT echo, log, or transmit through any LLM session."
  echo ""
  printf 'BRIDGE_SECRET=*** "$BRIDGE_SECRET"
} > "$TMP_FILE"
chmod 600 "$TMP_FILE"
mv -f "$TMP_FILE" "$SECRET_FILE"
chmod 600 "$SECRET_FILE"
unset BRIDGE_SECRET
echo "[rotate] Wrote: $SECRET_FILE"
ls -la "$SECRET_FILE"
echo ""
echo "[rotate] SHA-256 of the new secret (for parity check, never the value):"
SECRET_VALUE=*** '^BRIDGE_SECRET=*** "$SECRET_FILE" | head -1 | cut -d= -f2-)"
echo -n "$SECRET_VALUE" | sha256sum
echo "Length: ${#SECRET_VALUE} chars"
unset SECRET_VALUE
