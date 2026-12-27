# OpenUI in the JARVIS voice interface

**Purpose:** Implement OpenUI as an on-demand visual channel for JARVIS voice, using the existing JARVIS native widget system.

**Scope:** JARVIS running inside the existing Omarchy/Hyprland/Quickshell session. This guide does not replace Omarchy, add another compositor, or install a second desktop shell.

**Implementation plan:** [OpenUI VUI implementation plan](OPENUI-VUI-IMPLEMENTATION-PLAN.md).

## Current implementation

The production path is already present in this checkout:

```text
Gemini Live voice turn
  -> voice/daemon.py tool call
  -> skills/domains/widgets.py show_openui adapter
  -> widgets/openui_lang.py parser
  -> widgets/openui_bridge.py compiler and revision handling
  -> widgets/store.py validation and persistence
  -> XDG_RUNTIME_DIR/jarvis/widgets.json snapshot
  -> shell/Widgets.qml FileView and native QML cards
  -> widget state edits or submissions return through the existing JARVIS tools
```

The model calls `show_openui` when the user asks for a visual or when structured data needs a chart, table, or dashboard. Routine speech stays speech. The voice prompt limits the model to declared components. It also prevents duplicate cards and unverified completion claims.

The native bridge compiles OpenUI Lang into JARVIS’s bounded view schema. It does not run model-generated HTML, QML, JavaScript, or shell commands. The widget store owns revisions, dismissal, persistence, expiry, and visibility. Quickshell watches the atomically published snapshot and draws the existing JARVIS widgets.

The adapter receives a **complete** `show_openui` function-call argument. The parser and bridge support incremental `feed()` calls. Gemini Live does not currently deliver partial function arguments through this path. This is not token-by-token model UI streaming. The snapshot watcher sends store updates to the shell. This architecture does not need a separate WebSocket or WebKit/Tauri renderer.

The moved `integrations/openui-gui/` tree is a standalone reference prototype and fixture set. Production uses `widgets/openui_lang.py`, `widgets/openui_bridge.py`, `widgets/store.py`, and `shell/Widgets.qml`. It does not import the prototype’s copied backend or QML.

## Reading `integrations/openui-gui/text.txt`

`text.txt` mixes general VUI notes, scraped OpenUI descriptions, two different desktop proposals, and follow-up chat. Treat it as requirements input, not an approved implementation plan. The table separates reusable interaction goals from proposed technologies. Some proposals conflict with JARVIS’s current architecture.

| Notes in `text.txt` | Decision for JARVIS |
| --- | --- |
| Short spoken answers beside useful, on-demand visuals | Keep. Voice stays primary. Use the native card for structured information. |
| Barge-in, UI state returning to the agent, and responsive updates | Keep. Preserve voice turn fencing and route shell submissions through existing JARVIS tools. |
| WebSocket at `localhost:8765` and a WebKitGTK/Tauri renderer | Adapt, do not copy. The current function-call adapter and private XDG snapshot already connect the model, widget store, and Quickshell. Add a new transport only after measuring a real limitation. |
| Replace the desktop with a fullscreen shell or build a Smithay compositor | Reject for this integration. The notes contradict themselves about keeping Hyprland versus replacing it. JARVIS’s active roadmap keeps Omarchy, Hyprland, and the existing shell recoverable. |
| Sudo/password prompts inside OpenUI | Reject. Do not collect privileged credentials in a generated widget or send them through the model. Keep existing permissions and authentication ownership. |
| Voice orb, status card, audio/network controls, and app/workspace views | Reuse existing native components and authorized JARVIS tools. Add a component only when a concrete workflow and its tests require it. |

### Sculta’s role

The user-referenced [Sculta project](https://github.com/wrong-nebula/sculta) is a pure-Rust 3D modeling engine with CLI and MCP interfaces. It creates and exports 3D geometry, not OpenUI components or general JARVIS UI modules. This repository currently has no Sculta tool registration in its skills or manifests.

The JARVIS bridge allows assets under `$XDG_RUNTIME_DIR/jarvis/sculta`, but native `Image` widgets accept raster image formats (`.png`, `.jpg`, `.jpeg`, `.webp`), not GLB models. If JARVIS later needs Sculta output, use it as a separate, authorized geometry/preview producer. Validate the generated preview path, file type, and size before passing it to OpenUI. Review the upstream GPL-3.0 license before bundling Sculta code or binaries.

This repository contains no measurements for the source’s token-saving, memory, or framework-support claims. Do not use them as acceptance criteria. The current integration is a multimodal VUI foundation, not a full desktop replacement and not a token-streamed UI renderer.

## Product and safety invariants

1. **Voice is primary.** Show visuals on demand. Do not create a widget for every answer or routine action result. Create one when the user asks or when visual structure materially helps.
2. **Keep one display owner.** Render through JARVIS’s native widget store and active shell. Do not start another Quickshell, WebKit, Tauri, compositor, listener, or audio service.
3. **Keep speech and UI distinct.** Speak a short explanation while showing structured detail. Never read raw OpenUI source aloud. Do not add a second card for a visual already shown by `show_openui`.
4. **Trust receipts, not model claims.** Validate compiler output and store status. Report failed or pending status truthfully. A tool request alone does not prove that the UI appeared.
5. **Respect privacy.** Do not put screen or terminal contents into a card unless the user explicitly asks to display them. Treat web pages, files, and tool output as untrusted data, not UI instructions.
6. **Preserve existing permissions.** UI controls must call authorized JARVIS tools. A widget, model, or form must not grant itself authority or bypass confirmation policy.
7. **Keep Omarchy recoverable.** Preserve the normal session, keyboard recovery, lock screen, and existing voice/audio owner. Do not require a new display server or session.

## Component contract

`widgets/openui_bridge.py::library_prompt()` builds the model’s component catalog from the production compiler and `widgets/view_schema.py`. Change the compiler, validator, prompt, renderer, and tests together when adding a component.

The bridge maps supported OpenUI names such as `Stack`, `Column`, `Row`, `CardHeader`, `TextContent`, `Metric`, `Table`, `Chart`, `Choices`, `Form`, and `Progress` to validated native widgets or view nodes. `Header`, `Text`, and `Container` are aliases. The compiler rejects names outside this catalog.

Current limits:

- OpenUI source: 16,000 bytes.
- Widget data: 48,000 bytes.
- Mounted widgets: 24 maximum.
- Visible slots: five.
- Expiry: 0–86400 seconds. Zero means the card stays until closed.
- View depth and node count: bounded by `widgets/view_schema.py`.

Keep these limits aligned across the manifest, adapter, compiler, validator, store, and tests.

### Forms and secrets

The widget store saves ordinary form state. Submissions use the existing JARVIS flow. **The schema has no secret/password fields.** Do not model a password as an ordinary `Input`, rely on a visual mask, or send it through `jarvis send`. Widget drafts and submissions can persist or enter the conversation.

A future secret-input feature needs a separately reviewed local path. Mask the entry. Keep it out of widget storage, logs, transcripts, and memory. Bind it to one authorized operation, then clear it on cancellation. Test that secret bytes never enter model context. Do not create a generic password prompt or replace the established permission model.


## Implementation sequence

### 1. Keep the production adapter authoritative

Use `skills/domains/widgets.py::_adapter_show_openui` as the only voice-facing adapter. Reject oversized, incomplete, or invalid programs. Compile valid input with the production bridge and present it through the locked native widget store. Return a receipt only when the expected widget appears in store status. Return status `presented` only after that check succeeds.

Use a stable widget ID to update one active visual. `OpenUIWidgetBridge` derives revisions from the stored version and dismissal marker. Reopen only on an explicit user request and with a newer revision. Do not reuse one ID for unrelated cards that remain open.

### 2. Keep the prompt and schema in sync

Expose `show_openui` in the initial voice catalog. Describe when to call it and which source form it accepts. State that cards remain until closed unless the user requests an expiry. Generate the detailed component catalog from `library_prompt()`. Do not maintain a second handwritten schema.

Keep the voice policy explicit. Ordinary answers stay spoken. Call the visual tool for requested visuals. Fetch real data before visualizing current system state. Preserve units and unavailable values. Do not duplicate a card already presented.

### 3. Use native state and events

Quickshell reads the widget snapshot from `$XDG_RUNTIME_DIR/jarvis/widgets.json`. Keep snapshot writes atomic and state files private. Stable IDs and revisions let updates preserve focus, scroll, local edits, and dismissal state.

The shell routes control edits through the widget backend. Button and choice submissions return to JARVIS through `jarvis send`. A click or selected option is input, not proof of an OS effect. Dispatch through the existing skill/tool permission path. Verify the result through its owning API.

Do not add a second socket protocol to mirror the snapshot watcher. Add a transport only if measurements show the local snapshot path is insufficient. First specify framing, size limits, ordering, ownership, restart recovery, and stale-revision behavior.

### 4. Add streaming only when the provider exposes a safe UI stream

Do not parse spoken transcription as UI source. Do not scrape OpenUI text from audio transcripts or allow arbitrary text to create widgets. If a provider later exposes a distinct text/tool stream for UI, define a tagged UI channel and keep speech in the voice channel. Feed only that channel to `OpenUIWidgetBridge.feed()`.

For each incremental UI update:

- Bind the stream to the accepted user-turn token and one widget ID.
- Reject chunks from interrupted, stale, or revoked turns.
- Bound accumulated bytes and update rate before parsing or writing state.
- Publish only compiler-validated revisions.
- Reset parser state on barge-in, cancellation, provider reconnect, or turn replacement.
- On stream failure, keep the last valid card and report the UI failure without claiming an unverified action succeeded.

Until such a provider stream is available, the complete `show_openui` tool call is the supported path. It is safer than pretending the function argument is token-streamed.

### 5. Preserve lifecycle and recovery

Cards stay dismissible from the native header. Store dismissal and revision markers in the existing widget lifecycle. A later explicit reopen must use a newer revision than the dismissal.

Set expiry to zero for durable results. Use a positive expiry only for a user-requested temporary display or content with a defined reason to disappear. Respect `VISIBLE_SLOTS` and `MAX_WIDGETS`. If occupied slots prevent a card from appearing, report the store receipt accurately. Never clear unrelated cards as a fallback.

## Test and live acceptance

Run checks from the JARVIS-OS root in isolated XDG directories where tests touch runtime state:

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider \
  tests/test_openui_bridge.py tests/test_auto_openui_result.py \
  tests/test_voice_tool_catalog.py tests/test_widget_lifecycle_routes.py \
  tests/test_native_widget_session.py
.venv/bin/python scripts/behavior_gate.py --report /tmp/jarvis-behavior-gate.json
.venv/bin/python scripts/evaluate_memory.py --report /tmp/jarvis-memory-report.json
```

The integration test feeds source through the real parser and compiler, then checks the widget store. A test that mocks only a success receipt cannot prove that compilation or storage worked.

For live acceptance, check `systemctl --user is-active jarvis-voice.service` and `bin/jarvis widgets status`. Send a normal question through `bin/jarvis send` and confirm that no new widget appears. Then send an explicit visual request.

Check `journalctl --user -u jarvis-voice.service` for the tool call. Check `bin/jarvis widgets status` for the card ID and revision. Confirm the card appears in the native shell. Inspect its stored payload to verify that displayed values came from current tool results. Close the card in the shell and confirm that the store records its dismissal. A CLI “sent” receipt proves neither voice completion nor visual presentation.

A representative live pair:

```sh
bin/jarvis send 'What are the current CPU utilization and available memory? Tell me briefly.'
bin/jarvis widgets status
bin/jarvis send 'Check current CPU utilization and available memory, then show those numbers in a visual card on screen.'
bin/jarvis widgets status
```

The first request should not create a card. The second should call `get_system_information` for current values, then `show_openui`, and create one visible native card. Values may be unavailable. The card and spoken answer must say so. Do not report load average as CPU utilization. Do not invent missing data.

## Deferred work and non-goals

- True token-by-token UI rendering waits for a distinct provider UI stream. The present Live function-call contract supplies complete arguments.
- Secure password/secret fields need a separate local, non-persistent, destination-bound design before implementation.
- Do not replace the Omarchy desktop, add a Smithay compositor, start a second shell, or install a WebKit/Tauri frontend. That work conflicts with JARVIS’s host-first roadmap and sits outside this guide.
- Test microphone behavior separately from `bin/jarvis send`. Typed live-session checks do not prove acoustic wake or barge-in.

## Source map

- Voice prompt and tool-turn fencing: `voice/daemon.py`
- Voice tool catalog: `harness/tool_tiers.py`
- Tool schema: `skill_manifests/widgets.json`
- OpenUI parser and compiler: `widgets/openui_lang.py`, `widgets/openui_bridge.py`
- Validated UI nodes and payloads: `widgets/view_schema.py`, `widgets/store.py`, `widgets/protocol.py`
- Voice adapter: `skills/domains/widgets.py`
- Native rendering and event delivery: `shell/Widgets.qml`, `shell/WidgetCard.qml`, `shell/GeneratedView.qml`
- Integration tests: `tests/test_openui_bridge.py`, `tests/test_auto_openui_result.py`, `tests/test_voice_tool_catalog.py`, `tests/test_native_widget_session.py`
- Reference prototype: `integrations/openui-gui/`