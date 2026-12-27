# Visual references

`visuals.html` is an offline reference board for component appearance only.
It is not the runtime UI and must not be presented as live Jarvis behavior.

No test in this folder may start the live screen shell or alter theme state.

Run `bash tests/show_visuals.sh` and `bash tests/show_rich_visuals.sh` from
the project root to regenerate `tests/system.png` and `tests/planning.png`.
These use sample data, the widget validator and Qt Quick's offscreen renderer
(`qml6`), not Quickshell, a live model or the machine's telemetry.
