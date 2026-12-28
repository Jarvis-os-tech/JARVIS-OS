import QtQuick
import Quickshell
import Quickshell.Wayland

PanelWindow {
    id: pointer
    color: "transparent"
    visible: lifetime.running
    WlrLayershell.namespace: "jarvis.pointer"
    WlrLayershell.layer: WlrLayer.Top
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
    exclusionMode: ExclusionMode.Ignore
    mask: Region {}
    anchors { top: true; bottom: true; left: true; right: true }
    property string marker: "circle"
    function point(x, y, style) {
        const output = Quickshell.screens.find(s => x >= s.x && y >= s.y && x < s.x + s.width && y < s.y + s.height)
        if (!output || !["circle", "arrow", "underline", "spotlight"].includes(style)) return false
        screen = output
        marker = style
        icon.x = x - output.x - 32
        icon.y = y - output.y - 32
        lifetime.restart()
        return true
    }
    function clear() { lifetime.stop() }
    Timer { id: lifetime; interval: 1350 }
    Item {
        id: icon
        width: 64; height: 64
        Rectangle {
            visible: pointer.marker === "spotlight"
            anchors.centerIn: parent
            width: 120; height: 120; radius: 60
            color: "#246edfd7"; border.color: "#8de2da"
        }
        Rectangle {
            visible: pointer.marker === "circle" || pointer.marker === "underline"
            x: 8; y: pointer.marker === "underline" ? 46 : 8
            width: 48; height: pointer.marker === "underline" ? 3 : 48
            radius: height / 2; color: "transparent"
            border.width: 2; border.color: "#82fff3"
        }
        Canvas {
            width: 28; height: 32; x: 30; y: 30
            onPaint: {
                const c = getContext("2d")
                c.clearRect(0, 0, width, height)
                c.beginPath(); c.moveTo(2, 2); c.lineTo(24, 15); c.lineTo(14, 17)
                c.lineTo(10, 28); c.closePath()
                c.fillStyle = "#82fff3"; c.strokeStyle = "#071b24"; c.lineWidth = 2
                c.fill(); c.stroke()
            }
        }
    }
}
