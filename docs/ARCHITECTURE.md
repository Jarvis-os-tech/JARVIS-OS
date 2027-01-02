# JARVIS-OS Architecture

- **Snapshot:** 2026-12-27, HEAD `7ba9deee` (branch `JARVIS-OS`); see the 2027-01-01 delta below for current HEAD.
- **Reality check:** This document maps the **implemented** system against the **target** 12-module spec in [PROJECT_SPEC.md](PROJECT_SPEC.md). No module is `Functionally Verified` end-to-end.

## 2027-01-01 delta (HEAD `4b47d527`, branch `starting-phase`)

The module table and runtime diagram below remain the 2026-12-27 baseline. Changes since then:

- **VOICE:** Conservative voice modes and `proactive_allowed()` admission exist in `voice/daemon.py`; direct spoken time questions are answered from the local clock via `control/nlu.py` without invoking a remote model tool.
- **CONTROL / GUARDIAN:** `control/lifecycle.py` stop generation invalidates pending workflow approvals across processes; `control/privileged.py` and browser step execution cancel active subprocesses on stop. Live physical interruption acceptance remains open.
- **DISCIPLINE / Proactive:** `memory/proactive/{runtime,sources,cli,store}.py` adds new source feeds; an uncommitted `proactive_daemon/` event-driven daemon with `SO_PEERCRED`-authenticated JSON IPC (`status`, `tick`, `shutdown`) sits alongside the older `kernel/proactive/` and `memory/proactive/` layers. Its systemd unit is not enabled.
- **Packaging:** `packaging/build-jarvis-de` now stages dereferenced symlinks and `bin/jarvis-lock` + `display_server/hypr/jarvis-desktop.lua`; `scripts/installation.py` prunes empty release trees on uninstall.
- **Verification:** Default suite 4,227 passed / 0 failed; `tests_e2e/` 178 passed / 0 failed; behavior gate PASS (311 cases); memory evaluation `quality_passed: true`.

No module is claimed `Functionally Verified` end-to-end; physical voice, desktop, and authenticated connector gates remain open.

---

## 1. Module Map: Target Spec vs Actual Implementation

| Module | Status | Real Paths / Units / DBs / Sockets | Key Gaps vs Spec |
|---|---|---|---|
| `CORTEX` | Implemented | `harness/{state_graph,model_routes,model_policy,routing,groq_tool_router,task_events}.py`, `contracts/{task-event-v1.json,phase1_contracts.py}` | No `INR 0`/quota gate. `model_routes.py:6-10` calls `google.genai` `v1beta` only (no Groq/NIM fallback). `routing.py:5-91` still delegates primary orchestration to external Hermes. Task states differ from Sec 05 (`PLANNED`, `VERIFYING`, `SUCCEEDED`, `BLOCKED` absent). Hardcoded model IDs beyond `gemini-3.8-live` remain unverified. |
| `MEMORY` | Implemented | `memory/{store,knowledge,continuous,vector_store,hybrid,retrieval,lifecycle,obsidian,bridge,importers,__main__}.py`, `department_agents/memory/`, `$XDG_STATE_HOME/jarvis/memory` (SQLite + packed float cosine vectors), `/home/gopi/JARVIS-OMA-Vault` (`1.2M`, `.jarvis-sync.json`), `jarvis-memory-highlights.timer` | No `export` command/method. No dedicated creator entity schema (generic JSON `entities.relationships` only). No contradiction-explanation engine (exact-key supersede only). `store.py:30-78` keeps Windows `msvcrt` helper. Nothing wires `importers.py` to creator sync UI. |
| `VISION` | Prototype | `control/{vision,vision_app}.py`, `control/tools.py:3066-3439`, `skills/native/bin/vision_ctrl`, `kernel/workspace_observer.py` | Camera companion uses `SO_PEERCRED` Unix socket + FFmpeg/FFplay. OCR uses `grim` + `tesseract` (`eng`/`osd` only, **no `tel`**). No AT-SPI2 tree (depends on optional external `cua-driver`). No live screen streaming. `vision_ctrl.cpp:205,218` calls `std::system()`. |
| `CONTROL` | Implemented | `control/tools.py` (5,325 lines), `control/hypr_native.py` + `jarvis_native.abi3.so` (Rust PyO3), `control/wayland_{pointer,keyboard}.py` + `libjarvis_wayland.so`, `control/{dag_workflows,safe_trash,privileged}.py`, `skills/{gui_control,browser_decision}.py`, `ydotool.service`, `/dev/uinput` | No visible AI cursor overlay. No Playwright stack. Nothing wires `dag_workflows.py:275` `emergency_stop()` globally, and it does not abort in-flight `executor.call()` threads (`dag_workflows.py:503-512`). `skills/browser_decision.py:28` hardcodes unverified `gemini-decision-1`. |
| `AVIE` | Prototype | `shell.qml`, `shell/{VoiceOrb,Widgets,WidgetCard,Briefing,Telemetry,Resonator,DrawCanvas,CommandPalette,NotificationCenter,GeneratedView}.qml`, `shell/island/`, `shell/orbit/`, `shell/vision_pip/`, `widgets/{openui_bridge,openui_lang,view_schema,store}.py`, `jarvis-shell.service`, `jarvis-widgets.service` | `jarvis.voice` sits on Layer 2 (`top`), not Layer 3 (`overlay`, empty). `jarvis-canvas` is an IPC target (`widgets/Widgets.qml:29`), while `SUPER+SHIFT+S` is unbound in repo. No selective backdrop blur or fullscreen yield. `OrbitOverlay` lacks click-through mask. OpenUI has `reopen=True`, `Image`-in-`Stack`, and path-check defects. Subprocess polling storms in QML. See [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md). |
| `VOICE` | Blocked | `voice/{daemon,config,recovery,speech,echo,engine,overlap,standby,needle_router,needle_worker,whistle_worker,local_speech,offline_speech,os_speaker,persona,interaction}.py`, `voice/assets/`, `jarvis-voice.service`, `jarvis-voice-speak.sock`, `~/.config/jarvis-voice/{config.toml,.env}` | Live PID `48278` connects to `gemini-3.8-live` (`voice=Aoede`) with PipeWire Monitor AEC active (`links_verified=True`), **but** default speaker sink is `[MUTED]`, turns 6 and 12 stalled (`8503 ms`, `7762 ms`), no bundled wake model, offline TTS is disabled, `whistle_worker.py:21` is English-only, no pronunciation dict, English-only `ack_*.pcm`, no Quiet/DND/Recording modes, `.100x/` reports conflict. |
| `DISCIPLINE` | Not Started | Infra only: `kernel/proactive/policy.py`, `memory/proactive/{policy,runtime}.py`, `jarvis-followups.service` | Zero Sec 10 routine (`13:00-15:00`, `14:50`, `15:00`, `15:10`), `DISCIPLINE_MODE`, YouTube-research guard, or reversible interventions. Two split `proactive/` packages. |
| `NEXUS` | Implemented | `connectors/{credentials,google_workspace,github,composio,integration_status,api_service,api_anything,agent_reach,internet_search}.py`, `department_agents/google_workspace/`, `connectors/.secrets/` (`0700`/`0600`), `jarvis-api-agent.service` | No YouTube/Studio API or vidIQ MCP. Drive, Sheets, and GitHub are read-only. `google_connection_status()` checks file presence only. `google_workspace.py:39` requests over-broad `mail.google.com`. No Gmail `threads.get` or incremental sync. See [INTEGRATIONS.md](INTEGRATIONS.md). |
| `CLOUD` | Not Started | Local BT only: `control/phone.py` | `README.md:61` excludes mobile companion, pairing, and mobile update. Zero cloud node, heartbeat, desktop-off queue, or PWA code. |
| `RESEARCH` | Prototype | `learning/research.py`, `youtube_brain/{client,domain}.py`, `department_agents/youtube_production/department.py`, `control/grounding.py`, `connectors/internet_search.py` | Offline citation corpus + Brave/Wiki + draft-only `department_agents/youtube_production/` (`publishing_enabled: False`) and separate read-only `youtube_brain` (`~/jarvis-yt-brain` absent). No full demand/competition concept evaluator. |
| `PREDICT` | Not Started | None | No deadline-risk, editing-time forecast, missing-thumbnail, unpaid-invoice, low-disk, or alternative-schedule predictor. |
| `GUARDIAN` | In Development | `control/{execution_policy,security,privileged,dag_workflows}.py`, `memory/{scanner,lifecycle}.py`, `kernel/secret_env.py` | Current source includes dangerous-action gates for Google send/delete, fail-closed unknown actions, caller-supplied reviewed workflow digests, and sanitized environment handling in the inspected privileged runner. Remaining privilege, redaction, kernel-boundary, keyring, and live acceptance checks are open. Historical findings are in [SECURITY.md](SECURITY.md). |

Workflows/media (Sec 12) remain **Prototype**: manual DAGs in `control/dag_workflows.py` and camera/subtitle FFmpeg (`filesystem/filesystem.py:562-650`, `control/vision_app.py`), with zero Remotion, editing/intro pipeline, or workflow-learning recorder.

---

## 2. Runtime Data Flow

```mermaid
flowchart TD
    Mic["PipeWire Mic + AEC (16 kHz / 20 ms)"] --> Voice["jarvis-voice.service (PID 48278)"]
    Wake["OpenWakeWord (Hey Jarvis; Vosk model missing)"] --> Voice
    Voice <--> Gemini["Gemini Live (gemini-3.8-live, Aoede)"]
    Voice --> Needle["Cactus-Needle offline worker (socket-blocked, no TTS)"]
    Voice --> Play["pw-play 24 kHz -> HiFi__Speaker__sink (MUTED)"]
    Voice --> Tools["control/tools.py + execution_policy.py"]

    CLI["bin/cli (15 commands) / Hyprland bindings"] --> IPC["Unix sockets ($XDG_RUNTIME_DIR/jarvis/*)"]
    IPC --> Session["control/session.py + os-bridge + api-agent"]
    Session --> Tools

    Tools --> Hypr["Rust Hyprland IPC + libjarvis_wayland.so"]
    Tools --> Priv["control/privileged.py (sudo -A / Btrfs)"]
    Tools --> Vision["grim + tesseract (eng/osd) + SO_PEERCRED camera"]
    Tools --> Conn["connectors/* (Google REST, GitHub RO, Composio)"]
    Tools --> DAG["control/dag_workflows.py (SHA-256 journal)"]

    Tools --> Mem["SQLite Memory + Cosine Vectors + Lexical"]
    Mem --> Vault["/home/gopi/JARVIS-OMA-Vault (Obsidian)"]
    Tools --> State["$XDG_RUNTIME_DIR/jarvis/{status,state,widgets}.json"]

    State --> QS["Quickshell (bar, dock, island, jarvis.widgets, jarvis.voice)"]
    OpenUI["widgets/openui_bridge.py + store.py"] --> State
    QS -->|"widget-events.sock"| Session
    Kernel["/dev/jarvis (10,261 root:jarvis)"] -. "policy_check() unused" .-> Tools
```

---

## 3. Fast Path vs Deep Path

| Path | Target Spec (Sec 06) | Actual Repo State |
|---|---|---|
| **Fast path** | Deterministic commands, app launches, known workflows, simple classification, brief replies | Split across `voice/needle_router.py` (20 bounded schemas, offline socket-blocked worker, English-only regexes), `control/tools.py` direct tool dispatch, and `harness/groq_tool_router.py`. No unified router with `INR 0` budget gate. |
| **Deep path** | Research, complex planning, hard computer use, sponsorship analysis, multi-step coordination | `harness/state_graph.py` (`TeamStateGraph`), `harness/task_events.py` (SQLite `TaskEventStore`), `harness/model_routes.py` (`ModelJobs`, Google `v1beta` only, with no Groq/NIM/local fallback). `harness/routing.py:5-91` still delegates primary orchestration to external Hermes. Neither `ollama` nor `llama-server` exists on this host, so embeddings point to `127.0.0.1:11434` with no server and fall back to Gemini or lexical search. |

---

## 4. Services, IPC, Audio, and Runtime Coupling

Active user units at snapshot: `jarvis-{api-agent,awareness,cli-agent,followups,monitor,os-bridge,statusd,voice,widgets}.service`, `jarvis-{session,shell}.service` (`active (exited)`), `ydotool.service`, `omarchy-healer@gopi.service`. Timers: `jarvis-memory-highlights.timer`, `omarchy-clock-resync.timer`. Installed inactive: `jarvis-os-speaker.service`. Masked: `mako.service -> /dev/null`.

**Duplicate healer:** both system and user `omarchy-healer` run simultaneously (~236 MiB RSS combined).

**Active sockets:**

- `/run/user/1000/jarvis/control.sock`, `/run/user/1000/jarvis/widget-events.sock`
- `/run/user/1000/jarvis.sock`, `/run/user/1000/jarvis-voice-speak.sock`, `/run/user/1000/jarvis-cli-agent/control.sock`
- `/dev/jarvis` (`crw-rw---- root:jarvis 10,261`, udev rule `/etc/udev/rules.d/99-jarvis.rules`, in-tree GPL `jarvis.ko.zst`)
- `/dev/uinput` (`crw-rw---- root:input`)

**Runtime coupling:** `~/.local/share/jarvis-runtime/{current,venv}` symlink directly to `/home/gopi/JARVIS-OS/{.,.venv}` (6 snapshots totaling `331M` exist in `~/.local/share/jarvis-runtime/releases`). Editing the repo affects live daemons immediately. `jarvis-voice` and `omarchy-healer` restarted mid-probe. `jarvis-session` transiently failed before auto-heal.

**Live audio reality (overrides stale `.100x/voice-runtime-baseline.md`):**

- `jarvis-voice` PID `48278` (restarted 22:45:38) logged `Connecting to gemini-3.8-live (voice=Aoede)` → `Connected to Gemini Live — streaming audio`.
- PipeWire `1.6.12` Monitor AEC is active (`links_verified=True`), creating nodes `jarvis_aec_8565c344{,_reference,_capture}` and `jarvis-microphone` (`pw-record` 16 kHz / 20 ms). `pw-play` runs at 24 kHz.
- Default sink `HiFi__Speaker__sink` is `Volume: 1.00 [MUTED]`. Default source `HiFi__Mic1__source` is `[vol: 0.37]`.
- Observed `speech_to_audio_ms`: `767`, `8503` (turn-6 stall), `7762` (turn-12 stall), `227`, `522`.
- Warning in journal: `Both GOOGLE_API_KEY and GEMINI_API_KEY are set. Using GOOGLE_API_KEY.`

**Security/IPC drift:** `SO_PEERCRED` exists on `workspace_observer.py`, `vision_app.py`, `vision.py`, and `release_manager.py`, but not on `kernel/ipc.py` or `connectors/api_service.py`. `systemd/{voice,os-bridge}.service` set `NoNewPrivileges=false`. See [SECURITY.md](SECURITY.md).

---

## 5. Hardware Constraints (Measured 2026-12-27)

| Resource | Measured Value | Architectural Impact |
|---|---|---|
| OS / Compositor | Omarchy `4.6.0-1`, kernel `7.3.7-3-jarvisos1.0`, `Hyprland 0.57.2-12`, `quickshell 0.3.2` | Linux/Wayland only. No Win32/DWM/DXGI |
| CPU | `i5-1235U` (10C/12T, max `4400 MHz`) | Subprocess polling storms (`AgentBridge.qml`, `OrbitOverlay.qml`, `VisionPip.qml`) compete with 20 ms audio frames |
| GPU | Intel Iris Xe `[8086:46a8]`, `i915`, no dGPU/VRAM | Local GPU inference unavailable |
| RAM | `7.4 GiB` usable (`3.9–4.0 GiB` used, `3.4–3.6 GiB` avail) and `14 GiB` swap (`7.4G` zram0 + `7.4G` swapfile) | Baseline excl. IDE/browser is `~1.5 GiB`: `jarvis-voice` `646 MiB` RSS (peak ~662k KiB, pre-restart `791 MiB`), `quickshell` `284 MiB` (`12.1%` CPU), dual `omarchy-healer` `236 MiB`, `Hyprland` `158 MiB`, other JARVIS daemons `~176 MiB`. No room for concurrent local LLMs/TTS/Whisper |
| Storage | `476.9G` Samsung PM9B1 NVMe, LUKS+btrfs (`98G` used, `377G` avail), `/boot` `2.0G` (`1.6G` avail) | Repo is `1.7G` (`.git` `925M`, `.venv` `705M`) |
| Display | `eDP-1` `1920x1080@60.056Hz` (`availableModes: [60.06Hz, 40.04Hz]`), scale `1.5` (`1280x720` logical), no VRR/HDR | Single panel only. Contradicts Sec 21 `100 Hz`. Tight logical area for overlays |
| Network / TZ | `wlo1` `RTL8822CE` 5 GHz (no wired NIC), `Asia/Kolkata` (IST, NTP synced) | Speed not measured. Offline fallback matters |
| Python / Node | `python3.14.10`, `node v26.14.0`, `ffmpeg n9.1`, `rustc/cargo 1.100.1`, `chromium 158.0.8127.107` | Missing: `ollama`/`llama.cpp`, local TTS (`piper`/`espeak-ng`/`kokoro`), `silero_vad`/`webrtcvad`, `groq`, `anthropic`, `mcp`, `playwright`, `remotion`, Telugu `tesseract` (`tel`), `oma`, `crontab` |

---

## 6. Major Missing Subsystems

- **Cloud node & mobile PWA (`AT-13`):** zero code; Google Drive folders exist under `~/GoogleDrive/*` with no active `rclone`/FUSE mount.
- **Discipline Protocol (`AT-10`):** no routine schedule, modes, YouTube-research guard, or reversible interventions.
- **PREDICT module:** no risk, duration, invoice, thumbnail, or disk-space forecasting.
- **Creator media pipeline:** no Remotion, silence-trim/editing pipeline, intro generator, or workflow-learning recorder.
- **Connector gaps (`AT-14`):** no YouTube/Studio or vidIQ MCP integration; read-only Drive/Sheets/GitHub.
- **Desktop automation gaps (`AT-07`):** no AT-SPI2 adapter, no Playwright stack, no visible AI cursor overlay.
- **Security/OS hygiene:** no OS keyring, no global cloud-independent emergency stop across voice/control/DAGs, stale `packaging/PKGBUILD` (`pkgrel=13` vs dist `-14`).

**Not verified in this snapshot:** physical mic/playback/barge-in/Telugu trials, GUI click-through/DPI/fullscreen, Wi-Fi throughput, `vainfo`/`vulkaninfo`/`glxinfo`, `/dev/jarvis` kernel driver source (`CAP_SYS_ADMIN` check), and full `tests_e2e/` or `.100x/` voice test re-runs.
