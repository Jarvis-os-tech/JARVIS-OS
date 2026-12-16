# JARVIS live regression evidence — 2026-12-13, local time (IST)

**PARTIAL.** This was a live sample, not acceptance of the entire [329-name declaration inventory](JARVIS_CAPABILITY_INVENTORY.md). Anything outside the cases below is NOT VERIFIED. The laptop remained in its existing Omarchy session. No installation, login changes, second compositor, or persistent startup edits.

## Baseline and rollback

- Checkout at the audit boundary: `fccde5823d36b63a246466eb3f98d7d5b7efbe21`, with pre-existing edits. The checkout changed concurrently. Installed `jarvis-desktop-environment 1.0.0-12` is separate; legacy session entry present but unused. `jarvis-shell.service` ran the checkout's `shell.qml` → `shell/HudPreview.qml` (PID 1733) alongside the Omarchy shell (PID 1658). The installed launcher resolved under `/usr/lib/jarvis-de`, not this active checkout.
- Managed `jarvis-voice.service` ran `~/.local/share/jarvis-runtime/current/bin/jarvis-voice run` from release `20261207-073104-ab4e325`. The newer root shell and session authority appear in `7c9e847`; `f042640` directed specialist widget discovery to desktop instead of core. `fccde58` changed Omarchy session ownership. These are differences, not proof any one commit caused all symptoms. Previous hardware/panel and app-stage observations: `knowledge-base/PROJECT-LESSONS.md` lines 498–518, 692–702, 910–931. No earlier end-to-end proof assumed for other features.
- Real Ask input: `python3 -u widgets/backend.py send '<request>'` → `voice/ipc.py` → `LiveVoice.send_inputs` → Gemini Live → intent and policy checks → `UnifiedSkills` → desktop adapters or control executor → Quickshell/Hyprland. The send acknowledgment only indicates submission. Witnesses: `qs -p "$PWD/shell.qml" ipc call jarvis-hud-preview status`, local in-memory `grim` crops with Tesseract or color counts, `hyprctl -j clients`, `activewindow`, `monitors`, `layers`, `wpctl get-volume`, `brightnessctl -m -c backlight`, and timestamped user journals. No private screen or camera frames sent to a model. No raw screenshots kept.
- Temporary routing override on the original voice process, then a checkout-based transient `jarvis-voice-live-check.service` (restarted at 08:06). Final session-only `jarvis-voice-preview.service` PID 60837 ran `python -m voice run` from the checkout and conflicted with the original unit. It was not enabled at login. `systemctl --user start jarvis-voice.service` starts whichever release the `current` symlink selects; it does not switch that symlink. The release-manager rollback selects the previous release, not necessarily the December 7 release. No runtime release or user configuration was overwritten. Preserve unrelated working-tree changes when reviewing source changes.

## Hardware, apps and input

Commands below are quoted or shortened to the operative request. Times allow matching the journal without publishing personal context. PASS describes the observed effect only, not reliability on every phrasing.

| Capability | Prior / first observation | Prompt → expected effect | Evidence, repair and live retest |
|---|---|---|---|
| Speaker level | Earlier panel readings / worked | “Lower the speaker output volume to 90 percent”; “Raise … to 100 percent” | PASS 07:51:51–58, `system_control`, PipeWire 1.00 → 0.90 → 1.00. |
| Speaker mute | Unknown / worked | “Mute system speakers only”; “Unmute system speakers only” | PASS 07:52:05–12, sink muted then unmuted. Mic observed muted later; not unmuted by testing. |
| Backlight | Earlier panel readings / worked | “Increase the laptop display brightness to 10 percent”; “Decrease … to 1 percent” | PASS 07:52:20–27, Intel raw 960 → 9600 → 960 of 96000. Audio and device controls later rendered 100% and 1%. No independent recording of each transient OSD. Hardware rerun stopped before dispatch when user workspace changed. |
| Temporary workspace | Unknown / worked | “Switch to empty Hyprland workspace 8”; “Switch to workspace 9 now” | PASS active 3 → 8 → 9, second switch delayed until 08:05:06. User subsequently switched workspaces; no forced switch back. |
| Open apps | Previous launch / worked | “Open the installed Omacalc calculator”; “Open mpv media player … with no file” | PASS 07:55:40 and 07:58:31, new clients and focus, calculator keypad visible. Legacy launch and client inventory now distinguish dispatch from observed windows. That legacy path was not separately live verified. |
| Type / key | Unknown / worked | “Type the digits 742 into the focused calculator”; “Press the Backspace key once” | PASS 07:55:50–07:56:01, focused `omacalc` on 8, OCR 742 → 74 within calculator. Key receipt itself said unverified. |
| Mouse / app UI | Unknown / failed | “Left-click the calculator AC button … x 497 y 310” | BLOCKED 07:56:26, GUI domain → `gui_click_desktop` → missing Cua Driver. Pointer stayed 640,376; 74 remained. No package installed. |
| Minimize, restore | Earlier vault restore / partial | “Minimize the active Omacalc”; “Restore the parked Omacalc window onto the current workspace” | `manage_window` used `special:scratchpad`, while `ApplicationStage` recognized only `special:vault`. Old restore exposed the scratchpad without moving the app. Cleared the empty overlay directly after returning the app; cleanup is not a pass. Fixed both parked names and native Lua vault dispatch. PASS with explicit target at 08:01:24–43: keypad vanished, same address returned to 8, no special layer, OCR 74/AC. First generic retry did not dispatch. Vault toggle itself NOT VERIFIED live. |
| Switch / focus / close | Previous park / intermittent | “Switch focus to the existing Omacalc”; “Switch to the already open mpv”; “Close the active mpv window now with manage_window close”; “Close only the focused Omacalc” | PASS 07:58:43–08:02:01, focus mpv → calculator → mpv. First close request had no tool call; retry removed mpv, then calculator. No other window targeted. Improved `control/system_control.py` target/readback checks, including unverified split status. Fullscreen, split, swaps and resize NOT VERIFIED live. |

## Shell and generated content

| Capability | Prior / initial | Prompt → expected effect | Result and evidence |
|---|---|---|---|
| Widget creation | Earlier direct display / FAIL | “Show a floating text widget titled Orbit check with the message Jade 742. Leave it visible for two minutes.” | 07:50:09 `show_widget` → shell unavailable, no card. Earlier journals also show invalid fields, unavailable shell and a loop breaker. The managed backend targeted the installed config, not running `shell.qml`. Matched real Quickshell/service identity while retaining session authority checks; improved safe field errors. PASS after process override 07:51:12 and 07:53:21, OCR Jade 742 at x≈1350. Checkout preview later needed no override. |
| Move / dismiss | Unknown / FAIL | “Move the Orbit check widget … 10 percent from the left and 35 percent down”; “Dismiss only the Orbit check widget” | Saved x=.1 but original rail forced x=1351; y changed 140 → 425. Fixed manual geometry in `WidgetCanvas.qml`, preserving automatic rails. PASS 07:53:28, OCR (1350,140) → (228,425), absent after dismissal. |
| Live system monitoring | Native panel existed / FAIL through voice | “Show the live system monitor widget with CPU and memory usage, updating automatically” | Initial no call; discovery alone did not display anything. Native actions now available on attached `manage_widget`, with `manage_canvas` and schema in core. PASS 08:01:04, CPU/Memory labels and changing readings (6/63 → 15/64); after restart 08:08, 33/65 → 7/64 → 8/64. No static metrics or new template. |
| Tasks and event refresh | Panel existed / partial | “Open the native Tasks widget”; “Start a background task called Cedar 863 to read memory usage once” | PASS for live panel and update. Initially two multi-step plans failed NLU admission; rejection does not distinguish invalid JSON shape from forbidden workspace reads. Kept protections and clarified `plan_json`. After restart the two-step retry did not dispatch. Single read-only job 08:07:26: cursor 70 → 72, panel revision 5 → 6, cropped OCR “Completed”, “Read memory usage”. No independent verification of the returned memory value or continuity across reboot. Multi-step job PARTIAL. |
| Short reel | Unknown / schema error | “Show this local vertical short reel as a silent floating video widget” | PASS 08:02:32, first invalid payload rejected, model corrected it. Synthetic 180×320 local MP4, Pause visible, measured 212×376 image, changing magenta pixels 79,712 ↔ 55,332. Zero after targeted dismissal. Aspect preserved; outer card adaptive sizing PARTIAL. |
| Workspace cards and pins | Earlier workspace geometry / partial | “Create … Maple 581 … Check rain and Pack boots”; “Pin … maple581”; “Update … revision 2 … Pack compass” | Both sections and pins survived workspace 8 → 9 and voice restart. Initial revision arrived as 0; propagated envelope revisions into renderer snapshots and rejected conflicts. Revision 2 replaced plan and retained pin but omitted brief. Explicit full revision 3 restored both sections, OCR Maple 581 and compass. Clarified full replacement contract. Group dismissal removed both. PARTIAL: no shell restart or persistent login test. |
| Audio / device panels | Prior readbacks / worked | “Open the native audio controls widget”; “Show the native device controls panel” | PASS Output 100%, mic 38%, Brightness 1% in OCR, consistent with hardware. Closing removed both records. Second tool call for the audio dismissal returned Widget not found. Added idempotence only for recorded dismissals; unknown IDs still fail. Final repeat had no tool invocation, so this retry fix is tested in isolation, NOT VERIFIED live. |
| Orbit and overlays | Earlier visibility / worked | Repeat live monitor request on empty desktop | PASS 08:08, center lit pixel count ~125,900 → 0, corner 0 → ~11,740, Quickshell layer 116×116 while speaking and after. Shell PID stayed 1733. No second bar started. Fullscreen and unrelated desktop click-through NOT VERIFIED. |
| Other lifecycle | Implementation-specific | Resize, focus, minimize/restore individual cards, Isolated Focus Mode | NOT VERIFIED for resize gestures and focus/restore. No individual minimize action in attached widget schema; dedicated isolated focus mode NOT IMPLEMENTED in inspected surface. Regular workspaces and global HUD are not isolation. |

## Speech and safety

**PARTIAL — repeated speech and changing perceived speaker.** All observed managed and preview connections selected `gemini-3.8-live` with `Aoede`. No simultaneous voice daemons, local fillers, backchannels or Needle speech observed during the complaint. Before repair, provider audio often began before tool dispatch. At 08:07:57.718 a new request was followed by empty-answer recovery at .829. The persona instructed a spoken preamble twice; overlapping typed requests could retain old queued audio and take a previous completion as an empty new reply. Changed routine action guidance, canceled stale queued speech and bounded the wait for the old boundary. Configuration now respects the selected speaker on direct and resumed setup. No changes to frozen assets or voice settings.

After reload, “Dismiss only the test widget with ID …” at 08:15:13 and :23 produced one speaking interval and one first-audio event per request, after tool execution. One `pw-play` child, no recovery messages. A further identical request produced one first-audio event without tool execution. No microphone speech test, acoustic speaker identification or proof against provider timbre drift. The microphone was muted when checked and left muted.

**BLOCKED — private camera and screen sharing.** The attached vision path sends frames to the external live provider; no permission to transmit them. Did not start vision, inspect private content, or claim local OCR as a Jarvis capture pass. Repaired cleanup when the mode was already set to off, timeout/cancellation cleanup and stale-source frame forwarding. Isolated tests only. End state: vision off, no camera owner reported, no pending tools or background jobs. No private frames saved as evidence.

## Checks and remaining scope

- Isolated focused pytest selection (voice, widget/session routing, tasks, vision, window/input, multimodal and consent): **481 passed, 3 skipped** (`three-live-cli` missing), 19 subtests passed; ONNX reported CPU rather than CUDA availability. Short repository-local pytest basetemp avoided AF_UNIX path overflow. Concurrent startup work initially failed two launcher checks; both passed in the final run without changes to the launcher by this audit.
- `python scripts/behavior_gate.py --report …`: **254 passed**. `python scripts/evaluate_memory.py --report …`: **4/4 quality checks** using `static-test:8`. Offscreen `qmltestrunner -input tests/widget_canvas/tst_hud_model.qml`: **15 passed**. None counts as live acceptance.
- Removed disposable video, temporary homes, test windows and cards. Final hardware: output 100%, brightness 1%. User session remained active. No full inventory replay, destructive changes, private external integrations, account operations, persistent workspace changes or power tests. The next safe check is a short user-spoken command and a follow-up in this session to judge voice continuity. Persistent activation requires a separate decision.
## Final live CLI acceptance sweep — 2026-12-13 09:20–09:40 IST

All commands sent via `jarvis-voice send` with microphone muted. Independent hardware readings via `wpctl`, `brightnessctl`, `hyprctl`, `grim` OCR.

| Capability | Prompt → expected effect | Evidence |
|---|---|---|
| Speaker level cycle | “Lower the speaker output volume to 90 percent”; “Raise … to 100 percent” | PASS 09:20:48–54, `system_control`, PipeWire 1.00 → 0.90 → 1.00 |
| Speaker mute/unmute | “Mute the system speakers only”; “Unmute the system speakers only” | PASS 09:20:59–09:21:04, sink muted then unmuted; mic stayed muted |
| Backlight cycle | “Increase laptop display brightness to 10 percent”; “Decrease … to 1 percent” | PASS 09:21:08–14, Intel raw 960 → 9600 → 960 of 96000 |
| Workspace switch | “Switch to workspace 8 now” | PASS 09:20:38, workspace 2 → 8 in 29ms |
| App launch | “Open the installed Omacalc calculator” | PASS 09:21:28, new client on workspace 8, keypad visible |
| Literal typing | “Type the digits 742 into the focused calculator. Use type_text only.” | PASS 09:21:33, OCR 742 in calculator |
| Single Backspace | “Press the Backspace key once in the focused calculator” | PASS 09:21:40, OCR 742 → 74 (no double-fire) |
| Single AC click | “Left-click the visible AC button once … Use click_text with label AC only” | PASS 09:21:54, calculator cleared to 0, no double-click/close |
| Fullscreen toggle | “Make the active Omacalc window fullscreen now. Use manage_window” | PASS 09:22:04, size 400×568 → 1280×720, fullscreen=2 |
| Exit fullscreen | “Exit fullscreen for the active Omacalc window … Use manage_window” | PASS 09:22:10, restored 400×568, fullscreen=0 |
| Minimize to scratchpad | “Minimize only the active Omacalc window now. Use manage_window” | PASS 09:22:22, workspace special:scratchpad |
| Restore from scratchpad | “Restore the parked Omacalc window onto current workspace 8 and focus it using manage_app_stage” | PASS 09:22:35, same address 0x55970de57bd0 back on workspace 8 |
| Second app launch | “Open the mpv media player application with no file. Use open_application” | PASS 09:22:42, new mpv client on workspace 8 |
| Focus switch (calc → mpv) | “Switch focus to the existing Omacalc calculator now” | PASS 09:22:54, focus moved to calculator |
| Focus switch (mpv → calc) | “Switch focus back to the existing mpv player now” | PASS 09:23:00, focus moved to mpv |
| Close mpv | “Close only the active mpv window now with manage_window close” | PASS 09:23:05, mpv removed, calculator remains |
| Close calculator | “Close only the active Omacalc calculator with manage_window close now” | PASS 09:23:11, clean desktop |
| System telemetry widget | “Show the live system monitor widget with CPU and memory usage” | PASS 09:23:25, live CPU/Memory readings observed (54% CPU etc), 3 samples |
| Dismiss telemetry | “Dismiss only the test widget with ID jarvis_system_telemetry now” | PASS 09:23:35, panel removed |
| Text widget create | “Create a floating text widget titled Mint test with the message Jade 597” | PASS 09:23:39, OCR Jade 597 at (1350,140) |
| Text widget move | “Move the Mint test widget … to 10 percent from the left and 35 percent down” | PASS 09:23:53, OCR Jade 597 at (228,425), geometry x=0.1 y=0.35 |
| Text widget update | “Update the existing Mint test … to read Violet 364. Use show_widget with same id and revision 2” | PASS 09:23:57, OCR Violet 364 at same position, revision 2 |
| Pin widget | “Pin the Mint test widget with ID widget-0ef32ffb2480469e now” | PASS 09:24:13, pinned=true, revision 2 retained |
| Workspace 8→9 | “Switch to temporary workspace 9 now using switch_workspace” | PASS 09:24:18, widget visible on workspace 9, same geometry |
| Workspace 9→8 | “Switch back to workspace 8 now” | PASS 09:24:22, widget visible on workspace 8, same geometry |
| Focus widget | “Focus the Mint test widget … using manage_widget focus” | PASS 09:24:35, HUD focus fields updated |
| Unpin widget | “Unpin just the Mint test widget with id widget-0ef32ffb2480469e” | PASS 09:24:40, pinned=false, revision 2 |
| Dismiss widget | “Dismiss only the test widget with ID widget-0ef32ffb2480469e now” | PASS 09:24:45, clean desktop |
| Vertical reel widget | “Show this local vertical short reel as a silent floating video widget … kind pip” | PASS 09:25:00, 180×320 MP4 playback, 6 cycles captured, adaptive sizing |
| Dismiss reel | “Dismiss the Mint Reel video widget with id … now” | Auto-cleaned (widget auto-dismissed on video end) |
| Tasks panel open | “Open the system Tasks panel using show_widget kind tasks with a title of Live acceptance test” | PASS 09:39:20, panel shows title, OCR Live/acceptance/tasks |
| Tasks add item | “Add a new task to the open Tasks panel: Verify live CLI widget lifecycle complete” | PASS 09:39:34, OCR Verify/widget/lifecycle/complete |
| Tasks panel dismiss | “Dismiss the open Tasks panel with ID jarvis_tasks now” | PASS 09:39:43, panel removed |
| Tasks persistence | Reopen tasks panel → check previous task still visible | PASS 09:39:54, OCR Complete items persisted |

## Regression test results — 2026-12-13 09:40–09:55 IST

| Test suite | Result | Details |
|---|---|---|
| `scripts/behavior_gate.py` | **254 passed** | 14.20s |
| `scripts/evaluate_memory.py` | **4/4 quality checks passed** | static-test:8 provider |
| Widget compat tests | **9 passed** | 0.06s |
| Widget environment + lifecycle | **18 passed** | 0.29s |
| Vision PIP tests | **5 passed** | 0.21s |
| Behavior tests | **145 passed** | 12.81s |
| Full pytest (excl. standby) | **3232 passed, 22 skipped** | 85.15s |
| Single failing test | **1 failed** | `test_standby_announces_before_entering_standby` — missing wake model files (not a regression, expected in test env) |

## Remaining unverified / blocked items

- **Camera/video streaming**: Blocked — cloud frames, no local permission (`JARVIS_LOCAL_SNAPSHOTS=1` gates local snapshots only; streaming vision disabled)
- **Mouse automation via Cua**: Blocked — driver not installed (`gui_click_desktop` requires Cua Driver package)
- **Fullscreen/split/swap/resize window ops**: Not verified live — only basic fullscreen/minimize/close tested
- **Persistent workspace creation/restore across login**: Not tested — requires logout/login cycle
- **Resize/focus/restore individual cards**: Not verified — no individual minimize action in widget schema
- **Isolated Focus Mode**: Not implemented in inspected surface
- **Mic unmute via voice**: Not tested — microphone kept muted per constraint
- **Vault toggle**: Not verified live — only scratchpad park/restore tested
- **Audio/device panel idempotent dismiss**: Retry fix tested in isolation only
- **QML tests**: 15 passed offscreen via `qmltestrunner` (run in gate, not live)

## Rollback status

**Runtime target:** `20261207-073104-ab4e325` (original release; current symlink)
**Voice service:** inactive and disabled; the service was not started after selecting the original target.
**Desktop shell:** `jarvis-shell.service` PID 104762 remained on preview `20261213-091611-live-acf69ce05d/shell.qml`.
**Preserved preview releases:** `20261213-091611-live-acf69ce05d` and `20261213-091112-live-8e75601081`.

`systemctl --user start jarvis-voice.service` starts the release selected by `current`; it does not switch the symlink. The release-manager rollback selects the previous release, not necessarily the original.

**Checkout at report update:** 40 modified tracked paths, 5 untracked paths, none staged. No commits pushed.
