hl.monitor({ output = "", mode = "preferred", position = "auto", scale = "auto" })
hl.config({
    ecosystem = { no_update_news = true },
    misc = { disable_hyprland_logo = true, disable_splash_rendering = true },
    general = {
        gaps_in = 4, gaps_out = 8, border_size = 2,
        col = { active_border = "rgba(62f7ffee)", inactive_border = "rgba(26405a88)" },
    },
    decoration = { rounding = 8 },
})

-- Keep the shell, shortcuts and session marker on the same release, including checkout logins.
local desktop = '"$JARVIS_DE_ROOT/bin/jarvis-de"'
local hud = 'qs --path "$JARVIS_DE_HUD_ENTRY" ipc call jarvis-hud-preview '
local handoff = '"$JARVIS_DE_ROOT/scripts/omarchy_desktop.py"'
hl.on("hyprland.start", function()
    hl.exec_cmd("dbus-update-activation-environment --systemd WAYLAND_DISPLAY DISPLAY HYPRLAND_INSTANCE_SIGNATURE XDG_CURRENT_DESKTOP XDG_SESSION_DESKTOP XDG_SESSION_TYPE")
    hl.exec_cmd(handoff .. " claim")
    hl.exec_cmd(desktop)
    hl.exec_cmd('hypridle -c "$JARVIS_DE_ROOT/display_server/hypr/idle.conf"')
    if liveIso then hl.exec_cmd("/opt/voice-os/start-setup") end
end)

hl.bind("SUPER + SPACE", hl.dsp.exec_cmd(hud .. "togglePalette"))
hl.bind("SUPER + N", hl.dsp.exec_cmd(hud .. "toggleNotifications"))
hl.bind("SUPER + L", hl.dsp.exec_cmd('"$JARVIS_DE_ROOT/bin/jarvis-lock"'))
hl.bind("SUPER + SHIFT + J", hl.dsp.exec_cmd(desktop))
hl.bind("SUPER + Return", hl.dsp.exec_cmd("foot"))
hl.bind("SUPER + E", hl.dsp.exec_cmd("folio"))
if liveIso then hl.bind("SUPER + P", hl.dsp.exec_cmd("/opt/voice-os/projects")) end
hl.bind("Print", hl.dsp.exec_cmd('region=$(slurp) && grim -g "$region" - | wl-copy --type image/png'))

hl.bind("SUPER + Q", hl.dsp.window.close())
hl.bind("ALT + F4", hl.dsp.window.close())
hl.bind("SUPER + F", hl.dsp.window.fullscreen({ mode = "fullscreen" }))
hl.bind("SUPER + T", hl.dsp.window.float({ action = "toggle" }))
hl.bind("ALT + TAB", hl.dsp.window.cycle_next())
hl.bind("ALT + SHIFT + TAB", hl.dsp.window.cycle_next({ next = false }))
hl.bind("SUPER + mouse:272", hl.dsp.window.drag(), { mouse = true })
hl.bind("SUPER + mouse:273", hl.dsp.window.resize(), { mouse = true })
hl.bind("SUPER + H", hl.dsp.workspace.toggle_special("vault"))
hl.bind("SUPER + SHIFT + H", hl.dsp.window.move({ workspace = "special:vault", follow = false }))
for _, direction in ipairs({ "left", "right", "up", "down" }) do
    hl.bind("SUPER + " .. direction, hl.dsp.focus({ direction = direction }))
    hl.bind("SUPER + SHIFT + " .. direction, hl.dsp.window.swap({ direction = direction }))
end
for i = 1, 10 do
    local key = i % 10
    hl.bind("SUPER + " .. key, hl.dsp.focus({ workspace = i }))
    hl.bind("SUPER + SHIFT + " .. key, hl.dsp.window.move({ workspace = i }))
end

hl.bind("XF86AudioRaiseVolume", hl.dsp.exec_cmd("wpctl set-volume -l 1 @DEFAULT_AUDIO_SINK@ 5%+"), { repeating = true })
hl.bind("XF86AudioLowerVolume", hl.dsp.exec_cmd("wpctl set-volume @DEFAULT_AUDIO_SINK@ 5%-"), { repeating = true })
hl.bind("XF86AudioMute", hl.dsp.exec_cmd("wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle"))
hl.bind("XF86AudioMicMute", hl.dsp.exec_cmd("wpctl set-mute @DEFAULT_AUDIO_SOURCE@ toggle"))
hl.bind("XF86MonBrightnessUp", hl.dsp.exec_cmd("brightnessctl -c backlight set 5%+"), { repeating = true })
hl.bind("XF86MonBrightnessDown", hl.dsp.exec_cmd("brightnessctl -c backlight -n 1 set 5%-"), { repeating = true })
hl.bind("XF86AudioPlay", hl.dsp.exec_cmd("playerctl play-pause"))
hl.bind("XF86AudioPause", hl.dsp.exec_cmd("playerctl pause"))
hl.bind("XF86AudioNext", hl.dsp.exec_cmd("playerctl next"))
hl.bind("XF86AudioPrev", hl.dsp.exec_cmd("playerctl previous"))
-- Restore Omarchy config on session end
hl.on("hyprland.shutdown", function()
    hl.exec_cmd(handoff .. " restore")
end)
