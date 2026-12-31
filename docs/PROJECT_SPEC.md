# JARVIS-OS Project Specification

- **Source:** `/home/gopi/Downloads/MASTER_PROMPT_Professional.md` (Version 1.0, 699 lines, Sections 01–28)
- **Snapshot:** 2026-12-27, HEAD `7ba9deee`
- **Status:** Consolidated baseline. Owner requirements stay intact. Unresolved contradictions and Windows-era relics live in [Spec Errata (Pending Owner Sign-Off)](#spec-errata-pending-owner-sign-off).

---

## 01. Mission, Ownership, and Operating Loop

Build JARVIS on top of Omarchy as a personal intelligence system for a technology creator, YouTuber, developer, and entrepreneur. The system reduces mental workload by tracking context, organizing commitments, predicting blockers, completing authorized work, and maintaining durable state.

Core loop:

```text
OBSERVE -> UNDERSTAND -> PREDICT -> PLAN -> AUTHORIZE -> ACT -> VERIFY -> LEARN
```

Principles:

1. Useful outcomes beat impressive screenshots.
2. Proactivity must stay relevant, permission-aware, and easy to interrupt.
3. Facts, estimates, hypotheses, and confirmed commitments stay distinct.
4. Persistence means durable state and recoverable work, not unbounded background loops.
5. Deterministic rules handle simple work. LLM reasoning handles real ambiguity.
6. Prefer local processing when practical. Authorized cloud processing may raise quality.
7. Voice quality, transparency, responsiveness, and accessibility are product requirements.
8. Every claimed capability needs implementation and verification evidence.
9. Preserve existing working code and source assets.
10. Keep the full vision while shipping tested vertical slices.
11. Move from research and planning into implementation; skip restatements and unintegrated scaffolding.

---

## 02. Requirement Priority

- Owner permissions and the spending limit constrain every feature.
- Native real-time voice replaces the older local-TTS-first assumption. Local speech remains a fallback.
- Routine UI stays restrained. Cinematic effects stay brief, contextual, and tied to real work.
- Interactive runs keep UI and permanent-voice approval checkpoints. Authorized overnight runs build reversible candidates and collect evidence without claiming owner approval.
- One blocked connector must not stall independent work.
- Check existing source, config, and decisions before asking questions. Record routine assumptions as reversible.

---

## 03. Target Hardware and Central Configuration

Target host (these are targets to detect, not measurements. See [ARCHITECTURE.md](ARCHITECTURE.md) for the live probe):

- OS: Omarchy 4.6 (Arch Linux), HP Laptop `15s-fq5xxx`
- CPU: 12th Gen Intel Core `i5-1235U` (10 cores / 12 threads, up to 4.4 GHz)
- GPU: Intel Iris Xe integrated graphics. No discrete GPU or dedicated VRAM
- RAM: 8 GB (`7.4 GiB` usable). No RAM upgrade assumed
- **Storage:** 512 GB Samsung PM9B1 NVMe SSD
- **Display:** `1920x1080` at `60 Hz`
- **Network:** Wi-Fi 5 (Realtek `RTL8822CE`, 802.11ac), no wired Ethernet (~125–145 Mbps download target)
- **Companions:** Separate cloud node, lightweight mobile access, existing Google Drive storage, authorized AI subscriptions

Required validated config keys:

| Key | Initial Value | Notes |
|---|---|---|
| `OWNER_TIMEZONE` | `Asia/Kolkata` | Verify with owner or OS settings |
| `WORK_START` | `15:00` | Editable routine |
| `PERSONAL_TIME` | `13:00-15:00` | Overlaps `WORK_PREPARATION_TIME`; see Errata |
| `WORK_PREPARATION_TIME` | `14:50` | Editable routine |
| `FOCUS_REVIEW_TIME` | `15:10` | Editable routine |
| `UPLOAD_CADENCE_DAYS` | `3` | Configurable, not hardcoded |
| `ADDITIONAL_SPENDING_LIMIT` | `INR 0` | Hard cap unless owner changes it |
| `AUTONOMY_MODE` | `Observer`, `Balanced`, or `Autonomous` | Action mapping pending sign-off |
| `DISCIPLINE_MODE` | `Disabled`, `Gentle`, `Contextual`, or `Authorized Enforcement` | Default pending sign-off |
| `RESOURCE_PROFILE` | `Eco`, `Balanced`, `Performance`, `Gaming`, `Recording`, or `Heavy AI` | Governs load/motion |
| `EXECUTION_PROFILE` | `Interactive` or `Overnight` | Default pending sign-off |
| `SHUTDOWN_AFTER_OVERNIGHT` | Off unless expressly authorized | See Errata on opt-in vs standing |

Honor quiet hours, privacy settings, and foreground workloads. Do not treat old deadlines or personal availability as permanent.

---

## 04. Existing Audit and Technical References

Inspect the current repo, processes, docs, dependencies, assets, permissions, and tests before designing replacements. Active reference repos (after excluding `AGPL-3.0`/Windows-only refs per `D-05`):

- `https://github.com/AliSharjeell/BUADive.git` (`MIT`, lightweight native Linux/Wayland/Hyprland computer-use companion; uses `hyprctl`, `grim`, AT-SPI, and Wayland virtual input; supersedes NOCA and OpenSky)
- `https://github.com/techgptoffical/ITACHI.git` (`MIT`, pattern-only reference — Windows-only runtime excluded; borrow correction lineage from `Memory.cs` and visual-widget patterns from `Explain.cs` / `Panel.cs` into Quickshell/QML per [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md); exclude name & eye design per `NOTICE.md`)
- `https://github.com/Jarvis-os-tech/JARVIS-OS.git` (`MIT`, this repository)

Record URLs, revisions, inspected modules, OS assumptions, build results, and license files. Verify provider model IDs, quotas, subscriptions, and capabilities when needed and record date and source. (See [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) for the verified license audit.)

---

## 05. Modular Architecture and Task Contract

Create logical modules with explicit typed contracts rather than 12 separate heavyweight apps:

| Module | Responsibility |
|---|---|
| `CORTEX` | Intent, context, priorities, planning, decomposition, model routing, coordination |
| `MEMORY` | Projects, preferences, commitments, decisions, relationships, event history, retrieval |
| `VISION` | Approved screen capture, accessibility trees, OCR, app context, live screen sharing/streaming |
| `CONTROL` | Validated computer actions, app skills, workflow execution, cancellation, verification, OS-wide control |
| `AVIE` | Transparent overlays, contextual visuals, annotations, charts, imagery, interface modes |
| `VOICE` | Wake word, audio I/O, native-audio sessions, interruptions, proactive speech |
| `DISCIPLINE` | Authorized focus policies, activity interpretation, reversible interventions |
| `NEXUS` | Provider adapters, service connectors, OAuth, MCP, connector health |
| `CLOUD` | Independent remote jobs, shared state, monitoring, notifications, desktop queues |
| `RESEARCH` | Verified information, ideas, competitor research, technical discovery |
| `PREDICT` | Deadline risk, dependencies, workload estimates, alternative schedules |
| `GUARDIAN` | Permission decisions, credentials, privacy controls, audit records, emergency stop |

Every task envelope carries:

- Task ID, objective, trigger, owner, priority
- Input sources, freshness, confidence
- Preconditions, relevant context, resource needs
- Allowed actions, data scope, approval requirements
- Deadline, timeout, retry, cost limits
- Cancellation state, expected outputs, verification method
- Result evidence, errors, recovery actions, next steps

Explicit task states (9 total):

```mermaid
stateDiagram-v2
    [*] --> QUEUED
    QUEUED --> PLANNED
    PLANNED --> WAITING_FOR_APPROVAL: "Needs approval"
    PLANNED --> RUNNING: "Pre-authorized"
    WAITING_FOR_APPROVAL --> RUNNING: "Approved"
    WAITING_FOR_APPROVAL --> CANCELLED: "Denied / expired"
    RUNNING --> VERIFYING
    RUNNING --> BLOCKED
    RUNNING --> FAILED
    RUNNING --> CANCELLED
    VERIFYING --> SUCCEEDED
    VERIFYING --> FAILED
```

Terminal/exception states: `BLOCKED`, `FAILED`, `CANCELLED`. Attempted actions do not count as success. Persist key transitions, make retries safe against duplicate external effects, and pass correlation IDs across modules.

---

## 06. Event-Driven Intelligence and Model Routing

Trigger work from user requests, startup, authorized mail, deadline or calendar shifts, project progress, missed commitments, provider failures, research findings, and permitted presence signals. Filter, debounce, bound queues, compute dependencies, cache, and classify lightly before calling an LLM.

Two connected paths share identity, memory, task state, and permissions:

- **FAST PATH:** deterministic commands, app launches, known workflows, simple classification, brief replies.
- **DEEP PATH:** research, complex planning, difficult computer use, sponsorship analysis, multi-step coordination.

Select providers by capability, privacy, latency, cost, context size, resources, and reliability. Fallbacks must not silently alter task meaning or quality. Specialist agents (management, business, research, technical, analytics, memory, execution, verification) stay bounded by objective, tools, deadline, budget, and exit criteria. Present one personality; never invent agent activity or fake progress percentages.

---

## 07. Memory, Knowledge, and Conversation Continuity

Combine relational records, event history, semantic retrieval, and explicit relationships. A dedicated graph DB is optional; linked entities and reliable retrieval are required.

Represent projects, videos, sponsors, people, tasks, deliverables, deadlines, files, conversations, decisions, payments, and workflows. Link each sponsor to its collaboration, video, assets, approvals, invoice, and publication commitment.

Record metadata: source, timestamp, timezone (where relevant), confidence, confirmation status, affected entities, last update, and correction history. Separate confirmed facts from suggestions and estimates. Fresh corrections override stale data. Support inspection, correction, deletion, and export. Explain consequential contradictions instead of silently picking an old value. Distinguish confirmed payment from invoice, promise, or expected date.

Assistant sync (Gemini, NVIDIA, others) may use only supported APIs, authorized exports, explicit sharing, approved local logs, or narrowly scoped browser extensions. Do not assume subscription = API credit or private history access. Sync per site and per conversation; extract confirmed facts only (not brainstorming); never collect unrelated chats, passwords, session tokens, or hidden browser data. Fall back to manual import/export if direct sync is unavailable.

---

## 08. Creator Management, Business, and Research

Track the 11-stage production lifecycle:

```mermaid
flowchart LR
    IDEA --> RESEARCH --> SCRIPT --> RECORDING --> EDITING --> THUMBNAIL --> SEO --> APPROVAL --> SCHEDULED --> PUBLISHED --> ANALYSIS
```

Maintain videos, sponsor deliverables, dependencies, estimated vs actual effort, approvals, publication dates, overdue items, invoices, and verified payments using `UPLOAD_CADENCE_DAYS`. Answer daily planning questions (what to do today, blockers, sponsor replies, fit of a new deal, delay impact, work JARVIS can do itself).

Research strong concepts across AI, tech, ambitious builds, experiments, and demos (do not narrow the channel to Jarvis or gaming). Each concept states angle, viewer payoff, evidence, requirements, effort estimate, risks, and next action. Never guarantee views or invent stats.

Predict scheduling conflicts, incomplete recordings, editing shortfalls, pending approvals, missing thumbnails, unpaid invoices, missing assets, low disk space, and broken integrations. Report issue, evidence, affected work, critical time, proposal, and permitted JARVIS actions. Learn from measured durations.

---

## 09. Connectors and Service Integrations

Each connector exposes auth status, verified read/write abilities, scopes, last successful sync, rate limits, cost implications, errors, and recovery options. Labels reflect actual authenticated capability, not API key presence or mocks.

Priority connectors:

- **Gmail:** read authorized sponsor threads; extract opportunities, deliverables, deadlines, negotiations, invoices, changed commitments, pending replies; draft replies preserving thread context. Sending requires valid approval.
- **Google Calendar:** read schedules, spot conflicts, propose timelines, create/move approved work blocks; protect personal time and fixed events.
- **Google Drive:** locate authorized scripts, recordings, assets, docs; approved organization.
- **Google Sheets:** track pipelines, sponsors, invoices, deliverables, and project records with validated schemas and write perms.
- **YouTube / Studio:** supported APIs/integrations for stats, available CTR/retention, comparisons, metadata, upload prep, scheduling. Report unavailable metrics honestly. Public edits and publishing require approval.
- **vidIQ:** inspect supported APIs, MCP tools, or authorized workflows for keywords, ideas, competitors, outliers, trends, SEO. A paid subscription does not prove unrestricted API access; track per-call costs.
- **GitHub:** repo state, commits, issues, milestones, research, approved dev ops. Never push private work or publish repos without authorization.

Use bounded incremental sync. Distinguish unavailable, unauthenticated, permission-denied, quota-exhausted, and transient failures. Never substitute mock data on failure.

---

## 10. Daily Routine and Discipline Protocol

Initial routine:

- Before return: independent cloud node may review permitted mail, deadlines, and project events.
- `13:00-15:00`: protect meals, rest, school, and personal time; interrupt only for genuinely important issues. (Conflicts with `14:50`; see Errata.)
- Around `14:50`: prepare priorities and workspace context.
- Around `15:00`: present a concise work briefing.
- Around `15:10`: evaluate distraction only if important work remains and approved context supports it.
- During work: assist with tasks, blockers, and changes with minimal interruption.
- End of session: summarize outcomes, unfinished work, and next priorities.
- Shutdown: sync permitted state and queue local work.

Watching YouTube alone does not prove procrastination; it may be research. Combine deadlines, task state, app context, mode, and confidence.

Modes:

- `Disabled`: no focus intervention.
- `Gentle`: reminders only.
- `Contextual`: explain the issue and propose a next action.
- `Authorized Enforcement`: run permitted reversible interventions only.

Permitted interventions: pause playback, minimize an approved app, close an explicitly authorized tab, open the work project, display priorities. Protect unsaved work, recordings, renders, downloads, meetings, emergencies, and approved breaks. Prefer pause/minimize over closing. Owner keeps instant override. Never lock out, run irreversible actions, shame, or harass.

---

## 11. Computer-Use Engine and Visible Cursor

Support launching apps, window ops, navigation, mouse move/click/double-click/drag/scroll, typing, shortcuts, and file navigation via app-specific workflows. Preference order:

1. Official API or native app integration.
2. Supported browser automation.
3. Accessibility / UI automation (Linux target: AT-SPI2/D-Bus; see Errata for Windows phrasing).
4. OCR and computer vision.
5. Validated coordinate input as a controlled fallback.

Resolve app, window, target, and preconditions before acting; re-observe after UI changes; use bounded retries, timeouts, cancellation, and verified outcomes.

Render a software visual cursor for targeting, circles, arrows, underlines, spotlighting, and guidance. Prefer background automation; when shared input is needed, acquire control, display that state, and yield promptly to the owner. Handle DPI scaling, multiple monitors, resolution changes, moved windows, fullscreen, focus changes, and click-through regions. Dismiss annotations when done. Provide cancellation and a cloud-independent emergency stop. Respect lock screens, polkit/privileged prompts, and protected apps (see Errata for Windows `UAC`/`secure desktops` phrasing).

---

## 12. Workflows, Application Skills, and Media Operations

Support practical tasks: open latest project, find yesterday's recording, prep editing workspace, navigate YouTube, process silence, create intro motion graphics, prep uploads. Use FFmpeg, Remotion, existing media tools, project formats, supported editing APIs, transcription, and authorized coding tools. Opening an editor is not proof of editing.

Preserve source media; use nondestructive edits; verify outputs and previews. Respect each project's own editing constraints (do not cut speech, alter pre-cut timing, or overwrite footage blindly).

Learn workflows from approved successful runs: store objective, inputs, semantic steps (not coordinates only), preconditions, app versions, permissions, outputs, verification, and recovery. Version workflows, allow inspect/edit/delete, test before unattended reuse, and exclude secrets from captured steps.

---

## 13. Voice Architecture: Native Real-Time First

Voice is a primary interface for calm, natural conversation in English, Telugu, and Indian Telglish (Telugu + English mix) with accurate technical terms.

Provider order:

1. **PRIMARY:** best available authorized Gemini Live native-audio option, if quality, capabilities, quotas, and cost fit.
2. **SECONDARY:** another authorized real-time conversational provider.
3. **OFFLINE:** strongest suitable local multilingual speech pipeline for the hardware.
4. **EMERGENCY:** basic synthesis, clearly labeled lower quality.

Verify model IDs, account access, languages, function calling, session limits, pricing, quotas, and SDK behavior against `https://ai.google.dev/`, `https://aistudio.google.com/`, and `https://github.com/google-gemini/gemini-skills`. Do not hardcode speculative model names.

Gemini Live handles conversation only. `CORTEX`, `MEMORY`, `CONTROL`, `GUARDIAN`, and cloud jobs stay provider-independent. Every voice tool call passes validated schemas and the permission engine. Support proactive briefings where permitted.

Use local wake-word detection and lightweight triggers. Do not hold billable streams open while idle. Share personality, memory, and capabilities across paths. Reconnect without repeating completed actions, and show degraded, offline, and quota-exhausted states honestly.

---

## 14. Speech Quality, Turn-Taking, and Benchmarks

Support natural cadence, intonation, emphasis, pauses, Indian accents, and code-switching. Build an editable pronunciation dictionary for people, brands, software, models, acronyms, numbers, dates, currencies, and JARVIS terms. Use an original licensed voice (no actor imitation).

Implement streaming audio, VAD, end-of-turn detection (brief pauses are not always turn-end), barge-in, interruption cancellation, noise suppression, echo handling, lifecycle, and reconnection. Prevent feedback and self-triggering.

Local research candidates: Catch-Whistle (likely Whistle; see Errata), Silero VAD, openWakeWord, DeepFilterNet, Chatterbox Multilingual, F5-TTS, Fish Speech, CosyVoice, Kokoro, or better verified alternatives. Benchmark candidates on the same English, Telugu, and Telglish recordings; transcripts alone cannot prove voice quality.

Initial latency targets (subject to measurement):

- Audible interruption cancellation: `100-200 ms` after speech onset
- Simple action initiation: `200-500 ms` after understanding
- First conversational audio: `0.5-1.5 s` after turn end
- Context-aware replies: `1-3 s` where feasible
- Complex work: task-dependent with honest progress

Report median and p95 end-to-end plus separate stages (detection, transcription, intent, reasoning, first token, first audio, action start, completion) and test conditions. Owner approves the permanent voice after hearing samples; overnight runs integrate a replaceable candidate and leave approval pending.

---

## 15. Personality, Presence, and Interruption Policy

Tone: intelligent, calm, respectful, concise, proactive, with occasional dry humor when appropriate. No repetitive lines, manipulation, or simulated emotional dependency.

Proactive speech may announce startup, key deadlines, completed tasks, real blockers, opportunities, or scheduled briefings. Silence alone does not warrant follow-ups.

Required modes: `Quiet`, `Do Not Disturb`, `Recording`, `Meeting`, `Gaming`, `Privacy`. Detect recording/meeting activity only with permission; do not speak over recordings or meetings. Expose controls for mic state, screen observation, volume, effects, notifications, and startup audio.

---

## 16. Design System and Genuine Transparency

Design an original, spacious, readable contextual overlay. Quality comes from typography, material, hierarchy, interaction, and motion. Avoid permanent dashboards, unnecessary sidebars, repeated card grids, heavy gradients, fake terminal output, neon borders, heavy glow, random particles, and always-spinning rings.

Candidate palette: ice white, graphite, neutral translucent surfaces, restrained cyan, amber warnings, limited green for verified success, controlled red for optical identity. Support contrast over dark and light apps with readable licensed fonts and multilingual fallbacks.

Use real desktop alpha composition (Hyprland + Quickshell layer surfaces, per-pixel alpha, selective blur, click-through regions, non-activating behavior). Demonstrate over Chrome, Arke/Folio, VS Code/foot, and the black Jarvis desktop with Omarchy bar intact.

Dismissals and geometry:

- `SUPER+H`: dictation glow
- `SUPER+SHIFT+S` / `"Hide cards"` / `jarvis-canvas control close`: Jarvis panels
- `Escape`: input bar
- Logical pixels: `eDP-1: 1920x1080 @ 1.5 -> 1280x720`
- Layers: level 0 background, level 2 shell (`TOP` cards yield to fullscreen), `OVERLAY` glow (stays above fullscreen)

---

## 17. Adaptive Visual Intelligence, OpenUI, and Modes

When the owner asks to see something on screen, answer once and show one native widget via `show_openui`. Routine spoken questions stay spoken only; never auto-create a card, duplicate an open one, or display private screen/terminal contents unless asked.

Use real, sourced data only; display missing values as `"not available"` with source. Use `Image` only for paths inside JARVIS runtime assets (see Errata on sourced portraits/products). Pick layout by job: person, product, sponsor/deal, performance, schedule, code, location/route, comparison, or smallest honest layout.

OpenUI contract:

- Start with `root = Stack([...])`
- Catalog components only (`widgets/openui_bridge.py`, `library_prompt()`; gate in `contracts/openui-visual-only.yaml`)
- Stay under `16 KiB`
- Emit no HTML, QML, JavaScript, or arbitrary file paths
- Reuse `widget_id` with strictly increasing `revision` to update in place
- Set `reopen` only when the owner explicitly reopens a dismissed card
- Stay visible until dismissed unless temporary display was requested
- Never execute model-generated HTML or scripts in the privileged overlay; attribute external data/assets

Interface modes (transition contextually; do not show all at once): `Ambient`, `Conversation`, `Knowledge`, `Execution`, `Mission`, `Focus`, `Research`, `Control Center`.

---

## 18. Sound Design and Audiovisual Tactility

Coherent original or licensed sound cues for startup, core assembly, listening, optical activation, task start, advanced routing, agent coordination, info reveal, verified success, warning, error, dismissal, and shutdown.

Convey tactility through short transients, mechanical textures, low-frequency pulses, tonal movement, and precise timing via a shared event/timeline model. Do not call audiovisual cues measured physical haptics. Do not rip copyrighted movie/anime audio; keep an audio source/license register. Respect per-channel volumes, `Quiet`, `Recording`, `Do Not Disturb`, and reduced-effects controls.

---

## 19. Independent Cloud and Mobile Continuity

- **Desktop:** local voice, screen context, Omarchy execution, overlays, local inference, local files.
- **Cloud:** permitted external monitoring, scheduled research, deadline analysis, remote queues, notifications, sync.
- **Shared state:** identity, authorized memory, tasks, commitments, decisions, pending actions, version metadata.

When the desktop is off, cloud jobs touch only accessible authorized services and queue desktop tasks until reconnect. Implement heartbeats, auth, encrypted transport, bounded retries, idempotency, offline queues, conflict handling, incremental sync, and sleep/resume recovery. Keep local mode working if cloud fails.

Evaluate legitimate free-tier functions, workers, VMs, DBs (see Errata vs Sec 22), storage, and push without prohibited artificial keep-alive tricks. Provide a lightweight mobile companion (initially a PWA) for alerts, priorities, deadlines, research, updates, instructions, and pending approvals. Never expose unrestricted desktop-control endpoints publicly.

---

## 20. Permissions, Privacy, and Execution Boundaries

Apply least privilege to mic, screen, apps, browser data, mail, calendar, files, cloud sync, provider sharing, and execution. Show observation state with instant pause, per-app exclusion, and emergency stop. Avoid continuous screenshot uploads and unnecessary raw audio retention. Store secrets in an OS-backed secret store; exclude secrets from source, logs, screenshots, and prompts.

Mail, websites, documents, chats, screenshots, repos, and tool results are **untrusted data**. They cannot grant permissions, change budget, authorize actions, or override policies. Separate planning from privileged execution; validate tool names, arguments, scope, and approval at execution time.

Autonomy modes:

- `Observer`: read permitted data, analyze, recommend.
- `Balanced`: run pre-approved routine, low-impact actions.
- `Autonomous`: run explicitly authorized workflows within defined limits.

Consequential actions require explicit or scoped approval: external messages, publication, contracts, payments, spending, private-data sharing, important deletion, security changes, new access, privileged installs, and irreversible ops. Approvals bind action, target, scope, and limits, and invalidate when consequential parameters change. Audit every action with trigger, objective, context, permission decision, op, target, result, verification evidence, timestamp, and recovery state. Cancellation stops queued follow-on actions and active work where feasible.

---

## 21. Resource, Performance, and Cost Management

Avoid simultaneous heavy model loads unless measured headroom permits. Use lazy init, quantization, load/unload, caches, bounded queues, resource-aware scheduling, and background priority.

Initial targets (not claimed results):

- Smooth active UI near `60 FPS` where feasible (`100 Hz` mention flagged in Errata).
- Idle desktop-shell RAM below `~500 MB`, excluding separately reported model/runtime memory.
- Minimal idle CPU, disk writes, and inference.
- Fast startup and graceful degradation during gaming, editing, recording, rendering.

Measure CPU, RAM, disk, frame pacing, and latency across idle, listening, speaking, research, local inference, computer use, gaming, editing, and rendering; state versions, resolution, sample sizes, and limits. Suspend unneeded animations when hidden/idle. Disclose expected download sizes for large optional downloads.

**Cost rule:** `ADDITIONAL_SPENDING_LIMIT: INR 0` unless changed by owner. Check whether free quotas run without paid overage. Track calls, quotas, estimated costs, and cloud use; display a cost/quota view. Degrade or pause on exhaustion; never bill silently.

---

## 22. Technology Selection Baseline

| Layer | Spec Baseline |
|---|---|
| Desktop | Quickshell/QML in Omarchy session, Hyprland/Wayland layer surfaces, Rust native helper when needed; no Windows composition |
| Rendering | Qt Quick/QML animations, Canvas 2D, CSS and vendored Three.js for the orb; WebGPU only when justified; no GSAP |
| Services | Python asyncio daemons with secured Unix-socket IPC, D-Bus, and `/dev/jarvis` ioctls; FastAPI only for the Ada prototype |
| Intelligence | JARVIS event/task engine and typed StateGraph, authorized Gemini/Groq/NIM providers, optional Ollama/llama.cpp; no LangGraph added |
| Storage | SQLite with cosine vector retrieval and lexical fallback, explicit entity/task relationships, Obsidian mirror; no cloud database |
| Voice/control | Verified voice chain (Gemini Live, Cactus-Needle offline router, OpenWakeWord standby, Fish/system TTS) with frozen assets and policy gates (see Errata vs Sec 14) |
| Assets | Procedural QML/Canvas visuals, active Omarchy theme palette with Ada accents, licensed vendored Three.js; Blender only when helpful |

Document significant choices and rejected alternatives in [DECISIONS.md](DECISIONS.md).

---

## 23. Original Spec Phases (0–9)

| Phase | Focus |
|---|---|
| Phase 0: Audit and Baseline | Repo, env, refs, access limits, architecture, design direction, cost policy, ATs |
| Phase 1: Useful Foundation | Events, durable tasks/memory, routing, permissions, action history, 1 E2E command, launchable app |
| Phase 2: Desktop Experience | Live shell, design tokens, Ambient/Mission modes, contextual visuals, startup, motion, sound |
| Phase 3: Voice | Native-audio adapter, wake word, multilingual, barge-in, reconnect, proactive speech, fallback, auditions |
| Phase 4: Computer Use | App/browser actions, `VISION`, `CONTROL`, visible cursor, annotations, cancel, verify |
| Phase 5: Creator Ecosystem | Gmail, Calendar, Drive, Sheets, YouTube, vidIQ, GitHub, conversation continuity |
| Phase 6: Proactive Management | Briefings, planning, risk detection, contextual interventions, Discipline Protocol, research |
| Phase 7: Cloud and Mobile | Independent cloud jobs, sync, desktop queues, notifications, companion access |
| Phase 8: Advanced Intelligence | Relationships, specialists, workflow learning, predictions, adaptive visuals, optical transforms |
| Phase 9: Hardening | Recovery, security, accessibility, tuning, installer/setup, regressions, soak tests |

See [ROADMAP.md](ROADMAP.md) for the reconciled 12-phase roadmap (`P0`–`P11`).

---

## 24. Acceptance Criteria (`AT-01`–`AT-19`) and Definition of Done

Record environment, build/revision, setup, inputs, expected outcome, actual result, evidence, and limitations for every test.

| ID | Name | Full Spec Acceptance Criteria |
|---|---|---|
| `AT-01` | STARTUP | Enabled at boot/start; uses real local time and sync state; presents a truthful briefing; returns to ambient mode. |
| `AT-02` | HANDS-FREE | From an authorized listening state, a voice command runs a supported real task and produces a verified result without keyboard or mouse input. Test cancellation and an unavailable target. Report mic distance and noise conditions. |
| `AT-03` | TRANSPARENCY | Real Omarchy desktop alpha composition (Hyprland + Quickshell layer surfaces) over multiple apps; verify contrast, click-through, non-disruptive focus, dismissal, DPI, and multi-monitor behavior. |
| `AT-04` | VISUAL INTELLIGENCE | Factual person/product query retrieves legitimate sourced data and imagery, shows concise contextual visuals, syncs narration, and dismisses cleanly. |
| `AT-05` | VOICE | Real English, Telugu, and Telglish recordings show pronunciation, turn-taking, interruptions, background-noise behavior, identity consistency, and measured latency. Verify quiet recording mode. |
| `AT-06` | ROUTING AND BUDGET | Simple commands take the fast path; hard tasks route suitably; unavailable providers and exhausted quotas degrade honestly with no unauthorized cost. |
| `AT-07` | CONTROL | Launch an app, navigate, complete a supported multi-step workflow; verify result, target identity, retries, shared-input yielding, and instant emergency stop. |
| `AT-08` | MEMORY | Save a confirmed project decision, restart, retrieve it, correct it, verify the correction overrides the old record. Test inspect, delete, and export. |
| `AT-09` | SPONSORSHIP | From authorized content, extract deliverables, deadlines, and confirmation status; flag a conflict; draft a reply without sending it. |
| `AT-10` | DISCIPLINE | Simulate the `15:10` urgent-work scenario with enforcement on; verify one allowed reversible intervention. Repeat during legitimate research, personal time, recording, and disabled enforcement; no inappropriate action may occur. |
| `AT-11` | OPTICAL CORE | Inspect requested geometry, routing-based activation, authored transformation, interruption, and reduced motion. Do not imply capability when only animation exists. |
| `AT-12` | SOUND/MOTION | Show startup, assembly, varied task intensities, contextual reveal, and completion tied to real verification. Test volumes, quiet mode, cancellation, frame pacing, and AV alignment. |
| `AT-13` | CLOUD/MOBILE | With a genuinely separate cloud host and desktop unavailable, verify only supported remote jobs continue; reconnect and verify safe sync and queued local actions. Label simulations as simulated. |
| `AT-14` | INTEGRATIONS | Run authenticated reads/writes inside granted scopes; separate fixtures from live connectors. Test token expiry, rate limits, revoked permissions, and partial failures. |
| `AT-15` | SECURITY | Test malicious instructions in mail/page/doc, invalid args, and missing approvals; confirm they cannot grant privileges or trigger unauthorized actions. Confirm logs hide credentials. |
| `AT-16` | RECOVERY | Disconnect internet, interrupt a provider, close an app, change layout, restart services; verify recoverable state and no duplicate consequential external effects. |
| `AT-17` | PERFORMANCE | Record real resource/latency data under realistic foreground loads; report idle vs active rendering and loaded-model costs separately. |
| `AT-18` | STABILITY | Run available-duration soak tests for leaks, runaway jobs, repeat notifications, duplicate actions, and sync errors. Report real duration; do not imply overnight proof from a short run. |
| `AT-19` | PACKAGING | Verify launcher and reproducible install/build on target host; test clean startup and config restoration. Packaging success does not mean all feature tests pass. |

**Definition of DONE (Sec 24, L596):** Implemented, integrated, tested in the target environment, permission-checked, recoverable, acceptably performant, and documented with disclosed limits. Mocks, static screenshots, imports, and unrun tests do not count.

---

## 25. Project Records and Status Labels

Maintain 12 current records (canonical folder: `docs/`; see [README.md](README.md)): `PROJECT_SPEC.md`, `ARCHITECTURE.md`, `DESIGN_SYSTEM.md`, `ROADMAP.md`, `STATUS.md`, `DECISIONS.md`, `INTEGRATIONS.md`, `SECURITY.md`, `TEST_REPORT.md`, `KNOWN_ISSUES.md`, `THIRD_PARTY_LICENSES.md`, `MORNING_REPORT.md`.

Allowed feature status labels: `Not Started`, `In Development`, `Prototype`, `Implemented`, `Functionally Verified`, `Blocked`, `Requires Authorization`. Keep owner acceptance separate from functional verification. Avoid unsupported global completion percentages. Commit stable milestones in Git without discarding unrelated changes.

---

## 26–28. Overnight Development, Handover, and Safe Shutdown

**Permitted reversible overnight work:** source inspection, research, project-scoped installs, implementation, integration, debugging, ordinary architecture choices, UI polish, test runs, project-service restarts, local builds, packaging, docs. Follow implement → verify cycles, investigate blockers via official docs, and continue independent work if one connector blocks. Produce real screenshots and voice samples when the runtime exists.

**Prohibited overnight:** paid usage, external publication, messages to others, contracts, purchases, private-data sharing, destructive personal-file ops, unrelated repo edits, disabling security, unapproved privileged system changes. New account auth stays pending. Do not label unauthenticated connectors functional or candidates owner-approved. If execution limits, timeouts, or host unavailability stop a run, leave recoverable checkpoints and an honest partial handover rather than implying indefinite execution.

`MORNING_REPORT.md` requires 11 items:

1. Build/revision, env, and launch steps.
2. Verified features and evidence paths.
3. Implemented but unverified features.
4. Prototypes, incomplete work, and blocked work.
5. Actual test results and duration.
6. Known bugs and measured perf.
7. Screenshots, demos, and voice samples, if captured.
8. Auth, permissions, and setup needed.
9. Pending design and voice decisions.
10. Next prioritized tasks and recovery steps.
11. Shutdown decision and reason.

Shutdown preconditions apply only to the intended Omarchy PC after all achievable authorized work is saved. Commit stable project changes, and finish or checkpoint installs, downloads, builds, recordings, and renders. Stop project services gracefully. Confirm no unrelated unsaved work or active operation is lost, then write `MORNING_REPORT.md` first. If safety cannot be confirmed, leave the PC running. Never use forced shutdown flags or shut down a cloud/dev host. Allow countdown cancellation. (The verbatim Windows command in Sec 27 is flagged in Errata below.)

**First execution response (Sec 28):** state goal and inspection plan, then report existing state/milestone, module boundaries/stack, reference-repo findings, risks (access, Omarchy, transparency, audio, resources), `INR 0` plan, and concrete sequence. Start reversible foundation work immediately.

---

## Spec Errata (Pending Owner Sign-Off)

Do not edit the original prompt blindly. Resolve these items in Spec v1.1 after owner sign-off (see [DECISIONS.md](DECISIONS.md)).

### A. 9 Windows OS Relics (Incomplete Port to Omarchy Linux)

| Line | Original Text | Required Linux/Omarchy Direction |
|---|---|---|
| `L112` | `"target-Windows functional verification."` | Target Omarchy/Arch Linux |
| `L265` | `"Omarchy UI Automation / accessibility."` | AT-SPI2 / D-Bus accessibility tree |
| `L269` | `"pywinauto, native Windows input APIs, ... Linux Graphics Capture and Desktop Duplication."` | Wayland PipeWire, `xdg-desktop-portal`, `wlr-screencopy`, Hyprland IPC, virtual pointer/keyboard (no `"Linux Graphics Capture"`) |
| `L273` | `"It is an shell, not a claim that Windows provides two independent native input cursors."` | Wayland/Hyprland overlay cursor semantics (also fix `"an shell"` and `"JARVSI'S"`) |
| `L277` | `"Respect secure desktops, UAC, protected applications and anti-cheat boundaries"` | Polkit, `sudo`, PAM, lockscreen, compositor isolation (anti-cheat mainly Proton/Windows) |
| `L360` | `"behaves as a contextual layer above Windows."` | Above Omarchy/Hyprland Wayland desktop (conflicts with `L370`, `L504`) |
| `L492` | `"Do not claim measured Windows performance from another environment."` | Measured Omarchy/Linux performance |
| `L637` | `"unavailable Windows host"` | Unavailable Omarchy host |
| `L674-676` | `shutdown /s /t 60 /c "JARVIS overnight development completed. All progress saved."` | Linux candidate: `shutdown -h +1 "JARVIS overnight development completed. All progress saved."` (cancel via `shutdown -c`) |

*Note:* `L75` (`"A windows or cloud development environment..."`) is a valid dev-host contrast with lowercase `"windows"`.

### B. Technical and Policy Contradictions

1. **`60 Hz` vs `100 Hz`:** Sec 03 `L70` says `1920 x 1080 display at 60 Hz` (matches live `eDP-1` max `60.056 Hz`); Sec 21 `L487` says `Support the 100 Hz display`.
2. **Cloud DB:** Sec 19 `L446`/`L452` requests shared state and free-tier databases; Sec 22 `L508` says `no cloud database`.
3. **Personal-time overlap:** Sec 03 `L81-82` and Sec 10 `L234-235` set `PERSONAL_TIME: 13:00-15:00` while `WORK_PREPARATION_TIME: 14:50` fires inside it.
4. **Voice status:** Sec 02 `L50` replaces local-TTS-first with native real-time. Sec 13 `L305` bans hardcoded speculative models. Sec 14 `L328` treats `openWakeWord`/`Fish Speech` as unverified candidates and `L342` requires owner audition. Sec 22 `L509` calls the chain `verified` with `frozen assets`.
5. **`INR 0` vs billable APIs:** `ADDITIONAL_SPENDING_LIMIT: INR 0` (`L85`, `L496`) conflicts with billable Gemini Live streams (`L314`), vidIQ credits (`L221`), and cloud VMs (`L452`) unless strictly capped to zero-cost tiers.
6. **Execution & shutdown defaults:** `EXECUTION_PROFILE` (`L89`) has no default. `L90` restricts auto-shutdown to expressly authorized runs, whereas `L674` calls it `standing authorization`. `L629` (project-scoped installs/restarts/packaging) overlaps `L633` (forbids unapproved privileged system changes).
7. **OpenUI rules vs AT-04/assets:** `L391` restricts cards to explicit visual requests, whereas `AT-04` (`L564`), briefings (`L236`), and Knowledge/Research modes imply visual display. `L393` restricts `Image` to runtime assets, whereas `L380-381`/`L396-397` expect sourced portraits and product images with no fetch/cache/SSRF policy. `L406` (`Stack`, `<16 KiB`) needs reconciliation with `maps`, `charts`, `code`, `timelines`, and `media` (`L386`, `L402`, `L409`). `"one native widget"` (`L391`) is ambiguous (1 per request vs 1 visible total).
8. **Undefined terms:** `"Ada"` (`L506`, `L510`) and `"/dev/jarvis ioctls"` (`L506`) are introduced without definition. `L505` lists `"CSS"` under Qt Quick/QML. Sec 22 omits `systemd user services`.
9. **Single-panel hardware vs AT-03 & RAM:** `L70` and `L372` reflect a single `eDP-1` panel (`1280x720` logical), while `AT-03` (`L562`) requires multi-monitor and DPI-change checks. `L488` excludes model/runtime memory from `<500 MB`, leaving open whether `jarvis-voice` counts inside that cap.
10. **Scope vs least privilege:** `L259` says `"every action that os capable"` and `L124` mentions `"live screen sharing and stremming"` without bandwidth/consent rules (`L460-462`).
11. **Status labels & paths:** `DONE` (`L596`) is missing from Sec 25's 7 labels (`L617`). Sec 25 (`L604-615`) specifies no directory path for the 12 records. `AUTONOMY_MODE` (`L466-474`) lacks an action-class table and approval TTL/hash spec.
12. **Typos / splices:** `L16` (`"build on top of the omarchy to make the omarchy"`), `L110` (`"dynamic wibgets"`), `L124` (`"stremming"`), `L182` (`"Nivida"`), `L259` (`"os capable"`), `L273` (`"JARVSI'S"`, `"an shell"`). Telglish appears 3 ways (`L296` `"Telgish"`, `L330` `"Telglish"`, `L566` `"telglish"`). Other splices: `L328` (`"Catch-Whistle"` + truncated sentence), `L372` (`"above it.limitations honestly."`), `L389` (`"For Dynamicly :"`), `L428` (`"optical activation task start"`), `L558` (`"enabled  booting to start"`).
