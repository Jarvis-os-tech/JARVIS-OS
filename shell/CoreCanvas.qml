import QtQuick
import Quickshell
import Quickshell.Wayland
import Quickshell.Hyprland
import Quickshell.Io
import "HudModel.js" as Hud
import "style"

PanelWindow {
    id: root
    property bool liveMode: false
    property bool themeMode: false
    property bool showShortcuts: false
    property bool showReactor: true
    property bool trackWindows: false
    property bool reactorOverlay: false
    property bool orbitVisible: true
    property var hudRects: []
    property int occTick: 0
    Timer { interval: 500; running: root.trackWindows; repeat: true; onTriggered: root.occTick++ }
    readonly property HyprlandMonitor monitor: screen && trackWindows ? Hyprland.monitorFor(screen) : null
    readonly property var occupied: {
        void occTick // re-evaluate periodically: toplevels.values snapshot does not notify on window changes
        const bounds = hudRects.slice()
        if (!monitor || !trackWindows) return bounds
        for (const window of Hyprland.toplevels.values) {
            const data = window.lastIpcObject
            const wsId = monitor.activeWorkspace ? monitor.activeWorkspace.id : -1
            const onThisWs = window.monitor && window.monitor.name === monitor.name &&
                ((window.workspace ? window.workspace.id : -2) === wsId || (data && data.pinned))
            if (!onThisWs) continue
            // New windows report no geometry at first: assume covered rather than overlapping them.
            if (!data || !data.at || !data.size || data.size[0] <= 0 || data.size[1] <= 0) {
                bounds.push({x: 0, y: 0, width: effW, height: effH})
                continue
            }
            if (data.mapped === false || data.hidden) continue
            bounds.push({x: data.at[0] - monitor.x, y: data.at[1] - monitor.y,
                width: data.size[0], height: data.size[1]})
        }
        return bounds
    }
    // Effective screen size: stays stable while this surface shrinks to the corner panel.
    readonly property int effW: liveMode && screen ? screen.width : width
    readonly property int effH: liveMode && screen ? screen.height : height
    property string dock: ""
    property bool manual: false
    property real manualX: 0
    property real manualY: 0
    readonly property var placement: {
        if (manual) {
            const s = Hud.cornerSize(effW, effH);
            return {corner: "manual", size: s,
                x: Math.max(0, Math.min(manualX, Math.max(0, effW - s))),
                y: Math.max(0, Math.min(manualY, Math.max(0, effH - s)))};
        }
        return liveMode
            ? Hud.liveReactorPlacement(effW, effH, occupied, dock)
            : Hud.reactorPlacement(effW, effH, occupied, dock);
    }
    // Docked = small corner layer panel (zone 0, no reserved space) placed only in a
    // free corner; apps keep their full area and the orbit never overlaps them.
    readonly property bool docked: liveMode && showReactor && orbitVisible && !manual
        && occupied.length > 0 && placement.size > 0
    property bool wasOccupied: false
    onOccupiedChanged: {
        const now = occupied.length > 0
        if (now !== wasOccupied) { wasOccupied = now; manual = false }
    }
    onPlacementChanged: {
        if (placement.size > 0 && placement.corner && placement.corner !== "manual" && dock !== placement.corner) {
            Qt.callLater(() => {
                if (dock !== placement.corner) dock = placement.corner
            })
        }
    }
    onOrbitVisibleChanged: {
        // Explicit "orbit appear" wins even when an app covers every free corner.
        if (orbitVisible && occupied.length && placement.size === 0) {
            const s = Hud.cornerSize(effW, effH)
            manualX = Math.max(0, effW - s - 12)
            manualY = Math.max(0, effH - s - 12)
            manual = true
        }
    }
    property bool voiceMuted: false
    property real voiceEnergy: 0
    property string voiceState: "standby"
    anchors { left: root.docked ? root.placement.corner.endsWith("left") : true; right: root.docked ? root.placement.corner.endsWith("right") : true; top: root.docked ? root.placement.corner.startsWith("top") : true; bottom: true }
    margins { left: root.docked && root.placement.corner.endsWith("left") ? 12 : 0; right: root.docked && root.placement.corner.endsWith("right") ? 12 : 0; top: root.docked && root.placement.corner.startsWith("top") ? 12 : 0; bottom: root.docked && root.placement.corner.startsWith("bottom") ? 12 : 0 }
    implicitWidth: root.docked ? root.placement.size : (root.screen ? root.screen.width : 0)
    implicitHeight: root.docked ? root.placement.size : (root.screen ? root.screen.height : 0)
    exclusiveZone: 0
    exclusionMode: ExclusionMode.Ignore
    WlrLayershell.layer: root.docked ? WlrLayer.Top
        : reactorOverlay ? WlrLayer.Overlay
        : (liveMode || themeMode) ? WlrLayer.Bottom : WlrLayer.Background
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
    mask: Region { item: reactor.visible ? reactor : null }
    color: reactorOverlay ? "transparent" : liveMode ? "#000000" : "#05080F"

    Canvas {
        id: bgCanvas
        anchors.fill: parent
        visible: !root.liveMode
        readonly property real glowX: root.placement.size > 0 ? (root.placement.x + root.placement.size * 0.5) : width * 0.5
        readonly property real glowY: root.placement.size > 0 ? (root.placement.y + root.placement.size * 0.5) : height * 0.5
        onPaint: {
            const ctx = getContext("2d")
            ctx.reset()
            const glow = ctx.createRadialGradient(glowX, glowY, 0, glowX, glowY, Math.max(width,height)*0.68)
            glow.addColorStop(0, "#0C2230")
            glow.addColorStop(0.58, "#08141E")
            glow.addColorStop(1, "#050A10")
            ctx.fillStyle = glow
            ctx.fillRect(0,0,width,height)
            ctx.fillStyle = "#193743"
            for (let y=23; y<height; y+=33)
                for (let x=19; x<width; x+=33) ctx.fillRect(x,y,1,1)
        }
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        Connections {
            target: root
            function onPlacementChanged() { bgCanvas.requestPaint() }
        }
    }
    ArcReactorCore {
        id: reactor
        visible: root.showReactor && root.orbitVisible && root.placement.size > 0 && (!root.liveMode || root.monitor !== null)
        x: root.docked ? 0 : root.placement.x
        y: root.docked ? 0 : root.placement.y
        width: root.placement.size
        height: width
        Behavior on x { enabled: !dragArea.pressed; NumberAnimation { duration: Style.duration(240); easing.type: Easing.Bezier; easing.bezierCurve: Style.easeOut } }
        Behavior on y { enabled: !dragArea.pressed; NumberAnimation { duration: Style.duration(240); easing.type: Easing.Bezier; easing.bezierCurve: Style.easeOut } }
        Behavior on width { enabled: !dragArea.pressed; NumberAnimation { duration: Style.duration(240); easing.type: Easing.Bezier; easing.bezierCurve: Style.easeOut } }
        voiceState: root.voiceState
        muted: root.voiceMuted
        energy: root.voiceEnergy
        MouseArea {
            id: dragArea
            anchors.fill: parent
            cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
            drag.target: null
            property real grabX: 0
            property real grabY: 0
            property bool moved: false
            onPressed: (mouse) => { grabX = mouse.x; grabY = mouse.y; moved = false }
            onPositionChanged: (mouse) => {
                if (!pressed) return
                if (!moved && Math.abs(mouse.x - grabX) + Math.abs(mouse.y - grabY) > 6) moved = true
                if (!moved) return
                let curX, curY
                if (root.manual) { curX = root.manualX; curY = root.manualY }
                else if (root.docked) { curX = root.placement.corner.endsWith("right") ? root.effW - root.width - 12 : 12; curY = root.placement.corner.startsWith("top") ? 12 : root.effH - root.height - 12 }
                else { curX = root.placement.x; curY = root.placement.y }
                const s = root.placement.size
                root.manualX = Math.max(0, Math.min(curX + mouse.x - grabX, Math.max(0, root.effW - s)))
                root.manualY = Math.max(0, Math.min(curY + mouse.y - grabY, Math.max(0, root.effH - s)))
                root.manual = true
            }
        }
    }

    Text {
        visible: root.showShortcuts && !root.occupied.length
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 24
        anchors.horizontalCenter: parent.horizontalCenter
        width: Math.max(0, parent.width - 32)
        horizontalAlignment: Text.AlignHCenter
        wrapMode: Text.WordWrap
        text: qsTr("Super+Space  Apps and commands     ·     Super+N  Notifications")
        textFormat: Text.PlainText
        color: "#ACBED0"
        font.pixelSize: 13
    }

}
