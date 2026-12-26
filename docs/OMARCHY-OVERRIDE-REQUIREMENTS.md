# Historical Omarchy Override Requirements (Superseded)

**Date:** 2026-12-02
**Status:** Historical audit and standalone-OS proposal; not current product requirements.
**Current product authority:** [`/home/gopi/Jarvis/docs/prd.md`](../../Jarvis/docs/prd.md).
**Current integration plan:** [Omarchy to JARVIS Voice OS Roadmap](OMARCHY_TO_JARVIS_ISO_ROADMAP.md).

This document records an earlier proposal to replace Omarchy runtime ownership. Current scope is an additive, reversible voice-first integration that preserves Omarchy's session and facility owners. Its override, login-manager, standalone-session, and ISO steps are not approved implementation requirements.
> **Attribution & License Notice:** Preserve upstream notices per `LICENSE` and `PROVENANCE.json`, including **CSE-OS by CSE-OS Contributors, adapted from Founder OS by Adam M. Adamek (Impact Brussels ASBL)**, `omarchy-voice` (MIT), and applicable desktop component licenses.  

---

## 1. Verified Host & Runtime Baseline

Measured inside the workspace sandbox on `2026-12-02`:

| Component | Observed State | Implication for Override |
|---|---|---|
| **OS & Kernel** | `Omarchy` (`VERSION_ID=4.5.0`, `ID_LIKE=arch`), kernel `7.2.15-1-omarchy` (`linux-omarchy 7.2.15-1`) | Host runs Omarchy 4.5.0 with Lua Hyprland configs; guest VM/ISO kernel must match host modules if `iso/build` compares `vmlinuz`. |
| **Compositor & Shell** | `hyprland 0.56.2-4`, `quickshell 0.3.2.r7.g2b4501a-1`, `xdg-desktop-portal-hyprland 1.4.1-2`, `uwsm 0.27.1-1` | Core Wayland compositor and Quickshell runtime are already installed. |
| **Display Manager** | `sddm 0.21.0-7` (`/etc/systemd/system/display-manager.service -> sddm.service`); `/etc/greetd` **absent**; `autologin.conf` launches `User=gopi`, `Session=omarchy.desktop` | Live override must either register a standalone `/usr/share/wayland-sessions/jarvis-de.desktop` in SDDM or install and switch to `greetd`. |
| **Locking** | `hyprlock` **not installed**; `/usr/bin/omarchy-system-lock` calls `omarchy-shell lock lock` | `packaging/PKGBUILD` currently depends on `hyprlock`; must install `hyprlock` (and `hypridle`) before cutting over locking/idle. |
| **Audio & Security** | `pipewire 1:1.6.9-1`, `pipewire-pulse`, `wireplumber 0.5.18-1`, `polkit 128-1`, `snapper 0.13.2-1` (`/etc/snapper/configs/root`), `btrfs-progs 7.1-1` | Audio, Polkit, and Snapper/Btrfs rollback infrastructure are present on host. |
| **Python Runtime** | System `/usr/bin/python` is `Python 3.14.8` (without `pip` or runtime deps); `.venv` symlink points to `/home/gopi/.local/share/jarvis-runtime/venv` (masked in sandbox) | `packaging/iso/voice/{stage,onboard,start-setup}` hardcode `python3.13` and must be updated to `python3` / dynamic version detection. |
| **Kernel Driver (`/dev/jarvis`)** | `/dev/jarvis` and `/sys/class/misc/jarvis` **not present**; no C/DKMS module source in repo | `kernel/jarvis_dev.py` is currently a userspace client only; must either ship DKMS + udev rule or back telemetry with native `/proc/pressure/*`, `cgroups v2`, and `/sys/class/*`. |
| **Virtualization & ISO Tools** | `/dev/kvm` and `/usr/lib/initcpio/busybox` and `/usr/lib/chromium` present; `qemu-system-x86_64`, `edk2-ovmf`, `xorriso`, `squashfs-tools`, `grub`, `mtools` **missing** | VM and ISO builds cannot execute until these Arch packages are installed. |
| **Pacman Sync DBs** | `/var/lib/pacman/sync/` contains only `offline.db`; `core.db`, `extra.db`, `omarchy.db`, `multilib.db` **missing** | `packaging/vm/build` fails immediately until `pacman -Sy` populates sync DBs or `vm/build` fetches/generates its own sync DBs. |
| **Systemd Units on Host** | `/etc/systemd/system/` contains copied `jarvis-*.service` & unprefixed `*.service` units using `%h`, `%t`, and `PartOf=graphical-session.target`; `/usr/lib/systemd/user` has **0** `jarvis-*` units | User-unit specifiers (`%h` -> `/root`) and `graphical-session.target` are invalid in `/etc/systemd/system/`; scope must be cleanly separated. |
| **Sandbox-Masked User Paths** | `~/.config/{omarchy,hypr,systemd/user}` and `~/.local/share/jarvis-runtime` (and `.venv` contents) were masked by the sandbox | Must be audited directly on the live host before applying overrides (`~/.local/bin/jarvis*` symlinks currently point to `~/.local/share/jarvis-runtime/{current,releases/...}`). |

---

## 2. Subsystem Ownership Matrix (Current Conflicts vs. Sole Controller Target)

To eliminate double-started daemons, competing DBus claims, and theme-gated UI behavior, every facility must have **one** unambiguous owner:

| Subsystem | Current Split / Conflict | Target JARVIS OS Sole Owner | Required Override Action |
|---|---|---|---|
| **Display Manager & Session** | SDDM (`omarchy.desktop` via `uwsm`) + `config/omarchy/hooks/post-boot.d/20-jarvis-shell` vs. unused `config/greetd/config.toml.example` | `greetd` (for ISO/standalone) or SDDM launching `/usr/share/wayland-sessions/jarvis-de.desktop` -> `/usr/bin/jarvis-de` | Deploy `jarvis-de.desktop`, remove reliance on `omarchy` post-boot hook, configure `greetd` in VM/ISO builds. |
| **Compositor & Keybinds** | `/usr/share/omarchy/{config,default}/hypr/*.lua` + `~/.config/hypr/bindings.lua` (mutated at runtime by `Island.qml`) vs. `display_server/hypr/minimal.{conf,lua}` | Standalone JARVIS Hyprland config (`display_server/hypr/`) | Ship complete Hyprland config (monitors, input, window/layer rules for all `jarvis-*` namespaces, binds), remove runtime mutation of `bindings.lua`, unify `SUPER+V` / `SUPER+SHIFT+V`. |
| **Desktop Shell Entry** | `bin/de` sets `omarchy theme set jarvis`; `shell/Shell.qml:10-12` & `shell/HudPreview.qml:17-21` gate visibility on `~/.local/state/omarchy/current/theme.name == "jarvis"`; `shell/launch.sh` defaults to `Theme.qml` | `bin/de` -> `jarvis-shell.service` -> `shell/Desktop.qml` (`HudPreview { standaloneMode: true }`) | Remove `followOmarchyTheme` gating in standalone mode; stop invoking `omarchy theme set jarvis` and `20-jarvis-shell-theme.sh`. |
| **Top Bar, Workspaces, Dock & Launcher** | `omarchy.bar` & `omarchy.dock` (`config/omarchy/shell.json`) + `TopBar.qml`/`CyberDock.qml`/`LeftNav.qml`/`QuickActions.qml` calling `omarchy-menu` & `omarchy launch` vs. `SessionBar.qml` & `ApplicationStage.qml` & `CommandPalette.qml` | Consolidated `SessionBar` + `TopBar` + `CyberDock` + `ApplicationStage` + `CommandPalette` | Disable `omarchy.bar`/`omarchy.dock`/`glass-dock`; replace all `omarchy-menu` and `omarchy launch` subprocesses in QML with native XDG desktop launching (`DesktopEntries` / `systemd-run`) and JARVIS IPC. |
| **Notifications (`org.freedesktop.Notifications`)** | 4-way split: `omarchy.notifications`, `config/omarchy/plugins/omarchy-dynamic-island/Notifications.qml`, `shell/island/Notifications.qml`, `shell/NotificationCenter.qml` (gated on `standaloneMode`) | Single JARVIS `NotificationServer` in `shell/NotificationCenter.qml` (or unified Island/HUD notification bridge) | Remove `standaloneMode`-only gate; stop disabling/re-enabling `omarchy.notifications` via `omarchy-plugin-disable`; ensure no other daemon claims `org.freedesktop.Notifications`. |
| **OSD (Volume, Brightness, Mic)** | `omarchy.osd` vs. `Island.qml` (`IpcHandler { target: "osd" }`) vs. `widgets/Widgets.qml` | Unified JARVIS OSD/HUD handler via `jarvis-hud-preview` / native QML OSD | Route hardware keybinds, PipeWire, and `brightnessctl` directly to JARVIS OSD IPC; remove `omarchy osd` references. |
| **Lock Screen & Idle** | `omarchy-system-lock` (`omarchy-shell lock lock`), `omarchy-shell lock isLocked`, `shell.json` `idle:{lock:300,screensaver:150}`, `omarchy toggle idle` | `hyprlock` (`display_server/hypr/lock.conf`) + JARVIS `hypridle` config/unit + `loginctl LockedHint` / `pgrep -x hyprlock` | Install `hyprlock` + `hypridle`; update `bin/lock`, `control/tools.py`, `control/vision_app.py`, and `skills/system_power.py` to prefer JARVIS lock state over `omarchy-system-lock` / `omarchy-shell`. |
| **Polkit & Privilege Elevation** | `SessionAuthentication.qml` (`PolkitAgent`, gated to `standaloneMode`) + `ExecutionAirlock.qml` vs. Tk `bin/askpass` (`sudo -A`) + external polkit agents (`polkit-gnome`/`hyprpolkitagent`) | Always-active `SessionAuthentication.qml` (`/org/jarvis/PolkitAgent`) + `ExecutionAirlock.qml` + `pkexec`/Polkit `.policy` rules | Enable `SessionAuthentication.qml` unconditionally in `HudPreview.qml`; ship Polkit `.policy` rules; fix `AgentBridge.qml` stubbed approval buttons; retire or re-theme `bin/askpass` without hardcoded `/home/g0pi`. |
| **System Controls & Telemetry** | `control/system_control.py`, `skills/system_control.py`, `skills/skills.py`, `control/capabilities.py`, `control/discovery.py` call `omarchy` CLIs & read `~/.local/state/omarchy/` | Native Linux primitives: `wpctl`/`pactl`, `brightnessctl`, `hyprsunset`, `control/bridge/{network,bluetooth}_control.py` (DBus), `hyprctl`, `$XDG_STATE_HOME/jarvis/` | Replace all `omarchy` subprocess calls and `/usr/share/omarchy` discovery in `control/` and `skills/` with native OS/DBus/Hyprland handlers. |
| **OS Event Reactor (`dbus`, `udev`, `journal`, `fs`)** | Duplicated across `control/bridge/` (`dbus_fast`, `pyudev`, `inotify_simple`, `journalctl`) and `voice/os_speaker.py` (`dbus-monitor`, `dbus_next`, `udevadm`, `nmcli`) | `control/bridge/` (`os-bridge.service`) as sole OS event collector publishing to `voice/os_speaker` & `control.sock` | Strip redundant polling/subprocess monitors from `voice/os_speaker.py`; remove `~/.local/state/omarchy/current/theme` watch from `control/bridge/fs_watcher.py:72`; ship udev rule for `/dev/jarvis`. |
| **Packaging & Updates** | `packaging/PKGBUILD` depends on `'omarchy'`; `harness/release_manager.py` points to `JARVIS-OMA.git`; `systemd/` mixes system & user scopes with `/home/g0pi` | Split Arch packages (`jarvis-os-base`, `jarvis-os-voice`, `jarvis-os-shell`, `jarvis-os-control`) installed to `/usr/lib/jarvis-os` & `/etc/jarvis`, zero `omarchy` dependency | Fix `DEFAULT_REPO_URL`, separate system vs user systemd units, fix all hardcoded user paths, and remove `sitecustomize.py` shim once imports are verified. |

---

## 3. Required System Packages & Host Prerequisites

### 3.1 Missing Packages Required on Host (for Full Override, VM Build & ISO Build)
1. **Desktop & Lock/Idle:** `hyprlock`, `hypridle` (plus `greetd` if testing greetd display-manager flow on host or inside VM/ISO).
2. **VM Build & Runtime:** `qemu-desktop` (or `qemu-base` + `qemu-ui-sdl` + `qemu-hw-display-virtio-vga-gl` / `qemu-system-x86_64`), `edk2-ovmf`.
3. **ISO Build:** `squashfs-tools` (`mksquashfs`), `libisoburn` (`xorriso`), `grub` (`/usr/lib/grub/{i386-pc,x86_64-efi}` and `grub-mkimage`), `mtools` (`mmd`, `mcopy`).
4. **Python / Audio / Auth Runtime Dependencies (in packaged venv or system Python):** `portaudio` (for `sounddevice`), `tk` (only while `bin/askpass` Tk fallback remains), `pytest` & `pytest-asyncio` (if `scripts/behavior_gate.py` runs during `jarvis update`).
5. **Pacman Sync State:** Synchronized `/var/lib/pacman/sync/{core,extra}.db` (and optionally `omarchy.db` only until `[omarchy]` repo coupling is removed from `packaging/vm/build`).

---

## 4. Exhaustive Code & Config Override Requirements

### 4.1 Shell, HUD, Widgets & Omarchy Config (`config/omarchy/`, `shell/`, `widgets/`)
1. **Remove Theme Gating & Omarchy Hook Reliance:**
   * `shell/Shell.qml:10-12,63`: Decouple `visible: isJarvisTheme` from `~/.local/state/omarchy/current/theme.name`.
   * `shell/HudPreview.qml:17-21,178-206,451-454,527-547,792-798,832-836`: Enable `NotificationCenter`, `SessionBar`, `SessionAuthentication`, lock, and logout unconditionally in JARVIS OS mode instead of gating behind `standaloneMode` / `activeTheme === "jarvis"`.
   * `bin/de:12-25`, `bin/theme-setup:5-24`, `shell/launch.sh:11-13`: Stop invoking `omarchy theme set jarvis`; launch `shell/Desktop.qml` directly as the default desktop shell.
   * `config/omarchy/shell.json` & `config/omarchy/hooks/theme-set.d/20-jarvis-shell-theme.sh`: Deprecate for standalone JARVIS OS (retain only as optional compatibility adapter if dual-booting/testing inside Omarchy).
2. **Replace `omarchy-menu` / `omarchy launch` / `omarchy-shell` Calls in QML & Widgets:**
   * `shell/TopBar.qml:96,268`: Fix workspace dispatch syntax (`Hyprland.dispatch("workspace " + wsBox.wsNum)` or verified `hl.dsp.focus` binding) and replace `["omarchy-menu", "toggle", "setup.power"]` with native JARVIS power overlay/palette.
   * `shell/CyberDock.qml:59,70,103,114,125,136`: Replace `omarchy-menu toggle root|search` and `omarchy launch browser ...` with `CommandPalette` / `ApplicationStage` and `xdg-open` / browser binary launch.
   * `shell/LeftNav.qml:14-21` & `shell/QuickActions.qml:42-157`: Replace `omarchy launch ...`, `omarchy capture screenshot`, and `omarchy-menu` with native `grim`/`slurp` screenshot helpers, XDG app launch, and JARVIS HUD actions.
   * `shell/AgentsStatusPanel.qml:35`: Remove `omarchy-update-agent` special case.
   * `shell/island/Island.qml:463,516-524,596-616` & `shell/island/Notifications.qml:219`: Remove `$OMARCHY_PATH/bin/omarchy-plugin-disable`, `omarchy-capture-screenrecording`, `omarchy-hyprland-focus-app`, and runtime writes to `~/.config/hypr/bindings.lua`.
   * `shell/island/AgentBridge.qml:162-170`: Wire `allowPending` / `denyPending` to real backend approval IPC (`widgets/backend.py` / `control.sock`), not local UI state only.
   * `shell/HudPreview.qml:445,524,846`: Fix `Quickshell.shellPath("widgets/backend.py")` -> `Quickshell.shellPath("../widgets/backend.py")` so packaged `/usr/lib/jarvis-de/{shell,widgets}` resolves correctly.
   * `shell/Shell.qml:86` & `shell/orbit/OrbitOverlay.qml:57`: Implement `bin/jarvis-sysinfo` (referenced by both files, currently missing in repo) or switch to native `/proc` / `Quickshell` telemetry.
   * `widgets/backend.py:250-306` & `skills/domains/widgets.py:18` & `harness/evolution.py:60`: Remove hard dependency/fallback on `omarchy-shell` and `~/.local/state/omarchy/current/theme.name`.

### 4.2 Compositor & Display Server (`display_server/`)
1. **Expand `display_server/hypr/minimal.lua` & `minimal.conf` into Full OS Compositor Config:**
   * Add `layerrule` entries for all JARVIS namespaces: `jarvis-os-shell`, `jarvis-core`, `jarvis-hud`, `jarvis-session-bar`, `jarvis-notifications`, `jarvis-dynamic-island`, `jarvis-aura-orbit`, `jarvis-command-palette`, `jarvis-execution-airlock`, `jarvis-authentication`, `jarvis-task-canvas`.
   * Start the full session service graph (`jarvis-shell.service`, `jarvis-voice.service`, `jarvis-os-bridge.service`, `jarvis-widget-hud.service`, `hypridle`) via systemd user target or `hl.on("hyprland.start", ...)`.
   * Reconcile conflicting keybindings (`minimal.lua` `SUPER + V` vs `bindings.lua.example` `SUPER + SHIFT + V` vs `control/omarchy_skill.py:21` note reserving `SUPER+H`).
2. **Lock & Idle Configuration:**
   * Keep `display_server/hypr/lock.conf` (`jarvis-lock.conf`), add `display_server/hypr/idle.conf` for `hypridle`, and update `bin/lock` so `hyprlock` / native session lock is primary without calling `/usr/share/omarchy/bin/omarchy-system-lock`.

### 4.3 Control, Skills, Voice & Kernel (`control/`, `skills/`, `voice/`, `kernel/`)
1. **Replace Omarchy CLI Fast Paths in `control/` & `skills/`:**
   * `control/system_control.py:95-445,726`: Replace `omarchy brightness`, `omarchy toggle {nightlight,idle,notification-silencing,touchpad,bar}`, `omarchy bluetooth power`, `omarchy audio output sink`, and `omarchy notification dismiss` with `brightnessctl`, `hyprsunset`, `systemd-inhibit`/`hypridle`, internal DND state, `control/bridge/bluetooth_control.py`, `hyprctl` input config, `Shell` IPC, and `wpctl`/`pactl`.
   * `control/tools.py:388-397,490,507,2602-2639,2896-2911,3158,4620-4644` & `control/vision_app.py:54-64`: Replace `omarchy launch`, `omarchy_cli`, `omarchy-shell lock isLocked`, `omarchy shell hide`, and `omarchy-system` / `omarchy-system-lock` priority with native `hyprlock`/`loginctl`/`systemctl` and XDG desktop execution.
   * `skills/system_control.py`, `skills/system_power.py`, `skills/skills.py`, `connectors/browser.py:16`: Migrate `omarchy-launch-webapp`, `omarchy-reminder`, `~/.local/state/omarchy/todos.json`, `omarchy-theme-*`, `omarchy-menu-keybindings`, and `ac.control-panel` scripts to `$XDG_STATE_HOME/jarvis/`, `hyprctl -j binds`, and native DBus/systemd APIs.
   * `control/capabilities.py`, `control/discovery.py`, `control/omarchy_skill.py`, `control/diagnostics.py:739`, `harness/{personas,prompt_style}.py`: Refactor OS capability discovery away from `/usr/share/omarchy` and `omarchy` binary checks to native Hyprland + JARVIS OS introspection.
   * `control/security.py:100-113`: Replace `'linux-omarchy'` protection with the active OS kernel package name (`'linux'` / `'linux-omarchy'` / `'linux-jarvisos'`).
2. **Respect Frozen Voice Core While Removing Omarchy Shell Hooks:**
   * **Protected / Frozen Files (DO NOT MODIFY without separate explicit approval):** `voice/engine.py`, `voice/downstream.py`, `voice/echo_cancel.py` (per `docs/designs/jarvis-ryoku-build-context.md` and `control/omarchy_skill.py:46`).
   * `voice/daemon.py:2894`: Replace `omarchy-shell -q vision-pip setState` subprocess call with native `jarvis-hud-preview` / `vision_pip` socket/IPC broadcast.
   * `voice/os_speaker.py`: Remove duplicate `dbus-monitor`, `udevadm`, `nmcli`, and `journalctl` subprocess loops (`L236,310,374,403,426,470`) and wire `os_speaker` to subscribe directly to `control/bridge/` (`jarvis-os-bridge.service`).
   * `control/bridge/fs_watcher.py:72`: Watch `$XDG_STATE_HOME/jarvis/theme` alongside or instead of `~/.local/state/omarchy/current/theme`.
3. **Auth, Polkit, Udev & Kernel Substrate:**
   * Enable `SessionAuthentication.qml` (`PolkitAgent`) unconditionally; deploy `/usr/share/polkit-1/actions/org.jarvis.*.policy` for package/service/snapshot actions.
   * Deploy `/usr/lib/udev/rules.d/99-jarvis.rules` (`SUBSYSTEM=="misc", KERNEL=="jarvis", GROUP="jarvis", MODE="0660"`) and fix `kernel/self_healer.py:304-309` `PROTECTED_COMM` to include `quickshell`, `qs`, `jarvis-shell`, and `hyprlock`.
   * Fix `control/privileged.py:22` (`ASKPASS_BIN`) and `bin/askpass:2` so `/home/g0pi` is removed and Polkit is primary.

### 4.4 Identity, Path Normalization & Systemd (`systemd/`, `bin/`, `scripts/`, `sitecustomize.py`)
1. **Remove All Hardcoded Dev Paths & Old Brand Identities:**
   * Purge `/home/g0pi`, `~/JARVIS OS` (with space), `JARVIS-OMA`, `/run/user/1000`, and `python3.13` across: `systemd/{os-speaker,monitor}.service`, `bin/{askpass,control,memory,vision,voice}`, `shell/orbit/OrbitOverlay.qml:57,85`, `shell/vision_pip/VisionPip.qml:31-33,67,75`, `voice/os_speaker.py:32`, `voice/config.py:108`, `control/{privileged.py:22,config.py,nlu.py:549}`, `connectors/api_anything.py:41-44`, `department_agents/memory/agents/a5_day_rollover_compactor.py:37`, `scripts/{mode.py:24,standby-toggle:2,ctl.py,system_monitor.py:48}`, `harness/release_manager.py:25`, and `packaging/PKGBUILD:1`.
2. **Fix Systemd Unit Scopes & Targets:**
   * Clean `/etc/systemd/system/` of mis-scoped user units (`%h`, `%t`, `PartOf=graphical-session.target`).
   * Separate true **system** units (`/usr/lib/systemd/system/`: e.g. system monitor, snapshot helper, greetd/logind hooks) from **user** units (`/usr/lib/systemd/user/`: `voice`, `shell`, `os-bridge`, `os-speaker`, `widget-hud`, `device-bridge`, `monitor`, `api-agent`, `cli-agent`) pointing to `/usr/lib/jarvis-os` (packaged) or `%h/.local/share/jarvis-runtime/current` (user runtime).
   * Remove `CPUAffinity=4-11` from `systemd/os-speaker.service:12` so 2-vCPU VMs and laptops do not fail or pin invalid CPUs.
3. **Retire `sitecustomize.py` Shim After AST Verification:**
   * Verify zero live imports depend on `core`, `voice_layer`, `jarvis_control`, `jarvis_os_bridge`, `jarvis_memory`, `orchestration`, `departments`, `widget_engine`, or `proactive`, then remove `sitecustomize.py`.
