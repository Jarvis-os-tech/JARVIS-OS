# JARVIS desktop

The installed `jarvis-shell.service` starts `shell/launch.sh`. This entry uses
the same HUD as the standalone preview and shows it when Omarchy's selected theme is
JARVIS. It reads the live voice state and microphone level from the existing JARVIS
runtime file. Switch to the JARVIS theme to use the live desktop. The workspace widget controller
routes `present`, widget management, and task batches to this HUD when JARVIS is
selected. Use the same widget ID to update a form without losing its edited fields.
Form buttons send the user's selected state to the existing voice session.

## Standalone preview

Launch the HUD from the repository while logged into Omarchy.

```bash
bin/jarvis-hud-preview
```

In another terminal, create a widget and open the keyboard palette.

```bash
python -m widgets.test_emit spawn_widget demo --payload '{"kind":"text","title":"JARVIS","data":{"text":"HUD online"}}'
qs -p shell/PreviewWindow.qml ipc call jarvis-hud-preview togglePalette
```

The palette handles Show system, Audio controls, Media controls, Device controls, Clear HUD, Pin that, Unpin that, and Dismiss that.
Audio controls show the current default output and microphone, with separate mute and level controls. Moving a level slider preserves mute. Media controls follow the active MPRIS player and only enable actions the player supports. Device controls show Wi-Fi and Bluetooth state and the default screen backlight level. Network selection and device pairing stay in the existing system panels.
Type `Open Firefox` or another installed app name to search and launch it. Type
`Windows` to focus an open window, park it in the vault, or restore it to the
current workspace. Type `Windows <title>` to filter the list. `Ask <request>`
sends a typed request to the existing JARVIS conversation. Use Up and Down to select a search result, and Enter to open the app or focus the selected window. Tab reaches the separate Park and Restore buttons. Show system opens live CPU and memory gauges that sample every two seconds while mounted. Escape closes the palette. Close the preview with Ctrl+C in its terminal or run `qs -p shell/PreviewWindow.qml ipc call jarvis-hud-preview stop`. The preview only accepts display data and local HUD lifecycle events. Its socket lives in your private session runtime directory. Text, progress, tables, charts, and generated views are available. Generated form fields work locally.

On a running Hyprland desktop, run `jarvis-de` to start the JARVIS Live Shell, `jarvis-de --commands` to open its palette, or `jarvis-de --check` to check its status. This launches only the JARVIS shell; it does not install Omarchy hooks, start another session, or change Omarchy settings.

The packaged **JARVIS Desktop** login is separate. It starts Hyprland with `display_server/hypr/jarvis-desktop.lua`, which launches the shell through `/usr/bin/jarvis-de`. The config does not source the user's Omarchy Hyprland files, and this standalone session does not read Omarchy's `shell.json`.

Build it with `packaging/build-jarvis-de`; choose **JARVIS Desktop** only when intentionally starting that separate session.

