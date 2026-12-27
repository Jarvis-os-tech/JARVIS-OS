# OpenUI VUI implementation plan

## Decision

Use JARVIS’s existing Gemini Live voice loop, validated OpenUI compiler, widget store, and Quickshell widgets. Keep Omarchy and Hyprland as the host. Do not add a WebSocket, WebKit/Tauri shell, second audio service, or compositor.

Speech stays on the current voice output path. Visuals use the `show_openui` tool with a complete OpenUI Lang program. The adapter compiles the program and updates the native widget store. Quickshell reads the snapshot. Gemini Live currently supplies complete function-call arguments, not partial UI tokens, so this is the supported architecture.

## Current baseline

These parts already exist:

- `voice/daemon.py` exposes `show_openui`, keeps ordinary replies spoken, and avoids duplicate result cards.
- `widgets/openui_lang.py` parses OpenUI Lang. `widgets/openui_bridge.py` maps approved components into JARVIS view nodes.
- `widgets/view_schema.py` validates generated views. `widgets/store.py` owns persistence, revisions, expiry, dismissal, and visible-slot limits.
- `shell/Widgets.qml` renders the snapshot and routes control edits and submissions through the existing JARVIS tools.
- A live visual request has produced a native metrics card. Tests cover parser, adapter, widget lifecycle, and voice behavior.

Sculta is a separate 3D modeling engine, not an OpenUI component or general UI-module generator. This repository has no Sculta tool registration. The OpenUI bridge allows image assets from `$XDG_RUNTIME_DIR/jarvis/sculta`, and the widget store accepts raster previews such as PNG. If a later task needs 3D visuals, integrate Sculta as a separately authorized asset producer. Validate its output, then let OpenUI display an approved preview image. Review Sculta’s GPL-3.0 license before bundling its code or binary.

The plan closes the remaining integration gaps and keeps the live path measurable.

## Build sequence

### 1. Keep one voice-to-UI contract

Use `show_openui` as the only voice-facing generated-UI tool. Keep its manifest and `library_prompt()` aligned with the compiler and view schema. The model calls it only for a requested visual or when structured data clearly benefits from one.

For current system data, call the owning read-only tool first. Build the UI from returned values and preserve units, timestamps, and unavailable results. Never infer telemetry or copy private screen/terminal content into a card without an explicit display request.

**Done when:** A routine answer creates no widget. A visual request fetches evidence, calls `show_openui`, and creates one card without a duplicate summary card.


### 2. Make presentation receipts truthful

Keep the production adapter on the native store path. Reject oversized, incomplete, invalid, stale, or dismissed source. Report `presented` only after the store contains the requested card. Preserve the last valid card when a new source fails. Use stable IDs for updates to the same visual and newer revisions for explicit reopen after dismissal.

Keep limits aligned across the schema, adapter, compiler, store, and tests:

- OpenUI source: 16,000 bytes.
- Widget data: 48,000 bytes.
- Mounted widgets: 24 maximum.
- Visible slots: five.
- Expiry: 0–86400 seconds. Zero means the user closes the card.

**Done when:** Compiler errors and store-capacity failures never return success. An occupied slot never clears another user card.

### 3. Return UI interactions through existing tools

Keep choice, button, and form submissions as user input, not completed OS actions. The native shell sends submission text and state through `jarvis send`. The voice loop routes requested effects through existing permission and verification paths. Verify each effect through its owning API.

Persist ordinary form state only. This plan does not implement secret/password fields. Do not add masked ordinary inputs for secrets. Any future secret entry needs a separate local, non-persistent, destination-bound design that keeps the value out of logs, transcripts, memory, and model context.

**Done when:** A choice or form submission reaches the active JARVIS conversation. State changes survive widget updates. No UI interaction bypasses existing authorization.
### 4. Add Sculta only to explicit 3D requests

Sculta creates 3D geometry. It does not create OpenUI components. Register it as a separate, scoped MCP or CLI tool for explicit 3D modeling requests. Give it a fixed private working root and constrain outputs to `$XDG_RUNTIME_DIR/jarvis/sculta`. Do not let the model supply arbitrary output paths.

Use Sculta’s raster preview output for OpenUI `Image` cards. Validate the resolved path, supported image type, and file size before display. Do not pass `.glb` meshes to the native `Image` widget. Keep model creation and UI compilation as separate tool steps. Do not bundle Sculta’s GPL-3.0 code or binary into JARVIS without license review.

**Done when:** An explicit 3D request can create a model and show its validated preview. An ordinary question never invokes Sculta. Invalid or oversized assets never reach the shell.

### 5. Verify the end-to-end path

Run the focused OpenUI and voice tests from the repository root:

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider \
  tests/test_openui_bridge.py tests/test_auto_openui_result.py \
  tests/test_voice_tool_catalog.py tests/test_widget_lifecycle_routes.py \
  tests/test_native_widget_session.py
.venv/bin/python scripts/behavior_gate.py --report /tmp/jarvis-behavior-gate.json
.venv/bin/python scripts/evaluate_memory.py --report /tmp/jarvis-memory-report.json
```

Then verify the live host. Check `systemctl --user is-active jarvis-voice.service`. Send a routine question with `bin/jarvis send` and confirm no new card appears.

Send an explicit visual request. Confirm the tool call in `journalctl --user -u jarvis-voice.service`. Check the widget ID and revision in `bin/jarvis widgets status`, then confirm the card appears in the native shell. Close it and verify that the store records dismissal. A CLI `sent` receipt alone does not prove voice completion or presentation.

## Not in this implementation

Do not claim token-by-token UI streaming. Do not parse spoken transcription as UI source. Revisit token streaming only if the voice provider exposes a distinct UI channel with turn IDs, cancellation, ordering, size limits, and stale-update fencing.

Keep Omarchy as the desktop host. Do not collect passwords in OpenUI or add a competing UI or audio service.