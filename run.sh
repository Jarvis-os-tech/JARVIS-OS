#!/usr/bin/env bash
set -euo pipefail
AGENT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

if [[ -f "${AGENT_DIR}/bin/_env.sh" ]]; then
    # This parser reads simple assignments only; the .env file itself is never sourced.
    # shellcheck disable=SC1091
    source "${AGENT_DIR}/bin/_env.sh"
    if [[ -f "${AGENT_DIR}/.env" ]]; then
        jarvis_load_env "${AGENT_DIR}/.env"
    fi
fi

owned_nonwritable_dir() {
    local directory="$1" mode
    [[ -d "$directory" && -O "$directory" ]] || return 1
    mode="$(stat -c '%a' -- "$directory" 2>/dev/null)" || return 1
    [[ "$mode" =~ ^[0-7]{3,4}$ && "${mode: -2:1}" != [2367] && "${mode: -1}" != [2367] ]]
}

# Match PipeWire's client period to ultra-low-latency 20 ms / 256 quantum frames
export PIPEWIRE_LATENCY="${PIPEWIRE_LATENCY:-256/48000}"
export PIPEWIRE_QUANTUM="${PIPEWIRE_QUANTUM:-256/48000}"
export PYTHONUNBUFFERED=1

# User services have a smaller PATH than interactive terminals. Agent CLIs are
# installed through mise; expose its stable shims without changing providers.
if owned_nonwritable_dir "${HOME}/.local/share/mise/shims"; then
    export PATH="${HOME}/.local/share/mise/shims:${PATH}"
fi
# Invoking the project's Python directly does not activate its virtualenv.
# Keep installed project CLIs discoverable under the smaller service PATH too.
if owned_nonwritable_dir "${AGENT_DIR}/.venv/bin"; then
    export PATH="${AGENT_DIR}/.venv/bin:${PATH}"
fi

PYTHON="${AGENT_DIR}/.venv/bin/python"
[[ -x "$PYTHON" ]] || PYTHON=python3

# systemd may retain XDG_RUNTIME_DIR while omitting the active compositor's
# display identifiers. Accept only plain assignments; never evaluate subprocess output.
desktop_values="$(cd -- "$AGENT_DIR" && "$PYTHON" -m kernel.desktop_session --wait-seconds 5)"
while IFS='=' read -r name value; do
    if [[ "$name" =~ ^[A-Za-z_][A-Za-z0-9_]*$ && "$value" =~ ^[A-Za-z0-9_.-]*$ ]]; then
        export "$name=$value"
    fi
done <<< "$desktop_values"

# The application also runs network, database and desktop work. Keep the
# process on normal scheduling; PipeWire manages its audio worker priority.
exec "$PYTHON" "${AGENT_DIR}/agent.py" "$@"
