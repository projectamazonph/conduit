#!/usr/bin/env bash
# rotate_secret.sh — operator-driven rotation with hash output.
# Reads the secret from the calling shell's environment, never from argv.
# Writes the secret file, prints SHA-256 for parity check.
#
# Environment variables (override defaults):
#   CONDUIT_SECRET_FILE  — path to the secret file (default: ~/.conduit/.env)
#   CONDUIT_KEY_NAME     — env-var key name (default: BRIDGE_SECRET)
#   CONDUIT_SECRET_ENV   — name of the env var holding the secret
#                          (default: BRIDGE_SECRET)
#
# Usage:
#   export BRIDGE_SECRET=***  bash rotate_secret.sh
#
# The secret is in the calling shell's environment, not in argv. This
# keeps it out of shell history (with `set +o history`) and out of the
# process command line.
set -euo pipefail

SECRET_FILE="${CONDUIT_SECRET_FILE:-$HOME/.conduit/.env}"
KEY_NAME="${CONDUIT_KEY_NAME:-BRIDGE_SECRET}"
SECRET_ENV="${CONDUIT_SECRET_ENV:-BRIDGE_SECRET}"

# Pull secret value from environment
SECRET_VALUE="${!SECRET_ENV:-}"
if [ -z "$SECRET_VALUE" ]; then
    echo "[rotate] ERROR: env var ${SECRET_ENV} is not set or is empty." >&2
    echo "[rotate] Set it before invoking: export ${SECRET_ENV}=***  bash rotate_secret.sh" >&2
    exit 1
fi

# Backup existing file (if any)
if [ -f "$SECRET_FILE" ]; then
    TS=$(date +%Y%m%dT%H%M%S)
    cp -p "$SECRET_FILE" "${SECRET_FILE}.bak.${TS}"
    echo "[rotate] Backed up previous file to ${SECRET_FILE}.bak.${TS}"
fi

# Atomic write: tmp file with 600 perms, then mv
umask 077
TMP_FILE="${SECRET_FILE}.tmp.$$"
{
    echo "# Conduit shared secret. ONE line, no quotes."
    echo "# ${KEY_NAME}=<value>"
    echo "# Operator-only. mqtt_relay.py reads this at runtime."
    echo "# DO NOT echo, log, or transmit through any LLM session."
    echo ""
    printf '%s=%s\n' "$KEY_NAME" "$SECRET_VALUE"
} > "$TMP_FILE"
chmod 600 "$TMP_FILE"
mv -f "$TMP_FILE" "$SECRET_FILE"
chmod 600 "$SECRET_FILE"

# Wipe in-memory
unset SECRET_VALUE

echo "[rotate] Wrote: $SECRET_FILE"
ls -la "$SECRET_FILE"
echo ""
echo "[rotate] SHA-256 of the new secret (parity check, never the value):"
STORED_VALUE="$(grep "^${KEY_NAME}=" "$SECRET_FILE" | head -1 | cut -d= -f2-)"
echo -n "$STORED_VALUE" | sha256sum
echo "Length: ${#STORED_VALUE} chars"
unset STORED_VALUE
