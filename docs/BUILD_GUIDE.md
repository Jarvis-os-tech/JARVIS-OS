# JARVIS-OS Full Visual Build Guide

- **Snapshot:** 2026-12-27 (`HEAD 7ba9deee`, branch `JARVIS-OS`)
- **Host:** Omarchy `4.6.0-1` (Arch Linux), `Hyprland 0.57.2-12`, `quickshell 0.3.2`, `i5-1235U`, Intel Iris Xe, `7.4 GiB` usable RAM, `eDP-1` `1920x1080@60.056Hz` (`1280x720` logical at `1.5x`).
- **Rule:** Finish and integrate the existing repository rather than rebuilding it. Nothing below claims unverified runtime passes or bypasses the owner decisions in [DECISIONS.md](DECISIONS.md).

Related records: [README.md](README.md), [PROJECT_SPEC.md](PROJECT_SPEC.md), [ARCHITECTURE.md](ARCHITECTURE.md), [ROADMAP.md](ROADMAP.md), [STATUS.md](STATUS.md), and [KNOWN_ISSUES.md](KNOWN_ISSUES.md).

---

## 1. Complete System Architecture and Operating Loop

JARVIS runs as one coordinated system over Omarchy, not 12 standalone apps. Every request moves through the eight-stage operating loop before results reach persistent memory.

```mermaid
flowchart TD
    Owner["Owner (Voice, Text, Desktop, Mobile PWA)"] --> Inputs["Inputs: VOICE and AVIE"]
    Inputs -->|"OBSERVE and UNDERSTAND"| Cortex["CORTEX (Intent, Context, Fast/Deep Routing)"]

    Cortex <-->|"Recall and Store"| Memory["MEMORY (SQLite, Cosine Vectors, Obsidian)"]
    Cortex <-->|"Screen and OCR"| Vision["VISION (grim, tesseract, Camera, AT-SPI2 Target)"]
    Cortex <-->|"PREDICT and RESEARCH"| Intel["PREDICT & RESEARCH (Risks, Cadence, Concepts)"]

    Cortex -->|"PLAN and AUTHORIZE"| Guardian["GUARDIAN (Policy, Approval Digest, Audit, Emergency Stop)"]

    Guardian -->|"ACT: Local"| Control["CONTROL (Hyprland IPC, Wayland Input, Cursor, Media)"]
    Guardian -->|"ACT: External"| Nexus["NEXUS (Gmail, Calendar, Drive, Sheets, YT, vidIQ, GitHub)"]
    Guardian -->|"ACT: Focus"| Discipline["DISCIPLINE (Routine, Modes, Reversible Focus Help)"]
    Guardian -->|"ACT: Remote"| Cloud["CLOUD (Remote Monitor, Sync Queue, Mobile PWA)"]

    Control --> Verify["VERIFY (Post-Action Outcome and Evidence Check)"]
    Nexus --> Verify
    Discipline --> Verify
    Cloud --> Verify

    Verify -->|"LEARN"| Memory
    Verify -->|"Outcome"| Cortex
    Cortex -->|"Synchronized Reply"| VoiceOut["VOICE (Gemini Live + Offline Fallback)"]
    Cortex -->|"Contextual Card"| AvieOut["AVIE (Quickshell Layer-Shell + OpenUI)"]
```

### Module build state at a glance

| Module | Current Status | Key Target Gaps |
|---|---|---|
| `CORTEX` | Implemented | Add `INR 0`/quota gate, Groq/NIM fallback, 9-state lifecycle, `correlation_id` |
| `MEMORY` | Implemented | Add `export`/`correct`/`import` CLI, creator entity schema, contradiction explainer |
| `VISION` | Prototype | Replace `std::system()` in `vision_ctrl.cpp`, add AT-SPI2 and Telugu OCR (`tel`) |
| `CONTROL` | Implemented | Wire global `emergency_stop`, route clicks via `wayland_pointer.py`, add AI cursor |
| `AVIE` | Prototype | Fix OpenUI `reopen=True`/`Image`/path bugs, move `jarvis.voice` to L3, stop QML polls |
| `VOICE` | Blocked | Unmute sink for tests, fix turns 6/12 stalls, fix `48->24 kHz` chime, align offline TTS |
| `DISCIPLINE` | Not Started | Build `13:00-14:50` / `14:50` / `15:00` / `15:10` loop, 4 modes, YT research guard |
| `NEXUS` | Implemented | Gate 3 Google tools, fix `composio.py`, add YouTube Reporting + vidIQ MCP |
| `CLOUD` | Not Started | Blocked on `O-05` (`no cloud database` vs `INR 0` host tradeoff) |
| `RESEARCH` | Prototype | Broaden topic scope beyond JARVIS updates; add demand/competition evaluator |
| `PREDICT` | Not Started | Build conflict, editing-time, missing-thumbnail, unpaid-invoice, and disk predictors |
| `GUARDIAN` | Blocked | Fix P0 gates, fail-closed `get_admin_tier()`, DAG self-signing, `privileged.py` leaks |

---

## 2. Task Lifecycle and Dual Routing Paths

Simple deterministic work takes the fast path. Complex planning, research, sponsorship review, and multi-step computer use take the deep path. Both share identity, memory, permissions, and the nine-state task envelope.

```mermaid
stateDiagram-v2
    [*] --> QUEUED
    QUEUED --> PLANNED: "CORTEX builds task envelope"
    PLANNED --> WAITING_FOR_APPROVAL: "GUARDIAN requires owner gate"
    PLANNED --> RUNNING: "Pre-authorized within scope"
    WAITING_FOR_APPROVAL --> RUNNING: "Valid bound approval"
    WAITING_FOR_APPROVAL --> CANCELLED: "Denied or expired"
    RUNNING --> VERIFYING: "Action dispatched"
    RUNNING --> BLOCKED: "Missing auth, quota, or target"
    RUNNING --> FAILED: "Execution error"
    RUNNING --> CANCELLED: "Emergency stop or user cancel"
    VERIFYING --> SUCCEEDED: "Independent outcome verified"
    VERIFYING --> FAILED: "Post-check failed"
    BLOCKED --> PLANNED: "Blocker cleared"
    SUCCEEDED --> [*]
    FAILED --> [*]
    CANCELLED --> [*]
```

- **Current code gap:** Four incompatible state enums exist (`contracts/task-event-v1.json`, `contracts/phase1_contracts.py`, `kernel/proactive/ledger.py`, `harness/state_graph.py`), and `correlation_id` is absent. Unify them in Phase 1 before scaling autonomy.
- **Hard rule:** Attempted execution never counts as `SUCCEEDED`. `control/outcomes.py` already marks raw UI clicks as `dispatched_unverified` until re-observed.

---

## 3. End-to-End Voice, Barge-In, and Fallback Pipeline

Live `jarvis-voice` (`PID 48278`) already connects to `gemini-3.8-live` (`Aoede`) with PipeWire Monitor AEC active (`links_verified=True`). Acceptance remains blocked because the speaker sink is `[MUTED]`, turns 6 and 12 stalled (`8.5 s`, `7.8 s`), offline TTS returns `b""`, and `.100x/` voice logs contradict each other.

```mermaid
sequenceDiagram
    participant U as Owner
    participant PW as "PipeWire Mic + AEC (16 kHz / 20 ms)"
    participant W as "Standby (OpenWakeWord / Vosk)"
    participant V as "voice/daemon.py"
    participant GL as "Gemini Live (gemini-3.8-live)"
    participant OL as "Offline Needle / Fallback TTS"
    participant G as "GUARDIAN + Tool Executor"
    participant UI as "AVIE (OpenUI / Sound)"

    U->>PW: "Speaks in English, Telugu, or Telglish"
    PW->>W: "Audio frames"
    alt "Idle standby"
        W->>V: "Wake detected (avoid idle streaming)"
    end
    V->>GL: "Stream audio when authorized and within INR 0"
    alt "Provider offline or quota exhausted"
        V->>OL: "Route bounded command locally (honest degraded mode)"
    end
    GL->>G: "Proposed tool call or speech"
    G->>G: "Validate schema, AUTONOMY_MODE, and approval"
    G-->>V: "Verified result"
    par "Audio reply (pw-play 24 kHz)"
        V->>U: "Natural voice response"
    and "Visual card (only when asked to see)"
        V->>UI: "show_openui (under 16 KiB, Text.PlainText)"
    end
    U-->>PW: "Starts speaking mid-reply (barge-in)"
    PW-->>V: "Cancel playback and abort turn"
```

### Concrete voice fixes before `AT-02` and `AT-05`

1. Unmute `HiFi__Speaker__sink` only during attended physical audio tests (`wpctl`).
2. Re-run the 4 disputed `.100x/` voice tests in an isolated temp `HOME`/`XDG_*` environment.
3. Fix `voice/config.py:71-72` (`GEMINI_API_KEY` copying into `GOOGLE_API_KEY`), remove empty `NVIDIA_NIM_API_KEY_2..5`, and fix `voice/daemon.py:66` (`48 kHz` chime played at `24 kHz`).
4. Stop `voice/daemon.py:4263-4265` from reconnecting every `0.25 s` after inactivity close; yield to standby instead.
5. Set `JARVIS_WAKE_MODEL` to `~/.local/share/jarvis-runtime/models/vosk-model-small-en-us-0.15` (or restore `voice/assets/wake-model`).
6. Resolve `O-03`: offline TTS policy, editable pronunciation dictionary, English/Telugu/Telglish sample auditions, and final latency SLA.

---

## 4. Visual Shell, Transparency Stack, and OpenUI Architecture

All overlays run as native Wayland layer-shell surfaces in Quickshell over Hyprland on `eDP-1` (`1920x1080@60.056Hz`, `scale: 1.5` → **`1280x720` logical pixels**). Keep the unwired 156k-particle Three.js orb (`shell/ada/`) off the live desktop because Iris Xe and `7.4 GiB` RAM cannot sustain it cleanly alongside audio.

```mermaid
flowchart TB
    subgraph L3["Layer 3: Overlay (Above Fullscreen — Currently Empty)"]
        DictGlow["Target: Dictation & Voice Glow (SUPER+H)"]
        AICursor["Target: Click-Through AI Cursor & Spotlights"]
    end

    subgraph L2["Layer 2: Top Shell Chrome (Must Yield to Fullscreen)"]
        Bar["omarchy-bar (1280x26; top reserved 32 px gap)"]
        Dock["omarchy-dock (1280x207)"]
        Island["omarchy-dynamic-island (1280x400, SUPER+ALT+I)"]
        Widgets["jarvis.widgets & OpenUI Cards (SUPER+SHIFT+S / Escape / jarvis-canvas)"]
        VoiceL2["Current: jarvis.voice sits here by mistake (VoiceOrb.qml:13)"]
    end

    subgraph Apps["Normal Application Windows"]
        Desktop["Chrome, Arke/Folio, VS Code, foot"]
    end

    subgraph L0["Layer 0: Background"]
        Bg["omarchy-background (1280x720)"]
    end

    L3 --> L2
    L2 --> Apps
    Apps --> L0
```

### Eight interface modes and OpenUI safety gate

```mermaid
flowchart LR
    Ambient["Ambient (Small orb / quiet)"] --> Conversation["Conversation (Listening / speaking)"]
    Conversation --> Knowledge["Knowledge (Facts, portrait, product, map)"]
    Conversation --> Execution["Execution (AI cursor, step status, stop)"]
    Conversation --> Mission["Mission (Briefing, timeline, deadlines)"]
    Mission --> Focus["Focus (Active task + discipline cues)"]
    Conversation --> Research["Research (Video concepts & evidence)"]
    Ambient --> ControlCenter["Control Center (Permissions, quota, logs)"]

    ModelOut["Model UI Output"] --> Gate{"OpenUI Gate"}
    Gate -->|"Starts with root = Stack(...)"| SizeCheck{"Under 16 KiB?"}
    SizeCheck -->|"Pass"| SafeCheck{"Catalog only + allowed asset Image?"}
    SafeCheck -->|"Pass"| Render["Render via Text.PlainText (no HTML/QML/JS)"]
    SizeCheck -->|"Fail"| Reject["Reject card"]
    SafeCheck -->|"Fail"| Reject
```

- **Fix first in OpenUI:** stop hardcoding `reopen=True` (`skills/domains/widgets.py:60`, `voice/daemon.py:2497`), allow `Image` inside `Stack` (or update `library_prompt()`), block arbitrary paths in `widgets/store.py:218-235`, and replace QML `sh -c cat` / `python3 -c` polling storms (`OrbitOverlay.qml`, `AgentBridge.qml`, `VisionPip.qml`).

---

## 5. Memory Graph and Creator Business Lifecycle

JARVIS unifies personal memory (`SQLite` + packed cosine vectors + lexical fallback + Obsidian mirror) with the 11-stage creator pipeline so sponsor commitments, video deadlines, and invoice payments stay connected.

```mermaid
flowchart LR
    IDEA --> RESEARCH --> SCRIPT --> RECORDING --> EDITING --> THUMBNAIL --> SEO --> APPROVAL --> SCHEDULED --> PUBLISHED --> ANALYSIS
```

```mermaid
erDiagram
    SPONSOR ||--o{ COLLABORATION : funds
    COLLABORATION ||--o{ DELIVERABLE : requires
    VIDEO ||--o{ DELIVERABLE : fulfills
    VIDEO ||--o{ ASSET : uses
    COLLABORATION ||--o{ APPROVAL : needs
    COLLABORATION ||--o{ INVOICE : bills
    INVOICE ||--o| PAYMENT : settles
    DECISION ||--o{ CORRECTION : supersedes
    VIDEO ||--o{ DECISION : records
```

- **Build gaps:** `department_agents/youtube_production/` only tracks 4 draft states and narrows prompts to Telugu JARVIS updates (violating Spec Section 08). Add `memory export`, contradiction explanation (stop silent `>60 s` collision supersede in `staleness_detector.py:350-352`), creator entity `KINDS`, payment-state separation (`confirmed` vs `invoice` vs `promise`), and deterministic `PREDICT` alerts.

---

## 6. Daily Routine and Discipline Protocol

All time triggers run in `Asia/Kolkata` (`IST`). Note that Spec Section 03 sets `PERSONAL_TIME: 13:00-15:00` while `WORK_PREPARATION_TIME: 14:50` fires inside it (`DECISIONS.md` `A-02` proposes `13:00-14:50` pending sign-off).

```mermaid
flowchart LR
    CloudPre["Pre-Return (Cloud Node if unblocked): Scan permitted mail & deadlines"] --> Personal["13:00-14:50 IST: Personal Time (Urgent alerts only)"]
    Personal --> Prep["14:50 IST: Workspace Prep (Load context & priorities)"]
    Prep --> Brief["15:00 IST: Concise Work Briefing (Mission mode)"]
    Brief --> Eval["15:10 IST: Distraction Check (Context + YT research guard)"]
    Eval --> Work["Work Hours: Quiet help, protect recordings/unsaved work"]
    Work --> Close["End of Session: Outcomes, pending items, safe shutdown check"]
```

- **Current gap:** `systemd/jarvis-followups.service:8` omits `--timezone` and `--quiet-hours`, so it runs in `UTC` with quiet hours disabled. Consolidate `kernel/proactive/` and `memory/proactive/`, wire `Asia/Kolkata` `13:00-14:50`, and build the 4 `DISCIPLINE_MODE` levels (`Disabled`, `Gentle`, `Contextual`, `Authorized Enforcement`).

---

## 7. Security Boundaries and Zero-Cost (`INR 0`) Budget Control

Untrusted inputs (mail, web pages, repo text, tool output) never gain execution authority. Every action routes through `GUARDIAN` before touching local OS controls or external APIs, and every provider path respects `ADDITIONAL_SPENDING_LIMIT: INR 0`.

```mermaid
flowchart TD
    Untrusted["Untrusted Data (Gmail, Web, Docs, OCR)"] -->|"Treat as data only"| Planner["Model / Planner"]
    Planner -->|"Typed ActionIntent"| Gate{"GUARDIAN Policy Gate"}
    Gate -->|"AUTONOMY_MODE + Tool Allowlist"| Tier{"Admin Tier (Fail Closed)"}
    Tier -->|"Routine & Allowed"| Exec["Execute with Sanitized Env & Audit Log"]
    Tier -->|"Consequential (Send Mail, Delete, Config)"| Confirm["Bound Approval Digest + Expiry"]
    Confirm -->|"Approved & Unchanged"| Exec
    Confirm -->|"Denied / Expired / Emergency Stop"| Halt["Block & Record in Trace"]
```

- **Fix P0s first:** Gate `gmail_send_draft`, `calendar_delete_event`, and `calendar_delete_calendar`. Make `get_admin_tier()` fail closed. Reject self-minted DAG digests (`control/tools.py:5294-5296`, `control/dag_workflows.py:630-631`). Sanitize `os.environ` and fix root `chmod 644`, the missing `"mask"` snapshot, and mic unmute in `control/privileged.py`. Expand log redaction in `control/security.py`. Run `chmod 600 ~/.config/jarvis/pairing_credentials.json`, and gate Groq notification forwarding in `voice/os_speaker.py:173-296`.

---

## 8. Hardware Budget Map (`7.4 GiB` Usable RAM)

On the target laptop (`12th Gen i5-1235U`, Iris Xe, `7.4 GiB` usable RAM), baseline desktop plus JARVIS processes already consume `~1.5 GiB` before opening Chrome, VS Code, Obsidian, or FFmpeg.

```mermaid
xychart-beta
    title "Measured Baseline Memory Footprint (MiB, Excl. IDE and Browser)"
    x-axis ["jarvis-voice", "quickshell", "dual omarchy-healer", "other daemons", "Hyprland"]
    y-axis "Memory (MiB)" 0 --> 700
    bar [646, 284, 236, 176, 158]
```

- **Build implication:** `quickshell` (`284 MiB`) fits the `<500 MB` shell cap, while `jarvis-voice` (`646 MiB`) and duplicate `omarchy-healer` processes (`236 MiB`) leave tight headroom. Stop the duplicate healer, add systemd `MemoryHigh`/`MemoryMax` limits, and replace shell polling loops in QML. Keep heavy local models (`ollama`/`llama.cpp`, Whisper, Chatterbox, Fish Speech) out of default startup, and keep `shell/ada/` unmounted.

---

## 9. Step-by-Step Build Sequence (`P0` to `P11`)

Build in four releases (`V1`–`V4`). Each phase uses one engineering loop: **Inspect → Implement → Integrate → Test → Debug → Verify → Document**. Do not mark any phase complete from file existence or mocks.

```mermaid
flowchart LR
    P0["P0: Audit, Symlink Decouple & Owner Sign-Off"] --> P1["P1: CORTEX + GUARDIAN (P0 Fixes & 1 E2E Slice)"]
    P1 --> P2["P2: Voice Core (AT-02, AT-05)"]
    P1 --> P3["P3: Persistent Memory (AT-08)"]
    P2 --> P4["P4: Control, Vision & AI Cursor (AT-07)"]
    P3 --> P4
    P4 --> P5["P5: AVIE Shell & OpenUI (AT-03, AT-04, AT-11)"]
    P5 --> P6["P6: Sound, Motion & Optical Core (AT-12)"]
    P3 --> P7["P7: NEXUS & Creator Ops (AT-09, AT-14)"]
    P6 --> P8["P8: Routine, PREDICT & Discipline (AT-01, AT-10)"]
    P7 --> P8
    P8 --> P9["P9: Bounded Specialists & Learned Workflows (AT-06)"]
    P9 --> P10["P10: Cloud Node & Mobile PWA (AT-13)"]
    P9 --> P11["P11: Hardening, Perf, Soak & Packaging (AT-15..AT-19)"]
```

### Phase-by-phase build checklist

1. **P0 — Baseline, Owner Sign-Off, and Runtime Decoupling (Current Gate)**
   - Resolve `O-01`–`O-06` in [DECISIONS.md](DECISIONS.md) (`INR 0`/privacy, `shutdown -h +1`, offline TTS/SLA, `shell/ada/` + license, cloud DB, `AUTONOMY_MODE`/OAuth scopes).
   - Point `~/.local/share/jarvis-runtime/{current,venv}` to a release snapshot instead of `/home/gopi/JARVIS-OS`, stop duplicate `omarchy-healer`, and `chmod 600 ~/.config/jarvis/pairing_credentials.json`.
   - Sync `AGENTS.md` with `CLAUDE.md`, clean stray root files (`final*.txt`, `ponytail_done.txt`), and reconcile `docs/ISSUE_INVENTORY.md` with Tier-4 validators.
2. **P1 — Core Spine (`CORTEX` + `GUARDIAN`)**
   - Fix all P0 security bugs (`control/execution_policy.py`, `control/security.py`, `control/tools.py`, `control/dag_workflows.py`, `control/privileged.py`, `voice/config.py:198` `allow_shell=False`).
   - Add unified 9-state task envelope, `correlation_id`, `AUTONOMY_MODE`, `INR 0` quota/budget ledger, `SO_PEERCRED` in `kernel/ipc.py`/`connectors/api_service.py`, `NoNewPrivileges=true` in units, and global cloud-independent `emergency_stop`.
   - **Verify:** isolated `pytest` on security/policy/DAG/IPC suites + 1 deterministic launchable E2E workflow logged in `verify/ledger.tsv`.
3. **P2 — Voice Core (`AT-02`, `AT-05`)**
   - Re-run the 4 conflicting `.100x/` voice tests in temp `HOME`/`XDG_*`. Inspect turns 6/12 stalls, fix the `48→24 kHz` chime and `FillerConfig`, and wire `JARVIS_WAKE_MODEL` or `wake-model`.
   - Build an editable pronunciation dict, the Telugu ASR/TTS path per `O-03`, and 6 presence modes (`Quiet`, `DND`, `Recording`, `Meeting`, `Gaming`, `Privacy`).
   - **Verify:** unmuted physical mic/speaker/headset trials in English, Telugu, and Telglish plus owner audio audition.
4. **P3 — Persistent Memory (`AT-08`)**
   - Add `memory export`, `correct`, and `import` CLIs. Replace silent `>60 s` collision supersede with contradiction explanations. Add creator entity `KINDS` and `0o600`/`secure_delete=ON` on `continuous.py`, and remove Windows `msvcrt` dead code.
   - **Verify:** save confirmed decision → restart → retrieve → correct → verify supersede → export → delete.
5. **P4 — OS Control, Vision, and Visible Cursor (`AT-07`)**
   - Replace `std::system()` in `vision_ctrl.cpp` and make `_session_is_locked()` fail closed. Route clicks through `wayland_pointer.py` and enforce `timeout_ms`. Add AT-SPI2, Playwright, Telugu `tesseract` (`tel`), drag action, and click-through AI cursor overlay plus input-yield state.
   - **Verify:** real multi-step desktop workflow, outcome re-observation, and emergency stop mid-run.
6. **P5 — AVIE Shell, OpenUI, and Design System (`AT-03`, `AT-04`, `AT-11`)**
   - Fix OpenUI `reopen=True`, `Image`-in-`Stack`, `store.py` path check, and `16_384` B bridge cap. Add `Noto Sans Telugu` fallback and `Style.qml` tokens. Move `jarvis.voice` to L3 `overlay` with fullscreen yield, add an `OrbitOverlay` click-through mask, remove QML polling storms, and wire 8 interface modes.
   - **Verify:** visual contrast, click-through, non-focus-steal, and dismissals (`SUPER+SHIFT+S`, `Escape`, `jarvis-canvas`) over Chrome, Arke/Folio, VS Code, and foot.
7. **P6 — Sound, Motion, and Optical Core (`AT-12`)**
   - Replace or downscale the unwired 156k-particle Three.js orb for Iris Xe. Wire `complete.wav`/`notice.wav` and all 13 Sec 18 cues onto a shared AV event timeline. Tie `reducedMotion` and DND/Quiet/Recording suppression across QML and audio, and finish audio/font provenance in [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
8. **P7 — `NEXUS` and Creator/Business Ops (`AT-09`, `AT-14`)**
   - Re-auth expired Google OAuth with minimal approved scopes, add live auth/expiry/quota/last-sync status, and fix `composio.py`. Add Gmail `threads.get`/incremental sync, sponsor/conflict extraction, and draft-only reply. Add YouTube Data + Reporting bulk CTR jobs, vidIQ MCP (`≤150` free credits/mo), `UPLOAD_CADENCE_DAYS`, and the 11-stage creator ledger.
9. **P8 — Routine, `PREDICT`, `RESEARCH`, and Discipline (`AT-01`, `AT-10`)**
   - Unify `proactive/` packages and set `--timezone Asia/Kolkata --quiet-hours 13:00-14:50` on `jarvis-followups.service`. Implement the `14:50`/`15:00`/`15:10` routine, `DISCIPLINE_MODE`, YouTube research guard, `PREDICT`, and routine-grounded startup briefing.
10. **P9 — Bounded Specialists and Learned Workflows (`AT-06`)**
    - Replace hardcoded `executor="codex"` in `specialist_registry.py` and wire Groq/NIM/local fallback routing inside `model_routes.py`. Build nondestructive FFmpeg/Remotion media skills and secret-free versioned workflow learning.
11. **P10 — Cloud Node and Mobile PWA (`AT-13`)**
    - Build only if `O-05` approves an `INR 0` remote host/DB tradeoff (otherwise stays honestly `Blocked`). Enforce encrypted transport, heartbeats, desktop-off queue, idempotent sync, and scoped mobile PWA without public desktop-control endpoints.
12. **P11 — Hardening, Performance, Soak, and Packaging (`AT-15`–`AT-19`)**
    - Run `AT-15` prompt-injection and redaction suite, OS keyring migration, 6 resource profiles, 9-workload real hardware benchmark, duration-disclosed soak test, `PKGBUILD` + pinned `requirements.txt` packaging, clean uninstall/rollback, and Linux `shutdown -h +1` overnight handover checks (`scripts/power.py`, `skills/system_power.py`, `bin/cli stop`).
