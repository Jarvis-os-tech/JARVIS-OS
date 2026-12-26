# Historical Cutover Roadmap (Superseded)

**Date:** 2026-12-02
**Status:** Historical standalone-session and ISO proposal; not an active execution plan.
**Current plan:** [Omarchy to JARVIS Voice OS Roadmap](OMARCHY_TO_JARVIS_ISO_ROADMAP.md).

This document preserves an earlier proposal to replace Omarchy ownership and build a standalone JARVIS OS image. The current goal is to add a reliable voice-first JARVIS layer to the existing Omarchy session. Do not execute the cutover or ISO steps below as current requirements.

**Prerequisite spec:** [OMARCHY-OVERRIDE-REQUIREMENTS.md](OMARCHY-OVERRIDE-REQUIREMENTS.md) (historical).
**Validation companion:** [DEPLOYMENT-AND-VM-VALIDATION.md](DEPLOYMENT-AND-VM-VALIDATION.md) (historical).

---

## Phase 0: Pre-Flight Host Inspection & Safety Net
**Goal:** Capture host state masked by the sandbox, establish Btrfs rollback safety, and install missing build/virtualization tools without altering the active desktop.

1. **Inspect Unmasked Host User State (Run Directly on Host Shell):**
   * Check `~/.config/omarchy`, `~/.config/hypr`, `~/.config/systemd/user`, `~/.local/share/jarvis-runtime`, and `systemctl --user status` (all masked inside the agent sandbox).
   * Audit `/etc/systemd/system/jarvis-*.service` and `/etc/systemd/system/*.service` (which currently hold user-scoped `%h`/`%t` units under system scope) and `/usr/local/bin/jarvis*`.
2. **Create Pre-Cutover Snapshot & Git Baseline:**
   * Create a pre-change Snapper/Btrfs snapshot (`snapper -c root create -d "pre-jarvis-cutover" -t pre`).
   * Reconcile `.venv` working-tree symlink modification on branch `srinu-dev`.
   * Run baseline test suite (`pytest tests/`) to record passing tests before edits.
3. **Install Missing Host Tooling & Refresh Pacman DBs:**
   * Install missing packages: `hyprlock`, `hypridle`, `qemu-desktop`, `edk2-ovmf`, `squashfs-tools`, `libisoburn` (`xorriso`), `grub`, `mtools`.
   * Run `sudo pacman -Sy` so `/var/lib/pacman/sync/{core,extra,omarchy}.db` exist for `packaging/vm/build` (or update `vm/build` to maintain its own sync DBs).

**Gate 0:** Snapshot created, host `~/.config` + runtime venv audited, missing VM/ISO tools installed, baseline tests recorded.

---

## Phase 1: Path Normalization, Service Hygiene & Release Fixups
**Goal:** Eliminate broken dev paths, mis-scoped systemd units, and stale repo URLs so live runtime, mode switching, and updates work reliably.

1. **Eliminate Stale Path & Identity Hardcodes:**
   * Remove `/home/g0pi`, `~/JARVIS OS`, `JARVIS-OMA`, `/run/user/1000`, and `python3.13` hardcodes across `systemd/`, `bin/`, `control/`, `voice/os_speaker.py`, `shell/orbit/OrbitOverlay.qml`, `shell/vision_pip/VisionPip.qml`, `scripts/`, and `packaging/`.
   * Fix `harness/release_manager.py:25` (`DEFAULT_REPO_URL` -> `https://github.com/Jarvis-os-tech/JARVIS-OS.git`).
   * Fix `bin/hud-preview:4` (`readlink -f`), `scripts/system_monitor.py:48` (`config/monitoring.json`), and `bin/monitor` / `bin/control` / `bin/memory` / `bin/vision` venv resolution.
   * Clean up or retire broken `scripts/ctl.py` (`jarvis-oma.service` / missing `mode.py` exports).
2. **Normalize Systemd Units & `install.sh` / `mode.py`:**
   * Remove invalid user-scope `jarvis-*.service` files from `/etc/systemd/system/` and replace with clean system units (only where root/system scope is required) plus complete user units in `/usr/lib/systemd/user/` or `~/.config/systemd/user/`.
   * Remove `CPUAffinity=4-11` from `systemd/os-speaker.service`.
   * Update `scripts/install.sh` and `scripts/mode.py` to manage the full active service set (`voice`, `os-bridge`, `os-speaker`, `shell`, `widget-hud`, `monitor`, `device-bridge`, `api-agent`, `cli-agent`) and make `device-bridge` degrade cleanly when `pairing_credentials.json` is not present.
   * Implement missing `bin/jarvis-sysinfo` (or remove its calls in `Shell.qml:86` and `OrbitOverlay.qml:57`).

**Gate 1:** `jarvis status`, `jarvis doctor`, `scripts/mode.py`, and all systemd user units start cleanly without path errors or crash-loops.

---

## Phase 2: Override Omarchy & Establish JARVIS as Sole OS Controller
**Goal:** Remove Omarchy runtime ownership on the live system so Hyprland + JARVIS `shell/`/`widgets/`/`voice/`/`control/` run as a self-contained OS desktop.

1. **Decouple Desktop Shell & Widgets from Omarchy:**
   * Update `shell/Shell.qml`, `shell/HudPreview.qml`, `shell/launch.sh`, `bin/de`, and `widgets/backend.py` so JARVIS Desktop runs unconditionally (`Desktop.qml` / `standaloneMode: true`) without checking `omarchy/current/theme.name`.
   * Consolidate `TopBar.qml`, `SessionBar.qml`, `CyberDock.qml`, `LeftNav.qml`, `QuickActions.qml`, `ApplicationStage.qml`, and `CommandPalette.qml` to launch apps, search, screenshots, and power actions natively—removing all `omarchy-menu`, `omarchy launch`, and `omarchy-shell` dependencies.
   * Enable `NotificationCenter.qml` (`org.freedesktop.Notifications`), `SessionAuthentication.qml` (`PolkitAgent`), and `ExecutionAirlock.qml` unconditionally; wire `AgentBridge.qml` approval controls to backend IPC; disable competing Omarchy notification/OSD/dock plugins.
2. **Own Lock, Idle, Auth & Hardware Events:**
   * Deploy `display_server/hypr/minimal.lua` (with layer rules for all `jarvis-*` namespaces and unified keybinds) + `display_server/hypr/lock.conf` (`hyprlock`) + `display_server/hypr/idle.conf` (`hypridle`).
   * Add `/usr/lib/udev/rules.d/99-jarvis.rules` (`/dev/jarvis` permissions) and `/usr/share/polkit-1/actions/org.jarvis.*.policy`.
   * Refactor `control/system_control.py`, `control/tools.py`, `control/vision_app.py`, `skills/system_control.py`, `skills/system_power.py`, and `skills/skills.py` to execute via native `wpctl`/`pactl`, `brightnessctl`, `hyprsunset`, `control/bridge` DBus clients, `hyprctl`, `hyprlock`, and `systemctl`/`loginctl`.
   * Consolidate `voice/os_speaker.py` onto `control/bridge/` (`jarvis-os-bridge.service`) without touching frozen files (`voice/engine.py`, `voice/downstream.py`, `voice/echo_cancel.py`).
3. **Cut Over Live Login Session (SDDM / `greetd`):**
   * Install `/usr/share/wayland-sessions/jarvis-de.desktop` and switch SDDM autologin/session (or `greetd` with `config/greetd/config.toml.example`) from `omarchy.desktop` to `jarvis-de.desktop`.
   * Verify clean login → voice startup → widget lifecycle → lock/unlock → logout → emergency TTY recovery on the live host.

**Gate 2:** Live host boots directly into JARVIS Desktop with zero `omarchy-shell`/`omarchy-menu`/`omarchy` process dependencies, single DBus `Notifications` and `PolkitAgent` ownership, working voice + widgets + lock.

---

## Phase 3: Standalone Arch Packaging (`packaging/`)
**Goal:** Package the complete JARVIS OS stack as clean, reproducible Arch package(s) free of Omarchy dependencies.

1. **Fix `packaging/build-jarvis-de` & `packaging/PKGBUILD`:**
   * Commit canonical `ATTRIBUTION.md` at repo root.
   * Fix symlink-dangling `cp --parents -a` bug in `build-jarvis-de` (dereference or copy real targets `bin/de`, `bin/theme-setup`, `systemd/shell.service`, `bin/lock`, `display_server/hypr/*`).
   * Fix `HudPreview.qml` widget backend relative path (`../widgets/backend.py`).
   * Remove `'omarchy'` from `PKGBUILD` `depends` (move to `optdepends` only if dual-mode compatibility is kept); add `hyprlock`, `hypridle`, `portaudio`, and desktop portal deps.
2. **Split / Expand OS Packaging:**
   * Package normalized pillars (`kernel/`, `control/`, `voice/`, `memory/`, `harness/`, `shell/`, `widgets/`, `display_server/`, `bin/`, `systemd/`) into `/usr/lib/jarvis-os/` and `/etc/jarvis/` rather than shell-only files, plus install `vision.desktop`, udev rules, Polkit policies, and `greetd` config templates.
   * Test local install in a clean chroot / staging root (`pacman -U` dry/isolated verify).

**Gate 3:** `makepkg` produces clean `.pkg.tar.zst` artifact(s) with zero dangling symlinks, zero `/home/g0pi` paths, and zero hard `omarchy` dependency.

---

## Phase 4: Isolated KVM VM Build & Validation (`packaging/vm/`)
**Goal:** Build and boot a clean virtual disk image from the newly built Arch package(s) and verify full desktop/service integration inside KVM.

1. **Fix `packaging/vm/build` & `packaging/vm/install-init`:**
   * Decouple `[omarchy]` pacman repo/DB requirement in `vm/build` (use standard `core`/`extra` + local package repo).
   * Update `vm/install-init:43,45,56` from stale `/usr/lib/jarvis-de/ui/JarvisTheme.qml` to `/usr/lib/jarvis-de/shell/Theme.qml` (or `Desktop.qml`).
   * Gate `QT_QUICK_BACKEND=software` only when GL acceleration is absent; wire `shell.raw` overlay usage in `vm/launch` if keeping live-overlay testing.
2. **Build & Boot VM Guest:**
   * Run `packaging/vm/build` targeting a fresh `JARVIS_VM_DIR` (never reusing a dirty disk).
   * Launch with `packaging/vm/launch` and verify: auto-login, Hyprland start, single `jarvis-*` layer surfaces, `qs ipc` command palette, lock/unlock (`jarvis` preview password or `hyprlock`), `systemctl --user` service health, and `desktop.png` / `launcher.png` captures.
   * **Important Hygiene Rule:** Keep one unbooted `desktop.raw` snapshot strictly reserved for ISO generation so VM preview logs/screenshots never leak into the ISO.

**Gate 4:** Fresh VM guest boots cleanly in KVM under 2 GiB / 8 GiB memory targets with all core services active and verified screenshots/logs.

---

## Phase 5: Bootable ISO Creation & Live/Install Boot Testing (`packaging/iso/`)
**Goal:** Repair the ISO staging pipeline, generate a reproducible UEFI+BIOS live ISO, and verify both live boot and persistent target-disk installation in KVM before bare-metal deployment.

1. **Fix `packaging/iso/voice/stage` & ISO Boot Scripts:**
   * Replace stale pre-restructure paths (`upstream/ryoku`, `ui/jarvis_shell`, `ui/ada`, `jarvis_voice`, `core`, `voice_layer`) with the normalized 10-pillar directories (`kernel/`, `control/`, `voice/`, `memory/`, `harness/`, `shell/`, `widgets/`, `department_agents/`, `display_server/`, `youtube_brain/`).
   * Eliminate the `realpath` `/usr` copy bug (`stage:17-18`) and hardcoded `python3.13` (`stage:21`, `onboard:41`, `start-setup:5`).
   * Add missing storage/VM kernel modules (`virtio_blk`, `virtio_pci`, `ext4`, `nvme`) to `packaging/iso/build:39` and `packaging/iso/init:11`, plus `|| true` guard on `blkid -L JARVIS_HOME`.
   * Match kernel release `$kver` to the guest image kernel rather than failing on host kernel mismatch (`build:26`).
   * Fix `iso/preview` (`QEMU_MODULE_DIR` guard and OVMF firmware auto-detection) and `iso/voice/{hyprland.lua,setup.py,KeySetup.qml,projects}` (Chromium `--no-sandbox` after `chmod`, non-repeating onboarding when `profile.json` + `env` exist, unified `profile.json` schema).
2. **Build & Verify ISO (`packaging/iso/build` + `packaging/iso/preview`):**
   * Generate ISO + `.sha256` from the **unbooted** verified `desktop.raw`.
   * Boot ISO in KVM UEFI mode (`OVMF`) with persistent `JARVIS_HOME` virtual disk and PipeWire audio passthrough (`iso/preview`).
   * Verify: first-boot onboarding (`welcome.html` / `setup.py` / profile persistence), reboot retention on `JARVIS_HOME` without re-triggering onboarding, voice capture/playback/barge-in, widget interactions, Polkit/Airlock approvals, and target-disk installation + independent reboot from virtual disk.
3. **Final Bare-Metal Boot Cutover:**
   * Verify SHA-256 checksum, keep emergency recovery TTY + prior Btrfs snapshot available, then flash/boot on target hardware and re-validate physical microphone, GPU, display hotplug, and suspend/lock behavior.

**Gate 5:** Reproducible `JARVIS_OS` ISO boots in UEFI/BIOS KVM, installs cleanly to a disposable virtual disk, reboots independently, passes voice/widget/lock/recovery acceptance checks, and is ready for physical hardware boot.
