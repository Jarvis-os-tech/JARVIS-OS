# Historical Deployment, Packaging & VM Validation Audit (Superseded)

**Date:** 2026-12-02
**Status:** Historical audit; host observations and findings require revalidation.
**Current plan:** [Omarchy to JARVIS Voice OS Roadmap](OMARCHY_TO_JARVIS_ISO_ROADMAP.md).

This document preserves earlier package, VM, and ISO findings. The active product goal is to convert the existing Omarchy desktop into a voice-first JARVIS experience, not to build or install a standalone ISO. Do not treat the steps below as current tasks; recheck any finding against the current source and host before reuse.

**Historical companion docs:** [OMARCHY-OVERRIDE-REQUIREMENTS.md](OMARCHY-OVERRIDE-REQUIREMENTS.md) · [JARVIS-OS-CUTOVER-ROADMAP.md](JARVIS-OS-CUTOVER-ROADMAP.md)
---

## 1. Critical Blockers Found in Current Pipeline

| Area | File & Line | Defect / Blocker | Required Fix |
|---|---|---|---|
| **Arch Package Build** | [packaging/build-jarvis-de](file:///home/gopi/Projects/JARVIS-OS/packaging/build-jarvis-de#L12-L15) | `cp --parents -a` copies symlinks (`bin/jarvis-de -> de`, `bin/jarvis-theme-setup -> theme-setup`, `systemd/jarvis-shell.service -> shell.service`) without their targets, creating **3 dangling symlinks** in `/usr/lib/jarvis-de`. Also omits `bin/lock`, `display_server/hypr/lock.conf`, `bin/hud-preview`, `bin/vision`, and `packaging/vision.desktop`. | Copy targets (`bin/de`, `bin/theme-setup`, `systemd/shell.service`, `bin/lock`, `display_server/hypr/lock.conf`) or dereference via `cp -L`; commit `ATTRIBUTION.md` at repo root. |
| **QML Relative Path** | [shell/HudPreview.qml](file:///home/gopi/Projects/JARVIS-OS/shell/HudPreview.qml#L445) | Calls `Quickshell.shellPath("widgets/backend.py")` (also at lines `524`, `846`), which resolves inside `shell/` instead of sibling `widgets/`. | Change to `Quickshell.shellPath("../widgets/backend.py")`. |
| **Missing Telemetry Binary** | [shell/Shell.qml](file:///home/gopi/Projects/JARVIS-OS/shell/Shell.qml#L86) | Invokes `~/.local/bin/jarvis-sysinfo` (also at [OrbitOverlay.qml](file:///home/gopi/Projects/JARVIS-OS/shell/orbit/OrbitOverlay.qml#L57)), which does not exist in `bin/`. | Implement `bin/jarvis-sysinfo` or replace with direct `/proc` / `Quickshell` read. |
| **PKGBUILD Dependencies** | [packaging/PKGBUILD](file:///home/gopi/Projects/JARVIS-OS/packaging/PKGBUILD#L1-L22) | Hard-depends on `'omarchy'` and `'hyprlock'` (not installed on host); omits `'portaudio'`; only packages `shell`/`widgets`. | Remove `'omarchy'` from `depends`; split or expand package to include `voice/`, `control/`, `kernel/`, `memory/`, `harness/`, `systemd/`, `polkit`, `udev`. |
| **VM Installer Script** | [packaging/vm/build](file:///home/gopi/Projects/JARVIS-OS/packaging/vm/build#L14-L26) | Copies `/var/lib/pacman/sync/{core,extra,omarchy}.db` (missing on host; only `offline.db` exists) and pulls `[omarchy]` repo. | Support `fakeroot pacman -Sy` into `$vm/db` and decouple `[omarchy]` repo. |
| **VM First-Boot Hook** | [packaging/vm/install-init](file:///home/gopi/Projects/JARVIS-OS/packaging/vm/install-init#L43-L56) | Checks `/usr/lib/jarvis-de/ui/JarvisTheme.qml` (pre-restructure path) instead of `/usr/lib/jarvis-de/shell/Theme.qml`; forces `QT_QUICK_BACKEND=software` (`L30`). | Update to `shell/Theme.qml` (or `Desktop.qml`); only force software backend when GL is unavailable. |
| **ISO Staging Script** | [packaging/iso/voice/stage](file:///home/gopi/Projects/JARVIS-OS/packaging/iso/voice/stage#L10-L28) | References deleted `upstream/ryoku/`, stale `ui/{jarvis_shell,jarvis_widgets,omarchy-jarvis-island,ada}`, pre-restructure dirs (`core`, `voice_layer`, `jarvis_control`, `jarvis_memory`, `orchestration`, `departments`), hardcoded `python3.13` (host is `3.14.8`), AND `realpath` on venv python resolves to `/usr/bin/python`, making `cp -a` copy **`/usr`** into `$out/python`! | Rewrite to stage directly from repo root's normalized pillars + dynamic Python version + isolated venv copy without `realpath` traversing to `/usr`. |
| **ISO Initramfs Modules** | [packaging/iso/build](file:///home/gopi/Projects/JARVIS-OS/packaging/iso/build#L39) | Module list (`iso/build:39` & `iso/init:11`) omits `virtio_blk`, `virtio_pci`, `ext4`, and `nvme`, and `iso/build:26` fails if host and guest kernel versions differ. | Add `virtio_blk virtio_pci ext4 nvme` and match `$kver` to the guest image's kernel. |
| **ISO Runtime Launchers** | [packaging/iso/voice/hyprland.lua](file:///home/gopi/Projects/JARVIS-OS/packaging/iso/voice/hyprland.lua#L1-L9) | `dofile("/opt/voice-os/resize.lua")` fails (file missing); unconditionally runs `start-setup` on every boot; `start-setup:5` & `onboard:41` hardcode `python3.13` and `-m voice_layer`; `Desktop.qml:1` imports `"jarvis_shell"`; `setup.py`/`KeySetup.qml`/`projects` launch Chromium without `--no-sandbox` (broken after squashfs `chmod -R a+rX`). | Remove missing `resize.lua` `dofile`; gate onboarding on missing `profile.json`/`env`; use `python3 -m voice`; align `Desktop.qml` import to `shell`; pass `--no-sandbox` for squashfs Chromium or restore sandbox setuid cleanly. |
| **ISO Preview Script** | [packaging/iso/preview](file:///home/gopi/Projects/JARVIS-OS/packaging/iso/preview#L15-L20) | Unconditionally sets `QEMU_MODULE_DIR` (fails if `host-modules` absent) and hardcodes `/usr/share/edk2/x64/OVMF.4m.fd`. | Guard `QEMU_MODULE_DIR` with `if [[ -d ... ]]` and auto-detect available OVMF firmware paths. |
| **Release Manager URL** | [harness/release_manager.py](file:///home/gopi/Projects/JARVIS-OS/harness/release_manager.py#L25) | `DEFAULT_REPO_URL` points to `JARVIS-OMA.git` instead of `JARVIS-OS.git`; `verify_health` requires `jarvis-device-bridge.service` (omitted by `install.sh` and crashes without `pairing_credentials.json`). | Point to `https://github.com/Jarvis-os-tech/JARVIS-OS.git` and align service health requirements with installed units. |
| **Installer & Mode Scripts** | [scripts/install.sh](file:///home/gopi/Projects/JARVIS-OS/scripts/install.sh#L177-L180) | Installs only `jarvis-voice.service` and broken `jarvis-monitor.service` (`%h/JARVIS OS`), omitting `device-bridge`, `os-bridge`, `os-speaker`, `shell`, `widget-hud`, `api-agent`, `cli-agent`; creates `$INSTALL_DIR/.venv` instead of `$RUNTIME_ROOT/venv`. [scripts/mode.py](file:///home/gopi/Projects/JARVIS-OS/scripts/mode.py#L24) defaults `TEST_ROOT` to `~/JARVIS OS`; [scripts/ctl.py](file:///home/gopi/Projects/JARVIS-OS/scripts/ctl.py#L256) crashes with `ImportError`. | Align `install.sh`, `mode.py`, and `systemd/*.service` on shared paths, full service set, and XDG/system layout; retire or repair `ctl.py`. |
| **Systemd Units & CLI Wrappers** | [systemd/os-speaker.service](file:///home/gopi/Projects/JARVIS-OS/systemd/os-speaker.service#L8-L12) | Hardcodes `/home/g0pi/JARVIS OS` and `CPUAffinity=4-11` (invalid on 2-vCPU VM). [systemd/monitor.service](file:///home/gopi/Projects/JARVIS-OS/systemd/monitor.service#L8-L9) hardcodes `%h/JARVIS OS`. [bin/hud-preview](file:///home/gopi/Projects/JARVIS-OS/bin/hud-preview#L4) breaks when invoked via symlink. [scripts/system_monitor.py](file:///home/gopi/Projects/JARVIS-OS/scripts/system_monitor.py#L48) reads deleted `configs/monitoring.json`. | Remove `/home/g0pi`, `JARVIS OS`, and `CPUAffinity=4-11`; fix `readlink -f` in `bin/hud-preview`; fix `config/monitoring.json` path; fix system vs user scope in `/etc/systemd/system/`. |

---

## 2. Host Tooling & Pre-Flight Verification Commands

Run these **read-only** checks outside the sandbox before modifying live config or running any build script:

```bash
# 1. Inspect user-home configs & systemd state that are masked inside the sandbox
ls -la ~/.config/omarchy ~/.config/hypr ~/.config/systemd/user ~/.local/share/jarvis-runtime ~/.local/bin
systemctl --user list-units 'jarvis-*' 'omarchy-*' pipewire wireplumber --all

# 2. Inspect existing system-scope systemd units placed in /etc/systemd/system/
ls -la /etc/systemd/system/jarvis-* /etc/systemd/system/*bridge* /etc/systemd/system/*speaker* /etc/systemd/system/*shell*

# 3. Verify Python venv dependencies
.venv/bin/python --version
.venv/bin/python -m pip list

# 4. Verify required Arch tools for VM & ISO pipelines
for cmd in qemu-system-x86_64 xorriso mksquashfs grub-mkimage mmd mcopy makepkg fakeroot debugfs hyprlock hypridle; do
    command -v "$cmd" || echo "MISSING: $cmd"
done
ls -la /usr/share/edk2*/x64/OVMF*.fd /usr/lib/grub /var/lib/pacman/sync/ 2>&1 || true
```

---

## 3. Safe Validation Workflow (Zero Live-Host Corruption)

Follow these isolation guardrails at every stage so testing never breaks your active host session or leaks state into distributed images:

### Stage A — Live Repo & Syntax Checks (Safe Anytime)
```bash
# 1. Run test suite in current workspace
.venv/bin/python -m pytest tests/

# 2. Validate systemd unit syntax before installing
systemd-analyze verify systemd/*.service
```
*(Note: [display_server/hypr/minimal.conf](file:///home/gopi/Projects/JARVIS-OS/display_server/hypr/minimal.conf#L2) comments `bin/jarvis-de --verify-minimal`, which is not currently implemented in [bin/de](file:///home/gopi/Projects/JARVIS-OS/bin/de#L5-L9).)*

### Stage B — Isolated Runtime Install Test (`JARVIS_INSTALL_HOME`)
Never run `scripts/install.sh` directly against `$HOME` while testing packaging changes. Use a throwaway staging home:
```bash
stage_home="$(mktemp -d)"
JARVIS_INSTALL_HOME="$stage_home" ./scripts/install.sh
# Inspect generated symlinks, release.json, and systemd user units under "$stage_home"
rm -rf "$stage_home"
```
**Never** pass `--auto-push` to `scripts/ci_self_heal.py` during local testing (it commits and force-pushes).

### Stage C — Package Build Validation (`packaging/build-jarvis-de`)
Build into an explicit isolated output directory and inspect the `.pkg.tar.zst` payload for dangling symlinks or leaked user paths before installing anywhere:
```bash
pkg_out="$(mktemp -d)"
JARVIS_PACKAGE_OUT="$pkg_out" ./packaging/build-jarvis-de --nodeps
bsdtar -tvf "$pkg_out"/*.pkg.tar.zst | grep -E 'g0pi|JARVIS OS|->' || true
```

### Stage D — Isolated KVM VM Validation (`packaging/vm/`)
1. **Clean Build Directory:** Always point `JARVIS_VM_DIR` to a fresh directory (`packaging/vm/build` refuses to overwrite an existing `desktop.raw`).
2. **Preserve Clean Golden Disk for ISO:**
   ```bash
   # Build clean unbooted guest image
   JARVIS_VM_DIR="$PWD/packaging/dist/vm-clean" ./packaging/vm/build /abs/path/to/pkg.pkg.tar.zst
   # Copy clean disk before booting preview so logs/screenshots/configs stay out of ISO
   mkdir -p "$PWD/packaging/dist/vm-test"
   cp --reflink=auto "$PWD/packaging/dist/vm-clean"/{desktop.raw,vmlinuz} "$PWD/packaging/dist/vm-test/"
   JARVIS_VM_DIR="$PWD/packaging/dist/vm-test" ./packaging/vm/launch
   ```
3. **Verify Inside VM:** Confirm Hyprland startup, single `jarvis-*` layer ownership, widget `send`/`approval`, `jarvis-lock`, and clean `systemctl poweroff` via `boot.log` and captured `desktop.png` / `launcher.png`.

### Stage E — Reproducible ISO Build & Boot Verification (`packaging/iso/`)
1. **Only Build From Unbooted `vm-clean`:**
   ```bash
   ./packaging/iso/build "$PWD/packaging/dist/vm-clean" "$PWD/packaging/dist/jarvis-os-candidate-x86_64.iso" "<guest-kver>"
   ```
2. **Audit ISO Contents Before Booting:**
   * Verify `mksquashfs` payload size (must NOT contain `/usr` inside `/opt/voice-os/python`).
   * Verify zero `.env`, `.sqlite`, `GEMINI_API_KEY`, or personal OAuth files inside `system.sfs`.
3. **Test ISO in Isolated KVM (`packaging/iso/preview`):**
   * Use a disposable `VOICE_OS_HOME_DISK` so `GEMINI_API_KEY` tests do not linger on shared disks.
   * Test both first-boot voice onboarding and second-boot persistence (confirming onboarding does **not** repeat after `profile.json` and `env` exist).
   * Exercise virtual target-disk install + independent reboot from the installed disk (with ISO detached) before promoting any ISO as a release candidate.
