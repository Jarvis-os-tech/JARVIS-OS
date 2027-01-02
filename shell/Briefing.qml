import QtQuick
import Quickshell
import Quickshell.Wayland
import "Assistant.js" as Assistant
import "style" as Theme

Rectangle {
  id: root
  required property date now
  required property var status
  required property Telemetry telemetry
  required property bool selected
  signal refreshRequested()
  readonly property alias controls: actions
  property double deadline: 0
  readonly property int seconds: Math.min(1500, Assistant.remaining(deadline, now.getTime()))
  readonly property bool finished: deadline > 0 && seconds === 0
  readonly property int focusMinutes: seconds ? Math.ceil(seconds / 60) : 25
  readonly property var advice: Assistant.suggest(status, telemetry.reserve, telemetry.memory, telemetry.forecast, focusMinutes, now.getHours())
  readonly property string incident: advice.key
  readonly property color ink: incident ? Theme.Style.warning : Theme.Style.accent
  property var lastNotice: ({})
  width: 260
  height: 244
  radius: 20
  color: Theme.Style.surface
  border.color: Qt.alpha(ink, 0.28)

  function act() {
    switch (advice.action) {
      case "Activity": Quickshell.execDetached(["omarchy", "launch", "or", "focus", "tui", "btop"]); break
      case "Power": Quickshell.execDetached(["omarchy-shell", "shell", "toggle", "omarchy.power"]); break
      case "Audio": Quickshell.execDetached(["omarchy-shell", "shell", "toggle", "omarchy.audio"]); break
      case "Setup": Quickshell.execDetached(["omarchy", "launch", "or", "focus", "tui", "--app-id=org.jarvis.setup", Quickshell.env("HOME") + "/.local/bin/jarvis", "setup"]); break
      case "Refresh": refreshRequested(); break
    }
  }

  // Only sustained incidents cross into app windows. Never take input or play sound.
  onIncidentChanged: {
    if (notice.kind && notice.kind !== "focus") hide.stop()
    if (incident) confirm.restart()
    else confirm.stop()
  }
  onFinishedChanged: if (finished) notice.showMessage("focus", "Focus complete. Take a short break.")
  onSelectedChanged: if (!selected) { hide.stop(); confirm.stop(); deadline = 0 }
  Timer {
    id: confirm
    interval: 8000
    onTriggered: {
      const key = root.incident
      if (!root.selected || !key || Date.now() - (root.lastNotice[key] || 0) < 600000) return
      root.lastNotice[key] = Date.now()
      notice.showMessage(key, root.advice.title + "  ·  " + root.advice.text)
    }
  }
  Timer { id: hide; interval: 7500 }
  PanelWindow {
    id: notice
    property string kind: ""
    function showMessage(key, text) {
      kind = key
      message.text = text
      hide.restart()
    }
    visible: root.selected && hide.running
    anchors.top: true
    margins.top: 56
    WlrLayershell.namespace: "jarvis.notice"
    WlrLayershell.layer: WlrLayer.Top
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
    exclusionMode: ExclusionMode.Ignore
    mask: Region {}
    color: "transparent"
    implicitWidth: Math.min(480, screen.width - 32)
    implicitHeight: message.implicitHeight + 32
    Rectangle {
      anchors.fill: parent
      color: "#f806151e"
      radius: 14
      border.color: notice.kind === "focus" ? "#59ede3" : "#ffd58a"
      Text {
        id: message
        anchors.centerIn: parent
        width: parent.width - 40
        wrapMode: Text.WordWrap
        horizontalAlignment: Text.AlignHCenter
        color: "#e5f7f3"
        font.family: "Inter"
        font.pixelSize: 14
      }
    }
  }

  Text {
    x: 22; y: 20
    text: root.incident ? "ATTENTION" : "BRIEFING"
    color: root.ink
    font.family: "Inter"
    font.pixelSize: 11
    font.letterSpacing: 2
  }
  Row {
    anchors.right: parent.right
    anchors.rightMargin: 22
    y: 23
    spacing: 3
    Repeater {
      model: 5
      Rectangle {
        width: 3
        height: [4, 8, 12, 8, 4][index]
        y: (8 - height) / 2
        radius: 1.5
        color: root.ink
      }
    }
  }
  Text {
    x: 22; y: 48
    width: 216
    height: 28
    text: root.incident ? root.advice.title : root.finished ? "Focus complete" : root.seconds ? "Focus in progress" : root.advice.title
    color: "#e5f7f3"
    font.family: "Inter"
    font.pixelSize: 20
    font.weight: Font.DemiBold
    fontSizeMode: Text.Fit
    minimumPixelSize: 15
  }
  Text {
    x: 22; y: 86
    width: 216
    text: root.incident ? root.advice.text : root.finished ? "Take a short break. Start another session when you’re ready." : root.seconds ? "I’ll let you know when time is up, even while you’re in another app." : root.advice.text
    wrapMode: Text.WordWrap
    color: "#c5dce4"
    font.family: "Inter"
    font.pixelSize: 14
    lineHeight: 1.25
  }
  Rectangle {
    x: 22; y: 174
    width: 216
    height: 2
    color: "#243e4c"
    Rectangle {
      width: root.deadline ? parent.width * (1 - root.seconds / 1500) : 0
      height: 2
      color: "#c4a6ff"
    }
  }
  Row {
    id: actions
    x: 22; y: 190
    spacing: 8
    HudButton {
      width: 122
      ink: "#d1baff"
      label: root.finished ? "Dismiss" : root.seconds ? "End  " + Math.floor(root.seconds / 60) + ":" + String(root.seconds % 60).padStart(2, "0") : "Focus  25 min"
      onActivated: root.deadline = root.deadline ? 0 : Date.now() + 1500000
    }
    HudButton {
      width: 86
      ink: root.ink
      label: root.advice.action
      onActivated: root.act()
    }
  }
}
