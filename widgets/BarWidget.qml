import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Ui

BarWidget {
  id: root
  moduleName: "jarvis.widgets"
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight
  property string voiceState: "unavailable"

  function applyVoiceState(raw) {
    try {
      const state = JSON.parse(raw).state
      voiceState = ["idle", "listening", "speaking", "thinking", "standby",
                    "muted", "connecting", "offline", "microphone_muted",
                    "microphone_silent", "ducked", "barged_in"].includes(state)
        ? state : "unavailable"
    } catch (e) {
      voiceState = "unavailable"
    }
  }

  Socket {
    id: voiceStatus
    path: Quickshell.env("XDG_RUNTIME_DIR") + "/jarvis/control.sock"
    parser: SplitParser {
      splitMarker: "\n"
      onRead: data => root.applyVoiceState(data)
    }
    onConnectionStateChanged: {
      if (connected) {
        write(JSON.stringify({command: "subscribe"}) + "\n")
        flush()
      } else {
        root.voiceState = "unavailable"
      }
    }
    Component.onCompleted: connected = true
  }

  FileView {
    id: voiceStateFile
    path: Quickshell.env("XDG_RUNTIME_DIR") + "/jarvis/state.json"
    watchChanges: true
    printErrors: false
    onFileChanged: this.reload()
    onLoaded: if (!voiceStatus.connected) voiceStatus.connected = true
  }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: "J"
    tooltipText: "JARVIS"
    active: ["listening", "speaking", "thinking"].includes(root.voiceState)
    onPressed: function(mouseButton) {
      if (mouseButton === Qt.LeftButton)
        root.bar.run("omarchy-shell jarvis-canvas control open")
    }
  }
}
