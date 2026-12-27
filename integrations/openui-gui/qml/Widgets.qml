import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import Quickshell.Wayland

PanelWindow {
  id: root
  color: "transparent"
  WlrLayershell.namespace: root.namespace + ".widgets"
  WlrLayershell.layer: WlrLayer.Top
  WlrLayershell.keyboardFocus: WlrKeyboardFocus.OnDemand
  exclusionMode: ExclusionMode.Ignore
  visible: root.floatingIds.length > 0 || root.canvasIds.length > 0
  implicitWidth: Math.min(1060, screen.width)
  implicitHeight: Math.min(756, screen.height - 64)

  readonly property string namespace: Quickshell.env("OPENUI_NAMESPACE") || "jarvis"
  readonly property string backend: Quickshell.env("OPENUI_BACKEND") || (Quickshell.env("HOME") + "/openui-gui/python/backend.py")
  readonly property string runtimeRoot: Quickshell.env("XDG_RUNTIME_DIR") || ""

  FileView {
    id: snapshot
    path: root.runtimeRoot ? (root.runtimeRoot + "/" + root.namespace + "/widgets.json") : ""
    watchChanges: true
    printErrors: false
    onFileChanged: this.reload()
    onLoaded: root.applySnapshot(text())
  }

  property var widgetMap: ({})
  property var floatingIds: []
  property var canvasIds: []
  property string activeWidgetId: ""
  property int canvasColumns: width >= 900 ? 2 : 1
  property var cmdQueue: []

  function arraysEqual(a, b) {
    if (a.length !== b.length) return false
    for (var i = 0; i < a.length; i++) {
      if (a[i] !== b[i]) return false
    }
    return true
  }

  function applySnapshot(raw) {
    var data
    try {
      data = JSON.parse(raw)
    } catch (e) {
      return
    }
    var list = Array.isArray(data.visible) ? data.visible : []
    var nextMap = {}
    var nextFloating = []
    var nextCanvas = []
    for (var i = 0; i < list.length; i++) {
      var item = list[i]
      if (!item || !item.id) continue
      nextMap[item.id] = item
      if (item.floating) nextFloating.push(item.id)
      else nextCanvas.push(item.id)
    }
    // Update map values first, then only replace ID arrays when membership/order
    // changes so active delegates keep keyboard focus and cursor position.
    root.widgetMap = nextMap
    root.activeWidgetId = typeof data.active_widget_id === "string" ? data.active_widget_id : ""
    if (!arraysEqual(root.floatingIds, nextFloating)) root.floatingIds = nextFloating
    if (!arraysEqual(root.canvasIds, nextCanvas)) root.canvasIds = nextCanvas
  }

  function enqueue(args) {
    root.cmdQueue.push(args)
    flushQueue()
  }

  function flushQueue() {
    if (backendProc.running || root.cmdQueue.length === 0) return
    var next = root.cmdQueue.shift()
    backendProc.command = ["python3", "-I", root.backend].concat(next)
    backendProc.running = true
  }

  function touch(id, active) {
    if (!id) return
    enqueue(["interact", id, active ? "on" : "off"])
  }

  function saveState(id, values) {
    if (!id) return
    enqueue(["manage", id, "state", "--data", JSON.stringify(values || {})])
  }

  function togglePin(id, pinned) {
    if (!id) return
    enqueue(["manage", id, pinned ? "unpin" : "pin"])
  }

  function dismiss(id) {
    if (!id) return
    enqueue(["manage", id, "dismiss"])
  }

  function submit(id, prompt, values) {
    if (!id) return
    enqueue(["submit", id, prompt, "--state", JSON.stringify(values || {})])
  }

  Process {
    id: backendProc
    stdout: StdioCollector { id: out }
    stderr: StdioCollector {}
    onExited: code => {
      try {
        var result = JSON.parse(out.text)
        if (code !== 0 || result.ok === false) {
          console.error("Widget backend rejected request:", result.error || result)
        }
      } catch (e) {
        if (code !== 0) console.error("Widget backend failed with exit code:", code)
      }
      root.flushQueue()
    }
  }

  Item {
    anchors.fill: parent

    // Canvas widgets: grouped grid filling the surface.
    ScrollView {
      id: canvasScroll
      anchors.fill: parent
      visible: root.canvasIds.length > 0
      clip: true
      GridLayout {
        id: grid
        width: canvasScroll.availableWidth
        columns: root.canvasColumns
        rowSpacing: 16; columnSpacing: 16
        Repeater {
          model: root.canvasIds
          WidgetCard {
            required property string modelData
            readonly property var entry: root.widgetMap[modelData] || ({id: modelData, kind: "text", title: "", data: {}})
            Layout.fillWidth: true
            Layout.preferredWidth: 440
            Layout.preferredHeight: implicitHeight
            widget: entry
            savedState: entry.state || ({})
            isActive: modelData === root.activeWidgetId
            onPinToggled: root.togglePin(modelData, !!entry.pinned)
            onDismissRequested: root.dismiss(modelData)
            onInteracted: active => root.touch(modelData, active)
            onStateEdited: values => root.saveState(modelData, values)
            onSubmitted: (prompt, values) => root.submit(modelData, prompt, values)
          }
        }
      }
    }

    // Floating widgets: layered overlay cards keyed stably by widget ID.
    Repeater {
      model: root.floatingIds
      Item {
        required property string modelData
        required property int index
        readonly property var entry: root.widgetMap[modelData] || ({id: modelData, kind: "text", title: "", data: {}})
        width: 440
        height: Math.min(560, floatingCard.implicitHeight)
        x: Math.max(20, Math.min(root.width - width, 40 + 50 * index))
        y: Math.max(20, Math.min(root.height - height, 40 + 40 * index))
        WidgetCard {
          id: floatingCard
          anchors.fill: parent
          widget: entry
          savedState: entry.state || ({})
          isActive: modelData === root.activeWidgetId
          onPinToggled: root.togglePin(modelData, !!entry.pinned)
          onDismissRequested: root.dismiss(modelData)
          onInteracted: active => root.touch(modelData, active)
          onStateEdited: values => root.saveState(modelData, values)
          onSubmitted: (prompt, values) => root.submit(modelData, prompt, values)
        }
      }
    }
  }
}
