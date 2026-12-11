#!/usr/bin/env bash
set -euo pipefail

launcher="$(readlink -f -- "${BASH_SOURCE[0]}")"
shell_dir="$(cd -- "$(dirname -- "$launcher")" && pwd)"
umask 077
session_dir="${XDG_STATE_HOME:-$HOME/.local/state}/jarvis/widget-session"
[[ ! -L "$session_dir" ]] || { echo "Widget session directory must not be a symlink" >&2; exit 1; }
mkdir -p -- "$session_dir"
chmod 700 -- "$session_dir"
if [[ "${JARVIS_LIVE_SHELL:-}" == 1 ]]; then
    export JARVIS_DE_HUD_ENTRY="$(dirname -- "$shell_dir")/shell.qml"
    theme_path="$JARVIS_DE_HUD_ENTRY"
else
    theme_path="$shell_dir/Theme.qml"
fi
exec qs --no-duplicate --path "$theme_path" "$@"
