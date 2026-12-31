# JARVIS-OS Redesign Implementation Checklist

Trackable to-do list translating the selected patterns from **BUADive** (`MIT`), **ITACHI** (`MIT`, pattern-only), **Roamies** (`AGPL-3.0`, ideas/architecture only), and **Jarvis-I** (`AGPL-3.0`, ideas/architecture only) into JARVIS-OS. See [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md) (Sections 10–13) and [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) for source files and license boundaries.

> **License rule:** Never copy code or assets from `Roamies` or `Jarvis-I` (`AGPL-3.0`), or ITACHI's name/eye design (`NOTICE.md`). Re-implement patterns cleanly in Python/QML.

---

## Completed Foundation

- [x] Clone and inspect reference repositories under `.jarvis-references/`
- [x] Select **BUADive** as the lightweight native Hyprland/Wayland computer-use reference (`D-05`), superseding NOCA and OpenSky
- [x] Record exact ITACHI, Roamies, Jarvis-I, BUADive, OpenSky, NOCA, and upstream JARVIS-OS patterns in [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md)
- [x] Clean `.jarvis-references/` build caches and superseded clones (`5.3 GB` → `253 MB`)
- [x] Audit and patch HIGH/CRITICAL memory bugs across `memory/`, `memory/proactive/`, and `department_agents/memory/`
- [x] Fix `cap_desktop.py` shadowed `execute()`, `cap_network.py` `camera.inspect`, `voice/ipc.py` full `state.json` writes, `voice/daemon.py` `'connected'` key, `voice/standby.py` wake phrases, and `voice/offline_speech.py` safe JSON parsing
- [x] Fix file manager resolution (`control/tools.py`, `skills/skills.py`) to query `xdg-mime query default inode/directory` (resolves **Arke** on this host)

---

## Phase 1 — Native Hyprland Control & Safety (BUADive + Jarvis-I + OpenSky/NOCA patterns)

- [x] **Control modes (`Guide` / `Dry run` / `Background` / `Drive`)** *(Jarvis-I)* — `evaluate_control_mode()` / `normalize_control_mode()`, `ExecutionAirlock.qml` mode badge, `voice/daemon.py` `control_mode` state + `set_control_mode()`, and `voice/ipc.py` `control_mode` commands wired & unit-tested; live runtime check in Phase 5
  - Targets: `control/execution_policy.py`, `shell/ExecutionAirlock.qml`, `voice/daemon.py`
  - Done when: `Guide` only points/draws, `Dry run` previews target without clicking, `Background` leaves pointer alone (default), and `Drive` immediately pauses if user moves the mouse.
- [x] **Global double-tap `Esc` Stop & Stop socket** *(Jarvis-I + BUADive)* — `StopController`, airlock double-tap `Esc` signal, `voice/ipc.py` `emergency_stop`, `voice/daemon.py` hook (interrupt + `WorkflowStore().emergency_stop(True)`), and `jarvis emergency-stop` CLI wired & unit-tested; live runtime restart/verification tracked in Phase 5
  - Targets: `control/execution_policy.py`, `voice/daemon.py`, `bin/cli`
  - Done when: Triggering Stop cancels active actions and invalidates pending approvals immediately without cloud access.
- [x] **Pointer-independent safety checks** *(BUADive + OpenSky)* — `control/cap_pointer.py` enforces `STOP_CONTROLLER` abort, locked-seat check, exact foreground identity/geometry, frame-hash check, pointer-position verification, and overlapping-window occlusion check (unit-tested; live Hyprland check in Phase 5)
  - Targets: `control/cap_desktop.py`, `control/cap_window.py`, `control/cap_pointer.py`
  - Done when: Actions verify active unlocked seat, exact foreground window, intended pointer position, and abort on focus change.
- [x] **AT-SPI accessibility tree control** *(BUADive)* — `control/cap_access.py` provides bounded, foreground-fenced AT-SPI discovery/action controls with sensitive-field blocking, SHA-256 control tokens, and `STOP_CONTROLLER` abort guard on mutating operations (unit-tested; live session check in Phase 5)
  - Targets: `control/cap_access.py`
  - Done when: Controls are discovered and acted on via AT-SPI before falling back to coordinate clicks.
- [x] **State-bound observation & non-replay** *(NOCA pattern + upstream `control/tasks.py`)* — single-use `ObservationState` in `control/execution_policy.py` and atomic SQLite `receipts` / `claim_receipt()` in `kernel/background_tasks.py` wired & unit-tested
  - Targets: `control/execution_policy.py`, `kernel/background_tasks.py`
  - Done when: Each observation invalidates the previous state ID and task/input receipts prevent duplicate replay.
- [x] **Collision-checking Hyprland Lua shortcut helper** *(BUADive `setup_hyprland.py`)* — `control/hypr_shortcuts.py` + `jarvis computer shortcuts [--apply] [--file PATH]` preview free vs conflicting bindings and check `hyprctl configerrors` before/after writing (unit-tested; host `~/.config/hypr/` untouched)
  - Targets: `bin/cli`, `control/hypr_shortcuts.py`, `display_server/hypr/minimal.lua`
  - Done when: Installer previews free keybindings before modifying Lua config and checks `hyprctl configerrors`.
- [x] **Migrate `jarvis computer` off `control/noca*.py` to native BUADive-aligned workflow** *(BUADive)* — `bin/cli` now routes `jarvis computer` to `control.hypr_shortcuts` (`observe`, `ui`, `shortcuts`) with no X11/NOCA controller dependency (`control/noca*.py` retained only for legacy tests)
  - Targets: `bin/cli`, `control/hypr_shortcuts.py`, `control/noca.py`, `control/noca_client.py`
  - Done when: `jarvis computer` uses native Hyprland/AT-SPI control with no X11 controller dependency.

---

## Phase 2 — Memory Resilience & Privacy (Jarvis-I + ITACHI patterns)

- [ ] **Correction lineage** *(ITACHI `Memory.cs`)*
  - Targets: `memory/knowledge.py`, `memory/lifecycle.py`
  - Done when: Every fact update/supersession records origin, prior ID, and rationale.
- [ ] **Serialized atomic writes with `.bak` & `.corrupt-<ts>` quarantine** *(Jarvis-I `store.mjs`)*
  - Targets: `memory/store.py`, `memory/lifecycle.py`
  - Done when: Per-file writes queue (`temp → fsync → rename`, `0600`), keep `.bak`, drain cleanly on shutdown, and move unreadable files to `.corrupt-<timestamp>` instead of overwriting.
- [ ] **Folded-turn local archive** *(Jarvis-I `archiveFolded`)*
  - Targets: `memory/session.py`, `department_agents/memory/agents/a5_day_rollover_compactor.py`
  - Done when: Compaction appends raw displaced turns to `<session>.folded.jsonl` (`0600`) so history is never permanently lost.
- [ ] **Ephemeral screenshots with honesty marker** *(Jarvis-I `forDisk`/`stripImages`)*
  - Targets: `memory/session.py`, `voice/daemon.py`
  - Done when: Screenshots stay in memory for the active turn only and are replaced on disk with a marker instructing the resumed model to re-observe before describing/pointing.

---

## Phase 3 — Visual Widgets & Layer-Shell HUD (ITACHI + Roamies + Jarvis-I patterns)

- [ ] **Click-through Layer-Shell input regions** *(Roamies `roamies-overlay.rs`)*
  - Targets: `shell/orbit/OrbitOverlay.qml`, `shell/island/Island.qml`
  - Done when: Only visible cards/buttons accept pointer clicks; empty overlay area passes clicks straight through.
- [ ] **Multi-monitor safe-area coordinate mapping** *(Roamies `Layout`)*
  - Targets: `shell/ActionPointer.qml`, `shell/orbit/OrbitOverlay.qml`
  - Done when: Global pointer and work-area coordinates map accurately to local surface origin inside bar/dock insets on every monitor.
- [ ] **Lightweight shared widget shell + decoupled hit-testing** *(ITACHI `Panel.cs`)*
  - Targets: `shell/WidgetCard.qml`, `shell/Widgets.qml`
  - Done when: Widgets share one minimal frame (`Head`, `Close`, `Button`, `Line`, `Arc`, `Dot`) and a unified hit-test list while keeping custom inner layouts.
- [ ] **Adaptive edge contrast & `"Demo data"` badge** *(ITACHI `Panel.cs`)*
  - Targets: `shell/StateColors.js`, `shell/style/Style.qml`, `shell/WidgetCard.qml`
  - Done when: Accent colors deepen automatically over bright backgrounds and mock/sample widgets visibly show `"Demo data"`.
- [ ] **Progressive "words first, visuals second" explainer cards** *(ITACHI `Explain.cs`)*
  - Targets: `widgets/view_schema.py`, `shell/GeneratedView.qml`, `shell/Widgets.qml`
  - Done when: Tabbed text facts render immediately while images load asynchronously into a bounded 20-topic cache (updating only if still open).
- [ ] **Voice-synced highlight pointer (`guide.at` / `guide.rest`)** *(ITACHI `Explain.cs`)*
  - Targets: `voice/ipc.py`, `shell/island/`, `shell/GeneratedView.qml`
  - Done when: Active `(tab, card)` highlights in sync with speech and clears cleanly when speech pauses or ends.
- [ ] **Interactive step/slider & rich answer cards** *(Jarvis-I + Roamies)*
  - Targets: `widgets/view_schema.py`, `shell/GeneratedView.qml`, `shell/Widgets.qml`
  - Done when: Supports pin/expandable charts, timelines, flowcharts, step sliders, and quizzes with retry-missed-only.
- [ ] **Live Step-Trail Card & collision-aware placement** *(Roamies `agent-cards.js`)*
  - Targets: `shell/island/`, `shell/WidgetCard.qml`, `shell/ActionPointer.qml`
  - Done when: Multi-step requests tick off live (`now` pulse, `ok` check + strikethrough, `bad` X + `why`, `X of N`), flip around orb/bubbles inside safe insets, and auto-dismiss after completion.
- [ ] **Placement modes & `"Keep replies up"` toggle** *(Roamies)*
  - Targets: `shell/island/Island.qml`, `shell/ActionPointer.qml`
  - Done when: Users can switch between beside-cursor and top-capsule placement and pin replies open until dismissed.

---

## Phase 4 — Voice, Multilingual & UX Polish (ITACHI + Roamies)

- [ ] **Multilingual voice tab navigation (English / Telugu / Telglish)** *(ITACHI `Explain.cs`)*
  - Targets: `control/nlu.py`, `voice/local_speech.py`
  - Done when: `"next tab"`, `"previous tab"`, `"continue"`, and named tab jumps work reliably in all 3 languages.
- [ ] **State-bound audio & reduced-motion cues** *(Roamies `agent-cards.js`, `sfx.js`)*
  - Targets: `shell/style/Style.qml`, `voice/assets/sounds/`
  - Done when: Step transitions play subtle distinct cues (`tick`/`error`/reveal) and `reducedMotion` disables unfold/pulse animations.
- [ ] **Region walkthrough (`"Ask about an area"`)** *(Roamies)*
  - Targets: `shell/DrawCanvas.qml`, `shell/ActionPointer.qml`, `control/cap_desktop.py`
  - Done when: Selecting a screen region steps through sequential guided UI pointers on Wayland.
- [ ] **Unified scheduled routines & collapsible token-usage drawer** *(Roamies)*
  - Targets: `memory/proactive/`, `shell/island/`
  - Done when: One panel lists reminders + recurring routines (pause / run-now / last-run) and collapsible token usage.

---

## Phase 5 — Deferred Bug Fixes & Live Deployment

- [x] Deploy updated `/home/gopi/JARVIS-OS` checkout to `~/.local/share/jarvis-runtime/current` and restart `jarvis-voice.service` (deployed `20261229T215751Z-pillar5-multitask`, previous rollback preserved)
- [x] Fix remaining MEDIUM/LOW review findings: `control/cap_access.py` first-paragraph off-by-one, `control/cap_window.py` `window.snap` target overwrite, `control/cap_browser.py` `driver.wait()` + symlink guard, `control/system_control.py` case-insensitive address compare, `voice/haptic.py` lock/fd-leak/docstring, `voice/local_speech.py` safe `.get()`, `widgets/publisher.py` `chmod` inside lock, `kernel/background_tasks.py` WAL/timeout/`0o600`/`close()`, `filesystem/filesystem.py` `EXDEV` partial-move reporting + cached `renameat2` guard
- [x] Fix remaining deferred memory audit items: `obsidian.py` UTF-8/`fsync`, `continuous.py` `0o700`/`0o600`, `importers.py` drop `immutable=1`/`fsync`, `nim_highlights.py` fallback cache skip, `evaluation.py` `scope` + `None` metric guards, `knowledge.py` preserve `expires_at`, `lifecycle.py` `key<>''`, `extractor.py` filter non-string array items
- [ ] Verify end-to-end on live Omarchy/Hyprland session (file manager launch via Arke, click-through overlay, voice-synced card, Stop shortcut)
