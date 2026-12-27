import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import "../shell" as Native
import "TaskEvents.js" as Tasks

Item {
  id: root
  property var tasks: Tasks.initial()
  property bool tasksOpen: false
  property bool inputOpen: false
  readonly property string release: identity.loaded ? identity.text().trim() : ""
  property string controls: ""
  Native.ApplicationStage { id: stage }
  Native.VoiceOrb {
    id: orb
    widgetRects: panel.rects
    onVisibleChanged: if (!visible) { root.inputOpen = false; root.tasksOpen = false; root.controls = "" }
  }
  Native.Widgets { id: panel; readings: orb.status.readings || ({}) }
  FileView {
    id: identity
    path: (Quickshell.env("XDG_CONFIG_HOME") || Quickshell.env("HOME") + "/.config")
          + "/omarchy/plugins/jarvis.widgets/release"
    printErrors: false
  }
  IpcHandler {
    target: "jarvis-canvas"
    function status(): string {
      return JSON.stringify({ok: true, engine: "jarvis-native-v1", visible: orb.visible, release: root.release})
    }
    function control(action: string): string {
      if (!orb.visible) return JSON.stringify({ok: false, error: "JARVIS theme is not selected"})
      switch (action) {
        case "open": panel.showDeck(true); break
        case "close": panel.showDeck(false); root.tasksOpen = false; root.inputOpen = false; root.controls = ""; break
        case "showSystem": case "showMedia": case "showAudio": case "showDevices":
          root.controls = action; break
        case "input": root.inputOpen = true; input.takeFocus(); break
        case "closeInput": root.inputOpen = false; break
        case "showTasks": root.tasksOpen = true; break
        default: return JSON.stringify({ok: false, error: "Unknown canvas command"})
      }
      return JSON.stringify({ok: true, mounted: root.tasksOpen})
    }
    function desktop(payload: string): string {
      if (!orb.visible) return JSON.stringify({ok: false, error: "JARVIS theme is not selected"})
      try {
        const arg = JSON.parse(payload)
        switch (arg.action) {
          case "applications":
            return JSON.stringify({ok: true, applications: stage.findApps(arg.query || "").map(app => ({id: app.id, name: app.name}))})
          case "windows": return JSON.stringify({ok: true, windows: stage.listWindows()})
          case "launch": return JSON.stringify(stage.launch(arg.id))
          default: return JSON.stringify(stage.control(arg.action, arg.address))
        }
      } catch (e) { return JSON.stringify({ok: false, error: "Invalid desktop request"}) }
    }
    function move(id: string, x: string, y: string): string {
      return JSON.stringify({ok: orb.visible && panel.moveCard(id, Number(x), Number(y))})
    }
    function taskEvents(batch: string): string {
      try {
        const next = Tasks.apply([], root.tasks, JSON.parse(batch), Date.now())
        root.tasks = next.state
        return JSON.stringify({ok: true, accepted: next.accepted, mounted: root.tasksOpen})
      } catch (e) { return JSON.stringify({ok: false, error: "Invalid task snapshot"}) }
    }
  }
  PanelWindow {
    visible: orb.visible && root.controls !== ""
    color: "#06151e"
    implicitWidth: 420
    implicitHeight: tools.implicitHeight + 32
    WlrLayershell.namespace: "jarvis.controls"
    Column {
      id: tools
      anchors.centerIn: parent
      width: parent.width - 32
      spacing: 12
      Native.ActionButton { text: qsTr("Close"); onClicked: root.controls = "" }
      Loader {
        width: parent.width
        sourceComponent: root.controls === "showSystem" ? meters : root.controls === "showAudio" ? audio
                       : root.controls === "showMedia" ? media : root.controls === "showDevices" ? devices : null
      }
    }
    Component { id: meters; Native.LiveMeters { meters: ["cpu", "memory", "battery", "audio", "network"]; readings: panel.readings } }
    Component { id: audio; Native.AudioControls {} }
    Component { id: devices; Native.DeviceControls {} }
    Component { id: media; Native.MediaControls {} }
  }
  PanelWindow {
    visible: orb.visible && root.tasksOpen
    color: "transparent"
    implicitWidth: 420
    implicitHeight: Math.min(540, taskCard.implicitHeight)
    WlrLayershell.namespace: "jarvis.tasks"
    Native.WidgetCard {
      id: taskCard
      anchors.fill: parent
      widget: Tasks.panel(root.tasks)
      onDismissRequested: root.tasksOpen = false
    }
  }
  PanelWindow {
    visible: orb.visible && root.inputOpen
    color: "transparent"
    implicitWidth: 540
    implicitHeight: input.implicitHeight
    WlrLayershell.namespace: "jarvis.input"
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.Exclusive
    InputBar {
      id: input
      anchors.fill: parent
      busy: send.running
      onEdited: value => draft = value
      Keys.onEscapePressed: root.inputOpen = false
      onSubmitted: value => {
        send.command = [Quickshell.env("HOME") + "/.local/bin/jarvis", "send", "--", value]
        send.running = true
      }
    }
    Process {
      id: send
      onExited: code => {
        if (code) input.error = "Could not send to voice service"
        else { input.error = ""; input.draft = ""; root.inputOpen = false }
      }
    }
  }
}
