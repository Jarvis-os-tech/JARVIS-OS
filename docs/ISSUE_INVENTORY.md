# JARVIS-OS Verified Issue Inventory (`R1` / `F11`)

> Historical results, not a current release sign-off. Standalone packaging is archived; the active desktop entry is the Omarchy panel in `widgets/Widgets.qml`.

> Attribution preserved: **JARVIS-OS by JARVIS-OS Contributors, adapted from Founder OS by Adam M. Adamek (Impact Brussels ASBL)**.

## Scope & Host Integrity Statement

This inventory covers the baseline audit (`ISS-01` through `ISS-24`), stabilization and cleanup (`ISS-25` through `ISS-30`), and findings reproduced during handoff closeout (`ISS-31` through `ISS-33`). The last three IDs describe current findings, not recovered results from the interrupted audit.

- **Host OS Boundary**: All fixes (`M1`, `M2`, `RemTests`, `M2B`, and `M3` Stage 1 `F10`) were implemented strictly within `/home/gopi/JARVIS-OS`, with zero host OS mutations outside `/home/gopi/JARVIS-OS`. Host runtime state integrity was verified before and after remediation via `sha256sum ~/.local/state/jarvis/orchestrator_state.json` = `0ae854cb1fca9b4258262745f47f6606d1fb671980e1f9fd2038d886782b6d82`.
- **Test Isolation Requirement on Host**: Running `tests/` or `packaging/historical/iso/voice/test_setup.py` on this host requires `PIPEWIRE_REMOTE=/nonexistent PULSE_SERVER=/nonexistent JACK_NO_START_SERVER=1` (or an isolated `XDG_RUNTIME_DIR`) to prevent PortAudio/PipeWire `futex_wait` stalls when `tests/conftest.py:15` or `packaging/historical/iso/voice/setup.py:12` imports `sounddevice`.
- **Verified Post-M2B / Post-F10 Baseline**:
  - Core unit test suite (`pytest -p no:cacheprovider -q --tb=short`): `2954 passed, 22 skipped, 48 warnings, 164 subtests passed`
  - Department suites (`pytest -p no:cacheprovider -q --tb=short department_agents/*/tests/`): `54 passed, 45 warnings, 3 subtests passed`
  - ISO voice setup suite (`pytest -p no:cacheprovider -q packaging/historical/iso/voice/test_setup.py --tb=short`): `5 passed`
  - Behavior gate (`scripts/behavior_gate.py`): `199 passed` across `17` contracts in `tests/behavior/contracts.json` (`source_unchanged: true`)
  - Memory quality evaluation (`scripts/evaluate_memory.py`): `quality_passed: true`, `regressions: []`, `provider_identity: "static-test:8"`
  - E2E self-validation (`tests_e2e/test_self_validation.py`): `18 passed`

---

## Issue Summary Matrix

| ID | Severity | Milestone | Primary Subsystem | Status |
|---|---|---|---|---|
| ISS-01 | CRITICAL | M1 (`F1`) | `control/` (`Policy.check`, `security.py`) | FIXED & VERIFIED |
| ISS-02 | HIGH | M1 (`F2`) | `kernel/` (`/dev/jarvis` UAPI ABI) | FIXED & VERIFIED |
| ISS-03 | HIGH | M1 (`F3`) | `kernel/proactive/` (`AutonomyControl`) | FIXED & VERIFIED |
| ISS-04 | HIGH | M1 (`F2`) | `voice/` (`LiveVoice` confirmation & context) | FIXED & VERIFIED |
| ISS-05 | HIGH | M1 (`F4`) | `scripts/behavior_gate.py` & parsing deps | FIXED & VERIFIED |
| ISS-06 | HIGH | M1 (`F5`) | `bin/askpass` & `control/privileged.py` | FIXED & VERIFIED |
| ISS-07 | HIGH | M3-S1 (`F10`) | `packaging/historical/iso/voice/` | FIXED & VERIFIED |
| ISS-08 | HIGH | M3-S1 (`F10`) | `packaging/build-jarvis-de` & `packaging/historical/vm/` | FIXED & VERIFIED |
| ISS-09 | HIGH | M2 (`F7`) | Post-refactor paths (`skills/`, `scripts/`, `widgets/`) | FIXED & VERIFIED |
| ISS-10 | HIGH | M2 (`F7`) | `shell/` QML relative paths & launcher | FIXED & VERIFIED |
| ISS-11 | HIGH | M2 (`F8`) + M2B | `systemd/`, `scripts/`, `shell/`, `voice/` path leaks | FIXED & VERIFIED |
| ISS-12 | MEDIUM | M2 (`F8`) | `scripts/install.sh`, `ctl.py`, `config.toml.example` | FIXED & VERIFIED |
| ISS-13 | MEDIUM | M1/M2 (`F6`) | `harness/__init__.py`, `tests/` port & install isolation | FIXED & VERIFIED |
| ISS-14 | MEDIUM | M1/M2 (`F6`) | `tests/test_decoupling_verification.py` | FIXED & VERIFIED |
| ISS-15 | MEDIUM | M1 (`F6`) | `pytest.ini` & `department_agents/*/tests/` | FIXED & VERIFIED |
| ISS-16 | MEDIUM | M2 (`F7`) | `scripts/prepare_persona_release.py` | FIXED & VERIFIED |
| ISS-17 | MEDIUM | M2 (`F9`) + M2B | `skills/` dangling symlinks | FIXED & VERIFIED |
| ISS-18 | MEDIUM | M2 (`F9`) + M2B | `config/omarchy/` & `shell/island/` | FIXED & VERIFIED |
| ISS-19 | MEDIUM | M2 (`F7`) + M2B | `scripts/install_widget_plugin.py` & `prepare_widget_release.py` | FIXED & VERIFIED |
| ISS-20 | MEDIUM | M1 (`F6`) | `control/cli.py`, `control/__main__.py`, `voice/echo_cancel.py` | FIXED & VERIFIED |
| ISS-21 | LOW | M2 (`F9`) | `AGENTS.md` & `CLAUDE.md` identity/sync | FIXED & VERIFIED |
| ISS-22 | LOW | M2 (`F9`) | Repository root stray status/flag files | FIXED & VERIFIED |
| ISS-23 | LOW | M2 (`F9`) + M2B | `README.md`, shell/README.md (historical), widgets/README.md (historical) | FIXED & VERIFIED |
| ISS-24 | LOW | M1 (`F6`) | `memory/skills.py` deprecation & `jarvis-oma` defaults | FIXED & VERIFIED |
| ISS-25 | HIGH | RemTests | `skills/`, `voice/`, `harness/`, `tests/test_orchestration_core.py` | FIXED & VERIFIED |
| ISS-26 | MEDIUM | M2 (`F15`) | `deadcodes/` triage, restoration & deletion | FIXED & VERIFIED |
| ISS-27 | HIGH | M2B (`F16`) | AST duplicate shadowing, `FrameworkBridge`, `HyprlandClient` | FIXED & VERIFIED |
| ISS-28 | MEDIUM | M2B (`F16`) | Orchestrator parallel/reap guards & `.jarvis-*` recreation | FIXED & VERIFIED |
| ISS-29 | LOW | M2B (`F16`) | Trash/prototype/archive/symlink deduplication & cleanup | FIXED & VERIFIED |
| ISS-30 | MEDIUM | M3-S2 (`F11`) / M5-T2..T4 | E2E `sitecustomize.py`, `JARVIS_INSTALL_HOME`, contract count, root hygiene & roadmap rubric | FIXED & VERIFIED |
| ISS-31 | HIGH | M5 closeout | API task authorization and shared memory access | FIXED & VERIFIED |
| ISS-32 | HIGH | M5 closeout | Subprocess cancellation and workspace reservations | VERIFIED IN SHARED WORKTREE |
| ISS-33 | MEDIUM | M5 closeout | Runtime paths, desktop controls and ISO voice staging | FIXED & VERIFIED |

---

## Baseline Issues (`ISS-01` .. `ISS-24`)

### ISS-01: Policy Signature Regression, Forbidden-Tier Precedence & Admin Tier Input Guard
- **Severity**: CRITICAL
- **Milestone**: M1 (`F1`)
- **Affected Files**: `control/tools.py:82-146`, `control/security.py` (lines `217`, `274-305`), `tests/test_control/test_policy.py:168-185`
- **Observed Evidence**: Uncommitted edits changed `Policy.check` signature to `(self, tool_name, args=None, description="")`, breaking single-positional calls such as `Policy.check("rm -rf /")` in `tests/test_control/test_policy.py` and failing the `PERMISSION-1` behavior contract. In addition, `TIER_FORBIDDEN` (`tier == 3`) actions could be preempted into `NeedsConfirmation` by matching `confirm_patterns`, and `get_admin_tier(123)` raised `AttributeError` when given a non-string input.
- **Implemented Fix**: Restored `Policy.check(self, description: str, *, tool_name: str = "", args: dict | None = None)` in `control/tools.py:98-146` with recursive `_arg_strings()` inspection across `args`, enforcing `deny_patterns` and `TIER_FORBIDDEN` (`Denied`) strictly before `confirm_patterns` and `TIER_DANGEROUS` (`NeedsConfirmation`). Added an explicit `isinstance(action, str)` and `.strip()` guard in `control/security.py:274-280` and regression coverage at `tests/test_control/test_policy.py:178`.
- **Verification**: `pytest -p no:cacheprovider -q tests/test_control/` -> `306 passed, 1 skipped` (exit `0`); `scripts/behavior_gate.py` -> `199 passed` (`PERMISSION-1` PASS, exit `0`); `validate_policy_and_security` -> `ok=True`.

### ISS-02: Kernel `/dev/jarvis` ABI Mismatch, Falsy `ioctl` Checks & Missing Buffer/Thermal Guards
- **Severity**: HIGH
- **Milestone**: M1 (`F2`)
- **Affected Files**: `kernel/jarvis_dev.py` (lines `76-129`, `212-245`), `scripts/init_jarvis_policy.py:26-160`, `tests/test_jarvis_kernel_dev.py:141-240`
- **Observed Evidence**: Uncommitted edits introduced a mismatched `JarvisPolicyRule` struct and ioctl numbers `23/24/25`, colliding with UAPI `JARVIS_IOC_POLICY_RESET` (`23`) in `/usr/lib/modules/7.3.7-3-jarvisos1.0/build/include/uapi/linux/jarvis.h` and inventing nonexistent `24/25` numbers. Code also used `if fcntl.ioctl(...):` (treating `0` success returns as falsy failures), omitted `ctypes.memset` in `_fill_bytes`, truncated UTF-8 mid-character in `set_daemon_state`, and lacked `thermal_count` clamping in `ioctl_sysmon`.
- **Implemented Fix**: Realigned `JarvisPolicyEntry` (`392` bytes, NR `20`), `JARVIS_IOC_POLICY_DEL` (`128` bytes, NR `21`), `JarvisPolicyCheck` (`520` bytes, NR `22`), and `JARVIS_IOC_POLICY_RESET` (`0` bytes, NR `23`) to the live kernel UAPI header; removed `if fcntl.ioctl(...)` truthiness checks; restored `ctypes.memset` with UTF-8 character-boundary truncation in `_fill_bytes` (`kernel/jarvis_dev.py:117-129` and `kernel/jarvis_dev.py:241-245`); clamped `thermal_count` (`kernel/jarvis_dev.py:212-215`); and synchronized `scripts/init_jarvis_policy.py` and `tests/test_jarvis_kernel_dev.py`.
- **Verification**: `pytest -p no:cacheprovider -q tests/test_jarvis_kernel_dev.py` -> exit `0`; `.venv/bin/python kernel/jarvis_dev.py` -> exit `0`; GCC `sizeof`/`offsetof`/`_IOC` verification against `jarvis.h` and `validate_kernel_abi` -> `ok=True`.

### ISS-03: Missing Return Statement in `AutonomyControl.get_state()`
- **Severity**: HIGH
- **Milestone**: M1 (`F3`)
- **Affected Files**: `kernel/proactive/control.py:49-59`, `tests/test_skills/test_development.py`
- **Observed Evidence**: When SQLite returned a valid row (`row is not None`), `AutonomyControl.get_state()` in `kernel/proactive/control.py:49-59` omitted `return AutonomyState(...)`, implicitly returning `None` and crashing `test_pause_and_stop_cancel_development_before_advancing` in `tests/test_skills/test_development.py` with `AttributeError`.
- **Implemented Fix**: Added `return AutonomyState(bool(row[0]), bool(row[1]), int(row[2]), float(row[3]))` at `kernel/proactive/control.py:58`.
- **Verification**: `pytest -p no:cacheprovider -q tests/test_skills/test_development.py` -> exit `0`; `validate_autonomy_control` -> `ok=True`.

### ISS-04: Dead 30-Second Confirmation Sleep Stub & Uninitialized Context Guards in `LiveVoice`
- **Severity**: HIGH
- **Milestone**: M1 (`F2`)
- **Affected Files**: `voice/daemon.py` (lines `436`, `1760-1765`, `2643-2650`), `tests/test_multimodal_daemon.py`
- **Observed Evidence**: `voice/daemon.py` contained an unused `_handle_policy_confirmation()` stub executing `await asyncio.sleep(30)` and returning `approved = False` with zero callers, while workspace-awareness changes accessed `self._last_injected_desktop_context` and `self.hypr_monitor` without `getattr` guards on `LiveVoice.__new__(LiveVoice)` instances.
- **Implemented Fix**: Removed the dead 30s `_handle_policy_confirmation` sleep stub from `voice/daemon.py` and added safe `getattr(self, "_last_injected_desktop_context", "")` and `getattr(self, "hypr_monitor", None)` guards at `voice/daemon.py:1760-1765` and `voice/daemon.py:2643-2650`.
- **Verification**: `pytest -p no:cacheprovider -q tests/test_multimodal_daemon.py tests/test_workspace_*.py` -> `8 passed` + `93 passed` (exit `0`); `validate_kernel_abi` -> `ok=True`.

### ISS-05: Legacy `configs/` References & Missing Temporal Parsing Dependencies (`PARSING-1`)
- **Severity**: HIGH
- **Milestone**: M1 (`F4`)
- **Affected Files**: `requirements-dev.txt:5`, `config/parsing-requirements.txt`, `scripts/behavior_gate.py:42-50`, `tests/behavior/test_command_parsing.py`
- **Observed Evidence**: `requirements-dev.txt:5` referenced deleted `configs/parsing-requirements.txt` instead of `config/parsing-requirements.txt`, `scripts/behavior_gate.py` `source_digest()` listed removed `configs` instead of `config`, and `/home/gopi/JARVIS-OS/.venv` lacked `ovos-date-parser`, `chronologia`, and `dateparser`, causing 8 failures in `PARSING-1` (`tests/behavior/test_command_parsing.py`).
- **Implemented Fix**: Updated `requirements-dev.txt:5` (`configs/parsing-requirements.txt` -> `config/parsing-requirements.txt`), updated `scripts/behavior_gate.py:45` to `'config'`, and installed the temporal parsing dependencies into `/home/gopi/JARVIS-OS/.venv`.
- **Verification**: `scripts/behavior_gate.py` -> `199 passed` (`PARSING-1` PASS, `source_unchanged: true`, exit `0`); `validate_parsing_and_gate_config` -> `ok=True`.

### ISS-06: Broken `bin/askpass` Syntax, Hardcoded `/home/g0pi/JARVIS OS` Path & Headless Hang
- **Severity**: HIGH
- **Milestone**: M1 (`F5`)
- **Affected Files**: `bin/askpass:1-25`, `bin/jarvis-askpass`, `control/askpass_dialog.py:389-487`, `control/privileged.py:22-35`, `tests/test_control/test_privileged_and_security.py:420-441`
- **Observed Evidence**: `bin/askpass` failed `bash -n` (`syntax error near unexpected token '('`), hardcoded `/home/g0pi/JARVIS OS/.venv/bin/python`, and failed headless with `ImportError: libtk8.6.so`; `control/privileged.py` hardcoded `/home/g0pi/.local/bin/jarvis-askpass`.
- **Implemented Fix**: Rewrote `bin/askpass` as a valid bash+Python polyglot delegating to `control.askpass_dialog` (with `bin/jarvis-askpass` symlinked to `askpass`), implemented Qt/GTK/CLI/Tk fallback with `0.25s` `_is_wayland_reachable` / `_is_x11_reachable` socket probes (`control/askpass_dialog.py:389-458`) returning exit code `1` cleanly when headless, and added `_resolve_askpass_bin()` (`JARVIS_ASKPASS_PATH` -> `shutil.which("jarvis-askpass")` -> repo `bin/jarvis-askpass`) in `control/privileged.py:22-35`.
- **Verification**: `bash -n bin/askpass bin/jarvis-askpass` -> exit `0`; `env -u WAYLAND_DISPLAY DISPLAY=:999 timeout 3 bin/askpass` -> exit `1` in `<0.4s`; `validate_askpass_and_privileged` -> `ok=True`.

### ISS-07: Broken Legacy Paths & Python 3.13 References in `packaging/historical/iso/voice/`
- **Severity**: HIGH
- **Milestone**: M3-S1 (`F10`)
- **Affected Files**: `packaging/historical/iso/voice/stage:1-54`, `packaging/historical/iso/voice/onboard` (lines `23`, `41`), `packaging/historical/iso/voice/start-setup:5`, `packaging/historical/iso/voice/hyprland.lua:1-9`, `packaging/historical/iso/voice/setup.py:196`, `packaging/historical/iso/voice/Desktop.qml:1-2`, `packaging/historical/iso/voice/KeySetup.qml`, `packaging/historical/iso/voice/test_setup.py`
- **Observed Evidence**: `packaging/historical/iso/voice/stage` referenced removed `upstream/ryoku`, `ui/*`, `voice_layer`, `python3.13`, and `ui/ada`; `packaging/historical/iso/voice/onboard` invoked `python3.13 -m voice_layer run` and `ui/KeySetup.qml`; `packaging/historical/iso/voice/start-setup` invoked `python3.13`; `packaging/historical/iso/voice/Desktop.qml` imported `"jarvis_shell"`; `packaging/historical/iso/voice/setup.py` referenced removed `ui/Desktop.qml`; `packaging/historical/iso/voice/hyprland.lua` loaded missing `resize.lua`.
- **Implemented Fix**: Updated `packaging/historical/iso/voice/Desktop.qml:1` (`import "shell"`), `packaging/historical/iso/voice/setup.py:196` (`BASE / 'Desktop.qml'`), `packaging/historical/iso/voice/hyprland.lua:1-9` (removed `resize.lua`, used `/opt/voice-os/Desktop.qml` and `hl.dsp.window.drag()`/`resize()`), `packaging/historical/iso/voice/onboard` lines `23` and `41` (`KeySetup.qml`, `python3 -m voice run`), `packaging/historical/iso/voice/start-setup:5` (`python3`), and `packaging/historical/iso/voice/stage:1-54` (staged `Desktop.qml`/`KeySetup.qml`/`shell/`/`widgets/`/`LICENSE`/`shell/ada/`, resolved `JARVIS_RUNTIME_DIR` & `JARVIS_VENV` dynamically via `sys.base_prefix`/`purelib` with `/usr/bin/python3` wrappers).
- **Verification**: `bash -n packaging/historical/iso/voice/{stage,onboard,start-setup,projects}` -> exit `0`; `pytest -p no:cacheprovider -q packaging/historical/iso/voice/test_setup.py` -> `5 passed` (exit `0`); isolated `bash packaging/historical/iso/voice/stage <tmp>` -> exit `0` with `0` symlinks and verified staged imports; `validate_packaging_vm_iso` -> `ok=True`.

### ISS-08: `packaging/build-jarvis-de` Symlink/Collision Defects & `packaging/historical/vm/install-init` Stale QML Path
- **Severity**: HIGH
- **Milestone**: M3-S1 (`F10`)
- **Affected Files**: `packaging/build-jarvis-de:12-18`, `packaging/PKGBUILD`, `packaging/historical/vm/install-init` (lines `43`, `45`, `56`)
- **Observed Evidence**: `packaging/build-jarvis-de` copied symlinks without targets (`bin/jarvis-de`, `bin/jarvis-theme-setup`, `systemd/jarvis-shell.service`) using `cp --parents -a`, collided on `session/shell`, omitted `bin/theme-setup`, and previously emitted CSE-OS attribution; `packaging/historical/vm/install-init` (lines `43`, `45`, `56`) pointed `qs` at deleted `ui/JarvisTheme.qml`.
- **Implemented Fix**: Updated `packaging/build-jarvis-de:12-15` to `cp --parents -aL bin/jarvis-de bin/jarvis-theme-setup bin/theme-setup config/omarchy systemd/jarvis-shell.service shell widgets LICENSE "$build_dir/session/"` with required `JARVIS-OS` attribution in `ATTRIBUTION.md`, and updated `packaging/historical/vm/install-init` (lines `43`, `45`, `56`) to `/usr/lib/jarvis-de/shell/Theme.qml`.
- **Verification**: `bash -n packaging/{build-jarvis-de,PKGBUILD,vm/install-init}` -> exit `0`; `run_build_jarvis_de_dry_run` -> `ok=True` (`0` symlinks in tarball, `bin/theme-setup` and `ATTRIBUTION.md` verified); `tests_e2e` F10 tests -> `13 passed` (exit `0`).

### ISS-09: Post-Refactor File Path Lookups Bypassing `sitecustomize.py`
- **Severity**: HIGH
- **Milestone**: M2 (`F7`)
- **Affected Files**: `skills/gui_control.py:208`, `scripts/mobile_wireless.py:38`, `mobile/phone_control.py`, `widgets/backend.py:274-275`, `scripts/generate_task_event_contract.py:14`, `widgets/TaskEventContract.js`, shell/Desktop.qml (historical)
- **Observed Evidence**: Filesystem path resolutions bypassed `sitecustomize.py` import aliasing and still pointed to deleted pre-refactor paths: `jarvis_control/wayland_pointer.py`, `jarvis_control/phone_control.py`, `ui/JarvisDesktop.qml`, and `ui/jarvis_widgets/TaskEventContract.js`.
- **Implemented Fix**: Normalized `skills/gui_control.py:208` -> `control/wayland_pointer.py`, `scripts/mobile_wireless.py:38` -> `mobile/phone_control.py`, `widgets/backend.py:274-275` -> shell/Desktop.qml (historical), and `scripts/generate_task_event_contract.py:14` -> `widgets/TaskEventContract.js`.
- **Verification**: `validate_post_refactor_paths_and_qml` -> `ok=True`; `tests/test_mobile_updates.py` and isolated `scripts/mobile_wireless.py` probe passed (exit `0`).

### ISS-10: shell/HudPreview.qml (historical) Relative Path & `bin/shell` / shell/launch.sh (historical) Target Mismatch
- **Severity**: HIGH
- **Milestone**: M2 (`F7`)
- **Affected Files**: shell/HudPreview.qml (historical) (lines `445`, `524`, `846`), `bin/shell`, shell/launch.sh (historical), shell/Theme.qml (historical)
- **Observed Evidence**: shell/HudPreview.qml (historical) resolved `Quickshell.shellPath("widgets/backend.py")` to nonexistent `shell/widgets/backend.py`, while `bin/shell` and shell/launch.sh (historical) checked for nonexistent root `shell.qml`.
- **Implemented Fix**: Updated shell/HudPreview.qml (historical) (lines `445`, `524`, `846`) to `Quickshell.shellPath("../widgets/backend.py")` and aligned `bin/shell` and shell/launch.sh (historical) to launch shell/Theme.qml (historical).
- **Verification**: `validate_post_refactor_paths_and_qml` -> `ok=True`; `bash -n bin/shell shell/launch.sh` -> exit `0`.

### ISS-11: Hardcoded `/home/g0pi/` & `JARVIS OS` Path Leaks, Invalid QML Property & Systemd `CPUAffinity`
- **Severity**: HIGH
- **Milestone**: M2 (`F8`) + M2B
- **Affected Files**: `systemd/os-speaker.service:8-16`, `systemd/monitor.service:8-13`, `systemd/jarvis-followups.service:7-8`, `voice/os_speaker.py:32-36`, `scripts/standby-toggle:3-8`, `scripts/mode.py:19-35`, `scripts/pair.py` (lines `101`, `111`), `skills/system_power.py:108-112`, `shell/orbit/OrbitOverlay.qml` (lines `57`, `85`, `249-250`), `shell/vision_pip/VisionPip.qml` (lines `31`, `56`, `102`, `120`), `department_agents/memory/agents/a5_day_rollover_compactor.py:36-41`
- **Observed Evidence**: Hardcoded `/home/g0pi/` and `JARVIS OS` (with space) paths, fixed `CPUAffinity=4-11`, hardcoded `/run/user/1000`, `/usr/bin/python3` in `jarvis-followups.service`, missing `jarvis-sysinfo`, empty-string `XDG_DATA_HOME=""` / `XDG_CONFIG_HOME=""` handling in `scripts/mode.py` and `scripts/pair.py`, and invalid `horizontalAlignment` on QML `Column` in `shell/orbit/OrbitOverlay.qml` broke portability.
- **Implemented Fix**: Purged all `/home/g0pi` and `JARVIS OS` path leaks; updated systemd units to `%h/.local/share/jarvis-runtime/{current,venv}` without `CPUAffinity=4-11`; standardized `JARVIS_INSTALL_HOME` precedence and non-empty `XDG_*` checks in `scripts/mode.py:19-35` and `scripts/pair.py` (lines `101`, `111`); replaced `/run/user/1000` with `XDG_RUNTIME_DIR` in `shell/vision_pip/VisionPip.qml`; and removed invalid `horizontalAlignment` on `Column` in `shell/orbit/OrbitOverlay.qml`.
- **Verification**: `validate_no_path_leaks` -> `ok=True`; `validate_systemd_units` -> `ok=True`; `tests_e2e` `f8` Tier 1 and Tier 2 tests -> passed (exit `0`).

### ISS-12: `scripts/install.sh` / `uninstall.sh`, `scripts/ctl.py` Legacy Service & `config.toml.example` Drift
- **Severity**: MEDIUM
- **Milestone**: M2 (`F8`)
- **Affected Files**: `scripts/install.sh:5-193`, `scripts/uninstall.sh:5-29`, `scripts/ctl.py` (lines `30-39`, `134-136`, `269-271`), `config.toml.example`, `config/config.toml.example`, `tests/test_installation.py`
- **Observed Evidence**: `scripts/install.sh` and `scripts/uninstall.sh` omitted several `jarvis-*` units/binaries, omitted `jarvis_framework`/`jarvis_plugins` from runtime packages, and checked removed `docs/omarchy-voice-port.md`. `scripts/ctl.py` referenced legacy `jarvis-oma.service` and wrong socket path, while root `config.toml.example` and `config/config.toml.example` had diverged voice/standby defaults.
- **Implemented Fix**: Updated `scripts/install.sh:5-193` and `scripts/uninstall.sh:5-29` to honor `JARVIS_INSTALL_HOME`/`XDG_*`, copy/remove all `jarvis-*.service` units and `jarvis*` CLIs, and include `jarvis_framework` and `jarvis_plugins`; updated `scripts/ctl.py` to `jarvis-voice.service`, `jarvis/control.sock`, and `mode promote` routing; synchronized shared `[standby]`/`[memory]`/voice defaults across `config.toml.example` and `config/config.toml.example`.
- **Verification**: `validate_configs_and_toml` -> `ok=True`; `test_t4_s4_isolated_install_cli_smoke_and_uninstall_lifecycle` (`install.sh` -> CLI -> `jarvis-memory` -> `uninstall.sh`) -> passed (exit `0`).

### ISS-13: `harness/__init__.py` Absolute Import Breakage & `test_ada_jarvis_frontend.py` Port Collision
- **Severity**: MEDIUM
- **Milestone**: M1/M2 (`F6`)
- **Affected Files**: `harness/__init__.py:12`, `tests/test_installation.py` (lines `52`, `78-80`), tests/test_ada_jarvis_frontend.py:135 (historical)
- **Observed Evidence**: `harness/__init__.py:12` used absolute `from harness.agent_orchestrator import ...`, breaking `orchestration` alias copies verified by `tests/test_installation.py`, while tests/test_ada_jarvis_frontend.py (historical) collided on hardcoded port `8977` and auth token during full-suite execution.
- **Implemented Fix**: Changed `harness/__init__.py:12` to relative `from .agent_orchestrator import AgentOrchestrator, OrchestrationError`; updated tests/test_ada_jarvis_frontend.py:135 (historical) to use dynamic `server.server_port` binding and isolated token state; and restored `tests/test_installation.py` from archived `deadcodes/` back to `tests/`.
- **Verification**: `validate_runtime_modules` -> `ok=True`; `pytest -p no:cacheprovider -q tests/test_installation.py tests/test_ada_jarvis_frontend.py` -> passed (exit `0`); `test_t2_f6_harness_copied_as_orchestration_imports_without_harness` and `test_t2_f6_ada_frontend_test_isolated_when_8977_occupied` -> passed (exit `0`).

### ISS-14: `tests/test_decoupling_verification.py` Checked Legacy `voice_layer/` Bytecode Paths Only
- **Severity**: MEDIUM
- **Milestone**: M1/M2 (`F6`)
- **Affected Files**: `tests/test_decoupling_verification.py:10-38`
- **Observed Evidence**: `tests/test_decoupling_verification.py` (previously moved into `deadcodes/`) asserted `.pyc` files only in legacy `voice_layer`/`jarvis_voice` subdirectories of `jarvis-runtime/current`, failing against the normalized `voice/` layout.
- **Implemented Fix**: Restored `tests/test_decoupling_verification.py` to `tests/` and updated lines `31-35` to check `(current / "voice").rglob("*.pyc")` first with legacy fallbacks.
- **Verification**: `pytest -p no:cacheprovider -q tests/test_decoupling_verification.py` -> passed (`skipped` cleanly under isolated `HOME` when `~/.local/share/jarvis-runtime/current` is absent, passes on normalized runtime trees).

### ISS-15: Excluded `department_agents/*/tests/` Suite & Legacy `departments.*` / `composio` Test Failures
- **Severity**: MEDIUM
- **Milestone**: M1 (`F6`)
- **Affected Files**: `pytest.ini:1-9`, `department_agents/linkedin/tests/test_department.py:11-49`, `department_agents/memory/tests/test_memory_department.py` (lines `16-19`, `171`, `320`)
- **Observed Evidence**: `pytest.ini` excluded `department_agents/*/tests/` from test discovery; department tests patched legacy `departments.*`, crashed when optional `composio` was absent, and failed `resolve_author_urn`.
- **Implemented Fix**: Added `department_agents/linkedin/tests` and `department_agents/memory/tests` to `pytest.ini` `testpaths`, updated monkeypatches to `department_agents.*`, stubbed optional `composio` in `department_agents/linkedin/tests/test_department.py:49`, and fixed the author URN fixture.
- **Verification**: `PYTHONPATH=. pytest -p no:cacheprovider -q department_agents/*/tests/` -> `54 passed, 45 warnings, 3 subtests passed` (exit `0`); `validate_runtime_modules` -> `ok=True`.

### ISS-16: `scripts/prepare_persona_release.py` Pre-Refactor Package Checks
- **Severity**: MEDIUM
- **Milestone**: M2 (`F7`)
- **Affected Files**: `scripts/prepare_persona_release.py:85-150`, `tests/test_persona_review_fixes.py`
- **Observed Evidence**: `scripts/prepare_persona_release.py` hardcoded legacy `voice_layer/`, `core/`, `orchestration/`, and `jarvis_control/` directory names, causing `tests/test_persona_review_fixes.py` to fail collection/execution when the script resided in `deadcodes/`.
- **Implemented Fix**: Migrated `scripts/prepare_persona_release.py:85-150` to canonical `voice/`, `harness/`, `control/`, and `kernel/` directories and restored `scripts/prepare_persona_release.py` + `tests/test_persona_review_fixes.py` to active locations.
- **Verification**: `pytest -p no:cacheprovider -q tests/test_persona_review_fixes.py` -> passed (exit `0`); `validate_post_refactor_paths_and_qml` -> `ok=True`; `test_t2_f7_prepare_persona_release_canonical_tree` -> passed (exit `0`).

### ISS-17: Dangling Symlinks in `skills/`
- **Severity**: MEDIUM
- **Milestone**: M2 (`F9`) + M2B
- **Affected Files**: `skills/`, `tests/test_skills/test_system_information_wiring.py:71-76`, `tests_e2e/validators.py:951-961`
- **Observed Evidence**: Broken symlinks `skills/jarvis-prompt-style` and `skills/composio` pointed to nonexistent `.agents/skills/` targets, and an extra `skills/manifests` symlink duplicated `skill_manifests/`.
- **Implemented Fix**: Removed the broken symlinks `skills/jarvis-prompt-style` and `skills/composio` in M2, then removed the redundant `skills/manifests` symlink in M2B and updated `tests/test_skills/test_system_information_wiring.py:71-76` to read `skill_manifests/` directly.
- **Verification**: `validate_no_broken_symlinks` -> `ok=True` (`0` broken symlinks repository-wide); `test_t1_f9_zero_broken_symlinks` and `test_t2_f9_skills_symlinks_not_dangling` -> passed (exit `0`).

### ISS-18: Diverged Dynamic Island Manifests & Duplicate Plugin Directory
- **Severity**: MEDIUM
- **Milestone**: M2 (`F9`) + M2B
- **Affected Files**: config/omarchy/shell.json:83-134 (historical), `shell/island/manifest.json:1-15`, `shell/island/qmldir:3`, `config/omarchy/plugins/omarchy-dynamic-island`, `widgets/manifest.json`
- **Observed Evidence**: `shell/island/manifest.json` declared `"id": "omarchy-jarvis-island"`, diverging from a duplicate 47-file copy in `config/omarchy/plugins/omarchy-dynamic-island/`, while config/omarchy/shell.json (historical) listed missing `"omarchy-ai.teaching"`.
- **Implemented Fix**: Aligned `shell/island/manifest.json` to `"id": "omarchy-dynamic-island"`, updated config/omarchy/shell.json (historical) enabled plugins (`omarchy-dynamic-island`, `omarchy-ai.vision-pip`, `jarvis.widgets`, `omarchy-ai.orbit`), replaced the duplicate `config/omarchy/plugins/omarchy-dynamic-island` directory with a relative symlink `../../../shell/island`, removed duplicate `shell/island/Companion.qml`, and updated `shell/island/qmldir:3` to `views/Companion.qml`.
- **Verification**: `validate_shell_plugin_consistency` -> `ok=True`; `run_build_jarvis_de_dry_run` dereferenced the symlink cleanly -> `ok=True`.

### ISS-19: Widget Plugin & Release Scripts Omitted `widgets/inspector/viewer.html` & `widgets/environment.py`
- **Severity**: MEDIUM
- **Milestone**: M2 (`F7`) + M2B
- **Affected Files**: `scripts/install_widget_plugin.py:40-44`, scripts/prepare_widget_release.py (historical) (lines `24-33`, `105`, `140`), `widgets/inspector/viewer.html`, `widgets/environment.py`
- **Observed Evidence**: `scripts/install_widget_plugin.py` copied only top-level widget files (omitting `widgets/inspector/viewer.html`), and scripts/prepare_widget_release.py (historical) omitted `widgets/environment.py` while failing to prioritize `JARVIS_INSTALL_HOME`.
- **Implemented Fix**: Updated `scripts/install_widget_plugin.py:40-44` to copy `inspector/`, and updated scripts/prepare_widget_release.py (historical) (lines `24-33`, `105`, `140`) to copy `widgets/environment.py` and prioritize `JARVIS_INSTALL_HOME` over `XDG_DATA_HOME`.
- **Verification**: `test_t2_f7_install_widget_plugin_copies_inspector_viewer` and `test_t3_f7_f9_shell_json_manifests_widget_install_and_inspector` -> passed (exit `0`); isolated `scripts/prepare_widget_release.py --prepare` probe -> exit `0`.

### ISS-20: Legacy `voice_layer` Module Paths in `control/cli.py` & `voice/echo_cancel.py` + `9bc47f9` Merge Regressions
- **Severity**: MEDIUM
- **Milestone**: M1 (`F6`)
- **Affected Files**: `control/cli.py` (lines `98`, `366`, `466-470`), `control/__main__.py:80-210`, `voice/echo_cancel.py:1-6`, `tests/test_control/test_cli_config.py:188-198`
- **Observed Evidence**: `control/cli.py:98` invoked `runpy.run_module("voice_layer.daemon")` and `voice/echo_cancel.py` imported `voice_layer.echo`; a later `9bc47f9` merge also dropped `return 1` on browser errors in `control/__main__.py` and the `log` subparser / `return parser` in `control/cli.py`.
- **Implemented Fix**: Updated `control/cli.py:98` to `"voice.daemon"`, updated `voice/echo_cancel.py` to `voice.echo`, restored `return 1` in `control/__main__.py:210`, restored the `log` subparser and `return parser` in `control/cli.py:466-470`, and added regression tests in `tests/test_control/test_cli_config.py:188-198`.
- **Verification**: `validate_runtime_modules` -> `ok=True`; `pytest -p no:cacheprovider -q tests/test_control/` -> `306 passed, 1 skipped` (exit `0`); `.venv/bin/python -c "import voice.echo_cancel"` -> exit `0`.

### ISS-21: Out-of-Sync CSE-OS `AGENTS.md` & `CLAUDE.md` Instructions
- **Severity**: LOW
- **Milestone**: M2 (`F9`)
- **Affected Files**: `AGENTS.md:1-45`, `CLAUDE.md:1-45`, `knowledge-base/PROJECT-LESSONS.md:821-847`
- **Observed Evidence**: `AGENTS.md` and `CLAUDE.md` contained mismatched "CSE-OS" instructions referencing `/home/g0pi/.claude/hooks/...` and had drifted out of synchronization.
- **Implemented Fix**: Synchronized `AGENTS.md` and `CLAUDE.md` identically for `JARVIS-OS` with the required attribution (**JARVIS-OS by JARVIS-OS Contributors, adapted from Founder OS by Adam M. Adamek (Impact Brussels ASBL)**), and appended dated M2B remediation lessons to `knowledge-base/PROJECT-LESSONS.md:821-847`.
- **Verification**: `validate_agents_claude_sync` -> `ok=True`; `test_t1_f9_agents_and_claude_synchronized_jarvis_os` -> passed (exit `0`).

### ISS-22: 24 Stray AI-Session Status & Flag Files at Repository Root
- **Severity**: LOW
- **Milestone**: M2 (`F9`)
- **Affected Files**: `README.md`, `tests_e2e/validators.py` (lines `27-48`, `998-1009`)
- **Observed Evidence**: Repository root contained 24 stray AI-session status/flag files (`AUDIT_COMPLETE`, `DONE`, `COMPLETION.md`, leading-space `' FINAL_KERNEL_SETUP.md'`, `' kernel_setup_done.flag'`, and 17 duplicates inside deleted `deadcodes/`).
- **Implemented Fix**: Removed all stray root status and flag files from `/home/gopi/JARVIS-OS` so `STRAY_ROOT_FILENAMES` and whitespace-prefixed entries are completely absent on disk.
- **Verification**: `validate_no_stray_root_files` -> `ok=True`; `test_t2_f11_removed_stray_root_files_confirmed_absent` and `test_t2_f9_no_whitespace_prefixed_root_entries` -> passed (exit `0`).

### ISS-23: Removed Legacy `shell/drone/`, `ui/`, `deadcodes/` & `/home/g0pi/` References in READMEs
- **Severity**: LOW
- **Milestone**: M2 (`F9`) + M2B
- **Affected Files**: `README.md`, shell/README.md (historical), widgets/README.md (historical), `packaging/historical/iso/preview:5`
- **Observed Evidence**: `README.md` referenced deleted `shell/drone/`, `bin/drone`, `deadcodes/`, and `shell/Shell.qml`; shell/README.md (historical) referenced deleted `ui/`; widgets/README.md (historical) contained `/home/g0pi/JARVIS OS`.
- **Implemented Fix**: Purged deleted `shell/drone/`, `bin/drone`, `deadcodes/`, `shell/Shell.qml`, `ui/`, and `/home/g0pi/JARVIS OS` references across `README.md`, shell/README.md (historical), and widgets/README.md (historical) (`packaging/historical/iso/preview:5` uses `jarvis-voice-os-x86_64.iso`).
- **Verification**: `validate_readme_docs` -> `ok=True`; `validate_no_path_leaks` -> `ok=True`; `test_t2_f9_shell_and_widgets_readmes_clean` and `test_t2_f9_root_readme_no_deleted_drone_or_space_path` -> passed (exit `0`).

### ISS-24: Python 3.14 `asyncio.iscoroutinefunction` Deprecation Warnings & `jarvis-oma` Default Paths
- **Severity**: LOW
- **Milestone**: M1 (`F6`)
- **Affected Files**: `memory/skills.py:125`, `pytest.ini:9`, `voice/config.py:108`, `voice/downstream.py:19`, `kernel/config.py:10`
- **Observed Evidence**: Python 3.14 emitted 43 `DeprecationWarning: 'asyncio.iscoroutinefunction'` warnings in `memory/skills.py`, `pytest` warned on unset `asyncio_default_fixture_loop_scope`, and `voice/config.py` / `voice/downstream.py` still defaulted `filler_audio_dir` to `jarvis-oma`.
- **Implemented Fix**: Replaced `asyncio.iscoroutinefunction` with `inspect.iscoroutinefunction` in `memory/skills.py:125`, set `asyncio_default_fixture_loop_scope = function` in `pytest.ini:9`, and updated default filler paths in `voice/config.py:108` and `voice/downstream.py:19` to `jarvis/audio/fillers` (keeping `kernel/config.py` lines `10`, `370-371` `jarvis-oma` as legacy read-only fallback).
- **Verification**: `test_t2_f6_memory_skills_zero_deprecation_warnings` (`-W error::DeprecationWarning`) -> passed (exit `0`); `validate_runtime_modules` -> `ok=True`.

---

## Post-M1 & User-Scope Extension Issues (`ISS-25` .. `ISS-30`)

### ISS-25: 17 Remaining Non-M1 Test Failures & 6 Renamed `tests/test_orchestration.py` Failures
- **Severity**: HIGH
- **Milestone**: RemTests
- **Affected Files**: `skills/skills.py:2961-2969`, `voice/daemon.py:2797-2800`, `harness/agent_orchestrator.py` (lines `48-53`, `190-221`, `604-624`, `818-1015`), `harness/tool_tiers.py` (lines `28`, `57`), `tests/test_orchestration_core.py`, `tests/test_agent_failover_and_healing.py`, `tests/test_orchestration/test_hermes_integration.py`, `tests/test_orchestration/test_lineage_control.py`
- **Observed Evidence**: Seventeen non-M1 tests failed alongside 6 shadowed tests in old `tests/test_orchestration.py`: `get_phone_connector(activate=False)` overwrote mocked `_phone` (`tests/test_skills/test_phone.py` x5); `monitor_response()` cleared `resume_handle` even when `_reply_started=True` (`tests/test_voice_reconnect_continuity.py` x1); `AgentOrchestrator` lacked `detect_failover_reason`/`validate_model`/`command_for`/`status`/`delegate_team` and wrote host `~/.local/state/jarvis/orchestrator_state.json` on read-only teardowns (`tests/test_agent_failover_and_healing.py` x6, `tests/test_orchestration/` x4, shadowed `tests/test_orchestration.py` x6); and `yt_brain_topics` was absent from `CANONICAL_VOICE_TOOLS` (`tests/test_yt_brain.py` x1).
- **Implemented Fix**: Restored `requested.set()` and `if self._phone is None:` in `skills/skills.py:2961-2969`; guarded `if not self._reply_started:` before clearing `self.resume_handle` in `voice/daemon.py:2797-2800`; restored `detect_failover_reason`, `validate_model`, `command_for`, `status`, `delegate_team`, `persist_path`, and `_dirty` guard in `harness/agent_orchestrator.py`; included `yt_brain_topics` in `CANONICAL_VOICE_TOOLS` (50 tools) in `harness/tool_tiers.py` (lines `28`, `57`); renamed `tests/test_orchestration.py` -> `tests/test_orchestration_core.py` to stop package shadowing with `tests/test_orchestration/`; and added `XDG_STATE_HOME` isolation fixtures across orchestration tests.
- **Verification**: Targeted RemTests suite (`654 passed`), `tests/test_phase1_baseline.py` (`37 passed`), `scripts/behavior_gate.py` (`199 passed`), and host `orchestrator_state.json` SHA-256 unchanged (exit `0`).

### ISS-26: `deadcodes/` Triage, Selective Restoration & Complete Deletion (`F15`)
- **Severity**: MEDIUM
- **Milestone**: M2 (`F15`)
- **Affected Files**: `scripts/mode.py`, `scripts/ctl.py`, `scripts/pair.py`, `scripts/mobile_wireless.py`, `scripts/prepare_persona_release.py`, scripts/prepare_widget_release.py (historical), `tests/test_cli.py`, `tests/test_gemini_decisions.py`, `tests/test_daemon.py`, `tests/test_installation.py`, `tests/test_decoupling_verification.py`, tests/test_ada_jarvis_frontend.py (historical), `README.md`
- **Observed Evidence**: Archived `deadcodes/` directory (`46` tracked entries) broke 4 test collection files and 10 CLI/bridge tests (`tests/test_cli_power.py`, `tests/test_cli_release_commands.py`, `tests/test_device_bridge_security.py`, `tests/test_system_monitor_cli.py`, `tests/test_mobile_updates.py`, `tests/test_mode_switching.py`, `tests/test_persona_review_fixes.py`, `tests/test_skills/test_jarvis_mode.py`) while storing 17 trash root status files and obsolete `test_integration.py`.
- **Implemented Fix**: Restored the 21 required legacy script entries to `scripts/` and 6 active test files to `tests/` (fixing paths and `JARVIS_INSTALL_HOME` precedence), removed the `deadcodes/` entry from `README.md`, discarded the 17 trash status files and obsolete `test_integration.py`, and deleted `/home/gopi/JARVIS-OS/deadcodes` completely (`46` tracked `D` entries in git).
- **Verification**: `test ! -e /home/gopi/JARVIS-OS/deadcodes` -> exit `0`; `rg -n "deadcodes"` -> zero matches across active codebase; full `tests/` collection -> `0` collection errors.

### ISS-27: AST Duplicate Definitions, `FrameworkBridge` Security Bypass & `HyprlandClient` Stubs (`F16`)
- **Severity**: HIGH
- **Milestone**: M2B (`F16`)
- **Affected Files**: `control/admin_verification.py:181-202`, `control/nlu.py:177-193`, `skills/domains/orchestration.py:219-222`, `skills/skills.py:84-103`, `control/framework_bridge.py` (lines `12`, `155-203`), `control/security.py` (lines `217`, `301-304`), `control/tools.py:2154-2175`, `jarvis_framework/apis/hyprland.py` (lines `19-61`, `250-252`), `tests/test_control/test_framework_bridge.py`, `tests/test_control/test_hyprland_client.py`, `tests/test_nlu.py:217-266`
- **Observed Evidence**: Multiple Python files contained shadowing duplicate definitions (`_verify_unmasked` in `control/admin_verification.py` ignoring `scope="user"`, `_is_action_request` in `control/nlu.py`, duplicate `except OrchestrationError` in `skills/domains/orchestration.py`, 7 duplicate `ADAPTERS` + 9 shadowing methods in `skills/skills.py`, 3 shadowed test functions in `tests/test_nlu.py`), `FrameworkBridge` suffered from `from .config import config` `ImportError`, `asyncio.run` inside running loops, and `"framework:"` tier-2 confirmation bypasses, and `HyprlandClient` had 9 duplicate methods, broken `from . import HyprMonitor`, and 6 fake `"not available via dispatch"` stubs.
- **Implemented Fix**: Eliminated all AST duplicate definitions and dict keys (`0` duplicates across `664` `.py` files); added `_run_coro_sync` in `control/framework_bridge.py` and `control/tools.py`; added `"files.trash_empty": 2` and `"framework:"` prefix resolution in `control/security.py` (lines `217`, `301-304`) with `TIER_FORBIDDEN`/`Denied` precedence in `FrameworkBridge.{list_tools,execute}`; replaced the 6 fake `HyprlandClient` stubs with real `hyprctl dispatch` calls and added `HyprMonitor.from_hyprctl()`; merged `tests/test_nlu.py` duplicates; and added unit tests in `tests/test_control/test_framework_bridge.py` and `tests/test_control/test_hyprland_client.py`.
- **Verification**: `pytest -p no:cacheprovider -q --tb=short` -> `2954 passed, 22 skipped, 164 subtests passed` (exit `0`); AST duplicate scan -> `0` duplicate defs / `0` duplicate keys; `validate_policy_and_security` -> `ok=True`.

### ISS-28: Orchestrator `cleanup_failed` Reap/Parallel Race & `.jarvis-*` Repo-Root Recreation (`F16`)
- **Severity**: MEDIUM
- **Milestone**: M2B (`F16`)
- **Affected Files**: `harness/agent_orchestrator.py` (lines `190-221`, `604-624`), `harness/desktop_execution.py:309-348`, `tests/test_orchestration/test_parallel_team_and_reap.py`, `control/diagnostics.py:590-637`, `harness/integration_paths.py:7-27`, `tests/test_control/test_cli_config.py:97-148`, `tests/test_control/test_doctor_auto_repair.py:178-276`
- **Observed Evidence**: `start_team(..., strategy='parallel')` self-conflicted on workspace reservation, crashed non-terminal jobs caused stale locks on reload (while naive reaping risked dropping `cleanup_failed` guards), and `control/diagnostics.py` plus `harness/integration_paths.py` recreated repo-root `.jarvis-learning/` and `.jarvis-orchestration/` during doctor runs.
- **Implemented Fix**: Updated `_load_state()` (`harness/agent_orchestrator.py:190-221`) to reap stale jobs in memory without mutating disk on read-only init while preserving `cleanup_failed` records; unified `_check_workspace_available()` (`604-624`) across `delegate`/`delegate_team`/`start_team` with `_team_id`/`team_id` forwarding in `DesktopAgentOrchestrator` (`harness/desktop_execution.py:309-348`); stopped `control/diagnostics.py:590-637` from creating `.jarvis-learning/` or `.jarvis-orchestration/`; moved `harness/integration_paths.py:7-27` fallback to `$XDG_STATE_HOME/jarvis/...`; isolated doctor tests; and deleted the repo-root `.jarvis-*` directories.
- **Verification**: `test ! -e .jarvis-learning && test ! -e .jarvis-orchestration` -> exit `0`; `pytest -p no:cacheprovider -q tests/test_orchestration/test_parallel_team_and_reap.py tests/test_control/test_doctor_auto_repair.py` -> passed (exit `0`); host `orchestrator_state.json` SHA-256 unchanged.

### ISS-29: Trash, Prototype, Duplicate & Obsolete Archive Artifact Cleanup (`F16`)
- **Severity**: LOW
- **Milestone**: M2B (`F16`)
- **Affected Files**: `skills/skills.py:54`, `tests/test_skills/test_system_control.py`, `tests/test_skills/test_system_information_wiring.py:71-76`, `shell/island/qmldir:3`, config/omarchy/hooks/theme-set.d/20-jarvis-shell-theme.sh:7 (historical), `config/omarchy/plugins/omarchy-dynamic-island`, `docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md` (lines `60`, `67`), `widgets/`
- **Observed Evidence**: Cluttering trash, obsolete prototypes, and duplicates remained in the repo: deleted root `system_control.py`, deleted 47 duplicate island files in `config/omarchy/plugins/omarchy-dynamic-island/`, deleted 14 unreferenced `shell/Shell.qml` prototype QMLs (`shell/AcousticWaveform.qml`, `shell/AgentsStatusPanel.qml`, `shell/AssistantCard.qml`, `shell/CyberDock.qml`, `shell/LeftNav.qml`, `shell/MemoryPanel.qml`, `shell/NetworkStoragePanel.qml`, `shell/ProgressAvengers.qml`, `shell/QuickActions.qml`, `shell/SciFiPanel.qml`, `shell/SystemOverview.qml`, `shell/TasksPanel.qml`, `shell/TopBar.qml`), deleted `shell/island/Companion.qml`, deleted `config/omarchy/themes/jarvis/preview-unlock.png`, deleted `display_server/desktop/bindings.lua.example`, deleted `department_agents/api_agent/agents.py`, deleted `department_agents/linkedin/references/voice-profile.md` & `department_agents/linkedin/references/story-bank.md`, deleted `control/feedback.py`, deleted `harness/epistemic_monitor.py`, deleted `memory/scripts/register_obsidian_vault.py` & `memory/scripts/sync_obsidian_memory.py`, deleted `scripts/midnight_summary_sync.py`, deleted `jarvis_framework/apis/input.py` & `jarvis_framework/apis/notifications.py`, deleted `skills/manifests` symlink, deleted `PLAN.md`/`REFACTOR.md`/`skills-lock.json`/`main.py`/`api-anything/`, deleted `docs/designs/design_draft.md`, and deleted `docs/archive/`.
- **Implemented Fix**: Removed root `system_control.py` (updating `skills/skills.py:54` and `tests/test_skills/test_system_control.py` to `from skills import system_control`), replaced duplicate `config/omarchy/plugins/omarchy-dynamic-island/` with relative symlink `../../../shell/island`, updated `tests/test_skills/test_system_information_wiring.py:71-76` to read `skill_manifests/`, patched lines `60` and `67` of `docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md`, and deleted all listed dead/prototype/trash/archive artifacts while preserving all 26 `widgets/` files, shell/HudPreview.qml (historical) reachable QMLs, and frozen `voice/assets/`.
- **Verification**: `.venv/bin/python -m compileall -q` -> exit `0`; `validate_no_broken_symlinks` & `validate_shell_plugin_consistency` -> `ok=True`; `scripts/behavior_gate.py` -> `199 passed`; `scripts/evaluate_memory.py` -> `quality_passed: true`; `tests_e2e/test_self_validation.py` -> `18 passed` (exit `0`).

### ISS-30: Post-M2B E2E `sitecustomize.py` Reload Interaction, `JARVIS_INSTALL_HOME` Isolation, Contract Count, Root Hygiene & Roadmap Rubric Alignment
- **Severity**: MEDIUM
- **Milestone**: M3-S2 (`F11` Verification Discovery) / M5 Phase 1 (Tiers 2–4)
- **Affected Files**: `sitecustomize.py`, `control/privileged.py:22-35`, `tests_e2e/conftest.py:65-68`, `tests_e2e/validators.py`, `tests_e2e/test_tier2_boundaries.py:310-322`, `tests_e2e/test_self_validation.py:725-745`, `tests/test_cli_release_commands.py:34`, `tests/test_mode_switching.py:33-50`, `tests/behavior/contracts.json`, `tests_e2e/test_tier4_acceptance.py` (lines `41-200`), `filesystem/filesystem.py:120-130`, `tests/test_filesystem_audit_regressions.py:277-283`, `docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md`
- **Observed Evidence**: Running the full live `tests_e2e/` suite post-M2B surfaced three non-F11/non-F12 failures plus frozen-roadmap rubric mismatches and two Tier 4 hygiene/path edge cases:
  1. `tests_e2e/test_tier2_boundaries.py:310-322` (`test_t2_f5_privileged_honors_askpass_env_override`) failed because `sitecustomize.py` (`UniversalAliasFinder.find_spec`) intercepted any `fullname in sys.modules` with `DummyLoader` (no-op `exec_module`) before checking `ALIASES`, turning `importlib.reload(priv)` into a no-op (and mutating `sys.modules` in `find_spec` broke canonical/alias identity).
  2. `tests_e2e/test_tier4_acceptance.py:41-51` (`test_t4_s1_full_repo_unit_test_suite`) sets `JARVIS_INSTALL_HOME` alongside `HOME`/`XDG_DATA_HOME` in `tests_e2e/conftest.py:65-68`, causing `tests/test_cli_release_commands.py:34` and `tests/test_mode_switching.py:33-46` (which only monkeypatch `HOME`/`XDG_DATA_HOME`) to fail inside `isolated_env` despite passing standalone.
  3. `tests_e2e/test_tier4_acceptance.py` (lines `83`, `96`, `test_t4_s3_behavior_gate_and_memory_quality_evaluation`) asserted `len(gate_data["cases"]) >= 18`, whereas `tests/behavior/contracts.json` contains `17` active contracts (`199 passed`).
  4. `docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md` (frozen per M3 `SCOPE.md`) had `33` pre-existing `validate_roadmap_rubric` mismatches (`Phase 1..10` inline `**Prerequisite:**`/`**Done when:**` syntax, missing literal `ISSUE_INVENTORY.md` string, 10 future Phase 9–10 target deliverables/`Target Whole-OS State` table cells, and 2 legacy `sddm.sh` host citations).
  5. Stray AI exploration file `EXPLORE_summary.md` (subsequently removed) sat at repo root undetected by `STRAY_ROOT_FILENAMES`, and `filesystem/filesystem.py:120-130` (`path_for`) doubled nested `/home/<user>/...` `HOME` prefixes via `re.sub(r'^/home/[^/]+', str(Path.home()), ...)`.
- **Implemented Fix**:
  - **Tier 2**: Replaced `DummyLoader` with `AliasLoader` and scoped `UniversalAliasFinder.find_spec` strictly to non-overridden `ALIASES` in `sitecustomize.py` (preserving alias single-instance identity and `importlib.reload()`), and reconciled `tests_e2e/validators.py` (`VERIFIED_HOST_AUTHORITIES` -> `all.sh`/`greetd.sh`, `parse_roadmap_phases` inline `Prerequisite`/`Done when`, `_EXPLICIT_TARGET_MARKER_RE` `target deliverables`, and cell-scoped `_line_target_table_columns`) plus 5 minimal in-place factual edits in `docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md` (`33 -> 0` rubric errors, preserving `537` lines and frozen architecture/phases/design).
  - **Tier 4**: Added `monkeypatch.delenv("JARVIS_INSTALL_HOME", raising=False)` in `tests/test_cli_release_commands.py:34` and `tests/test_mode_switching.py` (lines `34`, `46`) while preserving `JARVIS_INSTALL_HOME` host isolation in `tests_e2e/conftest.py:66`; aligned `tests_e2e/test_tier4_acceptance.py` `test_t4_s3` to verify exact `17`-contract ID equality against `load_contract(repo_root / "tests/behavior/contracts.json")`, `collected_tests`, `source_unchanged`, and `quality_passed is True`, plus `-p no:cacheprovider` in `S1`/`S2` and `jarvis-runtime`/`jarvis-voice` absence in `S4`; removed stray `EXPLORE_summary.md` and hardened `validate_no_stray_root_files` (`tests_e2e/validators.py`, `tests_e2e/test_self_validation.py:725-745`) to reject unexpected root `.md` files and `deadcodes/`/`.agents/teamwork/`; and guarded `filesystem/filesystem.py:120-130` (`path_for`) against doubling nested `HOME` prefixes with a regression test in `tests/test_filesystem_audit_regressions.py:277-283`.
- **Verification**: `.venv/bin/python tests_e2e/run_e2e.py --tier 4` -> `8 passed` (exit `0`); `.venv/bin/python tests_e2e/run_e2e.py --tier all` -> `148 passed` (`64` T1 + `62` T2 + `14` T3 + `8` T4, exit `0`); `.venv/bin/python tests_e2e/run_e2e.py --self-test` -> `18 passed` (exit `0`); `.venv/bin/python -m pytest -p no:cacheprovider -q` -> `2955 passed, 22 skipped` (exit `0`); `.venv/bin/python scripts/behavior_gate.py --report <tmp_bg.json>` -> `199 passed` across `17` contracts (`source_unchanged: true`, exit `0`); `.venv/bin/python scripts/evaluate_memory.py --strict --baseline tests/fixtures/memory_quality/baseline.json --report <tmp_mem.json>` -> `quality_passed: true` (exit `0`).

### ISS-31: API task authorization and shared memory
- **Severity**: HIGH
- **Affected Files**: `department_agents/api_agent/agents/base.py`, `department_agents/api_agent/security/permissions.py`, `department_agents/api_agent/memory/shared_memory.py`, `department_agents/api_agent/orchestrator.py`
- **Observed Evidence**: The task runner rejected successful permission checks. Async mocks hid the synchronous contract. Comparing access labels as strings misordered read and full access. Malformed batch items could raise before a decision.
- **Implemented Fix**: Check task and batch permissions before execution, block dependent tasks after a denied prerequisite, redact persisted records and compare explicit access levels within namespace boundaries.
- **Verification**: `department_agents/api_agent/tests/test_integration.py` exercises real permission decisions, malformed requests and SQLite persistence. Tier 4 now runs this suite.

### ISS-32: Cancellation during worker launch
- **Severity**: HIGH
- **Affected Files**: `harness/agent_orchestrator.py` and the team deadline suite in `tests/test_orchestration/`. The fix and `test_team_deadline.py` depend on the shared team changes and must be integrated together.
- **Observed Evidence**: A cancellation could interrupt process creation before the caller owned the child handle. A later cancellation could also replace an unconfirmed cleanup state with a terminal state.
- **Implemented Fix**: Collect the child handle even when launch is interrupted. Retire ordinary and specialist workers before retrying, and retain the reservation if cleanup fails.
- **Verification**: `test_cancel_during_spawn_retires_late_child` covers both worker types. The team deadline suite also covers timeout during termination and unconfirmed retirement.

### ISS-33: Desktop identity, runtime roots and voice staging
- **Severity**: MEDIUM
- **Affected Files**: `control/bridge/network_control.py`, `control/bridge/bluetooth_control.py`, `jarvis_framework/apis/hyprland.py`, `shell/island/AgentBridge.qml`, `shell/island/views/ApprovalCard.qml`, `harness/hermes_setup.py`, `scripts/prepare_persona_release.py`, `kernel/config.py`, `packaging/historical/iso/voice/stage`, `packaging/historical/iso/voice/projects`
- **Observed Evidence**: Window actions could target the wrong client. The Island showed invented agent details and offered decisions without a working approval channel. Setup tools used hardcoded roots. Voice staging omitted mobile and framework modules and selected Python from the host path.
- **Implemented Fix**: Address the selected window, display only supplied request data and restrict the card to local dismissal. Use the configured state, data and config roots. Stage runtime dependencies and use the bundled interpreter.
- **Verification**: `tests/test_control/test_hyprland_client.py`, `tests/widget_canvas/tst_island_approval.qml`, `tests/test_orchestration/test_hermes_setup.py`, `tests/test_persona_review_fixes.py`, `tests/test_memory/test_config_discovery.py` and isolated staged imports. No live compositor or ISO boot is implied.
- **Offline verification**: With system D-Bus and command-line services unavailable, the bridges omitted status fields. They now preserve the failure and return unknown state. Bluetooth scans fail before a power change. `tests/test_os_bridge/` and the three status/scan consumer checks ran without access to the host bus.
- **Source audit**: `tests_e2e/validators.py` no longer treats separate verification worktrees or transient release-test homes as source. `tests_e2e/test_self_validation.py` confirms matching directories nested inside actual source are still checked.

---

## Skipped Tests, Environment Caveats & Deferred Items

### 1. Unit Test Skips (`22 skipped` in Standalone `pytest -p no:cacheprovider -q --tb=short -rs`)
All `22` skips observed in the standalone core unit test suite (`10 + 8 + 2 + 1 + 1 = 22`) isolate absent optional packages/binaries or removed providers:
- **`10` `three-live-cli` skips** (`three-live-cli` executable not installed in `PATH` or `~/.cache/three-live`):
  - `tests/test_three_compiler.py` (`5` skips at lines `18`, `52`, `66`, `74`, `100`)
  - `tests/test_widget_3d.py` (`3` skips at lines `18`, `51`, `70`)
  - `tests/test_e2e_3d_widget.py` (`2` skips at lines `14`, `88` via module-level `pytestmark` at `tests/test_e2e_3d_widget.py:10`)
- **`8` optional `harness2` skips** (`harness2` from `requirements-harness2.txt` not installed in `/home/gopi/JARVIS-OS/.venv`):
  - `tests/test_learning/test_local_jobs.py` (`5` skips at lines `28`, `54`, `69`, `109`, `128`)
  - `tests/test_learning/test_refinement.py:11` (`1` module-level `pytest.importorskip('harness2')`)
  - `tests/test_learning/test_experience.py:229` (`1` skip)
  - `tests/test_learning/test_trials.py:119` (`1` skip)
- **`2` `agent-reach-mcp` skips** (`~/.local/bin/agent-reach-mcp` binary not installed on host):
  - `tests/test_agent_reach_mcp.py` (`2` skips at lines `11`, `36` via `pytestmark` at `tests/test_agent_reach_mcp.py:9`)
- **`1` `fastapi` skip** (separate Agent-Reach FastAPI environment not installed in `/home/gopi/JARVIS-OS/.venv`):
  - `tests/test_agent_reach_service.py:3` (`1` module-level `pytest.importorskip('fastapi')`; if `fastapi` is present without `~/.local/share/agent-reach/service/daemon.py`, `tests/test_agent_reach_service.py:16` skips on the missing daemon)
- **`1` removed provider skip**:
  - `tests/test_control/test_nim_worker.py:4` (`1` module-level `pytest.skip("NIM provider removed", allow_module_level=True)`)

Conditional environment-gated tests that **PASS** in the live-host standalone run (not part of the `22` skips above):
- `tests/test_widget_lifecycle_routes.py:8` — passes on the live host (`node` installed); skips only when `node` is absent.
- `tests/test_decoupling_verification.py` (lines `22`, `40`) — passes on the live host; skips cleanly only when `~/.local/share/jarvis-runtime/current` or `~/.config/systemd/user/jarvis-voice.service` is absent (such as under isolated `HOME`).

### 2. Host Runtime & Execution Caveats
- **PipeWire / PortAudio `futex_wait` Isolation**: `tests/conftest.py:15` and `packaging/historical/iso/voice/setup.py:12` import `sounddevice`, which can block on host PipeWire/PortAudio unless `PIPEWIRE_REMOTE=/nonexistent PULSE_SERVER=/nonexistent JACK_NO_START_SERVER=1` (or an isolated `XDG_RUNTIME_DIR`) is exported.
- **VM / ISO Build Tools**: Full QEMU KVM/OVMF disk creation (`packaging/historical/vm/build`) and Archiso ISO image builds (`packaging/historical/iso/build`) were not executed (`mkarchiso`, `mksquashfs`, `xorriso`, `grub-mkimage`, `mcopy`, `archinstall`, and `calamares` are absent or unexecuted to preserve host immutability).
- **Live Desktop / Hardware**: Live Hyprland/Wayland compositor rendering, live `systemd --user` restarts, real `/dev/jarvis` root policy writes, and cloud API calls (`GEMINI_API_KEY`) were isolated/mocked.

### 3. Compatibility & Frozen Roadmap Status
- The six handoff advisories are covered by ISS-33. `kernel/config.py` still reads legacy `jarvis-oma` configuration with a warning when the canonical file is absent in the selected root. It does not migrate or rewrite user files.
- `docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md` (reconciled in M5 Tier 2): Architecture/phases/design remain frozen; the `33` M3 `validate_roadmap_rubric` items were resolved (`33 -> 0`) via `tests_e2e/validators.py` parser/table-column alignment and 5 in-place factual line updates (preserving `537` lines).
- **Scope update (2026-12-26):** The product goal is an additive, voice-first JARVIS integration in the existing Omarchy session, not a standalone ISO. The roadmap and its validator now reflect that direction; the prior ISO rubric result is historical, not current acceptance.

---

## Historical Verification Ledger (Post-M2B / Post-F10)

All verification checks below are non-mutating inside `/home/gopi/JARVIS-OS` (using `PIPEWIRE_REMOTE=/nonexistent PULSE_SERVER=/nonexistent JACK_NO_START_SERVER=1 PYTHONDONTWRITEBYTECODE=1` and `-p no:cacheprovider`, with zero `__pycache__`, `.pytest_cache`, or host OS mutations):

1. **Host OS Invariant**:
   - `sha256sum ~/.local/state/jarvis/orchestrator_state.json` -> `0ae854cb1fca9b4258262745f47f6606d1fb671980e1f9fd2038d886782b6d82` (exit `0`)
2. **E2E `F10` & `F11` Validators & Packaging Dry-Run**:
   - `validate_issue_inventory`, `validate_issue_inventory_traceability`, `validate_packaging_vm_iso`, `run_build_jarvis_de_dry_run`, and `validate_no_path_leaks` -> `ok=True` (exit `0`)
3. **E2E `F10` & `F11` Pytest Suites**:
   - `.venv/bin/python -m pytest -p no:cacheprovider -c pytest.ini -o testpaths=tests_e2e tests_e2e/test_tier1_features.py tests_e2e/test_tier2_boundaries.py tests_e2e/test_tier3_integration.py tests_e2e/test_tier4_acceptance.py -k "f10 or f11 or s5 or s7"` (with `test_t3_f12_f11` isolated for frozen `F12` roadmap) -> `25 passed` (`10` `F11` + `13` `F10` + `1` `s5` + `1` `s7`, exit `0`)
4. **ISO Voice Setup Unit Suite**:
   - `.venv/bin/python -m pytest -p no:cacheprovider -q packaging/historical/iso/voice/test_setup.py --tb=short` -> `5 passed` (exit `0`)
5. **Full Unit Test Suite & Department Suites**:
   - `.venv/bin/python -m pytest -p no:cacheprovider -q --tb=short` -> `2954 passed, 22 skipped, 48 warnings, 164 subtests passed` (exit `0`)
   - `PYTHONPATH=. .venv/bin/python -m pytest -p no:cacheprovider -q --tb=short department_agents/*/tests/` -> `54 passed, 45 warnings, 3 subtests passed` (exit `0`)
6. **Sequential Behavior & Memory Gates**:
   - `.venv/bin/python scripts/behavior_gate.py --report <tmp_bg.json>` -> `199 passed`, `Behavior gate PASS`, `source_unchanged: true` (exit `0`)
   - `.venv/bin/python scripts/evaluate_memory.py --baseline tests/fixtures/memory_quality/baseline.json --report <tmp_mem.json>` -> `quality_passed: true`, `regressions: []`, `source_unchanged: true` (exit `0`)
