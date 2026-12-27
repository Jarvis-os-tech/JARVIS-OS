# JARVIS stack setup (converted from the generic desktop stack)

This document converts a generic desktop-assistant stack ("Tauri 2 + Rust + React, native Windows composition, WebGPU, FastAPI, LangGraph, Ollama/llama.cpp, SQLite + vectors") into the setup that actually runs on this machine: **JARVIS-OS on Omarchy 4.6.0-1, Hyprland/Wayland, Quickshell, PipeWire, systemd user units**.

Ground truth measured on 2026-12-27:

- Active runtime: `~/.local/share/jarvis-runtime/current` → `/home/gopi/JARVIS-OS`. Installer: `scripts/install.sh`.
- Live user services: `jarvis-voice.service`, `jarvis-statusd.service`, `jarvis-os-bridge.service`, `jarvis-api-agent.service`, `jarvis-cli-agent.service`, `jarvis-awareness.service`, `jarvis-monitor.service`, `jarvis-widgets.service`, `jarvis-followups.service`, `jarvis-shell.service` (oneshot panel load), `jarvis-session.service`.
- Shared runtime state: `$XDG_RUNTIME_DIR/jarvis/` (`status.json`, `state.json`, `control.sock`, `widget-events.sock`, `widgets.json`, `proactive.json`, `awareness/`), mode `0700`/`0600`.
- Voice config: `~/.config/jarvis-voice/config.toml` and `.env` (mode `0600`, symlinked as `JARVIS-OS/.env`). Model `gemini-3.8-live`, voice `Aoede`, barge-in on, local OpenWakeWord standby ("Hey Jarvis").
- Current status snapshot: `voice=muted`, `memory=ready`, `control=ready`, `kernel=ready`, `audio=ready`, `projects=ready`, `tool_count=341`.
- `jarvis-core.service` (the older root-level Ada FastAPI service described in `/home/gopi/Jarvis/docs/ada-gui-to-native-guide.md`) is **not present** on this host. The active stack is JARVIS-OS, not that guide's target.
- `ollama` and `llama-server` are not on `PATH`, although `config.toml` points embedding/extraction URLs at `http://127.0.0.1:11434`.

## Conversion map

| Generic stack line | JARVIS setup on this host | Why |
|---|---|---|
| Desktop: Tauri 2, Rust, React/TS | **Quickshell/QML** in `shell/` (`Widgets.qml`, `VoiceOrb.qml`, `CommandPalette.qml`, `GeneratedView.qml`, `shell/island/`, `shell/orbit/`), loaded by `bin/jarvis-de` via `jarvis-shell.service`. Rust exists in the OMA control daemon (`/home/gopi/OMA-JAR/native/control`), so reuse it if a native helper is needed; React/TS stays inside `shell/ada/frontend/` for the Ada visual prototype only. | The desktop shell must sit in the existing Omarchy session without replacing the compositor or stealing focus (`WlrLayershell.keyboardFocus: None`, `ExclusionMode.Ignore`). A second fullscreen Tauri window would duplicate the bar/panel rather than become the desktop. |
| "appropriate native Windows composition" | **Hyprland/Wayland + Quickshell layer surfaces + Hyprland IPC**. Direct socket IPC in `control/hypr_native.py`, window rules and layer shell for the HUD. No Windows APIs, no Win32/DWM composition. | This host is Arch/Omarchy on Wayland; `/dev/jarvis` and the systemd user units are Linux-specific. |
| Rendering: CSS, Canvas, SVG, WebGL, supported WebGPU, shaders, Motion/GSAP; Three.js only when justified | **Primary surface**: Qt Quick / QML with `NumberAnimation`, radial gradients and effects in `shell/` and `widgets/`. **Generative/visual surface**: `shell/ada/frontend/` uses CSS, Canvas and a vendored Three.js (`vendor/three/build/three.module.js`) for the orb and constellation (`orb-fallback.js` uses Canvas 2D). WebGPU is not used; if added later, gate it behind capability detection and never require it for the shell. No GSAP dependency. | Keeps idle RAM low (~7.4 GB machine) and avoids a browser engine as the desktop foundation. Motion stays native QML animations. |
| Services: Python/FastAPI, Rust or a smaller existing service with secured local IPC | **Python stdlib + asyncio daemons** as the default (`voice/daemon.py`, `control/session.py`, foundation and status daemons). FastAPI is isolated to `shell/ada/backend/main.py`, used only for the Ada prototype, not a new always-on service. **IPC**: Unix domain sockets with `SO_PEERCRED` uid checks (`control/vision.py`, `control/vision_app.py`, `control/session.py`), `$XDG_RUNTIME_DIR/jarvis/control.sock`, `widget-events.sock`, Hyprland `.socket.sock`, D-Bus (`dbus-fast`), `/dev/jarvis` ioctls (`kernel/jarvis_dev.py`), and systemd user units with `UMask=0077`, `NoNewPrivileges=true`. | Existing verified boundaries stay intact; no unauthenticated TCP listener is introduced. |
| Intelligence: event/task engine, structured planning, optional LangGraph, authorized providers, Ollama or llama.cpp | **Events/tasks**: `harness/task_events.py`, `control/dag_workflows.py`, `control/cli.py`, `contracts/task-event-v1.json`, `control/tasks.py`. **Structured planning**: `harness/state_graph.py` (typed StateGraph with nodes, conditional edges, retry loops) and `harness/agent_orchestrator.py` — already implements the LangGraph-style graph without adding LangGraph. **Providers**: authorized cloud keys in `~/.config/jarvis-voice/.env` (Gemini Live, Groq/NIM routes in `harness/model_routes.py`). **Local model**: Ollama-compatible endpoint `http://127.0.0.1:11434` configured for memory extraction/embeddings, with lexical fallback in `memory/retrieval.py` when no local server is running. | Do not add LangGraph or a second task runtime on top of `harness/`. Install `ollama` (or `llama-server` on 11434) only when local extraction/embedding is wanted. |
| Storage: SQLite, suitable vector retrieval and explicit relationships; cloud database only when needed | **SQLite** throughout (`memory/continuous.py`, `memory/store.py`, `memory/vector_store.py`), plus `memory/vector_store.py` cosine search over packed embeddings with dimension/namespace checks and `memory/hybrid.py` lexical+semantic fusion with lexical fallback. **Explicit relationships**: entity and task records in `memory/continuous.py`; Obsidian vault mirror at `/home/gopi/JARVIS-OMA-Vault` via `memory/obsidian.py` and `obsidian_auto_sync=true`. No cloud database. | Local-first, offline-capable, no new DB service; semantic retrieval degrades cleanly to word/concept search. |
| Voice/control: verified components selected in the corresponding sections | **Keep frozen and verified**: `voice/engine.py`, `voice/downstream.py`, `voice/echo_cancel.py`, `voice/assets/`. Active chain: PipeWire mic → VAD/barge-in (`voice/config.py`) → Gemini Live (`voice/daemon.py`) / Cactus-Needle offline router (`voice/needle_router.py`, <200 ms) → Fish Audio or system TTS (`voice/fish_speaker.py`, `voice/os_speaker.py`) → OpenWakeWord + Vosk standby (`voice/standby.py`). Control follows `control/tools.py` and `control/security.py` policy/confirmation gates; privileged work goes through `control/privileged.py` and `control/askpass_dialog.py`. | These are the tested safety and latency boundaries. Never bypass the policy gate or edit frozen voice assets. |
| Assets: original procedural graphics, licensed assets or original Blender work when beneficial | **Procedural QML/Canvas visuals** in `shell/` and `shell/ada/frontend/` (`orb.js`, `constellation.css`); vendored Three.js under `shell/ada/frontend/vendor/`. Palette from the active Omarchy theme (`~/.config/omarchy/current/theme/colors.toml`) with Ada teal/violet accents. Attribution preserved per `LICENSE` and `PROVENANCE.json`. | Keeps the repo self-contained and consistent with the active theme; no external asset dependency at boot. |

## Concrete setup layout

```
~/.config/jarvis-voice/config.toml      voice model, VAD, barge-in, standby, memory
~/.config/jarvis-voice/.env             authorized provider keys (0600)
~/.config/jarvis/config.toml            runtime/pairing settings
~/.config/systemd/user/                 installed jarvis-*.service units
~/.local/share/jarvis-runtime/current   -> /home/gopi/JARVIS-OS (active release)
~/.local/bin/                           jarvis, jarvis-voice, jarvis-de, jarvis-control, ...
$XDG_RUNTIME_DIR/jarvis/                status.json, state.json, control.sock,
                                        widget-events.sock, proactive.json, awareness/
$XDG_STATE_HOME/jarvis/memory           SQLite memory + vectors
/home/gopi/JARVIS-OMA-Vault             Obsidian memory mirror
```

Desktop composition chain at login:

1. `graphical-session.target` starts `jarvis-statusd.service`, `jarvis-widgets.service`, `jarvis-api-agent.service`, `jarvis-os-bridge.service`, `jarvis-awareness.service`, `jarvis-voice.service` (user units from `systemd/`).
2. `jarvis-shell.service` runs `bin/jarvis-de` to load the JARVIS panel into the running Omarchy Quickshell session. It does not replace Omarchy's bar/dock.
3. Panel and widgets read `$XDG_RUNTIME_DIR/jarvis/status.json` and `widgets.json`; user actions go out through `control.sock` and `widget-events.sock` with peer-credential checks.
4. Voice mutations pass `control/tools.py` / `control/security.py`; privileged actions require the approval flow in `control/askpass_dialog.py`.

## Verification

```bash
# Runtime and services
readlink -f ~/.local/share/jarvis-runtime/current
systemctl --user list-units 'jarvis-*.service' --no-pager
cat "$XDG_RUNTIME_DIR/jarvis/status.json"

# Voice, control, memory, rendering bridge
jarvis check
jarvis-de --check
jarvis task list

# Regression and behavior gates (from the repo root)
.venv/bin/python -m pytest tests/ -q --ignore=tests_e2e
python scripts/behavior_gate.py --report behavior-gate.json
python scripts/evaluate_memory.py
```

## Gaps and decisions

- **Local LLM**: `127.0.0.1:11434` is configured but no Ollama/llama.cpp server is installed or running. Until one is added, `semantic_provider="gemini"` handles embeddings and `memory/retrieval.py` provides lexical fallback when offline.
- **Tauri 2 / React / WebGPU**: not part of the active desktop. Adding a Tauri companion would be a new app alongside Quickshell, not a replacement for the shell. Decide only if a specific heavy visual feature needs WebGPU.
- **FastAPI**: only the Ada prototype uses it (`shell/ada/backend/`). Do not promote it to the primary service without a concrete need; the active daemons use Unix sockets and stdlib asyncio.
- **Windows composition**: dropped for this Linux target. If a Windows build is ever required, it needs its own audio/voice and IPC backend — none of `/dev/jarvis`, PipeWire, or the systemd units carry over.
