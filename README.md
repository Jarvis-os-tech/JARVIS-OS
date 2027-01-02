# JARVIS-OS

JARVIS adds voice, desktop controls, tasks and memory to an existing Omarchy session. The optional kernel integration uses `/dev/jarvis`.

**Quick start:** [Copy the AI setup prompt](#set-up-with-an-ai-agent) · [Install from the terminal](#install-from-the-terminal) · [Upgrade an older desktop](#upgrading-a-machine-that-shows-an-older-desktop)

## Entry points

| Subsystem | Entry points |
|-----------|--------------|
| Voice | `bin/jarvis-voice`, `voice/daemon.py` |
| Control and tasks | `bin/jarvis task`, `bin/jarvis say`, `bin/jarvis-control`, `control/cli.py` |
| Memory | `bin/jarvis-memory`, `memory/store.py`, `memory/retrieval.py` |
| Kernel | `kernel/jarvis_dev.py`, `kernel/workspace_observer.py` |
| Omarchy panel & UI | `bin/jarvis-de`, `widgets/Widgets.qml`, `shell/Widgets.qml` |
| Skills | `skills/skills.py` |
| Harness & Orchestration | `harness/agent_orchestrator.py` |

## Repository Structure

```
JARVIS-OS/
├── voice/              # Voice daemon, Gemini Live, VAD, TTS, local router (70 files)
├── control/            # Policy, executor, tasks, workers, CLI (82 files)
├── memory/             # SQLite, vectors, Obsidian sync, proactive follow-ups (65 files)
├── kernel/             # /dev/jarvis, system monitor, workspace observer (35 files)
├── harness/            # Orchestration, Hermes, tool routing, state graphs (30 files)
├── shell/              # Quickshell desktop, widgets, HUD, Ada (174 QML/JS)
├── widgets/            # Generative UI cards, QML bridge, visual store (21 files)
├── connectors/         # External APIs (GitHub, Google Workspace, Composio) (21 files)
├── department_agents/  # Specialized agent fleets (YouTube, LinkedIn, etc.) (105 files)
├── skills/             # Desktop control capabilities (29 files)
├── bin/                # CLI entry points (jarvis, jarvis-voice, jarvis-control, etc.) (16 tools)
├── config/             # Config templates, Omarchy plugins/themes
├── systemd/            # User service units (14 units)
├── scripts/            # Install, behavior gate, evaluation, maintenance
├── contracts/          # Schemas (systemd, connectors, memory, voice) (9 files)
├── knowledge-base/     # Post-mortems, prompt guides, crash healing patterns
├── packaging/          # Arch panel package and historical experiments
├── tests/              # 3500+ unit and integration tests
├── tests_e2e/          # End-to-end and boundary self-validation tests
├── docs/               # Architecture, build guide, roadmap, status, decisions, security
└── youtube_brain/      # YouTube analysis module
```

## Quick Start

Run setup as your regular user in an active x86-64 Omarchy/Hyprland session. You need Git, Python 3.12 or newer, Quickshell, PipeWire, WirePlumber, `pactl` and PortAudio. JARVIS installs into your existing desktop. It is not a bootable image.

### Set up with an AI agent

Paste this into a coding agent that can run terminal commands **on the machine you want to set up**:

```text
Set up JARVIS-OS on this machine using the starting-phase branch of
https://github.com/Jarvis-os-tech/JARVIS-OS.git

Check the README prerequisites and confirm I am in an Omarchy desktop session.
Use a fresh clone in a permanent directory or a clean, up-to-date checkout.
Do not overwrite local work. Check for an existing installation under
${XDG_DATA_HOME:-$HOME/.local/share}/jarvis-runtime/current

Follow the README's fresh install or upgrade steps as appropriate. Install the
JARVIS panel and black Dynamic Island. Ask before using sudo, changing my theme
or restarting active services. Preserve my files, settings and custom plugins.
Do not read or request API keys, enable the microphone or start voice for me.

Run jarvis check, jarvis-de --check and omarchy-shell dynamic-island state.
Confirm the panel is visible and the island reports its view. If a step fails,
stop and tell me which command failed and how to fix it. Report what changed
and leave optional voice setup to me.
```

### Install from the terminal

Use the current GitHub branch for the live shell, black Dynamic Island and JARVIS theme. An older archive will install its own snapshot.

For a **fresh install**, run this block in Bash. It selects the Jarvis theme and starts the shell at login. Keep the checkout and `.venv` in place.

If JARVIS is already installed, [upgrade it instead](#upgrading-a-machine-that-shows-an-older-desktop). The installer alone will not replace an existing runtime.

```bash
git clone --branch starting-phase https://github.com/Jarvis-os-tech/JARVIS-OS.git &&
cd JARVIS-OS &&
python3 -m venv .venv &&
.venv/bin/python -m pip install -r requirements.txt -r requirements-dev.txt &&
./scripts/install.sh &&
export PATH="$HOME/.local/bin:$PATH" &&
jarvis check &&
jarvis-theme-setup &&
omarchy theme set Jarvis &&
systemctl --user enable --now jarvis-shell.service &&
jarvis-de --check &&
omarchy-shell dynamic-island state
```

Look for `"ok": true` and `"visible": true` in the panel result, and a `view` in the island result. The black notch expands to show quick controls. Setup moves the stock clock cluster left but leaves customized bars alone.

### Enable voice (optional)

Run `jarvis setup` yourself in a private terminal. Never paste API keys into an agent chat. Check your microphone, speakers and provider budget before streaming. The following commands enable voice now **and on future logins**.

```bash
jarvis setup &&
systemctl --user enable --now jarvis-voice.service &&
jarvis status
```

Drag the orbit to reposition it. Click it to toggle microphone capture without cutting off a reply. The JARVIS status indicator is available in the bar editor. Use `jarvis task list` to check task providers.

Changing themes does not change microphone consent. The installer uses `config/config.toml.example` for new voice configurations, and the root example is for the separate kernel agent. Run `scripts/uninstall.sh` to remove unchanged installer-owned files; settings, user data and modified files stay in place.

### Remove JARVIS

To uninstall JARVIS while keeping your settings and data:

```bash
./scripts/uninstall.sh
```

This removes the panel, widgets, Dynamic Island, systemd services and CLI launchers.
Your settings, memory and connector credentials are preserved.
Re-run the install steps to restore the desktop components.

### Remove JARVIS with an AI agent

Paste this into a coding agent that can run terminal commands **on the machine where JARVIS is installed**:

```text
Remove JARVIS-OS from this machine completely.

Run the uninstall script at ./scripts/uninstall.sh from the JARVIS-OS checkout.
This removes the panel, widgets, Dynamic Island, systemd services and CLI launchers.
My settings, memory and connector credentials must be preserved.
Do not delete my data, voice credentials or connector tokens.
Re-run the install steps from the README if I want to restore it.
Confirm the panel and Dynamic Island are gone. Report what was removed.
```

### Upgrading a machine that shows an older desktop

From a current `starting-phase` checkout, use the installed runtime's interpreter. The update checks the new release before switching, then restarts running JARVIS services. Keep at least one JARVIS service running. These steps do not start the microphone.

```bash
runtime="${XDG_DATA_HOME:-$HOME/.local/share}/jarvis-runtime"
"$runtime/venv/bin/python" -m pip install -r requirements.txt -r requirements-dev.txt
systemctl --user start jarvis-statusd.service
"$runtime/venv/bin/python" scripts/release.py --branch starting-phase update
./scripts/install.sh
export PATH="$HOME/.local/bin:$PATH"
jarvis-theme-setup
omarchy theme set Jarvis
systemctl --user enable --now jarvis-shell.service
jarvis-de --check
omarchy-shell dynamic-island state
```

Stop if a command fails. `jarvis update --check` and `jarvis update` now follow `starting-phase`. `jarvis rollback` restores the previous runtime. Setup preserves custom shell settings and independently installed islands. If a custom island or theme hides the bundled version, back up that copy and move it out of the Omarchy plugin or theme directory before running `jarvis-theme-setup` again. Notification and volume overlays remain with Omarchy unless you opt in to the island's replacements.

Connector credentials live in `${XDG_DATA_HOME:-~/.local/share}/jarvis/connectors/` (directory `0700`, files `0600`). Releases exclude `connectors/.secrets/`. We do not move or delete existing files. To keep using an existing private store, set `JARVIS_CONNECTOR_SECRET_DIR` to its absolute path in the runtime environment. The installer copies `jarvis-memory-highlights.timer` but does not enable or start it.

### Local preferences

Set `OWNER_TIMEZONE` to an IANA name such as `Asia/Kolkata` in your private environment, or leave it unset to follow the system timezone. Explicit calendar zones, saved routines and `memory.obsidian_timezone` take precedence in their respective contexts.

In `~/.config/jarvis-voice/config.toml`, set `search_engine` under `[control]` to `google` or `duckduckgo` to restrict searches to one provider. `auto` retains the provider fallback order. “Browser” follows the desktop default. Under `[control.vision]`, `device = "auto"` selects a single camera; if multiple cameras are available, set a specific `/dev/videoN` or `/dev/v4l/by-id/NAME`. Selecting a device does not enable capture.

The proactive daemon reads `~/.config/jarvis/proactive.toml` at startup. Use top-level `tick_interval_seconds` and `system_watch_interval_seconds` (1–86400), plus `battery_critical_threshold`, `battery_low_threshold`, `battery_recover_threshold`, `disk_low_threshold`, `disk_recover_threshold`, `memory_low_threshold` and `memory_recover_threshold`. Thresholds are percentages of charge or free resources; critical must be below low, and recovery above low. These paths honor `XDG_CONFIG_HOME`.

`python -m connectors.companion serve` starts a loopback inbox. Run `python -m connectors.companion --help` for private queue setup. We do not include native mobile pairing or an update service. Existing device-tagged memory remains available and is not deleted.

`jarvis mission` opens the local briefing without taking keyboard focus. `jarvis ambient` dismisses it. `jarvis point 480 240 circle` highlights a point in logical desktop coordinates without moving the mouse. Other indicators: `arrow`, `underline`, `spotlight`. A dismissed OpenUI card needs an explicit reopen with a newer revision. Model-provided images must be in JARVIS runtime assets or generated Sculta storage.

### Project decisions and daily routine

`jarvis memory --json store --scope project:NAME --category decisions 'Decision text'` returns a memory ID. Use the same scope with `inspect ID`, `correct ID 'Replacement' --reason 'Why'`, `export NEW.json`, `erase ID` or `trash purge ID`. Export includes only current, confirmed, non-sensitive project decisions. Existing exports are independent files.

`jarvis memory proactive routine` shows the local timezone, personal time, preparation, work start and focus review. `--discipline-mode contextual` enables suggestions, not application control. Mark a check-in with `add "Goal" --due ISO_DATE_TIME --urgent`. Use `activity research`, `activity recording` or `activity meeting` to protect that activity. A focus review needs fresh explicit `activity off-task --application APP_ID` evidence.

`jarvis say 'Run in terminal: pwd'`, `jarvis say 'Type "Hello"'`, and `jarvis say 'Set volume to 35 percent'` run locally through the normal policy checks. Use the colon only for a literal shell command. Terminal commands use the focused terminal. JARVIS does not open another terminal or attach tmux as a fallback. Other requests use the configured planner.

For voice drafts, click in a non-terminal text field after discussing the details. Say “Summarize everything and put it here” or “Turn that into a short email and paste it here.” JARVIS uses the current conversation and leaves the draft unsent. Check the field before repeating the request. For word-for-word dictation, say “Type exactly” followed by the text.

Prerequisites on Arch/Omarchy:

- Present by default: `python-gobject`, `python-cairo`, `python-dbus`, `gtk3`, `at-spi2-core`, `libxtst`, `alsa-lib`, `libxkbcommon`, `grim`, `hyprctl`, `cargo`/`rustc`, `luac`, `xprop`.
- Additional packages if building BUADive locally: `gtk-layer-shell` (Wayland overlay) and `wmctrl` (X11 fallback).
- Bind a global Stop shortcut on Wayland before running computer-use tasks (`~/.local/bin/buadive control stop`).
- Optional pointer-independent touch fallback uses `/dev/uinput` (`root:input 0660`) and never requests `sudo`.

The `jarvis computer` command supports `observe`, `ui`, and `shortcuts` through native Hyprland control in `control/hypr_shortcuts.py`.

### Reviewed workflows

`jarvis-control workflow review NAME` prints a short-lived plan for a registered workflow. Save it privately, inspect its actions, then run `jarvis-control workflow run NAME --plan REVIEW.json --digest DIGEST` with the reviewed digest. Changing or disabling the workflow invalidates the review. The digest identifies the plan; it is not permission to bypass tool confirmations. Voice requests need a separate owner confirmation. Run steps that need individual confirmation separately.

For a registered event trigger, run `jarvis-control workflow watch NAME --plan REVIEW.json --digest DIGEST` instead of `run`. Leave the command running. It waits for one matching event or review expiry, then exits. A new watch needs a fresh review. Use `jarvis-control workflow unschedule NAME` to disable the trigger.

`jarvis-control workflow stop` blocks new actions and invalidates pending approvals across processes sharing the state directory. Background tasks, workers and browser steps check the stop generation. An already dispatched external effect may finish. `jarvis-control workflow resume` allows fresh work only. `AUTONOMY_MODE=Observer` limits tools to permitted reads and cancellation. Balanced (default) and Autonomous both retain tool confirmations and reviewed workflow requirements.

`jarvis-control history [--correlation-id ID]` shows recent action transitions without arguments or outputs. `jarvis-control budget` shows remaining UTC daily quotas. Remote model calls require an owner-only `~/.config/jarvis/budget.json` (mode `0600`). Only list exact models verified to have no paid overage, for example `{"routes":[{"provider":"gemini-live","model":"EXACT_MODEL_ID","verified_free":true,"paid_overage":false,"daily_calls":12}]}`. Each connection attempt counts, including retries across keys. The local limit cannot verify a provider's billing terms.

Gmail draft sends and Calendar deletions require a scoped control confirmation. The standalone desktop connector cannot authorize them. A voice service restart in the same login preserves microphone mute. If the last state was standby, dictation or unreadable, the service starts muted.
## Direct commands in foot

In an interactive Bash terminal, opt in after updating the installed runtime:

```bash
source "$HOME/.local/share/jarvis-runtime/current/scripts/jarvis-terminal.bash"
```

From the checkout root, use `source ./scripts/jarvis-terminal.bash` instead. No startup file is changed automatically. We refuse other shells and conflicting signal hooks rather than replacing them.

Keep that terminal focused at an idle prompt when requesting a command by voice. JARVIS runs it visibly in a child shell using the current directory, preserves your unfinished input line, and returns the command's bounded output and exit status. `cd`, aliases and variable changes inside the command do not modify your interactive shell. Missing integration, a busy shell or changed focus stops dispatch. There is no automatic tmux fallback. Running the CLI in that same shell makes it busy; use voice or a separate client instead.

Long commands return a `shell:` target for `read_terminal` and `watch_terminal`. Output is private to that command and is shared only while its terminal is focused and unlocked. Background notices report exit status, not output. Existing attached tmux sessions retain isolated-window execution and dispatch-only receipts. A launch receipt is not proof of success.

Speech interruption stops JARVIS's reply, not the terminal command. DNS-server questions use the network capability and speak its returned servers without opening a terminal.

## Optional workspace awareness

The workspace observer samples the focused app, primary selection and attached tmux pane locally. To include command metadata in an ordinary interactive Bash terminal, run this **after** prompt setup in that terminal:

```bash
source "$HOME/.local/share/jarvis-runtime/current/scripts/jarvis-shell-awareness.bash" "$(trap -p DEBUG)"
```

No tmux is needed for executable, working directory, lifecycle and exit status. The hook skips incompatible DEBUG traps. Automatic context excludes arguments, paths, titles, command history and raw text. Ask explicitly about a selection or terminal to share it. Ordinary terminal scrollback is unavailable. Inspecting the visible screen is a separate request. Say "Read my screen" for the screen or "Inspect the active window" for just that window. If JARVIS cannot locate the active window, it stops rather than capturing the whole screen.

From the checkout, run `python -m kernel.workspace_observer status` for source health and timestamps. Replace `status` with `pause` to clear captures or `resume` to start fresh. Lock and unknown lock state clear captures. Workspace samples expire after 5 seconds and OS samples after 10. To revoke workspace access, run `systemctl --user disable --now jarvis-awareness.service` and remove the source line if you added it to your Bash startup file.
```bash
# OpenAI Responses API
export OPENAI_API_KEY=sk-...
jarvis task submit spec.json

# For Codex, set "provider": "codex" in the JSON file and use a new request_key.
# The Codex CLI must be installed and authenticated.
```

For NVIDIA NIM tasks, set `nim_model` to the exact tool-capable model ID under `[control.tasks]`, provide `NVIDIA_NIM_API_KEY` privately, and approve that model under provider `nim` in the budget. Use `"provider": "nim"` in the task. `jarvis task list` reports local readiness, not remote authentication or remaining quota.

Task spec example (`spec.json`):

```json
{
  "goal": "Create a Python script that prints hello world",
  "criteria": ["script runs and prints hello world"],
  "request_key": "unique-key",
  "provider": "responses",
  "network": false
}
```

## Voice

- **Daemon**: `voice/daemon.py` — Gemini Live WebSocket, auto-VAD, reconnection
- **Local router**: `voice/needle_router.py` — Cactus-Needle offline commands (<200ms)
- **TTS**: `voice/os_speaker.py` (system playback)
- **Standby**: `voice/standby.py` — Vosk + OpenWakeWord hotword

Set a mode with `jarvis-voice mode MODE`. Check it with `jarvis-voice mode status`. Modes: `normal`, `quiet`, `dnd`, `recording`, `meeting`, `gaming`, `privacy`.

Quiet and Gaming suppress unsolicited alerts. DND permits critical alerts. Recording and Meeting suppress unsolicited speech. Privacy stops JARVIS microphone capture and screen/camera observation. Leaving Privacy does not unmute capture or restore vision.

Frozen components (do not modify): `voice/engine.py`, `voice/downstream.py`, `voice/echo_cancel.py`, and `voice/assets/`

## System Invariants & Security Boundaries

- **Policy & Confirmation Gates**: Never weaken confirmation gates in `control/tools.py` or policy boundaries in `control/security.py`. Dangerous operations (deletions, drafts, root execution) require explicit user confirmation.
- **Kernel ABI**: Preserve `/dev/jarvis` character device ABI contracts in `kernel/jarvis_dev.py` (ioctls 1–3, 8, 10, 20–23). Requires `linux-jarvisos` kernel (signed modules, `CONFIG_MODULE_SIG_FORCE=y`).
- **Voice Assets**: Frozen voice assets (`voice/assets/`) and engine pipeline (`voice/engine.py`, `voice/downstream.py`, `voice/echo_cancel.py`) are strictly preserved.
- **Test Isolation**: Development and install tests must keep the host OS intact. Run tests against isolated temporary `HOME` and `XDG_*` directories (`XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME`).

## Development

```bash
# Run control tests (fast)
.venv/bin/python -m pytest tests/test_control/ -q

# Run skills + memory tests
.venv/bin/python -m pytest tests/test_skills/ tests/test_memory/ -q

# Run voice latency/responsiveness tests
.venv/bin/python -m pytest tests/test_voice_latency.py tests/test_voice_responsiveness.py tests/test_voice_tool_catalog.py -q

# Full suite (excludes e2e)
.venv/bin/python -m pytest tests/ -q --ignore=tests_e2e

# Deterministic behavior gate
.venv/bin/python scripts/behavior_gate.py --report behavior-gate.json

# Memory evaluation benchmark
.venv/bin/python scripts/evaluate_memory.py --report memory-eval.json

# E2E boundary and self-validation suite
.venv/bin/python -m pytest tests_e2e/test_tier2_boundaries.py tests_e2e/test_self_validation.py -q
```

## Roadmap

[Documentation index](docs/README.md) · [Full visual build guide](docs/BUILD_GUIDE.md) · [Architecture](docs/ARCHITECTURE.md) · [System status](docs/STATUS.md) · [Roadmap](docs/ROADMAP.md) · [Omarchy integration](docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md)

JARVIS uses the existing Omarchy shell and login. The historical standalone ISO and compositor proposals are not release targets. Physical voice and recovery checks on the target laptop are still required.

## License

Code: Apache-2.0 | Content: CC-BY-4.0

**Attribution**: JARVIS-OS by JARVIS-OS Contributors, adapted from Founder OS by Adam M. Adamek (Impact Brussels ASBL). See [LICENSE](LICENSE).