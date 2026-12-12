# JARVIS desktop

Jarvis Live Shell runs inside an existing Omarchy/Hyprland login. It uses the
current Omarchy bar and the same compositor and session identity. The Jarvis
canvas draws the black desktop without changing the user's theme or wallpaper
configuration. The live widget backend uses the active Jarvis runtime record.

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

On the installed Omarchy system, run `jarvis-de` to activate the JARVIS shell or `jarvis-de --commands` to open its palette. Type an application name directly, select a result and press Enter. Run `jarvis-de --check` for the shell's live status. The post-boot hook activates the same shell at login.

On a clean preview, `python -m widgets.test_emit demo` sends six temporary cards across the two rails. Check that five mount and the remaining card appears in the overflow strip. **Show system** displays CPU, memory, the first thermal zone reading, Wi-Fi connection state, and Gemini connectivity.

The Omarchy preview exercises the widget stage without taking ownership of the existing desktop. The managed voice release needs the updated widget controller and tool manifest for spoken app-stage and widget commands. Automatic app promotion from a widget, native system controls, approvals, and session installation are separate integration milestones.

## Install into Omarchy

Build the Arch package with `packaging/build-jarvis-de`, then install it using
`sudo pacman -U <package-file>`. While logged into Omarchy, run:

```bash
jarvis-de --install-hook
jarvis-de
jarvis-de --check
```

The first command opts this user into starting Jarvis at normal Omarchy login.
It is safe to repeat and will not replace an unrelated or older-checkout hook.
The package no longer installs a Wayland session entry; upgrading with pacman
removes the old package-owned entry. If an older hook points to another checkout,
inspect the link and back it up outside the hooks directory before replacing it.
Do not delete hand-written hooks, Omarchy settings or saved widget state.

To roll back, remove only the hook symlink installed by `--install-hook` (or put
the verified previous hook back), then log out and back into Omarchy. This does
not change the selected theme or wallpaper. Keep the development preview closed
when testing the installed shell.
