.pragma library

// One canonical colour per JARVIS voice state, shared by every shell surface
// that indicates state (aura, status pill, island tone, companion).
var COLORS = {
  idle: "#00f0a8",
  listening: "#3b82f6",
  thinking: "#facc15",
  speaking: "#f97316",
  complete: "#34d399",
  standby: "#64748b",
  muted: "#d1baff",
  connecting: "#818cf8",
  error: "#ef4444",
  offline: "#8b99ae"
};

// State names from individual state machines that share a canonical colour.
var ALIASES = {
  ready: "idle",
  live: "idle",
  processing: "thinking",
  working: "thinking",
  disabled: "muted",
  "mic muted": "muted",
  microphone_muted: "muted",
  microphone_silent: "muted",
  ducked: "listening",
  barged_in: "listening",
  reconnecting: "connecting",
  alert: "error",
  "mic error": "error"
};
function parseThemeColors(text) {
  var out = {}
  var re = /^\s*([A-Za-z0-9_]+)\s*=\s*"(#[0-9A-Fa-f]{6})"\s*$/gm
  var m
  while ((m = re.exec(String(text || ""))) !== null) out[m[1]] = m[2]
  return out
}

function themePalette(colors) {
  colors = colors || {}
  var used = {}
  function pick(state, themeKey) {
    var value = String(colors[themeKey] || COLORS[state])
    if (used[value.toLowerCase()]) {
      value = COLORS[state]
      if (used[value]) {
        for (var key in COLORS) {
          if (!used[COLORS[key]]) {
            value = COLORS[key]
            break
          }
        }
      }
    }
    used[value.toLowerCase()] = true
    return value
  }
  return {
    idle: pick("idle", "green"),
    listening: pick("listening", "accent"),
    thinking: pick("thinking", "yellow"),
    speaking: pick("speaking", "orange"),
    complete: pick("complete", "bright_green"),
    standby: pick("standby", "muted"),
    muted: pick("muted", "magenta"),
    connecting: pick("connecting", "blue"),
    error: pick("error", "red"),
    offline: pick("offline", "dark_foreground")
  }
}

function color(state, palette) {
  var key = String(state || "").toLowerCase().trim()
  key = ALIASES[key] || key
  return palette && palette[key] || COLORS[key] || COLORS.idle
}
function secondary(state, palette) {
  var hex = String(color(state, palette)).slice(1)
  function mix(v) { return Math.round(v * 0.55 + 20).toString(16).padStart(2, "0") }
  return "#" + mix(parseInt(hex.slice(0, 2), 16))
             + mix(parseInt(hex.slice(2, 4), 16))
             + mix(parseInt(hex.slice(4, 6), 16))
}
