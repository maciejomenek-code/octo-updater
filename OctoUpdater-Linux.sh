#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
UPDATER_EXE="${OCTO_UPDATER_EXE:-$SCRIPT_DIR/OctoUpdater.exe}"
WINE_BIN="${WINE_BIN:-wine}"
WINEPREFIX="${WINEPREFIX:-$HOME/Games/octowow/prefix}"

if [[ ! -f "$UPDATER_EXE" ]]; then
    echo "OctoUpdater.exe not found: $UPDATER_EXE" >&2
    exit 1
fi
if ! command -v "$WINE_BIN" >/dev/null 2>&1 && [[ ! -x "$WINE_BIN" ]]; then
    echo "Wine executable not found: $WINE_BIN" >&2
    exit 1
fi
for command_name in python3 git; do
    if ! command -v "$command_name" >/dev/null 2>&1; then
        echo "Required host command not found: $command_name" >&2
        exit 1
    fi
done

# The helper inherits the current shell's SSH_AUTH_SOCK and uses the host
# user's ~/.ssh/config, keys and known_hosts. The random token limits access
# to this one updater session and the helper binds only to 127.0.0.1.
TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
coproc OCTO_GIT_BRIDGE {
    OCTO_GIT_BRIDGE_TOKEN="$TOKEN" python3 "$SCRIPT_DIR/octo_git_bridge.py"
}
BRIDGE_PID="$OCTO_GIT_BRIDGE_PID"
if ! IFS= read -r READY <&"${OCTO_GIT_BRIDGE[0]}"; then
    echo "Could not start the local Git/SSH bridge." >&2
    kill "$BRIDGE_PID" 2>/dev/null || true
    exit 1
fi
if [[ "$READY" != READY\ * ]]; then
    echo "Unexpected response from the local Git/SSH bridge: $READY" >&2
    kill "$BRIDGE_PID" 2>/dev/null || true
    exit 1
fi
PORT="${READY#READY }"

cleanup() {
    kill "$BRIDGE_PID" 2>/dev/null || true
    wait "$BRIDGE_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

export WINEPREFIX
export OCTO_UPDATER_GIT_BRIDGE_URL="http://127.0.0.1:$PORT"
export OCTO_UPDATER_GIT_BRIDGE_TOKEN="$TOKEN"
cd -- "$(dirname -- "$UPDATER_EXE")"
"$WINE_BIN" "$UPDATER_EXE" "$@"
