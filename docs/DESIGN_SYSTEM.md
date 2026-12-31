# JARVIS-OS Design System

- **Snapshot:** 2026-12-27, HEAD `7ba9deee`
- **Status:** Prototype / fragmented across active QML shell, Ada web prototype, and spec candidates. See [DECISIONS.md](DECISIONS.md) for pending palette and OpenUI sign-offs.

---

## 1. UI Principles

From [PROJECT_SPEC.md](PROJECT_SPEC.md) Sections 02 and 16:

- Useful, restrained, readable overlays. No permanent dashboard or unnecessary sidebar.
- No repeated card grids, heavy gradients, fake terminal output, decorative numbers, neon borders, heavy glow, random particles, or always-spinning rings.
- Quality comes from typography, material, hierarchy, interaction, and motion.
- Add text only when it informs, guides, or enables action.
- Cinematic effects stay brief, contextual, and proportional to real work.

---

## 2. Palette status (3 competing sources and drift)

| Source | Tokens / Values | Active? |
|---|---|---|
| **Active Omarchy theme** (`shell/island/Island.qml:99-127`) | Reads `Color.currentThemePath + "/colors.toml"` dynamically (`surface`, `fg`, `fgDim`, `accentColor`, `urgentColor`, `greenColor` = `themeColors.color2`, `orangeColor` = `themeColors.color3`, `outline`, `surfaceTop`, `surfaceBottom`, `rim`). | Used by `Island.qml` only. Note: `/home/gopi/.config/omarchy/current/theme/` was absent during the 2026-12-27 probe. |
| **Ada prototype accents** (`shell/ada/frontend/{style,constellation}.css`) | Background `#020809`, text `#d7f5ef`, panel fills `#052023ed` / `#252219f0` / `#20162bef` / `#062a2cf0`, state accents `#8de6c8` (connected), `#e6a293` (disconnected), `#8dbbb6` (closed), `#c4eee5` (status), `#e4cd9c` (thinking), `#efc28b` (muted), `#c7ad7c` (pill), border `#4fd9cf25`, pill bg `#061315cc`. CSS vars `--cyan`, `--amber`, `--violet`. | Unwired Pi-era web prototype (`shell/ada/`). |
| **Spec Sec 16 candidates** | Ice white, graphite, neutral translucent surfaces, restrained cyan, amber warnings, limited green verified success, controlled red optical identity. | Candidate guidance only. No hex values locked in spec. |
| **Hardcoded shell drift** | `#06151e`, `#59ede3`, `#00e5ff`, `#ff4da6`. `jarvis.controls` opaque `#06151e`. | Hardcoded in `VoiceOrb`, `Widgets`, `WidgetCard`, `Briefing`, `Telemetry`, `OrbitOverlay`, and `AuraFieldOrbit`. Breaks live Omarchy theming and transparency. |

---

## 3. Typography and multilingual fallbacks

- Referenced font families: `Inter`, `JetBrainsMono Nerd Font`, `iA Writer Quattro V` (and `DejaVu Sans`, `system-ui` in Ada CSS). None have verified license records yet (flagged in [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)).
- **Telugu fallback gap:** `Noto Sans Telugu`, `Noto Sans Telugu UI`, and `Noto Serif Telugu` exist on the host under `/usr/share/fonts/noto/`, but neither `shell/` nor `widgets/` declares a Telugu fallback font. Telugu and Telglish cards risk missing glyphs or mismatched fallback metrics until configured.
- Support contrast against both dark and light applications (untested across live apps).

---

## 4. Layer stack, geometry, and keybind dismissals

Target display: `eDP-1` `1920x1080@60.056Hz`, scale `1.5` → **`1280x720` logical pixels** (no VRR/HDR, single panel only, `availableModes: [60.06Hz, 40.04Hz]`).

### Layer stack (spec vs live `hyprctl layers`)

```mermaid
flowchart TB
    L3["L3 Overlay: Dictation & Voice Glow (Target — Currently Empty)"]
    L2["L2 Top: bar (26 px), dock, widgets, island, jarvis.voice (Currently Here)"]
    App["App Windows: Chrome, Arke/Folio, VS Code, foot"]
    L0["L0 Background: omarchy-background (1280x720 logical)"]
    L3 --> L2 --> App --> L0
```

| Layer | Spec Target (Sec 16) | Live Reality (2026-12-27) | Gap |
|---|---|---|---|
| **L0 (background)** | Background | `omarchy-background` (`1280x720`) | Match |
| **L2 (top)** | Shell chrome. `TOP` cards yield to fullscreen | `omarchy-bar` (`0,0`, `1280x26`), `omarchy-dock` (`0,513`, `1280x207`), `jarvis.widgets` (`1280x720`), `omarchy-dynamic-island` (`1280x400`), `jarvis.voice` (`1280x720`) | `VoiceOrb.qml:13` sets `compact ? WlrLayer.Top : WlrLayer.Bottom`, so `jarvis.voice` sits on L2, not L3. Repo `shell/island/Island.qml:1478-1479` (`jarvis-dynamic-island`, `Overlay`) drifts from deployed `omarchy-dynamic-island` (`L2`). No fullscreen yield. `reserved_area` top `32` vs bar height `26` (6 px gap). |
| **L3 (overlay)** | Dictation/voice glow stays above fullscreen | **Empty** | Fullscreen windows would cover `jarvis.voice`. |

Additional surface defects: there is no selective backdrop blur. `OrbitOverlay` lacks a click-through mask and duplicates on all screens. `jarvis.controls` is opaque (`#06151e`). `jarvis-canvas` exists as an IPC target (`widgets/Widgets.qml:29`, `omarchy-shell jarvis-canvas control close`), not a standalone binary. `VisionPip.qml` uses legacy `~/.local/state/omarchy-ai/` paths. Multi-monitor, DPI change, and fullscreen checks stay unverified because no 2nd monitor is attached.

### Keybind dismissals (spec vs live host vs repo)

| Action | Spec (Sec 16) | Live `~/.config/hypr/bindings.lua` / `shell.json` | Repo Status |
|---|---|---|---|
| Dictation glow | `SUPER+H` | `SUPER+H` → `whistle-dictate` | `control/omarchy_skill.py:21-22` reserves `SUPER+H` for `linux-voice`. No dictation glow surface |
| Toggle/hide Jarvis panels | `SUPER+SHIFT+S` / `"Hide cards"` / `jarvis-canvas control close` | `SUPER+SHIFT+S` → `jarvis toggle`, `SUPER+ALT+O` → `jarvis enable`, `SUPER+ALT+I` → `omarchy-dynamic-island` | `SUPER+SHIFT+S` not bound in repo. `jarvis-canvas` IPC target exists (`widgets/Widgets.qml:29`). `"Hide cards"` button exists |
| Dismiss input bar | `Escape` | Handled inside widgets/island (`widgets/Widgets.qml:119`, `Island.qml:1490`, `GeneratedView.qml:69`) | Present |
| Legacy CLI | — | Old backups reference `oma toggle` | `oma` CLI missing |

---

## 5. Eight interface modes

```mermaid
stateDiagram-v2
    [*] --> Ambient
    Ambient --> Conversation: "Wake / speech"
    Conversation --> Knowledge: "Factual card (show_openui)"
    Conversation --> Execution: "UI / OS workflow"
    Conversation --> Mission: "Briefing / timeline"
    Mission --> Focus: "Active work session"
    Conversation --> Research: "Concept discovery"
    Ambient --> ControlCenter: "Settings / quota / audit"
    Knowledge --> Ambient: "Dismiss"
    Execution --> Ambient: "Verified / stop"
    Mission --> Ambient: "Dismiss"
    Focus --> Ambient: "End session"
    Research --> Ambient: "Dismiss"
    ControlCenter --> Ambient: "Close"
```

| Mode | Spec Purpose (Sec 17) | Repo Status | Notes |
|---|---|---|---|
| `Ambient` | Small indicator, minimal render/info | Prototype (partial) | `shell/VoiceOrb.qml` |
| `Conversation` | Listening/speaking state + relevant context | Prototype (partial) | `JarvisCompact` / `JarvisHud` |
| `Knowledge` | Imagery, concise facts, explanation | Not Started | No dedicated mode |
| `Execution` | AI cursor, annotations, minimal status | Not Started | Real OS cursor moves via `hyprctl`. No overlay AI cursor |
| `Mission` | Greeting, date, priorities, deadlines, issues | Prototype | `Briefing.qml` + `Telemetry.qml`. No commitments, sponsors, or deadlines |
| `Focus` | Current work + authorized interventions | Prototype | 25 m timer only. No Discipline enforcement |
| `Research` | Concepts, evidence, opportunities | Not Started | No dedicated mode |
| `Control Center` | Permissions, connections, history, settings, resources | Prototype | System/Audio/Media/Devices only. Lacks permissions, connections, history, cost, and settings |

---

## 6. OpenUI visual-only contract

Defined by [PROJECT_SPEC.md](PROJECT_SPEC.md) Sec 17, `widgets/openui_bridge.py` (`library_prompt()`), and `contracts/openui-visual-only.yaml`.

Contract rules:

- Show a widget via `show_openui` only when the owner asks to see something on screen; routine spoken answers stay spoken only.
- One compact OpenUI Lang program starting with `root = Stack([...])`.
- Catalog components only: **26 aliases** in `openui_bridge.COMPONENT_TO_KIND` mapping to **14** validated `view_schema.NODE_FIELDS` nodes (`button`, `canvas`, `choice`, `column`, `divider`, `entry`, `heading`, `input`, `metric`, `row`, `select`, `slider`, `text`, `toggle`).
- Size limit: `<16 KiB` (`16_000` bytes).
- Security: no HTML, QML, JavaScript, or arbitrary file paths. Render text via `Text.PlainText` (`WidgetCard.qml:81,95`).
- Identity & updates: reuse `widget_id` with strictly increasing `revision`; set `reopen` only on explicit owner reopen of a dismissed card.
- Images: `Image` paths must stay inside JARVIS runtime assets (`_allowed_asset_dirs()` in `widgets/openui_bridge.py:60-66`).

### Verified OpenUI defects (2026-12-27)

1. `skills/domains/widgets.py:60` hardcodes `reopen=True` and drops `revision`, resurrecting dismissed cards.
2. `voice/daemon.py:2497` also hardcodes `reopen: True` on `voice_automatic_result`.
3. `openui_bridge.py:425-428` rejects `Image` inside `Stack` (`view_schema.NODE_FIELDS` lacks an `image` node), blocking Sec 17 person/product cards.
4. `widgets/store.py:218-235` allows any local absolute image path via `show_widget(kind="image")`, bypassing `_check_image_path`.
5. `16_000`-byte cap lives only in `skills/domains/widgets.py:55`, not in `openui_bridge.py`; `store.py:37` permits `48000` bytes.
6. No explicit HTML/QML/JS rejection detector (structural parser + prompt wording only).
7. `widget_id` defaults to `"openui_root"`, risking silent overwrites.
8. `Island.qml:186-250,1255-1335` retains IPC `demo` mock data; `widgets/inspector/viewer.html:76` loads external Google CDN `model-viewer.min.js`; `widgets/three_compiler.py:13` references `/tmp/three-live/bin/three-live-cli.js`.

0 live OpenUI trials are recorded (`AT-04` unverified).

---

## 7. Optical Core and render load

- **Unwired Three.js orb (`shell/ada/frontend/`):** vendored Three.js r170 (MIT) renders 156,000 particles (`64k+42k+34k+16k`) with `EffectComposer`, `UnrealBloomPass`, and `OutputPass` (`voice-core.js:38,87-92`, `powerPreference: 'high-performance'`, Pi-era prototype targeting 30 fps in `orb.js:102`). **Do not mount** on the `i5-1235U` / Iris Xe / `7.4 GiB` laptop without replacing or heavily cutting particle/post-process load.
- **Active Canvas 2D:** `shell/Resonator.qml` and `shell/orbit/AuraFieldOrbit.qml` (3×112-point paths + 2 radial gradients every `16 ms`, or `80 ms` in reduced mode).
- **Subprocess polling storms (audio-jitter & CPU risk):**
  - `OrbitOverlay.qml:31-52`: spawns `sh -c cat` every `200 ms` (5 forks/s).
  - `AgentBridge.qml:32-42,61-65`: spawns `cat state.json` every `1.5 s` (flashes offline). Line 112 curls `wttr.in`.
  - `VisionPip.qml:99-120`: spawns `python3 -c` repeatedly.
  - `VoiceOrb.qml:79-85`: calls `Hyprland.refreshToplevels()` every `500 ms`.
- `MultiEffect` blur (`blurMax: 40` at `Island.qml:1622`) adds compositor cost on Iris Xe.

---

## 8. Motion and sound design

- **Motion tokens (`shell/style/Style.qml`):** `easeOut: [0.23, 1.0, 0.32, 1.0, 1.0, 1.0]`, duration capped at `300 ms` (`duration(ms)` returns `0` when `reduceMotion` is true).
- **Sound cues required (Sec 18):** startup, core assembly, listening, optical activation, task start, advanced routing, agent coordination, info reveal, verified success, warning, error, dismissal, shutdown. Feedback is audiovisual tactility only. Never describe it as physical haptics.
- **Current sound reality:** `bin/voice-toggle` plays `wake.wav` and `standby.wav`; only `complete.wav` and `notice.wav` in `voice/assets/sounds/` are unreferenced. `voice/daemon.py:64-73` generates an inline sine wake chime at `48 kHz` into `pw-play --rate 24000` (plays half-pitch), and `Clocks.qml:102-103` plays `alarm-clock-elapsed.oga`. `FillerConfig` (`voice/config.py:124-130`) points to missing `~/.local/share/jarvis/audio/fillers/humm_thoughtful.pcm`. No shared AV timeline, alignment checks, or complete audio license register exist.

---

## 9. Accessibility and reduced-motion gaps

- `Style.qml:7` hardcodes `reduceMotion: false` (never wired to an OS or owner preference).
- `Resonator.qml` and `OrbitOverlay` ignore `reducedMotion`; `AuraFieldOrbit.qml` still repaints every `80 ms` in reduced mode.
- No `Quiet`, `Do Not Disturb`, `Recording`, `Meeting`, `Gaming`, or `Privacy` audio/visual suppression wired to `Notifications.qml` DND or recording detection.
- No verified contrast audit over Chrome, Arke/Folio, VS Code/foot, or the black Jarvis desktop.
- No keyboard focus-order, text-scaling, or screen-reader audit.

---

## 10. Reference patterns to adapt from ITACHI (MIT, pattern-only)

Do not copy ITACHI's Windows/.NET code, name, or eye design (excluded per ITACHI `NOTICE.md`). Adapt these exact patterns from `.jarvis-references/ITACHI` into JARVIS-OS's Quickshell/QML stack:

| Source file in ITACHI | Exact pattern to borrow | JARVIS-OS target |
|---|---|---|
| `src/Itachi.Service/Explain.cs` | **Progressive "words first, visuals second" explainer card** — opens a tabbed card immediately with text facts while images load asynchronously into a bounded LRU cache (20 topics), redrawing only if the same topic is still open. | `widgets/view_schema.py`, `shell/GeneratedView.qml`, `shell/Widgets.qml` |
| `src/Itachi.Service/Explain.cs` | **Voice-synced highlight pointer** — broadcasts `(tab, card)` (`guide.at`) while speaking so the UI highlights the exact card being explained, and clears it (`guide.rest`) when speech pauses or ends. | `voice/ipc.py`, `shell/island/`, `shell/GeneratedView.qml` |
| `src/Itachi.Service/Explain.cs` | **Multilingual voice tab navigation** — `"next tab"`, `"previous tab"`, `"continue"`, and jump-to-tab-by-name intents (adapt English/Hindi/Hinglish → English/Telugu/Telglish). | `control/nlu.py`, `voice/local_speech.py` |
| `src/Itachi.Spatial/Panel.cs` | **Lightweight shared widget shell + `Touches` hit-test list** — single minimal frame (`Head`, `Close`, `Button`, `Line`, `Arc`, `Dot`, `Brackets`) with hit-testing decoupled from rendering so each widget keeps its own layout. | `shell/WidgetCard.qml`, `shell/Widgets.qml` |
| `src/Itachi.Spatial/Panel.cs` | **Adaptive edge contrast (`Edge()`) & explicit `"Demo data"` badge** — deepens accent colors over bright desktop backgrounds for legibility, and labels mock/sample widgets visibly. | `shell/StateColors.js`, `shell/style/Style.qml`, `shell/WidgetCard.qml` |
| `src/Itachi.Core/Store/Memory.cs` | **Correction lineage** — tracks how individual facts/memories are updated or superseded with origin and rationale. | `memory/knowledge.py`, `memory/lifecycle.py` |

---

## 11. Reference patterns to adapt from Roamies (AGPL-3.0 — ideas/architecture only)

Do **not** copy any Roamies code or assets into JARVIS-OS (`AGPL-3.0`). Re-implement these architectural patterns cleanly in Quickshell/QML:

| Source file in Roamies | Exact pattern to adapt | JARVIS-OS target |
|---|---|---|
| `showcase/tauri/src-tauri/src/bin/roamies-overlay.rs` | **Click-through Layer-Shell input regions** — on Hyprland, layer surfaces (`Overlay`, `exclusive_zone = -1`, `KeyboardMode::None`) honor input regions so only active cards capture clicks while the rest passes through. | `shell/orbit/OrbitOverlay.qml`, `shell/island/Island.qml` |
| `showcase/tauri/src-tauri/src/bin/roamies-overlay.rs` | **Multi-monitor safe-area coordinate mapping (`Layout`)** — normalizes global pointer/work-area coordinates into the layer surface's local origin while respecting bar/dock safe insets. | `shell/ActionPointer.qml`, `shell/orbit/OrbitOverlay.qml` |
| `showcase/roamies/agent-cards.js` | **Live Step-Trail Card** — displays multi-step requests updating live (`now` pulsing ring, `ok` checkmark + strikethrough, `bad` X + `why` failure line, `X of N` counter, auto-dismiss `4.5s` after `final: true`). | `shell/island/`, `shell/WidgetCard.qml` |
| `showcase/roamies/agent-cards.js` | **Collision-aware card placement** — flips left/right/above/below around both the assistant orb and any active bubble, clamped inside safe insets. | `shell/ActionPointer.qml`, `shell/WidgetCard.qml` |
| `showcase/roamies/agent-cards.js`, `sfx.js` | **State-bound audio & reduced-motion cues** — subtle transition cues (`page`, `tick`, `error`, `poof`); skips unfold/pulse animations when reduced motion is enabled. | `shell/style/Style.qml`, `voice/assets/sounds/` |
| `README.md` | **Placement modes, region walkthroughs, routines & token drawer** — toggle between beside-cursor and top-capsule placement; `"Ask about an area"` sequential Wayland walkthroughs; pin/expandable cards (charts, timelines, quizzes with retry-missed); scheduled routines (pause/run-now/last-run) + collapsible token-usage summary. | `shell/island/Island.qml`, `shell/Widgets.qml`, `memory/proactive/` |

---

## 12. Reference patterns to adapt from Jarvis-I (AGPL-3.0 — ideas/architecture only)

Do **not** copy any Jarvis-I code or assets into JARVIS-OS (`AGPL-3.0`; macOS/Windows only). Re-implement these patterns cleanly in Python/QML:

| Source file in Jarvis-I | Exact pattern to adapt | JARVIS-OS target |
|---|---|---|
| `README.md` | **Four explicit control modes + mouse-yield safety** — `Guide` (point/draw only), `Dry run` (mark without clicking), `Background` (default; pointer stays put), `Drive` (real pointer; moving mouse pauses immediately), plus double-tap `Esc` global stop. | `control/execution_policy.py`, `shell/ExecutionAirlock.qml`, `voice/daemon.py` |
| `README.md` | **Fixed-rule safety gate + re-observe loop** — deterministic local rules classify each UI step (`allow`/`ask`/`refuse`), re-check right before execution, and capture a fresh frame before planning the next step. | `control/guardian.py`, `control/execution_policy.py` |
| `README.md` | **Interactive step/slider explainer cards** — one-off visual simulation card with a step slider for `"how does X work?"` questions. | `widgets/view_schema.py`, `shell/GeneratedView.qml` |
| `agent/src/memory/store.mjs` | **Serialized atomic writes + `.bak` / `.corrupt-<ts>` recovery** — per-file write queue (`temp → fsync → rename`, `0600`), `flushWrites()` on shutdown, rename unreadable files aside to `.corrupt-<ts>` and fall back to `.bak`. | `memory/store.py`, `memory/lifecycle.py` |
| `agent/src/memory/store.mjs` | **Folded-turn local archive (`archiveFolded`)** — append raw turns to `<session>.folded.jsonl` (`0600`) when summarizing/compacting so compaction never permanently loses detail. | `memory/session.py`, `department_agents/memory/agents/a5_day_rollover_compactor.py` |
| `agent/src/memory/store.mjs` | **Ephemeral screenshots with honesty marker (`forDisk`/`stripImages`)** — keep screenshots in memory for the current turn only; replace on save with a marker reminding the resumed model to look again before describing or pointing. | `memory/session.py`, `voice/daemon.py` |

---

## 13. Patterns recorded from remaining references (BUADive, OpenSky, NOCA, upstream JARVIS-OS)

| Reference | License & status | Best pattern to keep / grab | JARVIS-OS target |
|---|---|---|---|
| **BUADive** (`408c3e9c046f`) | MIT — **Selected (`D-05`)** | Native Hyprland/Wayland integration (`hyprctl`, `grim`, virtual pointer/keyboard, AT-SPI tree); pointer-independent mode checking active unlocked seat, foreground window, and overlapping surfaces before direct touch; `setup_hyprland.py` collision-checking Lua shortcut installer; global Stop socket (`buadive control stop`). | `control/cap_desktop.py`, `control/cap_window.py`, `control/cap_access.py`, `bin/cli` |
| **OpenSky** (`84ee4f2b6bd3`) | MIT — Superseded by BUADive | Focus-change & intended-pointer-position guard (`app/input-guard.js`, `app/wayland.js`): abort input immediately if the user moves the pointer or focus shifts. | `control/cap_pointer.py`, `control/execution_policy.py` |
| **NVIDIA NOCA** (`0807956d52a0`) | Apache-2.0 — Superseded by BUADive | State-bound observation IDs & single-use invalidation (a new observation expires the previous one; unlink state before dispatching input to prevent replay). | `control/noca.py`, `control/execution_policy.py` |
| **Upstream JARVIS-OS** (`0cd7b96a299b`) | MIT — Baseline | SQLite ownership and non-replay task records (`control/tasks.py`). | `kernel/background_tasks.py` |
