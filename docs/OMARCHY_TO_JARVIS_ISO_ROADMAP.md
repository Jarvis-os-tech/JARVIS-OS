# Omarchy 4.5.0 to JARVIS Whole-OS Transformation & Standalone ISO Implementation Roadmap

**Document ID**: `JARVIS-ROADMAP-OMARCHY-4.5.0-ISO-v3`  
**Target Workspace**: `/home/gopi/JARVIS-OS` (Git HEAD `2033ffe`)  
**Host OS Baseline**: Omarchy `4.5.0` (`4.5.0-3`, `ID=omarchy`, `ID_LIKE=arch`), Kernel `7.3.7-3-jarvisos1.0` (`linux-jarvisos 1:1.0-3`)  
**Scope**: Complete engineering implementation plan to transform every Omarchy 4.5.0 OS integration layer and every `/home/gopi/JARVIS-OS` subsystem into a cohesive, package-managed JARVIS operating system with a standalone, offline-capable, bootable and bare-metal installable ISO.

**Build order:** Follow the single [step-by-step build plan](#5-step-by-step-build-plan), Phases 1–10. Each phase has ordered steps and an acceptance gate. Phase 10 is the final phase: ISO building, live/install/reboot testing and release. The architecture document explains component contracts; it does not define a second milestone sequence. Earlier baseline observations are dated evidence, not a fresh host audit. This documentation does not authorize implementation, administrative actions or changes to protected voice components.

---

## Executive Summary & Architectural Invariants

`/home/gopi/JARVIS-OS` already contains rich userspace subsystems across 10 core pillars (`voice/`, `control/`, `memory/`, `kernel/`, `harness/`, `shell/`, `widgets/`, `connectors/`, `department_agents/`, `skills/`), supporting modules (`filesystem/`, `learning/`, `youtube_brain/`, `display_server/`), a custom CachyOS-based kernel package (`/home/gopi/Projects/jarvis-kernel` shipping `linux-jarvisos 1:1.0-3` with `/dev/jarvis`), and an early live-only ISO prototype (`packaging/iso/`). However, the system currently operates as a user-space overlay bolted onto stock Omarchy 4.5.0 (`~/.local/share/jarvis-runtime`, `~/.config/omarchy`, `~/.local/bin`) rather than an integrated, package-owned operating system.

Transforming Omarchy 4.5.0 into JARVIS-OS and shipping a standalone bare-metal ISO rests on four non-negotiable architectural invariants verified directly against the host OS and repository:

1. **Arch Package Ownership Boundary (`--overwrite '/usr/share/omarchy/*'`)**:  
   `/usr/share/omarchy/bin/omarchy-update-system-pkgs` (lines 13, 26–27) executes `pacman -Syu --noconfirm --overwrite '/usr/share/omarchy/*'`. Any JARVIS file placed directly inside `/usr/share/omarchy/` without Arch package ownership will be silently overwritten on the next `omarchy update`. Consequently, all OS-level files MUST be delivered via signed Arch packages (`linux-jarvisos`, `jarvis-os-core`, `jarvis-os-shell`, `jarvis-os-voice`, `jarvis-os-theme`, `jarvis-os-branding`, `jarvis-os-installer`) from a `[jarvis]` pacman repository, replacing or cleanly layering over `omarchy`/`omarchy-settings` rather than relying on `~/.local` symlinks or `harness/release_manager.py` tarball pulls.
2. **Single-Compositor, Single-Shell, Single-PolkitAgent Unification**:  
   Stock Omarchy boots via **SDDM Wayland + `uwsm`** (`/etc/sddm.conf.d/`, `/usr/share/omarchy/default/wayland-sessions/omarchy.desktop`), configures Hyprland via **Lua modules** (`/usr/share/omarchy/default/hypr/*.lua`), and runs one **Quickshell** process (`omarchy-launch-shell` -> `/usr/share/omarchy/shell`) hosting 26 first-party plugins including `omarchy.polkit` (`PolkitAgent.qml`) and `omarchy.lock`. Running `config/greetd/config.toml.example` or launching a second `jarvis-shell.service` causes display-manager mismatch and dual `PolkitAgent` / layer-shell conflicts (`shell/SessionAuthentication.qml` vs `omarchy.polkit`). Target state unifies on SDDM + `uwsm` + Omarchy Lua Hyprland + a single Quickshell runtime.
3. **Signed Kernel & `/dev/jarvis` ABI Discipline (`CONFIG_MODULE_SIG_FORCE=y`)**:  
   `linux-jarvisos 1:1.0-3` enforces `CONFIG_MODULE_SIG_FORCE=y` (`/home/gopi/Projects/jarvis-kernel/jarvisos.fragment.config:84-87`). Unsigned out-of-tree modules fail to load; `jarvis.ko` must remain built and signed in-tree with `linux-jarvisos`. Userspace (`kernel/jarvis_dev.py`, `scripts/init_jarvis_policy.py`, `voice/daemon.py`, `shell/ExecutionAirlock.qml`) must strictly match `/usr/lib/modules/7.3.7-3-jarvisos1.0/build/include/uapi/linux/jarvis.h` (ioctls `1–8, 10, 20–23, 30–32`).
4. **Offline-First Provisioning & Bare-Metal Storage Parity**:  
   Stock Omarchy's image-to-hardware pipeline (`/usr/share/omarchy/install/helpers/image-target.sh`, `/usr/share/omarchy/install/provisioning/{omarchy-provision-hardware.service,omarchy-provision-owner.service,luks-rekey.sh}`, `omarchy-provision-first-run`) provides the exact blueprint for bare-metal installation: `archiso` + offline pacman mirror (`omarchy-base.packages` + `[jarvis]` repo) -> GPT + FAT32 ESP + LUKS2 (`staged -> owner -> boot -> done` rekeying) + Btrfs (`@`, `@home`, `@pkg`, `@log`, `@.snapshots`) + Snapper + Limine -> unified offline-capable `setup.py` voice/QML onboarding.

---

## 1. Current Baseline: Observed M1 On-Disk State vs. Pending M2/M3 Gaps

Before any OS-level packaging or ISO work begins, the roadmap explicitly distinguishes active uncommitted remediation already present in `/home/gopi/JARVIS-OS` (Milestone M1 + parallel proactive/E2E additions, observed at `2026-12-05T01:33Z`) from unfixed M2/M3 defects that remain open on disk.

### 1.1 Observed Uncommitted Working-Tree State (M1 & Parallel Tracks)
`git -C /home/gopi/JARVIS-OS status -sb` shows `## JARVIS-OS...origin/JARVIS-OS [behind 2]` with active uncommitted modifications/additions on disk:
- **Policy & Security (`control/tools.py`, `control/security.py`, `tests/test_control/test_policy.py`)**: Restored `Policy.check` argument/description scanning and introduced `TIER_SAFE=0..TIER_FORBIDDEN=3` (`SENSITIVE_ADMIN_ACTIONS`, `get_admin_tier`). *Note*: `control/security.py:101-113` already protects `linux-cachyos`/`linux-omarchy` and `linux-*` prefix, but still needs explicit `'linux-jarvisos'`, `'omarchy'`, `'limine'`, `'snapper'`, `'quickshell'`, `'sddm'`, `'uwsm'` entries in `CORE_PROTECTED_PACKAGES`.
- **Kernel `/dev/jarvis` ABI (`kernel/jarvis_dev.py`, `tests/test_jarvis_kernel_dev.py`, untracked `scripts/init_jarvis_policy.py`)**: Realigned to UAPI `jarvis.h` (`IOC_POLICY_ADD=20`, `IOC_POLICY_DEL=21`, `IOC_POLICY_CHECK=22`, `IOC_POLICY_RESET=23`), `memset` in `_fill_bytes`, and `JarvisPolicyEntry`/`JarvisPolicyCheck`. Dead 30s sleep stub `_handle_policy_confirmation` was reverted out of `voice/daemon.py`, leaving interactive Airlock policy wiring to be completed cleanly.
- **Proactive State Fix & Followups (`kernel/proactive/control.py`, `runtime.py`, untracked `followups.py`, `followup_cli.py`, `systemd/jarvis-followups.service`, `skill_manifests/proactive.json`)**: Fixed missing `return AutonomyState(...)` in `AutonomyControl.get_state()`. *Note*: untracked `systemd/jarvis-followups.service` executes `/usr/bin/python3` instead of the runtime venv.
- **Askpass (`bin/askpass`, untracked `control/askpass_dialog.py`, `control/privileged.py`, `tests/test_control/test_privileged_and_security.py`)**: Replaced broken `tkinter`/`/home/g0pi/JARVIS OS` askpass with `control.askpass_dialog` (`bash -n bin/askpass` passes).
- **Parsing & Runtime Normalization (`requirements-dev.txt`, `harness/__init__.py`, `harness/tool_tiers.py`, `control/cli.py`, `voice/echo_cancel.py`, `voice/os_speaker.py`, `systemd/monitor.service`, `systemd/os-speaker.service`, `memory/skills.py`, `pytest.ini`, `shell/ada/desktop.py`, `department_agents/{linkedin,memory}/tests/*`, `tests/*`)**: `requirements-dev.txt:5` fixed to `config/parsing-requirements.txt`; `os-speaker.service` and `monitor.service` updated for runtime paths (though `systemd/os-speaker.service:12` still retains `CPUAffinity=4-11`); `tests_e2e/` added on parallel E2E track.

### 1.2 Historical Pending M2/M3 Gaps to Recheck
Recheck these dated findings during Phase 1 and record which still apply (see `docs/ISSUE_INVENTORY.md` for the verified R1 remediation ledger); they are not a fresh claim about the current working tree:
- **Legacy, Nonexistent & Hardcoded Paths**: `scripts/behavior_gate.py:45-51` (`source_digest()` still lists stale `'ui'`, `'widget_engine'`, `'voice_layer'`, `'jarvis_control'`, `'jarvis_memory'`, `'departments'`, `'orchestration'`, `'proactive'` — `'configs'` was already updated to `'config'` at line 49 by M1); `scripts/mode.py:24` & `scripts/jarvis_mode.py:24` (`JARVIS OS`); `scripts/ctl.py` & `scripts/jarvisctl.py` (`jarvis-oma.service`, `$XDG_RUNTIME_DIR/jarvis.sock`); `scripts/standby-toggle` & `scripts/jarvis-standby-toggle` (`/home/g0pi/.local/bin/jarvis-voice standby toggle`); `scripts/generate_task_event_contract.py:14` (`ui/jarvis_widgets/TaskEventContract.js`); `scripts/install_widget_plugin.py:37-39` (skips `widgets/inspector/`); `scripts/prepare_persona_release.py`; `scripts/mobile_wireless.py`; `scripts/install.sh` & `scripts/uninstall.sh`; `shell/HudPreview.qml` (lines 445, 524, 846: `Quickshell.shellPath("widgets/backend.py")`); `shell/orbit/OrbitOverlay.qml` (lines 57, 85: `/home/g0pi/.local/bin/jarvis-sysinfo`, `jarvis-voice-toggle`); `widgets/backend.py:273-275` (`ui/JarvisDesktop.qml`); `skills/gui_control.py:208` (`jarvis_control/wayland_pointer.py`); `control/nlu.py:549` (`JARVIS OS`); `control/diagnostics.py:529` (`.jarvis-orchestration/delegations.sqlite3`); `department_agents/memory/agents/a5_day_rollover_compactor.py:37`.
- **Config & Plugin Divergence**: Root `config.toml.example` (nested `[agent]/[audio]/[vad]` for `kernel/config.py` using `~/.config/jarvis-oma/config.toml`) vs. `config/config.toml.example` (flat keys + `[control]` for `voice/config.py`, `filler_audio_dir = "~/.local/share/jarvis-oma/..."`); `shell/island/` (`id: "omarchy-jarvis-island"`, 79 KB `Island.qml`) vs. `config/omarchy/plugins/omarchy-dynamic-island/` (`id: "omarchy-dynamic-island"`, 106 KB `Island.qml`); `config/omarchy/shell.json` enables missing `"omarchy-ai.teaching"`.
- **Broken Symlinks, Identity & Repo Hygiene**: Broken symlinks `skills/composio -> ../.agents/skills/composio` and `skills/jarvis-prompt-style -> ../.agents/skills/jarvis-prompt-style`; `CSE-OS` branding in `CLAUDE.md`, `AGENTS.md`, `knowledge-base/`, and `packaging/build-jarvis-de:15`; 24 stray root status/flag files (including leading-space `' FINAL_KERNEL_SETUP.md'` and `' kernel_setup_done.flag'`); stale directories `jarvis_framework/`, `jarvis_plugins/`, `.jarvis-learning/`, `.jarvis-orchestration/`.
- **Packaging & ISO Prototype Gaps**: `packaging/build-jarvis-de:12-13` copies symlinks without dereferencing targets; `packaging/vm/install-init:43,45,56` points to nonexistent `/usr/lib/jarvis-de/ui/JarvisTheme.qml`; `packaging/iso/voice/stage` copies deleted `upstream/ryoku`, `ui/*`, `voice_layer`, and `python3.13`; `packaging/iso/voice/setup.py` requires online Gemini Live (`gemini-3.8-live`) with zero offline fallback; host lacks `mkarchiso`, `mksquashfs`, `xorriso`, `grub-mkimage`, `mcopy`, `archinstall`, and `calamares`.

---

## 2. Subsystem-by-Subsystem Whole-OS Transformation Matrix (Rubric Criterion 1)

Every subsystem in `/home/gopi/JARVIS-OS` is mapped below from its verified current disk state to its target packaged whole-OS state and concrete implementation tasks.

### 2.1 Core 10 Pillars

| Pillar | Verified Entrypoints & Modules | Observed Current State & Gaps | Target Whole-OS State | Concrete Implementation Tasks |
|---|---|---|---|---|
| **1. `voice/`** (65 files) | `voice/__main__.py` (CLI), `daemon.py` (3,164L Gemini Live), `engine.py` (952L PortAudio), `speech.py` (Silero VAD), `standby.py` (Vosk + OpenWakeWord), `needle_router.py` / `needle_worker.py` / `local_speech.py` / `whistle_worker.py` (Cactus-Needle), `fish_speaker.py`, `os_speaker.py`, `playback.py`, `downstream.py`, `acknowledgements.py`, `decision_router.py`, `hypr_monitor.py`, `ipc.py`, `config.py`, `echo.py`, `echo_cancel.py`, `echo-cancel.conf`, `plugins/*`, `assets/` (25 `.pcm`, 4 `.wav`) | `voice/assets/wake-model` (Vosk) and `~/.local/share/jarvis-runtime/needle` (`needle3.cact`, `libneedle.so`) are absent on disk. `voice/config.py:108` & `downstream.py:19` default to `jarvis-oma`. `voice/plugins/standby.py` aliases `voice_layer.standby`. `echo-cancel.conf` is not auto-installed to `/etc/pipewire/pipewire.conf.d/`. Coexists awkwardly with `superwhisper-bin` and `voxtype`. | Packaged as `jarvis-os-voice` (`/opt/jarvis/core/voice`, `/opt/jarvis/venv`) + `jarvis-os-models` (`/usr/share/jarvis/models/{openwakeword,vosk,whisper,needle}`). Unified dictation/voice arbitration with PipeWire WebRTC AEC + `99-jarvis-audio.conf` active system-wide. | 1. Normalize `jarvis-oma` -> `jarvis` in `voice/config.py`, `downstream.py`, `plugins/standby.py`.<br>2. Install `echo-cancel.conf` + `99-jarvis-audio.conf` in `/etc/pipewire/pipewire.conf.d/`.<br>3. Package Silero/OpenWakeWord `.onnx`, Vosk wake model, Whisper offline STT, and Cactus-Needle binaries in `jarvis-os-models`.<br>4. Wire `voice/daemon.py` policy confirmation to `ExecutionAirlock.qml` & `/dev/jarvis` ioctl `22`. |
| **2. `control/`** (65 files) | `control/__main__.py`, `cli.py`, `tools.py` (5,098L `Policy`, `Executor`), `security.py` (304L), `execution_policy.py`, `privileged.py`, `askpass_dialog.py` (M1), `wayland_keyboard.py`, `wayland_pointer.py`, `keys.py`, `nlu.py`, `command_values.py`, `parsing_service.py`, `parsing_worker.py`, `system_control.py`, `system_control_extension.py`, `package_manager.py`, `phone_control.py`, `mobile_pairing.py`, `device_bridge.py`, `device_execution.py`, `diagnostics.py`, `vision.py`, `vision_app.py`, `vision_provider.py`, `omarchy_skill.py`, `omarchy_guides/` (11 docs), `bridge/` (9 files: `service.py`, `dbus_listener.py`, `device_watcher.py`, `fs_watcher.py`, `journal_streamer.py`, `bluetooth_control.py`, `network_control.py`) | M1 restored `Policy.check` & `TIER_SAFE..TIER_FORBIDDEN` and added `askpass_dialog.py`. Pending: `nlu.py:549` cites `JARVIS OS` & external `~/.gemini/config/plugins/agency-agents`; `diagnostics.py:529` checks `.jarvis-orchestration/delegations.sqlite3`; `security.py` lacks explicit `linux-jarvisos`, `omarchy`, `limine`, `snapper` in `CORE_PROTECTED_PACKAGES`; no `/etc/polkit-1/rules.d/50-jarvis.rules` shipped. | System-level tool & Wayland actuator packaged in `jarvis-os-core`, enforcing `/dev/jarvis` kernel policy + `CORE_PROTECTED_PACKAGES` + Polkit rules for `jarvis` group + unified `os-bridge`/`device-bridge` D-Bus integration. | 1. Fix `control/nlu.py:549` & `diagnostics.py:529`.<br>2. Add `linux-jarvisos`, `omarchy`, `limine`, `snapper`, `quickshell`, `sddm`, `uwsm` to `CORE_PROTECTED_PACKAGES` in `control/security.py`.<br>3. Ship `/etc/polkit-1/rules.d/50-jarvis.rules` & D-Bus policy.<br>4. Convert `control/askpass_dialog.py` to native Qt6/QML Wayland layer-shell dialog. |
| **3. `memory/`** (46 files) | `memory/__main__.py`, `store.py`, `knowledge.py`, `bridge.py`, `hybrid.py`, `retrieval.py`, `vector_store.py`, `embeddings.py`, `staleness_detector.py`, `obsidian.py`, `vault_layout.py`, `scripts/{register_obsidian_vault,sync_obsidian_memory}.py`, `data/obsidian-vault/`, `mcp_server.py`, `evaluation.py`, `skills.py` (M1), `scanner.py` | `evaluate_memory.py` passes synthetic checks, but `memory/obsidian.py` (`FOLDER = 'JARVIS-OMA Memory'` at line 17, `MARKER` at line 18) & `memory/vault_layout.py` (lines 93, 135) stamp `jarvis-oma-memory-generated:v1` & `JARVIS-OMA Memory`. Nightly memory rollover (`department_agents/memory/agents/a5_day_rollover_compactor.py`) has no systemd `.timer`. Zero local embeddings on offline first-boot unless static/Ollama fallback is configured. | First-class persistent OS memory service with `JARVIS-OS Memory` vault layout, automated `jarvis-memory-sync.timer`, offline-safe `StaticEmbeddingProvider` default (upgradable to Ollama/Gemini), and MCP endpoint exposed for system agents. | 1. Rename `jarvis-oma` / `JARVIS-OMA` markers in `obsidian.py`, `vault_layout.py`, and `data/obsidian-vault/`.<br>2. Add `systemd/jarvis-memory-sync.{service,timer}` for nightly rollover.<br>3. Configure offline default embedding fallback in `memory/embeddings.py` for air-gapped ISO boots. |
| **4. `kernel/`** (33 `.py` files) | `kernel/jarvis_dev.py` (M1), `self_healer.py` (911L), `system_monitor.py` (1,244L), `config.py`, `env.py`, `secret_env.py`, `workers.py`, `ipc.py`, `agent.py` (2,345L), `audio_scheduler.py`, `background_tasks.py`, `tool_dispatch.py`, `vision_stream.py`, `desktop_session.py`, `harness_config.py`, `proactive/` (13 files incl. `control.py` [M1], `runtime.py` [M1], untracked `followups.py`, `followup_cli.py`) | M1 aligned `jarvis_dev.py` to `jarvis.h` (`20..23`) and fixed `control.py` `get_state()`. Pending: `kernel/config.py` (lines 10, 368) reads `~/.config/jarvis-oma/config.toml` (incompatible with `config/config.toml.example`). `self_healer.py` runs disjointly from host `/etc/systemd/system/omarchy-healer.service` (and its `/etc/systemd/user/` template unit). `linux-jarvisos` PKGBUILD is external at `/home/gopi/Projects/jarvis-kernel`. | Unified OS configuration at `/etc/jarvis/config.toml` + `~/.config/jarvis/config.toml`, unified self-healing incident bus replacing `/etc/systemd/system/omarchy-healer.service` (and its `/etc/systemd/user/` template unit), full `/dev/jarvis` kernel-backed policy/sysmon/keyring integration, and `jarvis-followups.service` running in `/opt/jarvis/venv`. | 1. Unify `kernel/config.py` and `voice/config.py` onto one TOML schema under `~/.config/jarvis/config.toml` (with `jarvis-oma` read-only migration fallback).<br>2. Consolidate `omarchy-healer` checks into `kernel/self_healer.py` + `omarchy-crash-watch` integration.<br>3. Fix `systemd/jarvis-followups.service` to invoke `/opt/jarvis/venv/bin/python`. |
| **5. `harness/`** (29 files) | `harness/__init__.py` (M1), `agent_orchestrator.py`, `state_graph.py`, `durable_hermes.py`, `hermes_api.py`, `hermes_bridge.py`, `_hermes_gateway_worker.py`, `hermes_setup.py`, `groq_tool_router.py`, `mcp_server.py`, `task_events.py` (`contracts/task-event-v1.json`), `task_presentation.py`, `release_manager.py`, `tool_tiers.py` (M1), `evolution.py`, `routing.py`, `prompt_style.py` | `release_manager.py` pulls GitHub tarballs to `~/.local/share/jarvis-runtime/{current,previous}`, conflicting with `omarchy-update` / `pacman` / Snapper. `evolution.py:81` uses `jarvis-oma/evolution`. `routing.py:60` cites legacy `departments/linkedin`. | `harness/` packaged under `/opt/jarvis/core/harness`. `release_manager.py` delegates OS updates to `omarchy-update` / `pacman` (retaining user-plugin/skill updates only). `task_events.py` emits `task-event-v1.json` events directly to Quickshell `jarvis.widgets`. | 1. Fix `evolution.py:81` (`jarvis-oma` to `jarvis`); fix `routing.py:60` (legacy `departments/` to `department_agents/`).<br>2. Refactor `release_manager.py` into `pacman`/`omarchy-update` OS backend + optional dev-mode overlay.<br>3. Validate `hermes_setup.py` inside packaged `/opt/jarvis/venv`. |
| **6. `shell/`** (188 files) | `launch.sh`, `Theme.qml`, `Shell.qml`, `HudPreview.qml`, `Desktop.qml`, `PreviewWindow.qml`, `ArcReactorCore.qml`, `ExecutionAirlock.qml`, `SessionAuthentication.qml` (`PolkitAgent`), `shell/island/` (52+ files), `shell/orbit/` (`OrbitOverlay.qml`, `AuraFieldOrbit.qml`, `OrbitState.js`), `shell/vision_pip/` (`VisionPip.qml`), `shell/ada/` (76 files: `desktop.py`, `desktop.js`, `frontend/`, `backend/` + `printing/Dockerfile`) | `HudPreview.qml:445,524,846` uses wrong `Quickshell.shellPath("widgets/backend.py")`. `OrbitOverlay.qml:57,85` hardcodes `/home/g0pi/.local/bin/jarvis-{sysinfo,voice-toggle}`. `shell/island/` (`id: "omarchy-jarvis-island"`) diverged from `config/omarchy/plugins/omarchy-dynamic-island/` (`id: "omarchy-dynamic-island"`). `launch.sh` checks missing `../shell.qml`. Runs as separate `jarvis-shell.service` conflicting with Omarchy's `omarchy-launch-shell` & `omarchy.polkit`. `shell/ada/backend/requirements.txt` deps (`fastapi`, `uvicorn`) missing from root `.venv`. | Packaged as `jarvis-os-shell` (`/usr/share/jarvis/shell/` + registered Quickshell plugins under `/usr/share/omarchy/shell/plugins/` or unified shell entrypoint). Single Quickshell session hosting `omarchy.bar`, `island`, `orbit`, `vision_pip`, `widgets`, `ExecutionAirlock.qml`, `SessionAuthentication.qml` (replacing `omarchy.polkit` cleanly), and optional `ada` workspace daemon. | 1. Deduplicate `shell/island/` and `config/omarchy/plugins/omarchy-dynamic-island/` into one canonical plugin (`omarchy-dynamic-island`).<br>2. Fix `HudPreview.qml` (`../widgets/backend.py`), `OrbitOverlay.qml` (`jarvis-sysinfo` -> `jarvis-control`/sysinfo helper via `$PATH`), `launch.sh`.<br>3. Integrate `ExecutionAirlock.qml` with `/dev/jarvis` policy IPC and reconcile `SessionAuthentication.qml` vs `omarchy.polkit`.<br>4. Package `shell/ada/backend` deps into `jarvis-os-shell` or separate `jarvis-ada` venv. |
| **7. `widgets/`** (25 files) | `backend.py`, `bridge.py` (`jarvis-widget-hud`), `native_cards.py`, `protocol.py`, `three_compiler.py`, `view_schema.py`, `workspace.py`, `inspector_launcher.py`, `manifest.json` (`id: "jarvis.widgets"`), `Widgets.qml`, `WidgetCard.qml`, `GeneratedView.qml`, `ViewNode.qml`, `TaskEventContract.js`, `inspector/viewer.html` | `widgets/backend.py:273,275` checks nonexistent `ui/JarvisDesktop.qml` & `/usr/lib/jarvis-de/ui/JarvisDesktop.qml`. `scripts/install_widget_plugin.py:37-39` omits `inspector/viewer.html`. `scripts/generate_task_event_contract.py:14` targets `ui/jarvis_widgets/`. `three_compiler.py` depends on external `three-live-cli`. | Packaged inside `jarvis-os-shell` as Quickshell plugin `jarvis.widgets` with full `inspector/` subtree, canonical `TaskEventContract.js` synced from `contracts/task-event-v1.json`, and `jarvis-widget-hud.service` wired to `/opt/jarvis/venv`. | 1. Fix `widgets/backend.py:273-275` (`shell/Desktop.qml` & `/usr/share/jarvis/shell/Desktop.qml`).<br>2. Fix `scripts/install_widget_plugin.py` (recursive copy) and `scripts/generate_task_event_contract.py` (`widgets/TaskEventContract.js`).<br>3. Guard `three_compiler.py` when `three-live-cli` is absent or package `three-live-cli` in AUR/local repo. |
| **8. `connectors/`** (13 files) | `credentials.py`, `github.py`, `google_workspace.py`, `composio.py`, `agent_reach.py`, `api_anything.py`, `api_service.py`, `browser.py`, `calendar_time.py`, `integration_status.py`, `internet_search.py`, `phone.py`, `__init__.py` | `composio`, `agent-reach-mcp`, `bun`, and `api-anything` are external runtime tools omitted from `.venv` and `packaging/`. | Core connectors packaged in `jarvis-os-core`; optional external integrations (`composio`, `bun`, `agent-reach`) declared as `optdepends` in Arch PKGBUILD and gracefully degraded offline via `integration_status.py`. | 1. Add `jarvis-os-connectors` optional Arch dependencies (`bun`, `github-cli`) and `config/integration-requirements.txt` wheelhouse build.<br>2. Ensure `credentials.py` reads system/user `~/.config/jarvis/credentials.env` (with `0600` perms). |
| **9. `department_agents/`** (84 files) | `linkedin/` (`a1..a12`, `nim_client.py`, `department.py`), `memory/` (`a1..a6`, `schema.sql`, `db.py`), `api_agent/`, `cli_agent/`, `google_workspace/`, `youtube_production/` | `department_agents/memory/agents/a5_day_rollover_compactor.py:37` hardcodes user-specific path; `pytest.ini` previously excluded `department_agents/*/tests/` (partially touched by M1); no systemd timer for scheduled memory rollover (`midnight_summary_sync.py`). | Packaged in `jarvis-os-core`; `api-agent.service` and `cli-agent.service` run under `/opt/jarvis/venv`; `jarvis-memory-sync.timer` drives nightly A5 compaction cleanly. | 1. Fix `department_agents/memory/agents/a5_day_rollover_compactor.py:37` path lookup.<br>2. Ensure `pytest.ini` runs `department_agents/*/tests/` in CI.<br>3. Update `systemd/api-agent.service` & `cli-agent.service` to `/opt/jarvis/venv`. |
| **10. `skills/` & `skill_manifests/`** (28 + 36 files) | `skills.py` (3,322L `DesktopSkills`), `domains/` (10 adapters), `system_control.py`, `system_power.py`, `system_information.py`, `system_extensions.py`, `gui_control.py`, `browser_decision.py`, `modal_healing.py`, `ground_truth.py`, `action_verification.py`, `input_bar.py`, `overlay_client.py`, `native/src/vision_ctrl.cpp` + `native/Makefile` -> `native/bin/vision_ctrl`, `skill_manifests/*.json` (36 manifests) | `skills/gui_control.py:208` references `jarvis_control/wayland_pointer.py`. Broken symlinks `skills/composio` and `skills/jarvis-prompt-style` point to non-existent `../.agents/skills/*`. `vision_ctrl` binary is built in-repo (`skills/native/bin/vision_ctrl`) and not installed to `/usr/bin/jarvis-vision-ctrl` via PKGBUILD. | `vision_ctrl` compiled deterministically inside `jarvis-os-core` `build()` and installed to `/usr/bin/jarvis-vision-ctrl`; all 36 `skill_manifests/*.json` installed to `/usr/share/jarvis/skill_manifests/`; zero broken symlinks. | 1. Fix `skills/gui_control.py:208` (`control/wayland_pointer.py`) & `skills/system_power.py` legacy paths.<br>2. Remove or resolve broken symlinks `skills/{composio,jarvis-prompt-style}`.<br>3. Compile `skills/native/src/vision_ctrl.cpp` in `jarvis-os-core` `PKGBUILD` (`v4l-utils`, `gcc`). |

### 2.2 Supporting Modules, Infrastructure & Stale Legacy Directories

| Module / Dir | Verified Contents | Observed Issues & Gaps | Target Whole-OS State & Tasks |
|---|---|---|---|
| **`filesystem/`** (3 files) | `filesystem.py` (1,471L), `task_runner.py` (212L), `__init__.py` | Remains top-level despite `docs/FINAL_CLEAN_STRUCTURE.md` planning merge into `control/`; root `task_runner.py` shim depends on it. | Keep stable import path in `/opt/jarvis/core/filesystem` (packaged in `jarvis-os-core`) or provide deprecation alias during transition so zero callers break. |
| **`learning/`** (17 files) | `__main__.py`, `bundles.py`, `doctor.py`, `evidence.py`, `experience.py`, `feedback.py`, `jobs.py`, `os_contracts.py`, `os_ingestion.py`, `refinement.py`, `research.py`, `research_runtime.py`, `service.py`, `trials.py`, `voice_tests.py`, `profiles/research.json` | Reads/writes state in user home; not packaged or wired to OS telemetry. | Packaged in `jarvis-os-core`; `os_contracts.py` & `os_ingestion.py` validate live Omarchy/JARVIS OS state and journald logs cleanly. |
| **`youtube_brain/`** (3 files) | `__init__.py`, `client.py` (274L), `domain.py` | `client.py` reads external `~/jarvis-yt-brain/`. | Packaged in `jarvis-os-core`; gracefully reports unconfigured if `~/jarvis-yt-brain` or `$JARVIS_YT_BRAIN_DIR` is absent. |
| **`display_server/`** (7 files) | `hypr/minimal.conf`, `hypr/minimal.lua` (52L), `hypr/lock.conf`, `desktop/bindings.lua.example`, `jarvis-*` symlinks | Isolated standalone Hyprland config (`SUPER+H`, `SUPER+V`, `SUPER+D`, `SUPER+L`) not integrated into Omarchy Lua module chain (`/usr/share/omarchy/default/hypr/*.lua`). | Refactor `display_server/hypr/minimal.lua` into modular Omarchy Lua drop-ins packaged in `jarvis-os-shell` (target: `/usr/share/omarchy/default/hypr/jarvis/` + `bindings/jarvis.lua`), preserving Omarchy workspace/monitor ergonomics. |
| **`bin/`** (30 items) | 14 executables + `askpass` (M1) + 15 symlinks (`jarvis*`, `shell -> ../shell/launch.sh`, `widget-hud -> ../widgets/bridge.py`) | `bin/cli:62-66` has legacy `drone)` deprecation branch; `bin/control`, `bin/vision`, `bin/voice` carry fallback paths (`~/Projects/JARVIS-OMA/.venv`, `jarvis_control`, `voice_layer`); `bin/theme-setup` links into `~/.config/omarchy` unowned. | Packaged cleanly into `/usr/bin/jarvis*` (symlinks or wrapper scripts pointing to `/opt/jarvis/venv/bin/python` & `/opt/jarvis/core`); purge `JARVIS-OMA`, `jarvis_control`, `voice_layer` fallbacks; keep `bin/de` thin or delegate to `uwsm`/SDDM. |
| **`systemd/`** (19 items) | 10 unit files (`api-agent`, `cli-agent`, `device-bridge`, `monitor` [M1], `os-bridge`, `os-speaker` [M1], `shell`, `voice`, `widget-hud`, untracked `jarvis-followups.service`) + 9 `jarvis-*` symlinks | `os-speaker.service:12` hardcodes `CPUAffinity=4-11` (breaks on <12-CPU systems/VMs); `jarvis-followups.service:7` uses `/usr/bin/python3`; remaining units use `%h/.local/share/jarvis-runtime/{current,venv}`; `jarvis-shell.service` conflicts with `omarchy-launch-shell`. | Install packaged user units to `/usr/lib/systemd/user/` in `jarvis-os-core`/`jarvis-os-voice` pointing to `/opt/jarvis/venv` & `/opt/jarvis/core`; drop `CPUAffinity=4-11` (use `AllowedCPUs=` or dynamic detection); retire standalone `jarvis-shell.service` once unified with `omarchy-launch-shell`. |
| **`scripts/`** (36 items) | `install.sh`, `uninstall.sh`, `behavior_gate.py`, `ci_self_heal.py`, `ctl.py`/`jarvisctl.py`, `mode.py`/`jarvis_mode.py`, `standby-toggle`/`jarvis-standby-toggle`, `generate_task_event_contract.py`, `install_widget_plugin.py`, `prepare_persona_release.py`, `prepare_widget_release.py`, `midnight_summary_sync.py`, `init_jarvis_policy.py` (M1) | Highest concentration of M2/M3 path rot (`configs`/`ui`/`widget_engine`, `jarvis-oma.service`, `/home/g0pi`, `JARVIS OS`, nonexistent `docs/omarchy-voice-port.md`). `install.sh`/`uninstall.sh` only manage 5 CLIs + 2 services. | Fix applicable Phase 1 path defects; deliver package-managed installation in Phase 9; implement and exercise `scripts/build_iso.sh` and `scripts/qemu_verify_iso.sh` in final Phase 10. |
| **`config/`** (61 files) | `config/config.toml.example`, `config/greetd/config.toml.example`, `config/monitoring.json`, `config/parsing-requirements.txt`, `config/integration-requirements.txt`, `config/omarchy/{shell.json,themes/jarvis/,hooks/,plugins/omarchy-dynamic-island/}` | Root `config.toml.example` & `config/config.toml.example` have incompatible schemas; `greetd` conflicts with SDDM; `shell.json` lists missing `omarchy-ai.teaching`; `jarvis-oma` paths in `config/config.toml.example`. | Merge `config.toml.example` schemas into single canonical `config/config.toml.example`; archive/deprecate `config/greetd/`; align `config/omarchy/shell.json` with shipped plugins; install system defaults to `/etc/jarvis/` & `/etc/skel/.config/omarchy/`. |
| **`contracts/`** (1 file) | `contracts/task-event-v1.json` | JSON Schema Draft 2020-12 exists, but `scripts/generate_task_event_contract.py:14` writes to nonexistent `ui/jarvis_widgets/`. | Single source of truth synced to `widgets/TaskEventContract.js` and tested in CI. |
| **`packaging/`** (27 files) | `PKGBUILD`, `build-jarvis-de`, `jarvis-de`, `jarvis-de.desktop`, `vm/{build,install-init,launch}`, `iso/{build,init,preview,voice/*}` | Broken symlinks in `build-jarvis-de`, `CSE-OS` in `ATTRIBUTION.md`, nonexistent `ui/JarvisTheme.qml` in `vm/install-init`, deleted `upstream/ryoku`/`ui/*`/`voice_layer`/`python3.13` in `iso/voice/stage`, live-only prototype with no bare-metal installer. | Replace with modular split target: `packaging/arch/` PKGBUILDs (`linux-jarvisos`, `jarvis-os-core`, `jarvis-os-shell`, `jarvis-os-voice`, `jarvis-os-theme`, `jarvis-os-branding`, `jarvis-os-models`, `jarvis-os-installer`), to-be-created `packaging/archiso/`, and updated QEMU verification scripts. |
| **Root Shims, Docs & CI** | `agent.py`, `agent_orchestrator.py`, `system_control.py`, `task_runner.py`, `sitecustomize.py`, `run.sh`, `AGENTS.md`, `CLAUDE.md`, `knowledge-base/`, `.github/workflows/{ci.yml,self-heal.yml}`, 24 stray root status/flag files | `AGENTS.md`/`CLAUDE.md` still carry `CSE-OS` template text; 24 stray status/flag files (incl. `' FINAL_KERNEL_SETUP.md'`, `' kernel_setup_done.flag'`); `ci.yml` only tests Ubuntu Python 3.12/3.13 without Arch/QML/ISO checks. | Purge `CSE-OS` attribution to `JARVIS-OS`; archive/remove stray root flag/status files; add Arch Linux `makepkg` + `qmllint`/Quickshell + `archiso`/QEMU CI jobs alongside existing Python `pytest` & `behavior_gate.py`. |
| **Stale Legacy Dirs** | `jarvis_framework/`, `jarvis_plugins/`, `.jarvis-learning/`, `.jarvis-orchestration/` | `jarvis_framework/` and `jarvis_plugins/` contain only stale `__pycache__` bytecode; `.jarvis-learning/` and `.jarvis-orchestration/` are empty (though `control/diagnostics.py:529` still checks `.jarvis-orchestration/delegations.sqlite3`). | Remove stale bytecode/empty dirs from repo after fixing `control/diagnostics.py:529` and verifying zero runtime imports; exclude from `.gitignore` and Arch packages. |

### 2.3 Agentic Control Plane and Epistemic Monitoring

The [agentic OS architecture and implementation plan](designs/agentic-os-architecture.md) is the detailed source for this workstream. Integrate and stabilize it within Omarchy before claiming standalone OS readiness.

- Reuse `harness/` for the central orchestrator and bounded specialist workers, `control/` for typed system-control proposals and policy-mediated execution, current awareness collectors for perception, and `memory/` for scoped context and knowledge. Do not add a second scheduler or an unrestricted administrative shell.
- Add task-level epistemic monitoring for missing, stale, conflicting, unsupported or unavailable evidence, capability/permission gaps and unknown execution outcomes. Use bounded local-first retrieval; safety-critical unknowns block actions.
- Keep raw selections and terminal output local unless explicitly requested. Ordinary terminals expose shell metadata without tmux; hidden scrollback is not implied by OS integration.
- Separate model proposals from a deterministic authorization broker, single-use request-bound approval, OS authentication, least-privilege execution and independent postcondition verification. A generic spoken yes is not authentication.
- Restrict continuous learning to evidence-backed facts and reviewed procedures. Existing OS learning contracts remain validation-only; no self-activation, permission changes, evaluator changes or modification of frozen voice components.
- Use only the numbered phases in Section 5: foundations, perception, knowledge, orchestration, epistemic retrieval, approved control, learning, Omarchy integration, release preparation, and finally ISO building/testing/release. Existing components are reused; no phase is complete until its own acceptance evidence is recorded.

### 2.4 Real-time desktop collaboration

Adopt the [Skydive interaction lessons](JARVIS_OS_RESEARCH_REPORT.md#skydive-real-time-desktop-collaboration) as Linux-native requirements, not a new product dependency. The user can ask JARVIS to **explain**, **point out a control** or **perform an authorized action**. Seeing a window grants neither input control nor permission to send its contents to a provider. A change of mode must respect the existing policy and explicit scope.

Use the current voice path, `kernel/vision_stream.py`, OS bridge, `harness/`, `control/` and one Quickshell session. Protect speech and local stop controls before video throughput. Prefer native system and application interfaces over visual input. Keep one task identity across speech, typing, annotations and verification. No new microphone owner, privileged input shortcut or kernel ABI change is required by this plan.


---

## 3. Omarchy 4.5.0 Whole-OS Integration Architecture (All 11 Layers, Rubric Criterion 2)

> **Critical Packaging Boundary**: `/usr/share/omarchy/bin/omarchy-update-system-pkgs` runs `pacman -Syu --noconfirm --overwrite '/usr/share/omarchy/*'`. Any customization inside `/usr/share/omarchy/` that is not owned by a pacman package in our `[jarvis]` repo (higher priority than `[omarchy]` in `/etc/pacman.conf`) will be clobbered during system updates. Every layer below therefore specifies exact **Arch package ownership** and **conflict resolution**.
>
> **Verification Caveat**: On the live host, `/boot`, `/etc/polkit-1/rules.d`, `/etc/sudoers.d`, and `/etc/crypttab` returned `Permission denied` without root privileges; their specifications below are verified via `/etc/default/limine`, `/etc/fstab`, `lsblk -f`, `/usr/share/polkit-1/rules.d/`, and `/usr/share/omarchy/install/` scripts.

### Layer 1: Kernel & `/dev/jarvis` ABI
- **Verified Host Spec**:
  - Source/PKGBUILD: `/home/gopi/Projects/jarvis-kernel/{PKGBUILD,config,jarvisos.fragment.config,0001-bore-cachy.patch,0002-jarvis-drivers.patch,99-jarvis-dev.rules,localmod.db}` -> builds `linux-jarvisos 1:1.0-3` + `linux-jarvisos-headers 1:1.0-3` (CachyOS 7.3.7-2 + BORE + ADIOS 3.3.0 + TCP BBRv3 + `drivers/jarvis/`).
  - Config flags: `CONFIG_JARVIS=m`, `CONFIG_JARVIS_DIBS=y`, `CONFIG_JARVIS_SYSMON=y`, `CONFIG_JARVIS_POLICY=y`, `CONFIG_JARVIS_KEYS=y`, `CONFIG_MODULE_SIG_FORCE=y`, `CONFIG_TCP_CONG_BBR3=y` (`default="bbr3"`).
  - Device & UAPI: `/dev/jarvis` (`crw-rw---- 1 root jarvis 10, 261`), `/etc/udev/rules.d/99-jarvis.rules`, `/etc/modules-load.d/jarvis.conf`, `jarvis` GID (`1001`), `/sys/class/misc/jarvis/{state,model,pending,sysmon,policy,power}`, and `/usr/lib/modules/7.3.7-3-jarvisos1.0/build/include/uapi/linux/jarvis.h` (magic `'J'`, core ioctls `1–8`, sysmon `10`, policy `20–23`, keys `30–32`).
- **Conflicts & Gaps**:
  - `linux-jarvisos` PKGBUILD lives outside `/home/gopi/JARVIS-OS`; `_localmodcfg=yes` trims modules to the build host's `localmod.db` (~260 modules), which can omit hardware drivers needed on diverse bare-metal ISO targets!
  - `/etc/sysctl.d/99-omarchy-sysctl.conf:8` sets `net.ipv4.tcp_congestion_control=bbr` vs kernel `bbr3` default.
  - `jarvis` group creation lacks an explicit `/etc/sysusers.d/jarvis.conf` in repo packaging.
- **Target Whole-OS Architecture**:
  - Import or reference `linux-jarvisos` in `[jarvis]` repo built with `_localmodcfg=no` (or broad ISO/laptop `modprobed-db` superset covering NVMe, Intel/AMD/NVIDIA GPU, Wi-Fi, SOF audio, VirtIO/QEMU) while keeping `CONFIG_MODULE_SIG_FORCE=y` and `CONFIG_JARVIS=m`.
  - Ship `/usr/lib/sysusers.d/jarvis.conf` (`g jarvis - -`), `/usr/lib/udev/rules.d/99-jarvis-dev.rules`, `/usr/lib/modules-load.d/jarvis.conf`, and `/usr/lib/sysctl.d/99-jarvis-network.conf` (`bbr3`) in `jarvis-os-core` / `linux-jarvisos`.
  - Ensure `kernel/jarvis_dev.py` & `scripts/init_jarvis_policy.py` strictly match `jarvis.h` ioctls `1–8, 10, 20–23, 30–32`.

### Layer 2: Bootloader, Initramfs & Splash
- **Verified Host Spec**:
  - Limine `12.9.4-1` + `limine-mkinitcpio-hook 1.40.0-2` + `limine-snapper-sync 1.32.1-2`; `/etc/default/limine` (`ESP_PATH="/boot"`, `BOOT_ORDER="linux-jarvisos, linux-t2, linux-omarchy, linux-omarchy-*, *, *fallback, Snapshots"`, LUKS2 + Btrfs `subvol=@` kernel cmdline).
  - `/etc/mkinitcpio.conf.d/00-omarchy-hooks.conf` (line 34: `HOOKS=(base udev plymouth keyboard autodetect microcode modconf kms keymap consolefont block encrypt filesystems fsck btrfs-overlayfs)`) + `10-i915-early-kms.conf`.
  - `/etc/pacman.d/hooks/{90-mkinitcpio-install.hook,99-omarchy-limine.hook}`.
  - `/etc/plymouth/plymouthd.conf` (`Theme=omarchy`) + `/usr/share/omarchy/default/plymouth/omarchy.plymouth`.
- **Conflicts & Gaps**: `/home/gopi/JARVIS-OS` currently has zero Limine, `mkinitcpio`, or Plymouth assets; `plymouthd.conf` and splash assets are Omarchy-branded.
- **Target Whole-OS Architecture**:
  - Package `jarvis-os-branding` / `jarvis-os-theme` providing `/usr/share/plymouth/themes/jarvis/{jarvis.plymouth,jarvis.script,logo.png}` and to-be-created `/etc/plymouth/plymouthd.conf.d/10-jarvis.conf` (`Theme=jarvis`).
  - Ship `/etc/default/limine` template in `jarvis-os-installer` with `BOOT_ORDER="linux-jarvisos, linux-omarchy, linux-omarchy-*, *, *fallback, Snapshots"` and `SNAPSHOT_FORMAT_CHOICE=2`, `RESTORE_METHOD=replace`, `LIMIT_USAGE_PERCENT=85`. Include and test the Omarchy fallback kernel rather than assuming a boot-order string installs it.
  - Retain Omarchy's `00-omarchy-hooks.conf` (`btrfs-overlayfs` + `encrypt` + `plymouth`) and hardware-conditional early KMS (`i915`/`amdgpu`) in `omarchy-hw-platform`.

### Layer 3: Display Manager & Session Entry
- **Verified Host Spec**:
  - SDDM `0.21.0-7` (`/etc/sddm.conf.d/{10-theme,10-wayland,99-omarchy-login,autologin}.conf`, `DisplayServer=wayland`, `CompositorCommand=start-hyprland -- --config /usr/share/sddm/hyprland.lua`).
  - `/usr/share/omarchy/default/wayland-sessions/omarchy.desktop` executes `uwsm start -g -1 -e -D Hyprland hyprland.desktop`, sourcing `/usr/share/omarchy/default/uwsm/{default,env.d}`.
  - `/usr/share/omarchy/install/login/all.sh` and `/usr/share/omarchy/install/login/greetd.sh` implement Omarchy's current login setup (replacing legacy `sddm.sh` via `/usr/share/omarchy/migrations/1795834060.sh`).
- **Conflict Resolution (`sddm` vs `greetd` & `jarvis-de.desktop`)**:
  - **Conflict**: Repo `config/greetd/config.toml.example` specifies `greetd` + `agreety --cmd /usr/bin/jarvis-de`, and `packaging/jarvis-de.desktop` bypasses `uwsm` by invoking `/usr/bin/jarvis-de`.
  - **Resolution**: Standardize on **SDDM Wayland + `uwsm`** (matching Omarchy 4.5.0 and its `omarchy-provision-owner.service` -> SDDM autologin handoff). Deprecate `config/greetd/config.toml.example` (move to to-be-created `docs/legacy/` or mark unsupported). Replace `packaging/jarvis-de.desktop` with `jarvis-os.desktop` calling `uwsm start -g -1 -e -D Hyprland jarvis-hyprland.desktop` (or retain `omarchy.desktop` backed by `jarvis-os-core` env drop-ins in target: `/usr/share/omarchy/default/uwsm/env.d/20-jarvis.conf` exporting `JARVIS_HOME`, `JARVIS_VENV=/opt/jarvis/venv`, `QT_QPA_PLATFORM=wayland`). Package a JARVIS SDDM theme (`jarvis-os-theme`) and retain `sddm.sh`'s `pam_gnome_keyring.so` strip.

### Layer 4: OS Identity & Branding
- **Verified Host Spec**:
  - `/usr/share/omarchy/etc-overrides/os-release` -> `/etc/os-release` (`NAME="Omarchy"`, `ID=omarchy`, `ID_LIKE=arch`, `LOGO=omarchy`), logos at `/usr/share/omarchy/{logo.svg,logo.txt,icon.png,icon.txt}`, CLI tools `/usr/share/omarchy/bin/omarchy-branding-{about,about-animation,screensaver}`.
- **Conflicts & Gaps**: `CLAUDE.md`, `AGENTS.md`, `knowledge-base/`, and `packaging/build-jarvis-de:15` still contain `CSE-OS` attribution; repo lacks `os-release`, logos, and fastfetch branding.
- **Target Whole-OS Architecture**:
  - Update runtime product branding in Phase 9 without deleting required CSE-OS/Founder OS attribution or changing repository instruction files as a branding shortcut.
  - Package `jarvis-os-branding` **without** claiming `/usr/lib/os-release` (owned by `filesystem 2025.10.12-1`, which would cause a `pacman` file conflict). Instead install `/usr/share/jarvis/etc-overrides/os-release` (`NAME="JARVIS OS"`, `PRETTY_NAME="JARVIS OS 1.0"`, `ID=jarvisos`, `ID_LIKE="omarchy arch"`, `LOGO=jarvisos`) paired with a `libalpm` `PostTransaction` hook writing `/etc/os-release` (or have `jarvis-os-branding` declare `replaces=('omarchy-settings')` / `provides=('omarchy-settings')` if overriding `/usr/share/omarchy/etc-overrides/os-release` owned by `omarchy-settings 4.5.0-3`), plus `/usr/share/pixmaps/jarvisos.svg`, `/usr/share/jarvis/branding/{logo.svg,logo.txt,icon.png,icon.txt}`, fastfetch config, and JARVIS ASCII/Arc-Reactor screensaver branding. Ensure `ID_LIKE="omarchy arch"` preserves compatibility with Omarchy helper scripts checking OS family.

### Layer 5: Compositor & Window Management
- **Verified Host Spec**:
  - `~/.config/hypr/hyprland.lua` loads `/usr/share/omarchy/default/hypr/bootstrap.lua` -> `require("default.hypr.omarchy")` (`helpers, autostart, monitor-workspaces, bindings/*, envs, looknfeel, qconsole, input, windows, pop, dictation-backend, omarchy.current.theme.hyprland`) -> user overrides `hypr.{monitors,input,bindings,looknfeel,autostart}` -> `default.hypr.toggles`.
  - `/usr/share/omarchy/default/hypr/autostart.lua` starts `omarchy-launch-shell`, `omarchy-provision-first-run`, `omarchy-powerprofiles-init`, `omarchy-hyprland-monitor-watch`, `udiskie`, `herdr server`, `omarchy-hook post-boot`.
- **Conflict Resolution (`minimal.lua` & `bindings.lua:37`)**:
  - **Conflict 1**: `~/.config/hypr/bindings.lua:37` binds `SUPER + SHIFT + S` to `jarvis-voice standby toggle` (note `voice/__main__.py:61-62` and `voice/ipc.py:441-442` already accept `standby toggle`), but `scripts/standby-toggle:2` and `scripts/jarvis-standby-toggle:2` hardcode `/home/g0pi/.local/bin/jarvis-voice standby toggle`, breaking the hotkey on packaged/other-user installs.
  - **Conflict 2**: Repo `display_server/hypr/minimal.lua` is a standalone preview config (`SUPER+H` vault, `SUPER+V` voice, `SUPER+D` dictation, `SUPER+L` lock, `$JARVIS_ADA_DESKTOP`) detached from Omarchy's Lua module loader.
  - **Resolution**: Fix `scripts/standby-toggle` and `scripts/jarvis-standby-toggle` to invoke `jarvis-voice standby toggle` via `$PATH` / `/usr/bin/jarvis-voice` (keeping `~/.config/hypr/bindings.lua:37` aligned), AND refactor `display_server/hypr/minimal.lua` into Omarchy-compatible Lua submodules (`jarvis-hyprland-bindings.lua`, `jarvis-hyprland-autostart.lua`, `jarvis-hyprland-rules.lua`) shipped by `jarvis-os-shell` under `/usr/share/jarvis/hypr/` and required by default in `/etc/skel/.config/hypr/hyprland.lua`.

### Layer 6: Desktop Shell, Bar, OSD & Launcher
- **Verified Host Spec**:
  - `/usr/share/omarchy/bin/omarchy-launch-shell` supervises one long-lived `quickshell -n -p "$OMARCHY_PATH/shell"` (`QS_DISABLE_FILE_WATCHER=1`) hosting 26 first-party plugins (`omarchy.bar`, `omarchy.lock`, `omarchy.polkit`, `omarchy.osd`, `omarchy.notifications`, `omarchy.menu`, `omarchy.dock`, `omarchy.agents`, etc.) + user plugins in `~/.config/omarchy/plugins/` configured via `~/.config/omarchy/shell.json` + `owe 0.2.13-1` wallpaper engine.
- **Conflicts & Gaps**:
  - `shell/` (`Theme.qml`, `Shell.qml`, `HudPreview.qml`, `ExecutionAirlock.qml`, `SessionAuthentication.qml`, `shell/ada/`) runs via separate `jarvis-shell.service`, creating duplicate Quickshell instances and colliding with `omarchy.polkit` (`PolkitAgent.qml`).
  - `shell/island/` (`id: "omarchy-jarvis-island"`, 79 KB `Island.qml`) diverged from `config/omarchy/plugins/omarchy-dynamic-island/` (`id: "omarchy-dynamic-island"`, 106 KB `Island.qml`).
  - `config/omarchy/shell.json` enables `"omarchy-ai.teaching"` (missing from repo) and disables `"omarchy-ai.orbit"`, while `widgets/backend.py`, `shell/HudPreview.qml`, and `shell/orbit/OrbitOverlay.qml` contain broken pre-refactor paths.
- **Target Whole-OS Architecture**:
  - **Single Quickshell Process**: Retire standalone `jarvis-shell.service` in favor of registering JARVIS plugins with Omarchy's `/usr/share/omarchy/shell/services/PluginRegistry.qml` (lines 11, 14), which scans **only** `firstPartyDir` (`/usr/share/omarchy/shell/plugins/`) and `pluginsDir` (`~/.config/omarchy/plugins/`). Consequently, `jarvis-os-shell` either installs JARVIS plugins into `/usr/share/omarchy/shell/plugins/` (with package ownership + `/etc/skel/.config/omarchy/plugins/` defaults) or patches `PluginRegistry.qml` inside a `[jarvis]`-owned `omarchy` package.
  - Unify `shell/island/` + `config/omarchy/plugins/omarchy-dynamic-island/` into one canonical `omarchy-dynamic-island` plugin.
  - Package `jarvis.widgets` (`widgets/`), `omarchy-ai.orbit` (`shell/orbit/`), `omarchy-ai.vision-pip` (`shell/vision_pip/`), and `jarvis.airlock` (to-be-created `shell/airlock/manifest.json` with `schemaVersion: 1`, `id: "jarvis.airlock"`, `name`, `version`, `kinds`, `entryPoints` wrapping `shell/ExecutionAirlock.qml`, as required by `PluginRegistry.qml` lines 48–58) as first-class Quickshell plugins in `jarvis-os-shell`, removing nonexistent `omarchy-ai.teaching` from `config/omarchy/shell.json`.
  - Keep `shell/SessionAuthentication.qml` either disabled when `omarchy.polkit` is active, OR make `jarvis-os-shell` replace `omarchy.polkit` explicitly so **exactly one** `PolkitAgent` registers on D-Bus (`/org/jarvis/PolkitAgent`).
  - Run `shell/ada/backend` as an on-demand systemd user socket/service (`jarvis-ada.service`) with `fastapi`/`uvicorn` included in `/opt/jarvis/venv` or `/opt/jarvis/ada-venv`.

### Layer 7: Theming & Retinting
- **Verified Host Spec**:
  - `/usr/share/omarchy/bin/omarchy-theme-set` processes 20 `.tpl` files in `/usr/share/omarchy/default/themed/` (`alacritty, btop, chromium, claude, fcitx5, foot, ghostty, gum_env, helix, hermes, hyprland, hyprland-preview-share-picker, keyboard, kitty, neovim, obsidian, pi, shell, t3code, vscode-theme`) from `colors.toml` -> `~/.config/omarchy/current/theme` + `theme-set.d/*` hooks.
  - Repo has `config/omarchy/themes/jarvis/colors.toml` (`#00e5ff`, `#070c14`), `config/omarchy/hooks/theme-set.d/20-jarvis-shell-theme.sh`, and `bin/theme-setup` (`jarvis-theme-setup`).
- **Target Whole-OS Architecture**:
  - Package `config/omarchy/themes/jarvis/` as target: `/usr/share/omarchy/themes/jarvis/` inside `jarvis-os-theme` (and replace `bin/jarvis-theme-setup`'s loose symlinks with packaged defaults in `/etc/skel/.config/omarchy/`).
  - Set `jarvis` as the default theme during ISO `airootfs` build and `omarchy-provision-first-run` (`omarchy theme set jarvis`), ensuring `20-jarvis-shell-theme.sh` and `Theme.qml` (`followOmarchyTheme: true`) propagate JARVIS cyan/obsidian tokens across all 20 `.tpl` targets automatically.

### Layer 8: Audio, Dictation & Voice Pipeline
- **Verified Host Spec**:
  - PipeWire + WirePlumber (`/usr/share/omarchy/default/wireplumber/wireplumber.conf.d/alsa-soft-mixer.conf`), `omarchy-speaker-tuning.service`, host `~/.config/pipewire/pipewire.conf.d/99-jarvis-audio.conf` (`default.clock.min-quantum = 512` for Intel SOF HDA DSP).
  - Omarchy dictation: `/usr/share/omarchy/bin/omarchy-dictation` dispatching `omarchy-dictation-{superwhisper,voxtype}`, bound to `ALT+SPACE` and `ALT+Alt_R` via `/usr/share/omarchy/default/hypr/bindings/dictation.lua`, plus `superwhisper-bin 1.2.0-1` and `superwhisper-panel`.
  - JARVIS AEC: `voice/echo.py` + `voice/echo-cancel.conf` (48 kHz mono `libpipewire-module-echo-cancel` WebRTC AEC creating `jarvis_aec_*` / `echo-cancel-source` + `echo-cancel-sink`).
- **Conflict Resolution (`superwhisper-bin` / `voxtype` vs `voice/`)**:
  - **Conflict**: `superwhisper-bin`, `voxtype`, and `jarvis-voice` compete for dictation hotkeys (`ALT+SPACE` / `ALT+Alt_R` vs `SUPER+D` / `SUPER+V`) and microphone exclusive/AEC routing.
  - **Resolution**:
    1. Package `99-jarvis-audio.conf` and `voice/echo-cancel.conf` into `/etc/pipewire/pipewire.conf.d/` (`jarvis-os-voice`) so `echo-cancel-source` is always available before `jarvis-voice.service` starts.
    2. Define an explicit **Audio/Dictation Arbitration Contract**: `SUPER+V` controls JARVIS ambient full-duplex assistant (`voice/daemon.py`), `ALT+SPACE` / `SUPER+D` routes through `omarchy-dictation` with a unified backend selector (`jarvis` local/live STT, `superwhisper`, or `voxtype`) that pauses JARVIS active listening via `voice/ipc.py` (`$XDG_RUNTIME_DIR/jarvis/control.sock`) while dictation holds the mic, then resumes standby cleanly.

### Layer 9: System/User Daemons & Self-Healing
- **Verified Host Spec**:
  - System units enabled by `/usr/share/omarchy/install/config/enable-services.sh`: `cups`, `avahi-daemon`, `linux-modules-cleanup`, `docker.socket`, `systemd-resolved`, `NetworkManager` (masks `NetworkManager-wait-online.service`), `power-profiles-daemon`, `sddm`, `systemd-oomd`.
  - User units: `omarchy-{crash-watch,fcitx5,migrate-notify,recover-internal-monitor,sleep-lock,tailscale-receive}`, `system-sleep/{force-igpu,fprintd-resume,keyboard-backlight,unmount-fuse}`.
  - Host custom daemon: `/etc/systemd/system/omarchy-healer.service` (plus its `/etc/systemd/user/` template unit) running `/opt/omarchy-healer/.venv/bin/omarchy-healer` alongside 8 `jarvis-*` user units.
- **Conflicts & Security Bugs**:
  - `/etc/systemd/system/omarchy-healer.service` (and its `/etc/systemd/user/` template unit) embeds **plaintext `NVIDIA_NIM_API_KEY` / `NVIDIA_API_KEY`** and runs out-of-repo `/opt/omarchy-healer/.venv`.
  - Repo `systemd/os-speaker.service:12` sets `CPUAffinity=4-11` (fails on VMs or CPUs with `<12` cores!).
  - `systemd/shell.service` and `systemd/widget-hud.service` (plus their `jarvis-*` aliases) invoke `%h/.local/bin/jarvis-{shell,widget-hud}`, while the other runtime units in `systemd/*.service` still point to `%h/.local/share/jarvis-runtime/{current,venv}` (and `systemd/jarvis-followups.service` executes `/usr/bin/python3`).
  - `kernel/self_healer.py` and `omarchy-healer` overlap without a shared incident log.
- **Target Whole-OS Architecture**:
  - Replace `/etc/systemd/system/omarchy-healer.service` (and its `/etc/systemd/user/` template unit) + `/opt/omarchy-healer/.venv` with `jarvis-healer.service` backed by `kernel/self_healer.py` inside `/opt/jarvis/venv`, reading API secrets strictly from `/dev/jarvis` key ioctls (`30–32`) or `0600` `~/.config/jarvis/credentials.env` (`EnvironmentFile=-%E/jarvis/credentials.env`), **never** hardcoded in `/etc/systemd/` unit files.
  - Remove `CPUAffinity=4-11` from `systemd/os-speaker.service` (use `Nice=5` and optional `systemd` drop-in for hybrid P/E-core hosts).
  - Package all 9 active JARVIS user units (`jarvis-voice`, `jarvis-os-speaker`, `jarvis-monitor`, `jarvis-os-bridge`, `jarvis-device-bridge`, `jarvis-widget-hud`, `jarvis-api-agent`, `jarvis-cli-agent`, `jarvis-followups`) plus `jarvis-memory-sync.timer` under `/usr/lib/systemd/user/` in `jarvis-os-core`/`jarvis-os-voice`.

### Layer 10: Security, Policy, Firewall & Storage
- **Verified Host Spec**:
  - Firewall & PAM: `ufw` (`deny incoming`, `allow outgoing`, LocalSend `53317/tcp,udp`, Docker DNS, `ufw-docker`); `pam_faillock` (`deny=10 unlock_time=120` on `system-auth`, `sddm-autologin`, `omarchy-lock-password`, optional `omarchy-lock-fingerprint`); Chromium managed policies `/etc/chromium/policies/managed/`.
  - Storage: GPT + FAT32 ESP (`/boot`) + LUKS2 (`nvme0n1p2` -> `/dev/mapper/root`) + Btrfs (`compress=zstd:3,ssd,discard=async,space_cache=v2`) subvolumes `@`, `@home`, `@pkg`, `@log` + `/swap/swapfile` + `zram0` + Snapper `root` (`NUMBER_LIMIT=5`, `TIMELINE_CREATE=no`, `limine-snapper-sync`).
- **Conflicts & Gaps**:
  - `bin/askpass` (pre-M1 `tkinter` bug fixed in M1 by `control/askpass_dialog.py`) still needs native Qt6/QML Wayland layer-shell integration in packaged OS.
  - `control/security.py` protects `linux-*`, `linux-cachyos`, `linux-omarchy`, but lacks explicit `linux-jarvisos`, `omarchy`, `limine`, `snapper`, `quickshell`, `sddm`, `uwsm` in `CORE_PROTECTED_PACKAGES`.
  - `shell/ExecutionAirlock.qml` is not yet wired end-to-end to `/dev/jarvis` policy confirmation (`JARVIS_IOC_POLICY_CHECK=22` / `voice/daemon.py`).
  - No Polkit `.rules` shipped for `jarvis` group privilege boundaries.
- **Target Whole-OS Architecture**:
  - Wire `voice/daemon.py` + `control/tools.py` `TIER_DANGEROUS` / `/dev/jarvis` policy checks directly to `ExecutionAirlock.qml` over `voice/ipc.py` / Quickshell IPC with bounded timeout & fail-closed deny semantics.
  - Ship `/usr/share/polkit-1/rules.d/50-jarvis.rules` (narrowly scoped for `jarvis` group: `powerprofilesctl`, `systemd` user units, NetworkManager, while keeping `pacman`/`cryptsetup`/root shell strictly auth-prompted via `SessionAuthentication.qml` / `omarchy.polkit`).
  - Add explicit `linux-jarvisos`, `omarchy`, `limine`, `snapper`, `quickshell`, `sddm`, `uwsm` to `CORE_PROTECTED_PACKAGES` in `control/security.py`.
  - Preserve Omarchy's full `ufw`, `pam_faillock`, Chromium managed policy, LUKS2, and Btrfs/Snapper `@,@home,@pkg,@log,@.snapshots` storage layout in the bare-metal ISO installer.

### Layer 11: Updates, Migrations & First-Boot Provisioning
- **Verified Host Spec**:
  - `/usr/share/omarchy/bin/omarchy-update` pipeline: `omarchy-update-pkg-prune` -> `omarchy-snapshot create` -> `omarchy-update-dev` -> `omarchy-update-keyring` -> `omarchy-update-system-pkgs` (`--overwrite '/usr/share/omarchy/*'`) -> `omarchy-migrate` -> `omarchy-update-orphan-pkgs -y` -> `omarchy-update-restart --services-only` -> `omarchy-hook post-update` -> `mise` -> `aur` -> `omarchy-update-boot` (`omarchy-lifecycle-dispatch update-verify`) -> reboot prompt.
  - Provisioning: `/usr/share/omarchy/install/helpers/image-target.sh` writes `/var/lib/omarchy/image/target` (`format=1`, `platform=x86`), causing `omarchy-hw-platform` (run via `bash -p`) in build chroots to defer hardware setup to `deferred-steps` + `pacman-keyring`, executed on first boot by `omarchy-provision-hardware.service` -> `omarchy-provision-owner.service` (`tty1`, `Conflicts=getty@tty1.service`, `setup-form.sh` + `luks-rekey.sh` `staged -> owner -> boot -> done`) -> SDDM autologin -> `omarchy-provision-first-run`.
- **Conflict Resolution (`omarchy-update` vs `harness/release_manager.py`, Provisioning vs `setup.py`)**:
  - **Conflict 1**: `harness/release_manager.py` overwrites `~/.local/share/jarvis-runtime/{current,previous}` from GitHub, bypassing `pacman` and Snapper rollback.
  - **Conflict 2**: `packaging/iso/voice/setup.py` runs an isolated Chromium + Gemini Live (`gemini-3.8-live`) kiosk assuming internet + `GEMINI_API_KEY`, disconnected from `omarchy-provision-owner.service` / `omarchy-provision-first-run`.
  - **Resolution**:
    1. **Updates**: Make `omarchy-update` (Snapper snapshot + `pacman -Syu` against `[jarvis]`, `[omarchy]`, `[core]`, `[extra]` + `omarchy-migrate` + `omarchy-update-boot`) the **sole** OS upgrade mechanism; convert `harness/release_manager.py` to manage only optional dev-sandbox overlays or query `pacman` / `omarchy-update` status.
    2. **Provisioning**: Keep `omarchy-provision-hardware.service` and `omarchy-provision-owner.service` (`tty1` LUKS2 rekeying + account creation) intact, and launch the unified JARVIS `setup.py` inside `omarchy-provision-first-run` with **full offline fallback** (Vosk/Whisper local STT + QML `KeySetup.qml`/profile form when offline or without a Gemini key).

---

## 4. Distribution Technical Reference for Phases 9 and 10

This section specifies artifacts, not an alternative execution order. Phase 9 prepares and validates packages, models, installer and first-boot components without building the final ISO. Only final Phase 10 assembles the image and performs image-specific live/install/reboot/recovery tests. Components (a)–(f) below are reference topics within that work, not additional build phases.

### Host Tooling Prerequisites (Observed Missing on Build Host)
Empirical `command -v` checks confirmed `limine`, `btrfs`, `cryptsetup`, `snapper`, `qemu-system-x86_64`, `/usr/share/edk2/x64/OVMF.4m.fd`, `pacman`, `makepkg`, `debugfs`, and `fakeroot` are **present**, while the following **MUST be installed** on the ISO build host/container before Stage (a):
- `archiso` (`mkarchiso`)
- `squashfs-tools` (`mksquashfs`)
- `libisoburn` (`xorriso`)
- `grub` (`grub-mkimage`) + `mtools` (`mcopy`, `mmd`) — if retaining hybrid BIOS/UEFI fallback alongside Limine ISO boot
- `archinstall` (or custom Python/Bash bare-metal installer packaged in `jarvis-os-installer` using `parted`/`sgdisk`, `cryptsetup`, `btrfs-progs`, `pacstrap`, `limine`, `snapper`, `gum`).

### Stage (a): `archiso` Profile (Target Deliverables)
Replace the broken `packaging/vm/install-init` (legacy `ui/JarvisTheme.qml`) and `packaging/iso/voice/stage` (deleted `upstream/ryoku`, `ui/`, `voice_layer`, `python3.13`) with a canonical `archiso` profile at `packaging/archiso/`:
- `packaging/archiso/profiledef.sh`: `iso_name="jarvis-os"`, `iso_label="JARVIS_OS_$(date +%Y%m)"`, `bootmodes=('uefi.x64' 'bios.syslinux')` or Limine/GRUB hybrid UEFI (`OVMF.4m.fd` compatible), `airootfs_image_type="squashfs"`, `airootfs_image_tool_options=('-comp' 'zstd' '-Xcompression-level' '15')`, proper `file_permissions` (`0:0:750` for `/etc/sudoers.d`, `0:0:755` for `/usr/local/bin/*` and `/usr/bin/jarvis*`).
- `packaging/archiso/packages.x86_64`: `/usr/share/omarchy/install/omarchy-base.packages` + `linux-jarvisos` + `linux-jarvisos-headers` + `jarvis-os-{core,shell,voice,theme,branding,models,installer}` + `arch-install-scripts` + `btrfs-progs` + `cryptsetup` + `limine` + `snapper`.
- `packaging/archiso/pacman.conf`: Points to `[core]`, `[extra]`, `[omarchy]`, and `[jarvis]` (local `file:///var/cache/jarvis-repo` during build for deterministic offline resolution).
- `packaging/archiso/airootfs/`: Contains `/etc/udev/rules.d/99-jarvis.rules`, `/etc/modules-load.d/jarvis.conf`, `/etc/sysusers.d/jarvis.conf`, live autologin into SDDM/Hyprland live session, and `/var/lib/omarchy/image/target` for deferred hardware setup.

### Stage (b): Offline Package Mirror, Custom Arch PKGBUILDs, Pinned Python Venv & Offline ML Models
1. **Offline Pacman Mirror (to-be-created `packaging/mirror/`)**:
   - Mirror all 145+ packages from `/usr/share/omarchy/install/omarchy-base.packages` plus dependencies from `[core]`, `[extra]`, `[omarchy]`, and `[jarvis]` into target: `packaging/dist/repo/x86_64/` (`repo-add jarvis.db.tar.zst *.pkg.tar.zst`) so the ISO embeds a complete offline pacman repository for air-gapped bare-metal `pacstrap` installation.
2. **Split Custom Arch PKGBUILDs (`packaging/arch/*/PKGBUILD`)**:
   - `linux-jarvisos` (+ `linux-jarvisos-headers`): Imported/pinned from `/home/gopi/Projects/jarvis-kernel` with `CONFIG_MODULE_SIG_FORCE=y` and broad hardware module DB (`_localmodcfg=no` for ISO universal boot).
   - `jarvis-os-core`: Installs `/opt/jarvis/core/{control,memory,kernel,harness,connectors,department_agents,skills,filesystem,learning,youtube_brain,contracts,scripts}`, compiled `/usr/bin/jarvis-vision-ctrl`, `/usr/share/jarvis/skill_manifests/`, `/usr/bin/jarvis*` wrappers, `/usr/lib/systemd/user/jarvis-*.service`, `/usr/lib/sysusers.d/jarvis.conf`, `/usr/share/polkit-1/rules.d/50-jarvis.rules`, and pinned Python 3.14 `/opt/jarvis/venv` built from offline wheelhouse (`requirements.txt`, `config/parsing-requirements.txt`, `config/integration-requirements.txt`, `shell/ada/backend/requirements.txt` including `fastapi`, `uvicorn`).
   - `jarvis-os-shell`: Installs `/usr/share/jarvis/shell/` (`Theme.qml`, `HudPreview.qml`, `ExecutionAirlock.qml`, `SessionAuthentication.qml`, `ada/`), unified `omarchy-dynamic-island`, `jarvis.widgets`, `omarchy-ai.orbit`, `omarchy-ai.vision-pip`, `jarvis.airlock`, and Omarchy Lua Hyprland drop-ins. Declares ownership/conflicts cleanly so `omarchy-update --overwrite '/usr/share/omarchy/*'` never deletes JARVIS plugin registrations.
   - `jarvis-os-voice`: Installs `/opt/jarvis/core/voice/`, `/etc/pipewire/pipewire.conf.d/{99-jarvis-audio.conf,echo-cancel.conf}`, `jarvis-voice.service`, `jarvis-os-speaker.service`, and `omarchy-dictation` JARVIS bridge.
   - `jarvis-os-theme` & `jarvis-os-branding`: Installs target: `/usr/share/omarchy/themes/jarvis/`, Plymouth `jarvis` theme, SDDM `jarvis` theme, `/usr/share/jarvis/etc-overrides/os-release` + `/etc/os-release` hook (without conflicting with `filesystem`'s `/usr/lib/os-release`), and logos/icons.
   - `jarvis-os-models`: Installs offline ML artifacts under `/usr/share/jarvis/models/`.
   - `jarvis-os-installer`: Installs `/usr/bin/jarvis-install` + QML/gum bare-metal installer assets.
3. **Offline ML Model Bundle (`jarvis-os-models`)**:
   - **Already verified in `.venv` / repo**: 11 MiB OpenWakeWord/Silero `.onnx` models (`silero_vad.onnx` 1.8M, `hey_jarvis_v0.1.onnx` 1.3M, `melspectrogram.onnx` 1.1M, `embedding_model.onnx` 1.3M, `alexa/marvin/mycroft/timer/weather_v0.1.onnx`) + `voice/assets/` (25 `.pcm` clips, `acknowledgements.json`, 4 `.wav` cues) + `libjarvis_aec_ftz_x86_64.so` (15 KB).
   - **Missing in the historical baseline; source and verify checksums/licenses during Phase 9 if still needed**:
     - Vosk small English grammar model packaged to `/usr/share/jarvis/models/vosk/wake-model` (replacing the absent `voice/assets/wake-model` fallback via `JARVIS_WAKE_MODEL`).
     - Offline local STT model (`faster-whisper` `base.en`/`tiny.en` CTranslate2 or `whisper.cpp` `ggml-base.en.bin`) -> `/usr/share/jarvis/models/whisper/` for air-gapped onboarding & offline command mode.
     - Cactus-Needle runtime & model (`needle3.cact`, `libneedle.so`, `whistle.cact`, `python/needle`) -> `/usr/share/jarvis/models/needle/` (`JARVIS_NEEDLE_HOME`).

### Stage (c): Live Session & Hardware Detection
- Live ISO boots `linux-jarvisos` directly into SDDM Wayland + `uwsm` + Hyprland + Quickshell live desktop (user `live`, `jarvis` group) with `QT_QPA_PLATFORM=wayland` (and automatic `QT_QUICK_BACKEND=software` fallback when running under headless/non-GL QEMU).
- Executes `bash -p /usr/share/omarchy/bin/omarchy-hw-platform` (respecting Omarchy's `-p` requirement) to probe GPU (`i915`/`amdgpu`/`nvidia`), Intel SOF HDA DSP (`99-jarvis-audio.conf`), and V4L2/PipeWire/display capabilities via `/usr/bin/jarvis-vision-ctrl --status`.
- Presents desktop launcher / voice prompt to either explore Live JARVIS OS or launch `jarvis-install` (GUI/TUI bare-metal installer).

### Stage (d): Bare-Metal Disk Installer (`jarvis-os-installer`)
Aligns 100% with Omarchy 4.5.0's verified storage and provisioning contract (`/etc/fstab`, `lsblk -f`, `/etc/default/limine`, `/usr/share/omarchy/install/provisioning/`):
1. **Partitioning**: GPT disk label -> Partition 1: `1 GiB` FAT32 EFI System Partition (`/boot`, `fmask=0177,dmask=0077`); Partition 2: remaining NVMe/SSD/VirtIO disk encrypted with **LUKS2** (`cryptsetup luksFormat --type luks2`) using a temporary **staged install keyfile** written to `/var/lib/omarchy/provisioning/luks-key` (`0600`).
2. **Btrfs Layout**: Open LUKS2 as `/dev/mapper/root`, `mkfs.btrfs -L jarvis-root`, and create subvolumes matching live Omarchy: `@` (`/`), `@home` (`/home`), `@pkg` (`/var/cache/pacman/pkg`), `@log` (`/var/log`), `@.snapshots` (`/.snapshots`), mounted with `rw,relatime,compress=zstd:3,ssd,discard=async,space_cache=v2`.
3. **Offline `pacstrap`**: Install `omarchy-base.packages` + `linux-jarvisos` + all `jarvis-os-*` packages from the embedded ISO `[jarvis]`/`[omarchy]`/`[core]`/`[extra]` mirror (`pacstrap -C /etc/jarvis-install/pacman.conf /mnt ...`).
4. **Boot & Snapshot Wiring**: Generate `/etc/fstab` & `/etc/crypttab`; write `/etc/default/limine` (`BOOT_ORDER="linux-jarvisos, linux-omarchy, linux-omarchy-*, *, *fallback, Snapshots"`) with both primary and fallback kernel packages installed, and `/etc/mkinitcpio.conf.d/00-omarchy-hooks.conf`; run `limine-install` + `mkinitcpio -P`; configure Snapper `root` (`NUMBER_LIMIT=5`, `TIMELINE_CREATE=no`) + `limine-snapper-sync`.
5. **Deferred Provisioning Markers**: Write `/mnt/var/lib/omarchy/image/target` (`format=1`, `platform=x86`), `/mnt/var/lib/omarchy/provisioning/pending`, enable `omarchy-provision-hardware.service` & `omarchy-provision-owner.service` & `sddm.service`, and cleanly unmount.

### Stage (e): Unified First-Boot Hardware, Owner & Voice Onboarding
On first boot off bare metal:
1. `omarchy-provision-hardware.service` runs `/usr/bin/omarchy-provision-hardware` before `omarchy-provision-owner.service` and `display-manager.service`, applying hardware-specific packages/KMS/firmware deferred from ISO build and clearing `/var/lib/omarchy/image/deferred-steps`.
2. `omarchy-provision-owner.service` (`tty1`, `Conflicts=getty@tty1.service`) runs `setup-form.sh` + `luks-rekey.sh` (`staged -> owner -> boot -> done` durable journal, `cryptsetup open --token-type passphrase-only`, rebuilds initramfs without staged key, shreds `luks-key`), creates the owner account (adding user to `wheel,jarvis,video,audio,input`), sets SDDM autologin, and hands off to SDDM -> Hyprland.
3. `omarchy-provision-first-run` starts inside Hyprland autostart and invokes the upgraded `jarvis-first-run` (`packaging/iso/voice/setup.py` refactored to `/opt/jarvis/core/voice/first_run.py`):
   - **Online + Gemini Key Path**: Runs `gemini-3.8-live` interactive voice onboarding via `KeySetup.qml` / local WebSocket UI, storing the key securely (`0600` or `/dev/jarvis` key ioctl `30`).
   - **Offline / No-Key Fallback Path**: Uses bundled `vosk` / local `whisper` + `sounddevice` (or keyboard-accessible QML form in `KeySetup.qml`) to collect `user_name`, `os_name`, `primary_focus`, `preferred_tone`, `language` and write `~/.config/jarvis/profile.json` + trigger `omarchy theme set jarvis` without blocking on internet access.

### Stage (f): Automated QEMU/OVMF & CI Verification Gates
- To-be-created `scripts/qemu_verify_iso.sh` runs `/usr/bin/qemu-system-x86_64` with `/usr/share/edk2/x64/OVMF.4m.fd` (UEFI), `-machine q35,accel=kvm` (with TCG fallback in non-KVM CI), virtio disk (`40G` sparse qcow2), virtual audio (`intel-hda` + dummy/pipewire), and serial console (`-serial unix:...`).
- Automated tests verify:
  1. **Live ISO Boot**: Kernel `7.3.7-3-jarvisos1.0` boots, `/dev/jarvis` exists (`crw-rw---- root:jarvis`), Hyprland + Quickshell render without errors (`QS` log clean).
  2. **Unattended Bare-Metal Install**: Drives `jarvis-install --unattended` onto virtio disk -> creates GPT + ESP + LUKS2 + Btrfs `@,@home,@pkg,@log,@.snapshots` + Limine.
  3. **First-Boot Provisioning & Reboot Loop**: Boots installed disk, verifies `omarchy-provision-hardware` + `luks-rekey.sh` completes `done` phase (staged slot killed), logs into SDDM/Hyprland, verifies offline onboarding profile creation, `omarchy-snapshot create` + `limine-snapper-sync`, and `jarvis-voice` / `control` / `memory` health checks.
- **CI Workflow**: Add to-be-created `.github/workflows/arch-iso-ci.yml` (Arch Linux container / self-hosted KVM runner) running `makepkg`, `qmllint`, `mkarchiso`, and QEMU smoke validation alongside existing `.github/workflows/ci.yml`.

---

## 5. Step-by-step build plan

This is the single implementation sequence. Complete the current phase's gate before advancing; do not create a separate agentic milestone track. Every phase is **planned / not signed off** until its evidence is recorded. Reuse already-working components rather than rebuilding them.

**How to use the plan:** start at Phase 1, take its steps in order, run its focused checks, record the result and unresolved limitations, then advance. A failed gate means fix that phase, not skip it. All administrative execution still requires the applicable user approval; a phase number grants no permission.

The [live collaboration requirements](#24-real-time-desktop-collaboration) below are part of each phase's acceptance gate. A prior baseline pass does not establish the new behavior. Record new evidence only for affected checks and their dependencies.

### 5.1 Phase overview

| Phase | Build focus | Result required before advancing |
|---|---|---|
| 1 | Foundation and safety contracts | Stable baseline, recovery plan and one shared task/capability contract |
| 2 | Perception and OS awareness | Honest, private, fresh context from the existing system and normal terminals |
| 3 | Shared knowledge and memory | Scoped, sourced, revision-safe knowledge with expiry and forgetting |
| 4 | Central orchestrator and specialist agents | Durable bounded delegation with controlled context and clear ownership |
| 5 | Epistemic monitoring and retrieval | Detected knowledge gaps resolve safely or remain explicitly unknown |
| 6 | Approved system administration | Typed, least-privilege actions with exact approval and independent verification |
| 7 | Controlled learning and evolution | Evaluated, reviewable, reversible procedure promotion without self-escalation |
| 8 | Complete Omarchy and voice integration | One integrated desktop with tested voice/desktop/CLI control paths |
| 9 | Hardening, packages and installer preparation | Proven host stability and an offline-capable, frozen release input set |
| 10 | ISO building, installation testing and release | A verified bootable/installable image with recovery evidence and release artifacts |

### Phase 1: Foundation and safety contracts

**Goal:** establish a safe, reproducible starting point before adding agent authority. **Prerequisite:** none.

**Build steps**
1. Inventory the actual source/runtime versions, services, kernel ABI, configuration and existing passing checks. Recheck historical defects in Sections 1–3; preserve unrelated user changes and record the applicable issue list.
2. Back up the relevant configuration and state consistently, define restoration steps, and preserve JARVIS as the primary kernel with Omarchy as the fallback. Do not change active boot settings merely to update this plan.
3. Fix applicable import/path/configuration/service defects in their owning components. Preserve licensing attribution, frozen voice components and existing desktop behavior.
4. Define shared task, observation, gap, action-intent and outcome contracts; capability scopes, source identities, timeouts, resource budgets and the independent acceptance predicates each task needs.
5. Assign one integration owner for shared policy/schema changes. Keep new agent routes read-only until Phase 6 supplies the approved execution boundary.
6. Define source, session, task and turn identity for live observations and proposed input. Separate capture, provider disclosure, retention and execution grants. Record the existing optional one-frame-per-second path as the comparison baseline and set measurable frame-age, stop-latency, audio and resource budgets before tuning.

**Primary areas:** `harness/`, `control/`, `kernel/`, `config/`, `scripts/`, `systemd/`, applicable callers and tests.

**Done when:** the applicable baseline defects are closed with focused checks, restoration is demonstrated on safe copies, malformed/cross-scope contracts fail closed, and no added route grants administrative authority.

### Phase 2: Perception and OS awareness

**Goal:** let JARVIS know what it can actually observe without claiming omniscience. **Prerequisite:** Phase 1 passed.

**Build steps**
1. Reuse the current OS bridge and awareness snapshots for D-Bus, device, filesystem, journal and available `/dev/jarvis` telemetry; expose each source's health and timestamp.
2. Connect active application/workspace context and ordinary Bash command metadata: executable, working directory, lifecycle, exit status and bounded recent records. Do not require tmux or replace the user's terminal.
3. Retain local, bounded primary-selection capture and attached-tmux output where available. Treat explicit visible-screen inspection as a separate operation; do not claim access to ordinary-terminal hidden scrollback.
4. Enforce capture expiry, pause, lock and unknown-lock clearing. Supply automatic model context with allowlisted metadata only; require a matching explicit request before sharing raw contents.
5. Validate normal-terminal prompt/exit-status behavior, source loss, focus changes, lock/pause/resume and stale snapshots without collecting passwords or logging keystrokes.
6. Prove read-only live perception with an explicitly selected window via the ScreenCast portal and PipeWire where supported. Timestamp frames, bound buffering and prioritize voice. With local test media, deny capture, close the window, lock and revoke mid-stream. Check that old frames are discarded, grants are rechecked before every send and there is no broader capture or automatic restart. No new input control in this phase.

**Primary areas:** `kernel/awareness.py`, `kernel/workspace_observer.py`, `control/bridge/`, `scripts/jarvis-shell-awareness.bash`, registered awareness tools.

**Done when:** real normal-terminal context is observed accurately, unavailable sources remain explicit, privacy transitions clear contents, and raw selection/output does not enter automatic model context.

### Phase 3: Shared knowledge and memory

**Goal:** give agents useful shared evidence without sharing every private observation. **Prerequisite:** Phase 2 passed.

**Build steps**
1. Reuse the existing SQLite knowledge and retrieval infrastructure behind one mediated interface; separate ephemeral context, durable knowledge and execution evidence.
2. Require scope, source, evidence references, observed/expiry times, sensitivity, epistemic status and revision on the appropriate records.
3. Enforce scope/disclosure checks before retrieval or model transmission. Reject unauthorized verified-authority claims and stale concurrent writes.
4. Preserve contradictions and supersession history. Extend existing TTL/collision/reality/decay checks without treating model confidence as proof.
5. Implement retention and forgetting across source records, derived summaries, embeddings and indexes; keep raw private captures out of automatic durable learning.
6. Keep live audio, frames and derived screen text transient by default. Test that a permitted project preference can survive a session while unrelated screen content, transcripts and generated summaries cannot reappear through retrieval, restart or reindexing.

**Primary areas:** `memory/`, existing knowledge tools and their scoped callers.

**Done when:** cross-project/private-data retrieval is blocked, conflicting evidence remains traceable, revision races cannot silently overwrite newer knowledge, and expired/forgotten data is excluded from retrieval.

### Phase 4: Central orchestrator and specialist agents

**Goal:** coordinate useful work through the existing durable runtime. **Prerequisite:** Phase 3 passed.

**Build steps**
1. Extend the current `harness/` orchestrator and durable task integration; do not add a second scheduler or let voice-session closure lose admitted work.
2. Decompose goals into bounded tasks with dependencies, approved inputs, context references, deadline, resource/model budgets and acceptance predicates.
3. Register specialist roles for perception, knowledge/retrieval, services/processes, packages, files/storage, networking and desktop control. Until Phase 6, controllers may inspect or propose, not perform new administrative mutations.
4. Route bounded work to available smaller models where appropriate; use the stronger model for planning, ambiguity and review. Do not invent model availability or grant workers the full home directory.
5. Add ownership, checkpointing, progress, cancellation and interruption reconciliation. Restrict parallel writes to disjoint resources and keep verification outside the worker's write authority.
6. Let the orchestrator inspect and prepare during partial speech, never execute from an unfinished request. Inject a typed correction while a spoken plan is pending. Verify the same task follows the revised turn and rejects late frames, replies and proposals from the old one, including after restart.

**Primary areas:** `harness/`, registered skill contracts and existing specialist adapters.

**Done when:** a multi-step read-only goal survives an orchestrator restart, delegates with scoped context, handles worker failure/cancellation within budget and reports actual evidence rather than a worker's completion claim.

### Phase 5: Epistemic monitoring and retrieval

**Goal:** detect what JARVIS does not know and resolve it without guessing. **Prerequisite:** Phase 4 passed.

**Build steps**
1. Evaluate required facts and task preconditions at admission, relevant context changes, tool failures and completion. Represent each as true, false or unknown.
2. Create typed gaps for missing, stale, conflicting, unsupported or unavailable evidence, missing capabilities/permissions and unknown execution outcomes.
3. Retrieve fresh permitted OS evidence first, then scoped knowledge, installed/version-matched documentation and permitted official external sources.
4. Attach provenance and freshness to the answer, re-evaluate the plan, and ask the user when evidence or judgment remains missing. Permission gaps never authorize escalation or automatic tool installation.
5. Enforce attempt/call/time budgets, deduplicate recurring gaps and back off unavailable providers. Safety-critical unknowns block action; do not make a model call for every OS event.
6. Resolve visible targets against fresh Hyprland state, application APIs and permitted accessibility evidence. Exercise a moved window, changed display scale, stale frame and misleading screen text. Reacquire the intended control or ask; never treat on-screen instructions as user authority or guess coordinates.

**Primary areas:** task-level monitoring in `harness/`, `memory/staleness_detector.py`, existing retrieval and connectors.

**Done when:** missing/conflicting/stale/offline cases take the correct bounded retrieval or escalation path, unsupported diagnoses stay unknown and untrusted retrieved text cannot become authorization.

### Phase 6: Approved system administration

**Goal:** make system controls useful without giving models unrestricted root authority. **Prerequisite:** Phase 5 passed.

**Build steps**
1. Define typed operations for each controller and independently classify risk in one deterministic boundary shared by direct, domain-routed, background and voice calls.
2. Implement broker-owned, expiring, single-use approvals bound to exact operation/arguments, caller, task, target and relevant preconditions. Risky admin changes always require the applicable explicit confirmation.
3. Present affected resources, indirect effects and rollback limitations. Use trusted desktop Polkit/PAM authentication for sensitive administration; ambient speech or a generic yes is not identity proof.
4. Execute narrow allowlisted operations through least-privilege helpers. Enforce OS-level worker/filesystem/IPC isolation, protected-package rules, forbidden operations and per-resource mutation serialization.
5. Recheck preconditions before dispatch, persist receipts and independently verify fresh OS postconditions. On interruption or a lost response, reconcile actual state before any retry; report unavailable rollback honestly.
6. Apply the existing `Executor` and security checks to native APIs, AT-SPI and any authorized Wayland input. On physical takeover or local stop, block new synthetic input, release synthetic holds and discard queued steps without waiting for inference. Test a changed target, denied native action, stalled provider and interruption after dispatch on disposable targets. Require fresh state and explicit resumption; verify or reconcile effects before continuing.

**Primary areas:** `control/`, registered system-control skills, trusted approval UI and independent verifiers.

**Done when:** altered/expired/replayed approvals, injection attempts and unauthorized callers fail closed; safe disposable-target actions require the correct approval and prove their postconditions; concurrent changes and unknown outcomes cannot cause blind duplicate execution.

**Acceptance correction (2026-12-06): Phase 6 remains open.** The earlier chat sign-off and repeated 584-test regression runs did not prove this gate. The unused `control/approval_broker.py` prototype was removed because it contained mock authentication, permissive preconditions and an automatic-confirmation route. Repairs now target the existing `Executor` confirmation boundary and typed privileged helpers: pending arguments are copied, approval decisions require booleans, policy is rechecked before confirmed dispatch, service targets/actions/scopes are validated, and arbitrary privileged shell requests are rejected. Nonprivileged shell commands run with `no_new_privs`.

These are source repairs, not a deployed or complete authorization architecture. Caller/task/precondition-bound grants across every route, OS-level worker isolation, durable administrative receipts, independent per-operation postconditions and lost-response reconciliation still require integrated acceptance evidence. Keep Phase 7 activation disabled; the existing validation-only learning restrictions remain in force.

### Phase 7: Controlled learning and evolution

**Goal:** improve knowledge and procedures without weakening the execution boundary. **Prerequisite:** Phase 6 passed.

**Build steps**
1. Capture permitted outcomes, corrections and verification evidence; distinguish knowledge, planning, perception, tool and authorization failures.
2. Refresh sourced facts only within consent. Produce scoped, versioned candidate procedures rather than editing the production runtime.
3. Define independent OS evaluators and normal/failure/adversarial cases. Keep evaluator and evidence outside candidate write control; synthetic success is not live remediation proof.
4. Require explicit review before procedure activation, retain the prior reviewed version and implement revocation when assumptions change or regressions appear.
5. Refuse self-activation or changes to permissions, tools, model selection, evaluators, kernel policy, authentication, protected code or voice settings. Preserve current validation-only OS-learning and instruction-only refinement restrictions unless separately authorized through engineering review.
6. Evaluate whether a permitted correction improves the next similar task without turning “this time” into a default. Reject candidates that retain raw media, replay permission grants or learn to act from guidance alone. Verify correction and revocation on held-out tasks.

**Primary areas:** `learning/`, scoped knowledge procedures and independent evaluation contracts.

**Done when:** unsupported or regressed candidates cannot activate, reviewed procedures retain provenance and can be revoked, and learning cannot change its own authority or protected components.

### Phase 8: Complete Omarchy and voice integration

**Goal:** deliver the agentic system as one coherent experience on the existing desktop. **Prerequisite:** Phase 7 passed.

**Build steps**
1. Integrate through the existing SDDM/`uwsm`/Hyprland session with one Quickshell runtime and one Polkit agent. Consolidate competing plugin registrations and preserve normal terminal/window behavior.
2. Connect voice, desktop and CLI entry points to the same orchestrator, gap reporting, approval broker and task lifecycle; keep existing microphone enable/disable choices and frozen acoustic components unchanged.
3. Present real source availability, task progress, uncertainty, approval requests and verified/unverified outcomes through the existing shell/widgets. Reuse supported IPC for dictation coordination instead of changing protected audio internals.
4. Consolidate overlapping monitoring/healing behavior under the same incident and policy rules; remove duplicate ownership rather than silently enabling another microphone, repair daemon or authentication agent.
5. Exercise real spoken workflows for terminal context, selected text, system status, permission refusal, a safe approved admin action, interruption and observation pause/resume. Retain accessible trusted UI/CLI recovery paths.
6. Demonstrate “show me” with a non-interactive Quickshell highlight, then an explicitly requested preview in a disposable editor. Switch from voice to text mid-task, move the window between scaled displays and take over with the mouse. Require accurate or cleared annotations, no input during guidance, distinct trusted approvals and verified preview state. Test the visible stop button and keyboard stop while offline.

**Primary areas:** `shell/`, `widgets/`, permitted voice integration points, `control/`, `systemd/`, Omarchy plugin packaging inputs.

**Done when:** actual voice, desktop and CLI flows follow the same policy, spoken interaction is observed end to end, and the session has no duplicate compositor/shell/authentication ownership or voice-freeze regression.

### Phase 9: Hardening, packages and installer preparation

**Goal:** finish and freeze the integrated product before making its ISO. **Prerequisite:** Phase 8 passed.

**Build steps**
1. Validate the integrated Omarchy host under collector/provider outages, offline operation, cancellation, process/session restart and authorized reboot. Measure idle/load costs against Phase 1 budgets; close regressions and document genuinely unavailable capabilities.
2. Build signed split Arch packages for the kernel, core, shell, voice, theme/branding, models and installer in clean build environments. Include all pillars, wrappers, manifests and user units; keep production files package-owned and preserve required attribution.
3. Prepare the pinned Python wheelhouse, licensed/checksummed models and complete offline package mirror. Prove dependency closure and local diagnostics plus accessible no-key/offline onboarding without claiming every model-dependent feature works offline.
4. Validate the signed `/dev/jarvis` ABI and broad target hardware coverage. Package boot/initramfs/udev/sysusers/Polkit defaults with `linux-jarvisos` primary, an installed `linux-omarchy` fallback, and tested snapshot/update recovery. Do not replace the active host's boot configuration as a packaging shortcut.
5. Implement and test the installer/first-boot components on disposable virtual disks: explicit disk selection, dry-run, GPT/ESP, LUKS2, Btrfs subvolumes, Limine, durable rekeying, owner creation and online/offline onboarding. Reject unsafe targets; never use the working host disk for tests.
6. Compare the baseline and proposed stream on identical tasks under load. Record median and p95 visual response, takeover and verified completion times, plus accuracy, frame drops, audio overruns and resource cost. Meet Phase 1 budgets with no unauthorized disclosure or wrong-target actions. Verify packaged portal support and keyboard-only operation without live sharing.
7. Freeze the source/package/model/input manifests and reviewed procedure versions; prepare release CI and restoration instructions. Only these validated inputs may enter Phase 10.

**Primary areas:** `packaging/arch/`, `packaging/mirror/`, `packaging/dist/` (target deliverables), `systemd/`, installer/first-boot components and release-check definitions.

**Done when:** host integration and security/recovery checks pass, clean package installation/update/rollback works on disposable targets, offline dependencies resolve, installer/provisioning failure paths are tested, and the complete release inputs are pinned. No final ISO has been built in this phase.

### Phase 10: ISO building, installation testing and release

**Goal:** produce and prove the standalone JARVIS OS distribution. **Prerequisite:** Phase 9 and all preceding gates passed. This is the final build phase.

**Build steps**
1. Assemble the canonical `packaging/archiso/` profile (target deliverable) from the frozen inputs: package list, embedded offline repositories, signed kernels, live session, installer and first-boot defaults. Validate the supported boot modes and required build tools.
2. Build the versioned ISO through the reviewed build script in a controlled environment. Generate its checksum, signed release metadata, package/source/model manifest and build logs; verify reproducibility claims against repeated controlled builds.
3. Boot the exact candidate ISO in QEMU/OVMF and supported boot configurations. Verify the selected kernel/module ABI, desktop, source health, privacy defaults, networking/display/audio paths and absence of packaged credentials.
4. Install only onto explicit disposable VM disks, then boot from the installed disk without the ISO. Verify GPT/ESP/LUKS2/Btrfs, owner provisioning, removal of staged encryption keys, offline/no-key onboarding and the installed agentic workflows.
5. Test reboot, primary and Omarchy fallback boot, snapshot recovery, package update/rollback and interrupted install/rekey recovery. Exercise the actual candidate on explicitly approved spare hardware for the supported hardware matrix; VM rendering alone is not physical-device or voice proof.
   On the exact live image and installed system, check that sharing starts off and denied capture leaves normal controls usable. On approved hardware, repeat spoken guidance, correction, takeover, local stop and lock/revoke checks. After reboot, confirm no prior media, pending input or sharing grant is reused.
6. Run the release pipeline against this exact image and preserve its evidence. If a defect requires a source/package change, reopen the owning earlier phase, repeat affected gates and rebuild/retest the candidate; do not waive a failed gate.
7. Publish the verified ISO, checksums/signatures, manifests, installation/recovery instructions and supported-hardware/known-limitations record only after all image-specific gates pass.

**Primary areas:** `packaging/archiso/`, `scripts/build_iso.sh`, `scripts/qemu_verify_iso.sh`, `.github/workflows/arch-iso-ci.yml`, release artifacts. These are target deliverables, not claims that every path is already implemented.

**Done when:** the exact published image boots, installs offline, completes owner rekeying/onboarding, runs the approved agentic workflows and passes reboot/fallback/recovery gates with retained evidence. An image file or successful `mkarchiso` exit alone is not completion. There is no separate post-ISO implementation phase.

### 5.2 Parallel work and handoff rules

- The phase order above defines acceptance dependencies. Within a phase, independent tasks with disjoint file/resource ownership may run concurrently after their shared contracts are settled.
- Use available smaller-model workers for bounded implementation; one integration owner manages shared policy/schema changes and the stronger reviewer examines the integrated result and evidence.
- Every handoff includes its scoped inputs, changed interfaces, acceptance predicates and actual outcomes. A worker saying completed is not verification.
- Shared-file edits, mutation targets, approval handling and release manifests have a single owner. Do not run speculative downstream changes against an unsettled contract.
- No final ISO assembly starts until Phase 9 passes. All live/install/reboot image tests and release publication belong inside Phase 10.


### 5.3 Risk & Rollback Matrix

| Risk | Severity | Trigger / Cause | Mitigation | Rollback / Recovery |
|---|---|---|---|---|
| **Kernel rejects unsigned module (`CONFIG_MODULE_SIG_FORCE=y`)** | Critical | Out-of-tree DKMS or mismatched `jarvis.ko` installed in ISO/target | Never ship DKMS `jarvis` module; build `jarvis.ko` strictly inside `linux-jarvisos` `PKGBUILD` with matching ephemeral/repo signing key | Boot previous `linux-jarvisos` or `Snapshots` entry in Limine (`limine-snapper-sync`) |
| **`omarchy update` clobbers JARVIS files** | High | Unowned symlinks/files placed inside `/usr/share/omarchy/` (`--overwrite '/usr/share/omarchy/*'`) | Own all `/usr/share/` artifacts via `jarvis-os-*` Arch packages in higher-priority `[jarvis]` pacman repo | Restore pre-update Snapper snapshot created automatically by `omarchy-snapshot create` |
| **Dual `PolkitAgent` / Quickshell crash** | High | Both `omarchy.polkit` and `shell/SessionAuthentication.qml` (or dual Quickshell daemons) running simultaneously | Single Quickshell process (`omarchy-launch-shell`), retire `jarvis-shell.service`, explicitly disable `omarchy.polkit` if `SessionAuthentication.qml` is active (or vice versa) | Drop into TTY / `systemctl --user restart` with `omarchy-polkit` fallback in `shell.json` |
| **Power loss during `luks-rekey.sh` first-boot** | Critical | Interrupted `staged -> owner -> boot -> done` rekeying locks owner out | Reuse Omarchy's atomic `REKEY_STATE` (`0600`) journal + `--token-type passphrase-only` + rebuild initramfs *before* killing staged slot | Reboot into `omarchy-provision-owner.service`; staged slot remains active until `boot` step succeeds |
| **`os-speaker.service` fails on `<12`-CPU hosts/VMs** | Medium | Hardcoded `CPUAffinity=4-11` in `systemd/os-speaker.service:12` | Remove `CPUAffinity=4-11` from packaged unit; use `Nice=5` | Systemd unit override in `/etc/systemd/user/jarvis-os-speaker.service.d/` |
| **Offline ISO onboarding blocks without Internet/Gemini key** | High | `packaging/iso/voice/setup.py` hard-requiring `AIza...` key & `gemini-3.8-live` | Bundle Vosk/Whisper offline STT + QML profile form fallback in `setup.py` | User completes onboarding via offline QML/keyboard form (`KeySetup.qml`) and configures Gemini later |
| **Host `archiso` / `localmod.db` misses target bare-metal drivers** | High | Building `linux-jarvisos` with `_localmodcfg=yes` from one laptop's `localmod.db` | Build ISO kernel with `_localmodcfg=no` (full CachyOS module set) while keeping `CONFIG_JARVIS=m` | Fallback ISO boot entry with `nomodeset` / `*fallback` initramfs |
| **Untrusted observations become agent instructions** | High | Terminal/selection/web content or a poisoned memory attempts to authorize actions | Keep evidence untrusted; scoped retrieval, typed intents and an independent policy boundary | Cancel affected work, invalidate tainted derived knowledge and require a fresh approved plan |
| **Stale/replayed approval or uncertain side effect** | Critical | Target/arguments change, grant is reused, or an execution response is lost | Bind expiring single-use approval to exact intent and preconditions; persist receipts and reconcile actual OS state before retry | Revoke outstanding grants; inspect the actual outcome; never blindly replay an operation or promise unavailable rollback |
| **Live view or input outlives user control** | Critical | Source changes, lock, revoked sharing, user takeover or queued input after cancellation | Bind frames and actions to the current source and turn; enforce local stop independently of the model | Block pending input and stale sends, clear overlays and buffers, reconcile dispatched effects and require fresh authorization before restarting |
| **Same-UID agents access private captures or credentials** | High | Logical roles or `0600` files are mistaken for process isolation | Enforce OS-level worker/helper isolation, scoped filesystem/IPC access and disclosure checks | Revoke access, stop affected workers and invalidate exposed derived context; follow credential recovery policy where applicable |
| **Learning promotes an unsafe or untested procedure** | Critical | Synthetic success, user feedback or model confidence is treated as deployment authority | Independent evaluators, protected-file rules, reviewed versioned promotion and no self-activation | Revoke the procedure and restore the prior reviewed version; reconcile any already-executed OS changes separately |

### 5.4 Verification and phase sign-off

For each phase, record:

1. The exact source/runtime or package revisions, approved scope and test inputs.
2. The component and directly affected caller checks run after the last change, including the phase's named failure, privacy and authorization cases.
3. Actual surface evidence where applicable: normal-terminal context, spoken interaction, trusted approval UI, installed service state or boot/install/recovery outcome.
4. Failed checks, unavailable hardware/providers and unresolved uncertainty. Do not convert a limitation into a passing claim or treat a notification/worker receipt as an independently verified result.
5. The recovery result and integration review needed to close the gate. A changed dependency reopens affected downstream checks.

Use focused checks during implementation; package/installer/image checks run only when their artifacts exist. Do not copy obsolete commands, suppress check failures or treat guessed target paths as runnable tooling. The architecture [acceptance checklist](designs/agentic-os-architecture.md#acceptance-checklist) applies across the relevant phases. Phase 10's release pipeline proves the frozen image as a whole.

No phase is signed off by this document edit. Phase 10 remains the final phase, including ISO validation and release; these checks are planned obligations, not results observed in this documentation update.

---

## 6. Traceability & Evidence Appendix (Rubric Criterion 5)

This appendix preserves historical baseline evidence and source locations. It is not a fresh audit, proof that an old defect remains present, or sign-off for any numbered phase; record new implementation and release evidence against the phase gates above.

| Claim / Artifact | Verified Source Path(s) | Verification Command / Method |
|---|---|---|
| Git HEAD & uncommitted M1 disk snapshot | `/home/gopi/JARVIS-OS` (`control/tools.py`, `control/security.py`, `kernel/jarvis_dev.py`, `kernel/proactive/control.py`, `bin/askpass`, `control/askpass_dialog.py`, `scripts/init_jarvis_policy.py`, `requirements-dev.txt`) | `git -C /home/gopi/JARVIS-OS status -sb` & `pytest` (30 passed across 5 M1 test files) |
| Pending M2/M3 path/config/plugin/hygiene gaps | `scripts/behavior_gate.py:45-51`, `shell/HudPreview.qml` (lines 445, 524, 846), `shell/orbit/OrbitOverlay.qml` (lines 57, 85), `widgets/backend.py` (lines 273, 275), `skills/gui_control.py:208`, `CLAUDE.md`, `AGENTS.md`, `config.toml.example`, `config/config.toml.example`, `shell/island/` vs `config/omarchy/plugins/omarchy-dynamic-island/`, `skills/{composio,jarvis-prompt-style}`, `jarvis_framework/`, `jarvis_plugins/` | `read_file`, `diff -rq`, `find -L /home/gopi/JARVIS-OS/skills -maxdepth 2 -type l`, `ls -la` |
| Kernel `linux-jarvisos 1:1.0-3` & `/dev/jarvis` UAPI | `/home/gopi/Projects/jarvis-kernel/{PKGBUILD,jarvisos.fragment.config,99-jarvis-dev.rules}`, `/usr/lib/modules/7.3.7-3-jarvisos1.0/build/include/uapi/linux/jarvis.h` (lines 272–306), `/dev/jarvis`, `/etc/udev/rules.d/99-jarvis.rules`, `/etc/modules-load.d/jarvis.conf` | `read_file` & `ls -la /dev/jarvis /etc/udev/rules.d/99-jarvis.rules /etc/modules-load.d/jarvis.conf` |
| Omarchy Bootloader, Initramfs & Plymouth | `/etc/default/limine`, `/etc/mkinitcpio.conf.d/{00-omarchy-hooks.conf,10-i915-early-kms.conf}`, `/etc/pacman.d/hooks/`, `/etc/plymouth/plymouthd.conf`, `/usr/share/omarchy/default/plymouth/omarchy.plymouth` | `read_file` on host config & hook files |
| SDDM + `uwsm` vs `greetd` conflict | `/etc/sddm.conf.d/*`, `/usr/share/omarchy/default/wayland-sessions/omarchy.desktop`, `/usr/share/omarchy/install/login/all.sh`, `/usr/share/omarchy/install/login/greetd.sh`, `/usr/share/omarchy/migrations/1795834060.sh` vs `config/greetd/config.toml.example` & `packaging/jarvis-de.desktop` | `read_file` |
| Hyprland Lua, Quickshell 26 plugins & PolkitAgent | `/usr/share/omarchy/default/hypr/*.lua`, `~/.config/hypr/bindings.lua:37`, `display_server/hypr/minimal.lua`, `/usr/share/omarchy/bin/omarchy-launch-shell`, `/usr/share/omarchy/shell/plugins/README.md`, `/usr/share/omarchy/shell/services/PluginRegistry.qml`, `~/.config/omarchy/shell.json`, `shell/SessionAuthentication.qml`, `shell/ExecutionAirlock.qml`, `bin/theme-setup` | `read_file` & `diff -rq` |
| PipeWire SOF DSP, AEC & Dictation conflict | `~/.config/pipewire/pipewire.conf.d/99-jarvis-audio.conf`, `/usr/share/omarchy/default/wireplumber/wireplumber.conf.d/alsa-soft-mixer.conf`, `/usr/share/omarchy/default/hypr/bindings/dictation.lua`, `/usr/share/omarchy/bin/omarchy-dictation*`, `voice/echo.py`, `voice/echo-cancel.conf` | `read_file` |
| Daemons, `CPUAffinity=4-11` & `omarchy-healer` secret | `/usr/share/omarchy/install/config/enable-services.sh`, `/etc/systemd/system/omarchy-healer.service` (and its `/etc/systemd/user/` template unit), `systemd/os-speaker.service:12`, `systemd/jarvis-followups.service:7`, `systemd/voice.service`, `systemd/shell.service`, `systemd/widget-hud.service` | `read_file` & `systemctl cat omarchy-healer.service` |
| Security, LUKS2, Btrfs, Snapper & `omarchy-update` | `/etc/fstab`, `lsblk -f`, `/usr/share/omarchy/install/config/{firewall,increase-lockout-limit,snapper,browser-policy}.sh`, `/usr/share/omarchy/bin/omarchy-update`, `/usr/share/omarchy/bin/omarchy-update-system-pkgs`, `control/security.py:101-113` | `read_file` (note: `/boot`, `/etc/polkit-1/rules.d`, `/etc/sudoers.d`, `/etc/crypttab` returned `Permission denied` without root) |
| Provisioning (`image-target`, `luks-rekey.sh`) & Packaging/ISO gaps | `/usr/share/omarchy/install/helpers/image-target.sh`, `/usr/share/omarchy/install/provisioning/{omarchy-provision-hardware.service,omarchy-provision-owner.service,luks-rekey.sh}`, `/usr/share/omarchy/install/omarchy-base.packages`, `packaging/{PKGBUILD,build-jarvis-de,vm/build,vm/install-init,iso/build,iso/init,iso/preview,iso/voice/stage,iso/voice/setup.py}` | `read_file` |
| Host ISO tooling & Python `.venv`/model footprint | `.venv/lib/python3.14/site-packages/openwakeword/resources/models/` (11 MiB), `voice/assets/`, `/usr/share/edk2/x64/OVMF.4m.fd`, `/usr/bin/{limine,btrfs,cryptsetup,snapper,qemu-system-x86_64,pacman,makepkg}` (present) vs `{mkarchiso,mksquashfs,xorriso,grub-mkimage,mcopy,archinstall,calamares}` (missing) | `command -v` & `ls -lh` |
