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

function color(state) {
  var key = String(state || "").toLowerCase().trim()
  return COLORS[ALIASES[key] || key] || COLORS.idle
}

// Darker partner for the aura gradient, derived from the same state colour.
function secondary(state) {
  var hex = color(state).slice(1)
  function mix(v) { return Math.round(v * 0.55 + 20).toString(16).padStart(2, "0") }
  return "#" + mix(parseInt(hex.slice(0, 2), 16))
             + mix(parseInt(hex.slice(2, 4), 16))
             + mix(parseInt(hex.slice(4, 6), 16))
}
