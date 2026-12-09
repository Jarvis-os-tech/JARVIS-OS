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

for svc_path in "${SERVICE_DIR}"/jarvis-*.service; do
    [[ -e "$svc_path" || -L "$svc_path" ]] || continue
    unit="$(basename "$svc_path")"
    systemctl --user disable --now "$unit" 2>/dev/null || true
    rm -f "$svc_path"
done
systemctl --user daemon-reload 2>/dev/null || true

rm -f "${BIN_DIR}/jarvis" "${BIN_DIR}"/jarvis-*
rm -rf "${DATA_HOME}/jarvis-voice" "${DATA_HOME}/jarvis-runtime"

echo "JARVIS Voice Core removed."
