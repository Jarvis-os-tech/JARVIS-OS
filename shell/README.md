# JARVIS desktop

## JARVIS Desktop login

The JARVIS OS VM and live ISO start Live Shell as the desktop. On Arch with
the Omarchy package repository enabled, run `packaging/build-jarvis-de`.
Install the new `jarvis-desktop-environment` package from `packaging/dist`
with `sudo pacman -U <package-file>`, then choose **JARVIS Desktop** at login.
You can also run `bin/jarvis-de` from a fresh TTY with the dependencies installed.
Keep the existing login option for recovery. Do not enable a second shell service.

Hyprland manages windows. Live Shell provides the panel, applications, Orbit,
widgets, notifications and system authentication. It works offline without the
voice runtime. The live image opens voice setup separately; close it to work offline.
NetworkManager and Bluetooth need their respective system services running.

| Shortcut | Action |
| --- | --- |
| Super+Space | Search applications or enter a JARVIS command |
| Super+Return / Super+E | Open Foot / Files |
| Alt+Tab / Alt+Shift+Tab | Next / previous window |
| Super+Q or Alt+F4 | Close the focused window, not the session |
| Super+F / Super+T | Toggle fullscreen / floating |
| Super+arrow / Super+Shift+arrow | Focus / swap windows |
| Super+left or right drag | Move / resize |
| Super+1…0 / Super+Shift+1…0 | Switch workspace / move a window there |
| Super+H / Super+Shift+H | Show the vault / park a window |
| Super+N / Super+L | Notifications / lock |
| Print | Copy a selected region to the clipboard |
| Super+P | Open Projects on the live ISO |
| Super+Shift+J | Recover a stopped shell without closing apps |

Use the session menu to log out. The desktop requests a lock after five minutes
of inactivity and before sleep. `jarvis-de --check` queries the running shell.
If the shell crashes twice in a row it gets one final restart. The terminal
and recovery shortcuts are handled by Hyprland even if the panel is down.

## Running over another desktop

In an existing Hyprland session, the Live Shell leaves the current bar, notifications
and authentication to the host. It shows one rotating Orbit over black. Orbit
shrinks into a corner when an app or widget opens and recenters when the screen clears.
It reads voice state and microphone level from the existing JARVIS runtime file.
Run `bin/jarvis-de` from the checkout or use the installed `jarvis-shell.service`,
not both. Use the same widget ID to update a form without losing its edited fields.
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
