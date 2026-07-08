#!/usr/bin/env bash
# update_secret.sh — operator-only secret rotation for the agent-bridge
#
# This script:
#   1. Backs up the current file (if any) to <secret_file>.bak.<timestamp>
#   2. Writes a fresh, mode-600 file
#   3. Prompts the operator for the new secret via read -s (no echo)
#   4. Writes the secret to the file in place
#   5. Verifies file mode, file perms, and key presence
#
# USAGE: bash update_secret.sh
#
# Environment variables (override defaults):
#   CONDUIT_SECRET_FILE  — path to the secret file (default: ~/.conduit/.env)
#   CONDUIT_KEY_NAME    — env-var key name (default: BRIDGE_SECRET)
#
# The secret is read interactively from the operator's terminal. It never
# appears in argv, never in a chat message, never in a tool parameter. The
# operator's keyboard is the only place the secret is ever typed.
#
# After this script completes, the secret lives ONLY in the configured
# secret file (mode 600, owner-readable only) and the SHA-256 hash can be
# computed and shared for parity checks.
set -euo pipefail

SECRET_FILE="${CONDUIT_SECRET_FILE:-$HOME/.conduit/.env}"
KEY_NAME="${CONDUIT_KEY_NAME:-BRIDGE_SECRET}"

# 1. Backup existing file (if any) — never destructive first
if [ -f "$SECRET_FILE" ]; then
    TS=$(date +%Y%m%dT%H%M%S)
    cp -p "$SECRET_FILE" "${SECRET_FILE}.bak.${TS}"
    echo "[update_secret] Backed up existing file to ${SECRET_FILE}.bak.${TS}"
fi

# 2. Read new secret from operator (silent prompt, no echo to terminal)
echo "[update_secret] About to read the new ${KEY_NAME} from your terminal."
echo "[update_secret] The value will NOT be echoed. Paste or type, then press Enter."
echo ""
read -r -s -p "Enter new ${KEY_NAME}: " NEW_SECRET
echo ""

if [ -z "$NEW_SECRET" ]; then
    echo "[update_secret] ERROR: empty secret rejected. Aborting. No file written." >&2
    exit 1
fi

# 3. Sanity check: warn on suspicious characters but do not reject
#    (some secrets include special chars — that's allowed)
LEN=${#NEW_SECRET}
echo "[update_secret] Received value of length ${LEN} chars."

# 4. Write the file atomically: write to .tmp, then mv into place
TMP_FILE="${SECRET_FILE}.tmp.$$"
umask 077
{
    echo "# MQTT bridge shared secret. ONE line, no quotes."
    echo "# ${KEY_NAME}=<value>"
    echo "# Operator-only. The agent that runs mqtt_relay.py reads this file."
    echo "# DO NOT echo, log, or transmit the value through any LLM session."
    echo ""
    printf '%s=%s\n' "$KEY_NAME" "$NEW_SECRET"
} > "$TMP_FILE"

# 5. Force permissions regardless of umask, then move into place
chmod 600 "$TMP_FILE"
mv -f "$TMP_FILE" "$SECRET_FILE"
chmod 600 "$SECRET_FILE"

# 6. Clear the in-memory variable (best effort, not a guarantee)
unset NEW_SECRET

# 7. Verify
echo ""
echo "[update_secret] Wrote: $SECRET_FILE"
ls -la "$SECRET_FILE"
echo ""
echo "[update_secret] Key line present:"
grep -c "^${KEY_NAME}=REDACTED" "$SECRET_FILE" | xargs -I{} echo "  matches: {}"
echo ""
echo "[update_secret] SHA-256 of the secret (for parity check, never the value):"
SECRET_VALUE="$(grep "^${KEY_NAME}=" "$SECRET_FILE" | head -1 | cut -d= -f2-)"
echo -n "$SECRET_VALUE" | sha256sum
unset SECRET_VALUE
echo ""
echo "[update_secret] Done. Compare the SHA-256 with Dusk's hash. If they match, secrets are aligned."
echo "[update_secret] The secret itself was never echoed and is not in this output."
