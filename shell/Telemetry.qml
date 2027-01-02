import QtQuick
import Quickshell.Services.UPower
import "Assistant.js" as Assistant
import "style" as Theme

Rectangle {
  id: root
  required property date now
  required property bool sampling
  required property var readings
  readonly property var battery: UPower.displayDevice
  readonly property real level: Assistant.percent(readings.battery)
  readonly property int reserve: Assistant.reserveMinutes(level, battery && battery.isPresent ? battery.timeToEmpty : 0, UPower.onBattery)
  readonly property real cpu: Assistant.percent(readings.cpu)
  readonly property real memory: Assistant.percent(readings.memory)
  property var history: []
  property int forecast: -1
  width: 260
  height: 244
  radius: 20
  color: Theme.Style.surface
  border.color: Qt.alpha(Theme.Style.accent, 0.28)

  function record() {
    const used = memory
    const at = Date.now() / 1000
    const last = history[history.length - 1]
    if (used < 0 || (last && (at <= last.at || at - last.at > 12))) history = []
    if (used >= 0) {
      history.push({ at, used })
      if (history.length > 18) history.shift()
    }
    forecast = Assistant.minutesToPressure(history)
  }
  onMemoryChanged: if (memory < 0) record()
  Timer {
    interval: 5000
    triggeredOnStart: true
    running: root.sampling
    repeat: true
    onTriggered: root.record()
  }

  Column {
    x: 22
    y: 20
    spacing: 5
    Text {
      text: Qt.formatDateTime(root.now, "ddd  /  dd MMM yyyy").toUpperCase()
      color: Theme.Style.accent
      font.family: "Inter"
      font.pixelSize: 11
      font.letterSpacing: 1.6
    }
    Text {
      text: Qt.formatDateTime(root.now, "HH:mm")
      color: Theme.Style.foreground
      font.family: "Inter"
      font.pixelSize: 42
      font.weight: Font.Light
    }
  }
  Column {
    x: 22
    y: 105
    spacing: 10
    Repeater {
      model: ["Processor", "Memory", "Battery"]
      delegate: Item {
        required property int index
        required property string modelData
        readonly property real value: index === 0 ? root.cpu : index === 1 ? root.memory : root.level
        readonly property color ink: index === 1 ? Theme.Style.secondary : index === 2 && root.reserve >= 0 && root.reserve < 25 ? Theme.Style.warning : Theme.Style.accent
        width: 216
        height: 28
        Text {
          text: modelData
          color: Theme.Style.mutedText
          font.family: "Inter"
          font.pixelSize: 13
        }
        Text {
          anchors.right: parent.right
          text: value < 0 ? "unknown" : Math.round(value) + "%"
          color: ink
          font.family: "monospace"
          font.pixelSize: 13
        }
        Rectangle {
          visible: value >= 0
          anchors.bottom: parent.bottom
          width: parent.width
          height: 3
          radius: 1.5
          color: Theme.Style.outline
          Rectangle {
            color: ink
            width: parent.width * Math.max(0, Math.min(1, value / 100))
            height: parent.height
            radius: parent.radius
            Behavior on width { NumberAnimation { duration: 320; easing.type: Easing.OutCubic } }
          }
        }
      }
    }
  }
  Text {
    x: 22
    y: 218
    width: 216
    text: "Output " + (root.readings.audio || "unknown") + "   ·   Network " + (root.readings.network || "unknown")
    color: Theme.Style.mutedText
    font.family: "Inter"
    font.pixelSize: 11
  }
}
