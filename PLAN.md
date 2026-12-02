# Plan: Complete Plugin Coverage for All APIs

## Objective
Add example plugins for Network, Bluetooth, Files, and Packages APIs so every system API has corresponding tools.

## Tasks

### 1. Network Plugin (`jarvis_plugins/network_tools.py`)
- `network.devices` - List network interfaces
- `network.wifi_scan` - Trigger WiFi rescan
- `network.wifi_list` - List available WiFi networks
- `network.wifi_connect` - Connect to WiFi (SSID + password)
- `network.wifi_disconnect` - Disconnect WiFi
- `network.connections` - List saved connections
- `network.connection_up` - Activate connection
- `network.connection_down` - Deactivate connection
- `network.vpn_list` - List VPN connections
- `network.vpn_connect` / `network.vpn_disconnect`
- `network.networking_toggle` - Enable/disable networking
- `network.wifi_toggle` - Enable/disable WiFi radio

### 2. Bluetooth Plugin (`jarvis_plugins/bluetooth_tools.py`)
- `bluetooth.adapters` - List Bluetooth adapters
- `bluetooth.adapter_power` - Power on/off
- `bluetooth.adapter_discoverable` - Set discoverable
- `bluetooth.scan_start` / `bluetooth.scan_stop`
- `bluetooth.devices` - List known devices
- `bluetooth.device_info` - Get device details (battery, RSSI)
- `bluetooth.pair` / `bluetooth.unpair`
- `bluetooth.trust` / `bluetooth.untrust`
- `bluetooth.connect` / `bluetooth.disconnect`
- `bluetooth.profile` - Set audio profile (a2dp-sink, hsp-hs)

### 3. Files Plugin (`jarvis_plugins/files_tools.py`)
- `files.list` - List directory contents
- `files.read` / `files.write` - Read/write files
- `files.delete` - Delete (trash by default)
- `files.copy` / `files.move` - Copy/move files
- `files.find` - Find files (fd)
- `files.grep` - Search content (ripgrep)
- `files.locate` - Quick locate (plocate)
- `files.trash_list` / `files.trash_restore` / `files.trash_empty`
- `files.xdg_dirs` - Get XDG user directories
- `files.mounts` - List mounts
- `files.mount` / `files.unmount` - Mount/unmount (sudo)

### 4. Packages Plugin (`jarvis_plugins/packages_tools.py`)
- `packages.installed` - List installed packages
- `packages.explicit` - List explicitly installed
- `packages.search` - Search repos
- `packages.search_aur` - Search AUR
- `packages.info` - Package details
- `packages.files` - List package files
- `packages.install` / `packages.install_aur` - Install packages
- `packages.remove` - Remove packages
- `packages.orphans` - Remove orphans
- `packages.updates` - Check updates
- `packages.updates_aur` - Check AUR updates
- `packages.upgrade` / `packages.upgrade_aur` - Full upgrade
- `packages.clean_cache` - Clean pacman cache

### 5. GitHub Push
- Commit all new plugin files
- Push to main branch

## Acceptance Criteria
- All 4 plugins load without errors
- Tools appear in dispatcher tool list
- Each tool maps to its API module correctly
- Capability declarations match API modules