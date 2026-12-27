# OpenUI integration reference

This folder keeps the standalone OpenUI prototype and visual fixtures. JARVIS production does not import its copied backend or QML; it uses the existing native widget store and JARVIS shell.

## Production path

- `widgets/openui_lang.py` parses OpenUI Lang.
- `widgets/openui_bridge.py` compiles approved components into validated JARVIS views and writes versioned widget state.
- `skills/domains/widgets.py` exposes `show_openui` to the voice tool loop.
- `widgets/store.py` persists widget state; `shell/Widgets.qml` observes the snapshot, renders the card, saves edits, and routes submitted prompts back through `jarvis send`.

Normal speech stays speech. The model calls `show_openui` for requested visuals. The tool currently receives a complete OpenUI program; the parser supports incremental `feed()` calls, but Gemini Live does not expose partial function arguments through this integration. Rendering uses the current native shell and snapshot watcher, not a second WebKit/Tauri shell or a separate UI WebSocket.

## Development and tests

Run the prototype tests from the JARVIS-OS root:

```sh
.venv/bin/python -m pytest integrations/openui-gui/tests/test_openui.py
```

The visual assets under `tests/` are offline references. Do not start another Quickshell instance or alter the active theme to validate the prototype.