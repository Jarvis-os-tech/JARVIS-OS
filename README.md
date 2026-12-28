# JARVIS-OS

JARVIS adds voice, desktop controls, tasks and memory to an existing Omarchy session. The optional kernel integration uses `/dev/jarvis`.

## Entry points

| Subsystem | Entry points |
|-----------|--------------|
| Voice | `jarvis-voice`, `voice/daemon.py` |
| Control and tasks | `jarvis task`, `jarvis say`, `control/cli.py` |
| Memory | `memory/store.py`, `memory/retrieval.py` |
| Kernel | `kernel/jarvis_dev.py` |
| Omarchy panel | `bin/jarvis-de`, `widgets/Widgets.qml` |
| Skills | `skills/skills.py` |

## Repository Structure

```
JARVIS-OS/
├── voice/              # Voice daemon, VAD, TTS, local router (33 files)
├── control/            # Policy, executor, tasks, workers, CLI (56 files)
├── memory/             # SQLite, vectors, Obsidian sync, MCP (34 files)
├── kernel/             # /dev/jarvis, self-healer, monitor (35 files)
├── harness/            # Orchestration, Hermes, state graphs (31 files)
├── shell/              # Quickshell desktop, widgets, HUD (165 QML/JS)
├── widgets/            # Generative UI cards, QML bridge (10 files)
├── connectors/         # External APIs (GitHub, Google, etc.) (13 files)
├── department_agents/  # Specialized agent fleets (47 files)
├── skills/             # Desktop control capabilities (25 files)
├── bin/                # CLI entry points (jarvis, jarvis-voice, askpass)
├── config/             # Config templates, Omarchy plugins/themes
├── systemd/            # User service units
├── scripts/            # Install, behavior gate, maintenance
├── packaging/          # Arch panel package and historical experiments
├── contracts/          # JSON schemas (task-event-v1.json)
├── tests/              # 2800+ tests (control, skills, memory, voice, orchestration)
├── docs/               # Roadmap, architecture, awareness
└── youtube_brain/      # YouTube analysis module

## Quick Start

```bash
# From repository root
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
./scripts/install.sh
jarvis check                            # Offline dependencies and config
jarvis setup                            # Optional private credentials
jarvis-theme-setup                      # Register the panel in the running Omarchy session
systemctl --user enable --now jarvis-shell.service
# Start voice only when ready to listen:
systemctl --user enable --now jarvis-voice.service

# Verify
jarvis-de --check                       # Loaded panel and theme visibility
jarvis task list                        # Task providers status
```

Select the JARVIS theme through Omarchy to display the panel. Changing themes does not change microphone consent. The installer uses `config/config.toml.example` for new voice configurations; the root example is for the separate kernel agent. Keep the selected Python environment available after installation. Run `scripts/uninstall.sh` to remove unchanged installer-owned files; settings, user data and modified files stay in place.

The mobile companion, pairing, and mobile update service are not included. Existing device-tagged memory remains available and is not deleted.

`jarvis mission` opens the local briefing without taking keyboard focus. `jarvis ambient` dismisses it. `jarvis point 480 240 circle` highlights a point in logical desktop coordinates without moving the mouse. Other indicators: `arrow`, `underline`, `spotlight`. A dismissed OpenUI card needs an explicit reopen with a newer revision. Model-provided images must be in JARVIS runtime assets or generated Sculta storage.

### Project decisions and daily routine

`jarvis memory --json store --scope project:NAME --category decisions 'Decision text'` returns a memory ID. Use the same scope with `inspect ID`, `correct ID 'Replacement' --reason 'Why'`, `export NEW.json`, `erase ID` or `trash purge ID`. Export includes only current, confirmed, non-sensitive project decisions. Existing exports are independent files.

`jarvis memory proactive routine` shows the local timezone, personal time, preparation, work start and focus review. `--discipline-mode contextual` enables suggestions, not application control. Mark a check-in with `add "Goal" --due ISO_DATE_TIME --urgent`. Use `activity research`, `activity recording` or `activity meeting` to protect that activity. A focus review needs fresh explicit `activity off-task --application APP_ID` evidence.

`jarvis say 'Run in terminal: pwd'`, `jarvis say 'Type "Hello"'`, and `jarvis say 'Set volume to 35 percent'` run locally through the normal policy checks. Use the colon only for a literal shell command. Terminal output stays in the terminal; a launch receipt does not confirm success. Other requests use the configured planner.

### Reviewed workflows

`jarvis-control workflow review NAME` prints a short-lived plan for a registered workflow. Save it privately, inspect its actions, then run `jarvis-control workflow run NAME --plan REVIEW.json --digest DIGEST` with the reviewed digest. Changing or disabling the workflow invalidates the review. The digest identifies the plan; it is not permission to bypass tool confirmations. Voice requests need a separate owner confirmation. Run steps that need individual confirmation separately.

`jarvis-control workflow stop` blocks new actions and invalidates pending approvals across processes sharing the state directory. Background tasks, workers and browser steps check the stop generation. An already dispatched external effect may finish. `jarvis-control workflow resume` allows fresh work only. `AUTONOMY_MODE=Observer` limits tools to permitted reads and cancellation. Balanced (default) and Autonomous both retain tool confirmations and reviewed workflow requirements.

`jarvis-control history [--correlation-id ID]` shows recent action transitions without arguments or outputs. `jarvis-control budget` shows remaining UTC daily quotas. Remote model calls require an owner-only `~/.config/jarvis/budget.json` (mode `0600`). Only list exact models verified to have no paid overage, for example `{"routes":[{"provider":"gemini-live","model":"EXACT_MODEL_ID","verified_free":true,"paid_overage":false,"daily_calls":12}]}`. Each connection attempt counts, including retries across keys. The local limit cannot verify a provider's billing terms.

Gmail draft sends and Calendar deletions require a scoped control confirmation. The standalone desktop connector cannot authorize them. A voice service restart in the same login preserves microphone mute. If the last state was standby, dictation or unreadable, the service starts muted.

## Optional workspace awareness

The workspace observer samples the focused app, primary selection and attached
tmux pane locally. To include command metadata in an ordinary interactive Bash
terminal, run this **after** prompt setup in that terminal:

```bash
source "$HOME/.local/share/jarvis-runtime/current/scripts/jarvis-shell-awareness.bash" "$(trap -p DEBUG)"
```

No tmux is needed for executable, working directory, lifecycle and exit status.
The hook skips incompatible DEBUG traps. Automatic context excludes arguments,
paths, titles, command history and raw text. Ask explicitly about a selection or
terminal to share it. Ordinary terminal scrollback is unavailable; inspecting
the visible screen is a separate request. Say “Read my screen” for the screen
or “Inspect the active window” for just that window. If JARVIS cannot locate
the active window, it stops rather than capturing the whole screen.

From the checkout, run `python -m kernel.workspace_observer status` for source
health and timestamps. Replace `status` with `pause` to clear captures or
`resume` to start fresh. Lock and unknown lock state clear captures. Workspace
samples expire after 5 seconds and OS samples after 10. To revoke workspace
access, run `systemctl --user disable --now jarvis-awareness.service` and
remove the source line if you added it to your Bash startup file.

## Task Workers

Two providers (both require external credentials):

```bash
# OpenAI Responses API
export OPENAI_API_KEY=sk-...
jarvis task submit spec.json

# For Codex, set "provider": "codex" in the JSON file and use a new request_key.
# The Codex CLI must be installed and authenticated.
```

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
- **TTS**: `voice/fish_speaker.py` (Fish Audio) + `voice/os_speaker.py` (system)
- **Standby**: `voice/standby.py` — Vosk + OpenWakeWord hotword

Frozen components (do not modify): `voice/engine.py`, `voice/downstream.py`, `voice/echo_cancel.py`

## Kernel Interface

`/dev/jarvis` character device (ioctls 1–8, 10, 20–23, 30–32) via `kernel/jarvis_dev.py`. Requires `linux-jarvisos` kernel (signed modules, `CONFIG_MODULE_SIG_FORCE=y`).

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

# Behavior gate
python scripts/behavior_gate.py --report behavior-gate.json
```

## Roadmap

[Track progress on GitHub](https://github.com/Jarvis-os-tech/JARVIS-OS/issues/7) · [Browse the nine guides](docs/guides/README.md) · [Read the engineering plan](docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md)

JARVIS uses the existing Omarchy shell and login. The historical standalone ISO and compositor proposals are not release targets. Physical voice and recovery checks on the target laptop are still required.

## License

Code: Apache-2.0 | Content: CC-BY-4.0

**Attribution**: JARVIS-OS by JARVIS-OS Contributors, adapted from Founder OS by Adam M. Adamek (Impact Brussels ASBL). See [LICENSE](LICENSE).