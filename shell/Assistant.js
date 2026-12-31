// Missing readings arrive as null. Never coerce them to a 0% measurement.
function percent(value) {
  return Number.isFinite(value) && value >= 0 && value <= 100 ? value : -1
}

// Fit usage against elapsed seconds. Ignore brief spikes and noisy trends.
function minutesToPressure(samples) {
  if (samples.length < 10 || samples[0].used < 0) return -1
  const last = samples[samples.length - 1]
  if (last.used < 75 || last.used >= 90 || last.at - samples[0].at < 45) return -1
  let sx = 0, sy = 0, sxx = 0, syy = 0, sxy = 0
  for (const sample of samples) {
    const x = sample.at - samples[0].at
    const y = sample.used
    sx += x; sy += y; sxx += x * x; syy += y * y; sxy += x * y
  }
  const n = samples.length
  const xx = n * sxx - sx * sx, yy = n * syy - sy * sy, xy = n * sxy - sx * sy
  if (xy <= 0 || xy * xy < 0.85 * xx * yy) return -1
  const minutes = Math.ceil((90 - last.used) * xx / xy / 60)
  return minutes > 0 && minutes <= 5 ? minutes : -1
}

function reserveMinutes(level, seconds, discharging) {
  if (!discharging || level < 0) return -1
  if (level <= 15) return 0
  if (!(seconds > 0)) return -1
  return Math.floor(seconds * (level - 15) / level / 60)
}

function remaining(deadline, now) {
  return Math.max(0, Math.ceil((deadline - now) / 1000))
}

function freshSnapshot(snapshot, now) {
  const age = now - Date.parse(snapshot && snapshot.at)
  return age >= 0 && age < 4000 ? snapshot : {}
}

function suggest(status, reserve, ram, forecast, focusMinutes, hour) {
  if (reserve >= 0 && reserve < 10)
    return { key: "low", title: "Connect power", text: reserve ? `About ${reserve} min until 15% battery. Save your work before continuing.` : "Battery at or near 15%. Save your work and plug in.", action: "Power" }
  if (ram >= 90 || forecast > 0)
    return { key: "memory", title: ram >= 90 ? "Memory pressure" : "Memory is climbing", text: ram >= 90 ? `${Math.round(ram)}% in use. Review large processes before opening more apps.` : `At this rate, memory may reach 90% in ${forecast} min. Check what's growing.`, action: "Activity" }
  if (!status.voice)
    return { key: "stale", title: "Status unavailable", text: "I can't confirm the microphone state. Check the status publisher.", action: "Refresh" }
  if (status.voice === "offline")
    return { key: "", title: "Voice is off", text: "Meters and Focus work offline. Set up keys privately without turning on the microphone.", action: "Setup" }
  if (status.audio === "offline")
    return { key: "audio", title: "Audio offline", text: "The PipeWire socket is missing. Check audio before starting a call.", action: "Audio" }
  if (["error", "mic muted", "mic error"].includes(status.voice))
    return { key: "voice", title: "Voice disconnected", text: "Check your input device and connection. The orb controls the microphone.", action: "Audio" }
  if (status.projects === "offline" || status.projects === "error")
    return { key: "projects", title: "Workspace offline", text: "Project updates have stopped. Local monitoring and focus still work.", action: "Refresh" }
  if (reserve >= 0 && reserve < focusMinutes)
    return { key: "reserve", title: "Power before focus", text: `About ${reserve} min until 15%. Plug in to finish ${focusMinutes} min above reserve.`, action: "Power" }
  const greeting = hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening"
  const text = reserve >= 0 ? `About ${reserve} min until 15% battery at this draw. A ${focusMinutes} min focus session fits.` : "I’ll watch for rising memory use and voice interruptions while you work."
  return { key: "", title: greeting + ", Gopi.", text, action: "Activity" }
}

function orbCornerSize(width, height) {
  const large = Math.min(width * 0.63, height * 0.60, 440)
  return Math.max(0, Math.floor(Math.min(large * 0.27, 120, width - 40, height - 40)))
}

function orbPlacement(width, height, occupied, previous) {
  const large = Math.floor(Math.min(width * 0.63, height * 0.60, 440))
  // Small cards can share the desktop. Dock when content takes an orb's worth of space.
  const area = occupied.reduce((sum, rect) => sum + rect.width * rect.height, 0)
  if (area <= large * large)
    return {corner: "", size: large, x: (width - large) / 2, y: (height - large) / 2}

  const margin = 20
  const size = orbCornerSize(width, height)
  const corners = [
    {corner: "bottom-right", size, x: width - size - margin, y: height - size - margin},
    {corner: "bottom-left", size, x: margin, y: height - size - margin},
    {corner: "top-right", size, x: width - size - margin, y: margin},
    {corner: "top-left", size, x: margin, y: margin}
  ]
  const free = corners.filter(candidate => !occupied.some(rect =>
    candidate.x < rect.x + rect.width + 8 && candidate.x + size + 8 > rect.x &&
    candidate.y < rect.y + rect.height + 8 && candidate.y + size + 8 > rect.y))
  return free.find(candidate => candidate.corner === previous) || free[0] || corners[0]
}
function dockedOrbPosition(x, y, dx, dy, width, height, size) {
  return {
    x: Math.max(0, Math.min(Math.max(0, width - size), x + dx)),
    y: Math.max(0, Math.min(Math.max(0, height - size), y + dy))
  }
}
