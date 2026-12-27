#!/usr/bin/env bash
# scripts/uninstall.sh — Remove JARVIS Voice Core
set -euo pipefail

INSTALL_HOME="$(realpath -m -- "${JARVIS_INSTALL_HOME:-${HOME}}")"
if [[ -n "${JARVIS_INSTALL_HOME:-}" ]]; then
    DATA_HOME="$INSTALL_HOME/.local/share"
    CONFIG_BASE="$INSTALL_HOME/.config"
else
    DATA_HOME="${XDG_DATA_HOME:-$INSTALL_HOME/.local/share}"
    CONFIG_BASE="${XDG_CONFIG_HOME:-$INSTALL_HOME/.config}"
fi
BIN_DIR="${INSTALL_HOME}/.local/bin"
SERVICE_DIR="${CONFIG_BASE}/systemd/user"

echo "Removing JARVIS Voice Core..."

repo="$(cd "$(dirname "$0")/.." && pwd)"
python3 -I "$repo/scripts/installation.py" uninstall "$DATA_HOME/jarvis-runtime" "$BIN_DIR" "$SERVICE_DIR"
if [[ -z "${JARVIS_INSTALL_HOME:-}" ]]; then systemctl --user daemon-reload; fi

echo "JARVIS Voice Core removed."
