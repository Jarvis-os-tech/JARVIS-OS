# JARVIS-OS

Voice-first personal AI operating system for Linux. Built on Omarchy (Arch), runs on `linux-jarvisos` kernel with `/dev/jarvis` character device.

## What Works Today

| Subsystem | Status | Entry Points |
|-----------|--------|--------------|
| **Voice** | Running (Gemini Live) | `jarvis-voice`, `voice/daemon.py` |
| **Control / Tasks** | Working (responses, codex providers) | `jarvis task`, `jarvis say`, `control/cli.py` |
| **Memory** | Working (SQLite + vector) | `memory/store.py`, `memory/retrieval.py` |
| **Kernel** | `/dev/jarvis` ioctl aligned | `kernel/jarvis_dev.py` |
| **Desktop** | [JARVIS Live Shell](shell/README.md) on Hyprland | `bin/jarvis-de`, `shell.qml` |
| **Skills** | 25 desktop capabilities | `skills/skills.py` |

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
├── packaging/          # Arch PKGBUILDs, ISO prototype
├── contracts/          # JSON schemas (task-event-v1.json)
├── tests/              # 2800+ tests (control, skills, memory, voice, orchestration)
├── docs/               # Roadmap, architecture, awareness
└── youtube_brain/      # YouTube analysis module

## Quick Start

For the full desktop, run `packaging/build-jarvis-de`, install the resulting
Arch package, then choose **JARVIS Desktop** at login. The VM and live image
use this session by default. Running `bin/jarvis-de` *inside* another Hyprland
session adds the HUD only. The voice runtime below is separate.

```bash
# From repository root
./scripts/install.sh                    # Installs deps, links binaries
systemctl --user daemon-reload
systemctl --user enable --now jarvis-voice.service
systemctl --user enable --now jarvis-os-bridge.service
systemctl --user enable --now jarvis-awareness.service

# Verify
jarvis doctor                           # System health check
jarvis task list                        # Task providers status
jarvis say "open a terminal"            # Desktop actuation
```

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

# Codex CLI (needs `codex` in PATH, authenticated)
jarvis task submit spec.json --provider codex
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
python scripts/behavior_gate.py --report
```

## Test Status (Core Suites)

| Suite | Tests | Status |
|-------|-------|--------|
| `tests/test_control/` | 302 | ✅ All pass |
| `tests/test_skills/` | 441 | ✅ All pass |
| `tests/test_memory/` | 207 | ✅ All pass |
| Voice latency/responsiveness | 13 | ✅ All pass |

## Roadmap

[Track progress on GitHub](https://github.com/Jarvis-os-tech/JARVIS-OS/issues/7) · [Browse the nine guides](docs/guides/README.md) · [Read the engineering plan](docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md)

Build and verify JARVIS on Omarchy first. A standalone ISO comes only after desktop integration, recovery and offline installation checks pass. Trusted Actions (phase 6) remains open.

## License

Code: Apache-2.0 | Content: CC-BY-4.0

**Attribution**: JARVIS-OS by JARVIS-OS Contributors, adapted from Founder OS by Adam M. Adamek (Impact Brussels ASBL). See [LICENSE](LICENSE).