pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Wayland

PanelWindow {
  id: root
  color: "transparent"
  WlrLayershell.namespace: "jarvis.widgets"
  WlrLayershell.layer: WlrLayer.Top
  WlrLayershell.keyboardFocus: WlrKeyboardFocus.OnDemand
  anchors { top: true; left: true; right: true; bottom: true }
  exclusionMode: ExclusionMode.Ignore
  visible: selection.loaded && selection.text().trim() === "jarvis"
  mask: Region {
    item: visibilityButton.visible ? visibilityButton : null
    Region { item: root.shown[0] ?? null }
    Region { item: root.shown[1] ?? null }
    Region { item: root.shown[2] ?? null }
    Region { item: root.shown[3] ?? null }
    Region { item: root.shown[4] ?? null }
  }
  required property var readings
  readonly property string backend: Quickshell.env("HOME") + "/.local/bin/jarvis-widgets"
  property var cards: []
  readonly property var shown: deck.visible ? cards : []
  property var positions: Object.create(null)
  property int front: 0
  readonly property var rects: {
    if (!visible || !visibilityButton.visible) return []
    const rects = [Qt.rect(visibilityButton.x, visibilityButton.y, visibilityButton.width, visibilityButton.height)]
    for (const card of shown) rects.push(Qt.rect(card.x, card.y, card.width, card.height))
    return rects
  }
  readonly property bool hovered: cards.some(card => card.hovered)

  Item { id: deck; anchors.fill: parent }
  function showDeck(show) { deck.visible = show }
  function moveCard(id, x, y) {
    const card = cards.find(c => c.widget.id === id)
    if (!card || !(x >= 0 && x <= 1 && y >= 0 && y <= 1)) return false
    card.moved(x * (deck.width - card.width), y * (deck.height - card.height))
    return true
  }
  ActionButton {
    id: visibilityButton
    visible: root.cards.length > 0
    anchors.right: parent.right
    anchors.rightMargin: 22
    y: 46
    width: 116
    height: 38
    text: deck.visible ? "Hide cards" : "Show cards"
    onClicked: deck.visible = !deck.visible
  }

  Component {
    id: floatingCard
    WidgetCard {
      id: card
      required property int slotIndex
      // The first snapshot can arrive before Wayland assigns the window its size.
      property point requested: root.positions[widget.id] || root.starts[slotIndex]
      property var localEdit: null
      readings: root.readings
      width: root.cardWidth
      height: Math.min(implicitHeight, root.cards.length > 2 ? root.rowHeight : 490, deck.height - 106)
      x: Math.max(12, Math.min(requested.x, deck.width - width - 12))
      y: Math.max(94, Math.min(requested.y, deck.height - height - 12))
      onRaised: z = ++root.front
      onMoved: (nextX, nextY) => {
        requested = Qt.point(Math.round(nextX), Math.round(nextY))
        root.positions[widget.id] = Qt.point(x, y)
      }
      onPinToggled: root.enqueue(["manage", widget.id, widget.pinned ? "unpin" : "pin"])
      onDismissRequested: root.enqueue(["manage", widget.id, "dismiss"])
      onStateEdited: values => {
        localEdit = values
        savedState = values
        root.enqueue(["manage", widget.id, "state", "--state-file", "-"], values)
      }
      onSubmitted: (prompt, values) => {
        const args = ["submit", widget.id, prompt, "--state-file", "-"]
        if (widget.workspace?.startsWith("jarvis_project_")) args.push("--revision", String(widget.revision))
        root.enqueue(args, values)
      }
      function notify(message) {
        feedback = message
        clearFeedback.restart()
      }
      Timer { id: clearFeedback; interval: 2400; onTriggered: card.feedback = "" }

      function updateRecord(record, state) {
        if (!record.updated_at || record.updated_at !== widget.updated_at ||
            record.pinned !== widget.pinned || record.floating !== widget.floating) {
          // Pinning changes metadata, not the generated control tree.
          if (JSON.stringify(record.data) === JSON.stringify(widget.data)) record.data = widget.data
          widget = record
        }
        // Writers publish on load as well as save. Ignore echoes of older edits.
        if (localEdit) {
          if (root.writing(widget.id) || JSON.stringify(state) !== JSON.stringify(localEdit)) return
          localEdit = null
        }
        if (JSON.stringify(savedState) !== JSON.stringify(state)) savedState = state
      }
    }
  }

  readonly property int cardWidth: Math.min(420, Math.max(320, Math.floor(deck.width * 0.31)), deck.width - 24)
  readonly property int rowHeight: Math.floor((deck.height - 120) / 2)
  readonly property var starts: [
    Qt.point(16, 94), Qt.point(deck.width - cardWidth - 16, 94),
    Qt.point(16, 106 + rowHeight), Qt.point(deck.width - cardWidth - 16, 106 + rowHeight),
    Qt.point((deck.width - cardWidth) / 2, 144)
  ]
  function sync(data) {
    const drafts = Object.create(null)
    for (const item of data.mounted) drafts[item.id] = item.state
    for (const id of Object.keys(positions)) if (!drafts[id]) delete positions[id]

    // Retain the same QML instance (focus, scroll, stacking and position) by ID.
    const next = []
    for (const card of cards) {
      if (data.visible.some(record => record.id === card.widget.id)) next.push(card)
      else card.destroy()
    }
    for (const record of data.visible) {
      const existing = next.find(card => card.widget.id === record.id)
      if (existing) {
        existing.updateRecord(record, drafts[record.id])
      } else {
        if (record.id.startsWith("voice_")) deck.visible = true
        const slotIndex = starts.findIndex((_, i) => !next.some(card => card.slotIndex === i))
        next.push(floatingCard.createObject(deck, {
          widget: record, savedState: drafts[record.id], slotIndex, z: ++front
        }))
      }
    }
    if (cards.length !== next.length || next.some((card, i) => card !== cards[i])) cards = next
    scheduleExpiry(data.visible)
  }

  FileView {
    id: selection
    path: Quickshell.env("HOME") + "/.local/state/omarchy/current/theme.name"
    watchChanges: true
    onFileChanged: this.reload()
  }

  FileView {
    id: snapshot
    path: Quickshell.env("XDG_RUNTIME_DIR") + "/jarvis/widgets.json"
    watchChanges: true
    printErrors: false
    onFileChanged: this.reload()
    onLoadFailed: if (!root.current) root.sync({visible: [], mounted: []})
    onLoaded: {
      try {
        root.sync(JSON.parse(text()))
      } catch (e) {
        console.error("Invalid widget snapshot:", e)
      }
    }
  }
  property var pending: []
  property var current: null
  function scheduleExpiry(widgets) {
    expiry.stop()
    if (current?.args[0] === "prune" || pending.some(job => job.args[0] === "prune")) return
    const deadlines = widgets.filter(w => !w.pinned && w.expires_at).map(w => w.expires_at)
    if (deadlines.length) {
      expiry.interval = Math.max(1, Math.min(...deadlines) - Date.now())
      expiry.start()
    }
  }
  Timer {
    id: expiry
    onTriggered: {
      if (root.hovered || deck.Window.window?.activeFocusItem instanceof TextInput) {
        interval = 1000
        restart()
      } else root.enqueue(["prune"])
    }
  }
  function writing(id) {
    const matches = job => job && job.args[0] === "manage" && job.args[1] === id && job.args[2] === "state"
    return matches(current) || pending.some(matches)
  }
  function enqueue(args, values) {
    const job = {args, values}
    const last = pending[pending.length - 1]
    if (last && args[0] === "manage" && args[2] === "state" && last.args[0] === "manage" && last.args[2] === "state" && args[1] === last.args[1])
      pending[pending.length - 1] = job
    else pending.push(job)
    pump()
  }
  function pump() {
    if (current || !pending.length) return
    current = pending.shift()
    backendProc.stdinEnabled = current.values !== undefined
    backendProc.command = [backend, ...current.args]
    backendProc.running = true
  }
  Process {
    id: backendProc
    stdout: StdioCollector {}
    onStarted: {
      if (stdinEnabled) {
        write(JSON.stringify(root.current.values) + "\n")
        stdinEnabled = false
      }
    }
    onExited: code => {
      const args = root.current.args
      const card = root.cards.find(item => item.widget.id === args[1])
      if (card && (code || args[0] === "submit" || args[2] === "state")) {
        if (code && card.localEdit === root.current.values) card.localEdit = null
        card.notify(code ? "FAILED" : args[0] !== "submit" ? "SAVED"
                    : args[5] === "--revision" ? "DONE" : "NO HANDLER")
      }
      root.current = null
      if (!code) snapshot.reload()
      Qt.callLater(root.pump)
    }
  }
}

