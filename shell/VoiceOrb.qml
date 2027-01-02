pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import Quickshell.Hyprland
import "Assistant.js" as Assistant
import "style" as Theme
import "StateColors.js" as StateColors

PanelWindow {
  id: orb
  color: "transparent"
  WlrLayershell.namespace: "jarvis.voice"
  WlrLayershell.layer: compact ? WlrLayer.Top : WlrLayer.Bottom
  WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
  anchors { top: true; left: true; right: true; bottom: true }
  exclusionMode: ExclusionMode.Ignore
  mask: Region {
    // The button stays centered locally while its parent moves across the layer.
    x: orbit.x + toggle.x
    y: orbit.y + toggle.y
    width: toggle.width
    height: toggle.height
    Region { item: briefing.visible ? briefing.controls : null }
  }
  visible: selection.loaded && selection.text().trim() === "jarvis"

  readonly property var monitor: Hyprland.monitors.values.find(m => m.name === screen?.name)
  property var placement: ({corner: "", x: 0, y: 0, size: 0})
  readonly property bool compact: placement.corner !== ""
  property bool dragging: false
  property bool reducedMotion: false
  property var dockedPosition: null
  onWidthChanged: updatePlacement()
  onHeightChanged: updatePlacement()
  onOccupiedChanged: updatePlacement()
  property int windowTick: 0
  Component.onCompleted: updatePlacement()
  function updatePlacement() {
    if (!screen || !occupied) return
    const next = Assistant.orbPlacement(screen.width, screen.height, occupied, previousCorner)
    if (next.corner) {
      if (dockedPosition) {
        dockedPosition = Assistant.dockedOrbPosition(dockedPosition.x, dockedPosition.y, 0, 0,
                                                     screen.width, screen.height, next.size)
        next.x = dockedPosition.x
        next.y = dockedPosition.y
      } else if (widgetRects.some(rect =>
          next.x < rect.x + rect.width && next.x + next.size > rect.x &&
          next.y < rect.y + rect.height && next.y + next.size > rect.y)) {
        next.x = (screen.width - next.size) / 2
      }
    } else {
      dockedPosition = null
    }
    placement = next
    if (next.corner && previousCorner !== next.corner) previousCorner = next.corner
  }
  function moveDockedOrb(dx, dy) {
    if (!compact || !screen) return
    const current = dockedPosition || placement
    dockedPosition = Assistant.dockedOrbPosition(current.x, current.y, dx, dy,
                                                 screen.width, screen.height, placement.size)
    placement = ({corner: placement.corner, x: dockedPosition.x, y: dockedPosition.y, size: placement.size})
  }
  property string previousCorner: ""
  required property var widgetRects
  property var status: ({})
  readonly property string voice: status.voice || "unavailable"
  readonly property string activeState: {
    if (voice === "muted" && voiceActivity.state === "speaking") return "speaking"
    if (!voiceAwake)
      return voice === "local wake" ? "standby"
        : ["live", "connecting"].includes(voice) ? voice : "offline"
    const raw = String(voiceActivity.state || "").toLowerCase().trim()
    if (["listening", "speaking", "thinking", "processing", "complete", "standby",
      "muted", "connecting", "error", "alert", "offline", "microphone_muted",
      "microphone_silent", "ducked", "barged_in"].includes(raw))
      return raw
    return voiceActivity.tools > 0 ? "thinking" : "idle"
  }
  readonly property color accent: stateColor(orb.activeState)
  readonly property var occupied: {
    void windowTick
    const areas = []
    if (monitor) {
      for (const window of Hyprland.toplevels.values) {
        const data = window.lastIpcObject
        const workspaceId = monitor.activeWorkspace ? monitor.activeWorkspace.id : -1
        if ((window.workspace ? window.workspace.id : -2) !== workspaceId && !(data && data.pinned)) continue
        if (!window.monitor) {
          areas.push({x: 0, y: 0, width: screen.width, height: screen.height})
          continue
        }
        if (window.monitor.name !== monitor.name) continue
        if (data && (data.mapped === false || data.hidden)) continue
        if (!data || !data.at || !data.size || data.size[0] <= 0 || data.size[1] <= 0) {
          areas.push({x: 0, y: 0, width: screen.width, height: screen.height})
          continue
        }
        areas.push({x: data.at[0] - monitor.x, y: data.at[1] - monitor.y,
                    width: data.size[0], height: data.size[1]})
      }
    }
    // Side cards leave the center free. App windows and centered panels dock the orb.
    const span = Math.min(screen.width * 0.63, screen.height * 0.60, 440)
    const left = (screen.width - span) / 2
    if (areas.length || widgetRects.some(rect => rect.x < left + span && rect.x + rect.width > left)) {
      areas.push(...widgetRects)
    }
    return areas
  }

  Timer {
    interval: 500
    running: orb.visible && !!orb.monitor
    repeat: true
    onTriggered: {
      orb.windowTick++
      Hyprland.refreshToplevels()
    }
  }

  // Hide as soon as Omarchy switches, before its deferred theme hooks run.
  FileView {
    id: selection
    path: Quickshell.env("HOME") + "/.local/state/omarchy/current/theme.name"
    watchChanges: true
    onFileChanged: this.reload()
  }

  function stateColor(state) {
    return StateColors.color(state, Theme.Style.voiceColors)
  }

  FileView {
    id: snapshot
    path: Quickshell.env("XDG_RUNTIME_DIR") + "/jarvis/status.json"
    watchChanges: true
    printErrors: false
    onFileChanged: this.reload()
    onLoadFailed: orb.status = ({})
    onLoaded: {
      try {
        const next = JSON.parse(text())
        orb.status = Assistant.freshSnapshot(next, Date.now())
      } catch (e) {
        orb.status = ({})
      }
    }
  }
  Timer {
    interval: 1000
    running: true
    repeat: true
    onTriggered: {
      if (!Assistant.freshSnapshot(orb.status, Date.now()).at) {
        orb.status = ({})
        snapshot.reload()
      }
    }
  }
  FileView {
    id: voiceActivity
    path: Quickshell.env("XDG_RUNTIME_DIR") + "/jarvis/state.json"
    watchChanges: true
    printErrors: false
    property string state: "idle"
    property int tools: 0
    onFileChanged: this.reload()
    onLoaded: {
      try {
        const next = JSON.parse(text())
        state = String(next.state || "")
        tools = Number(next.tools_in_flight) || 0
      } catch (e) {
        state = "idle"
        tools = 0
      }
    }
    onLoadFailed: { state = "idle"; tools = 0 }
  }
  readonly property bool voiceAwake: ["live", "local wake"].includes(orb.voice)
  readonly property bool voiceListening: voiceAwake && voiceActivity.state === "listening"

  Process {
    id: voiceToggle
    command: [Quickshell.env("HOME") + "/.local/bin/jarvis-voice", "listen", "toggle-mic"]
  }

  SystemClock {
    id: clock
    precision: briefing.deadline > 0 ? SystemClock.Seconds : SystemClock.Minutes
  }
  Column {
    anchors.horizontalCenter: parent.horizontalCenter
    y: 54
    spacing: 7
    visible: !orb.compact
    Text {
      anchors.horizontalCenter: parent.horizontalCenter
      text: "JARVIS"
      font.family: "Inter"
      font.pixelSize: 23
      font.weight: Font.Medium
      font.letterSpacing: 12
      color: "#e5f7f3"
      style: Text.Outline
      styleColor: "#80031019"
    }
    Rectangle {
      anchors.horizontalCenter: parent.horizontalCenter
      width: label.implicitWidth + 38
      height: 30
      radius: 15
      color: "#ee06151e"
      border.color: Qt.alpha(orb.accent, 0.42)
      Text {
        id: label
        anchors.centerIn: parent
        text: toggle.containsMouse ? "TOGGLE MIC" : "MIC  /  " + orb.voice.toUpperCase()
        font.family: "monospace"
        font.pixelSize: 12
        font.letterSpacing: 2
        color: orb.accent
      }
    }
  }

  Item {
    width: 1060
    height: 480
    anchors.centerIn: parent
    scale: Math.min(1, parent.width / width, parent.height / height)

    Telemetry {
      id: instruments
      visible: !orb.compact && orb.widgetRects.length <= 1
      x: 20
      y: 84
      now: clock.date
      sampling: orb.visible
      readings: orb.status.readings || ({})
    }
    Briefing {
      id: briefing
      visible: !orb.compact && orb.widgetRects.length <= 1
      x: 780
      y: instruments.y
      now: clock.date
      telemetry: instruments
      status: orb.status
      selected: orb.visible
      onRefreshRequested: snapshot.reload()
    }
  }
  Rectangle {
    id: strip
    visible: !orb.compact
    anchors.horizontalCenter: parent.horizontalCenter
    anchors.bottom: parent.bottom
    anchors.bottomMargin: 16
    width: orb.widgetRects.length > 1 ? 432 : 530
    height: 63
    radius: 18
    color: "#e607151f"
    border.color: "#5058b7b4"
    Row {
      anchors.centerIn: parent
      Repeater {
        model: ["voice", "memory", "control", "kernel", "audio", "projects"]
        delegate: Item {
          id: subsystem
          required property string modelData
          required property int index
          readonly property string reading: orb.status[modelData] || "—"
          width: (strip.width - 12) / 6
          height: 38
          Rectangle {
            visible: subsystem.index > 0
            width: 1
            height: 28
            anchors.verticalCenter: parent.verticalCenter
            color: "#3358b7b4"
          }
          Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: subsystem.modelData.toUpperCase()
            color: "#b1c7d1"
            font.family: "Inter"
            font.pixelSize: 10
            font.letterSpacing: 0.9
          }
          Text {
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            text: subsystem.reading
            width: parent.width - 4
            horizontalAlignment: Text.AlignHCenter
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: 9
            color: orb.stateColor(subsystem.reading)
            font.family: "monospace"
            font.pixelSize: 12
          }
        }
      }
    }
  }

  Resonator {
    id: orbit
    x: orb.placement.x
    y: orb.placement.y
    width: orb.placement.size
    height: width
    z: 1
    accent: orb.accent
    active: orb.visible && (!orb.compact || toggle.containsMouse || orb.voice === "live" || orb.voice === "connecting")
    muted: !["live", "local wake", "connecting"].includes(orb.voice)
    highlighted: toggle.containsMouse
    listening: orb.voiceListening
    reducedMotion: orb.reducedMotion
    Behavior on x { enabled: !orb.dragging; NumberAnimation { duration: 360; easing.type: Easing.OutCubic } }
    Behavior on y { enabled: !orb.dragging; NumberAnimation { duration: 360; easing.type: Easing.OutCubic } }
    Behavior on width { NumberAnimation { duration: 360; easing.type: Easing.OutCubic } }
    DragHandler {
      id: moveOrb
      enabled: orb.compact
      target: null
      property point startPosition
      onActiveChanged: {
        orb.dragging = active
        if (active) {
          startPosition = Qt.point(orbit.x, orbit.y)
          updatePosition()
        }
      }
      onTranslationChanged: if (active) updatePosition()
      function updatePosition() {
        const press = centroid.scenePressPosition
        const position = centroid.scenePosition
        orb.moveDockedOrb(startPosition.x + position.x - press.x - orb.placement.x,
                          startPosition.y + position.y - press.y - orb.placement.y)
      }
    }
    MouseArea {
      id: toggle
      anchors.centerIn: parent
      width: orb.compact ? parent.width * 0.65 : 160
      height: width
      hoverEnabled: true
      cursorShape: Qt.PointingHandCursor
      enabled: !moveOrb.active && !voiceToggle.running
      Accessible.role: Accessible.Button
      Accessible.name: "Toggle microphone, " + orb.voice
      Accessible.onPressAction: voiceToggle.running = true
      onClicked: voiceToggle.running = true
    }
  }
}