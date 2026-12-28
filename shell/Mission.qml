import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Wayland

PanelWindow {
    id: mission
    required property var status
    signal dismissed()
    color: "transparent"
    implicitWidth: Math.min(428, screen.width - 40)
    implicitHeight: body.implicitHeight + 48
    anchors { top: true; right: true }
    margins { top: 54; right: 24 }
    exclusionMode: ExclusionMode.Ignore
    WlrLayershell.namespace: "jarvis.mission"
    WlrLayershell.layer: WlrLayer.Top
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
    property var inbox: null
    readonly property real age: inbox ? clock.date.getTime() - Date.parse(inbox.at) : NaN
    readonly property bool fresh: age >= -60000 && age < 180000
    readonly property var items: fresh && inbox.state === "active" ? inbox.ready.slice(0, 3) : []
    SystemClock { id: clock; precision: SystemClock.Minutes }
    FileView {
        id: feed
        path: Quickshell.env("XDG_RUNTIME_DIR") + "/jarvis/proactive.json"
        watchChanges: true
        printErrors: false
        onFileChanged: reload()
        onLoadFailed: mission.inbox = null
        onLoaded: {
            try {
                const data = JSON.parse(text())
                mission.inbox = Array.isArray(data.ready) ? data : null
            } catch (_) { mission.inbox = null }
        }
    }
    component Label: Text {
        textFormat: Text.PlainText
        color: "#e6f1f5"
        font.family: "Inter"
        font.pixelSize: 14
        elide: Text.ElideRight
    }
    Rectangle {
        anchors.fill: parent
        color: "#f1111922"
        border.color: "#4b88a8b5"
        radius: 20
        Column {
            id: body
            anchors.centerIn: parent
            width: parent.width - 48
            spacing: 15
            Item {
                width: parent.width; height: 20
                Row {
                    spacing: 10
                    Rectangle { width: 9; height: 9; radius: 5; color: "#ee645f"; y: 4 }
                    Label { text: qsTr("MISSION"); color: "#9ce7e6"; font.letterSpacing: 2; font.pixelSize: 12; font.bold: true }
                }
                Label { anchors.right: parent.right; text: clock.date.toLocaleString(Qt.locale(), "ddd, d MMM  ·  HH:mm"); color: "#b3c6d2"; font.pixelSize: 13 }
            }
            Label {
                width: parent.width
                text: clock.date.getHours() < 12 ? qsTr("Good morning") : clock.date.getHours() < 17 ? qsTr("Good afternoon") : qsTr("Good evening")
                font.pixelSize: 29; font.weight: Font.DemiBold
            }
            Rectangle { width: parent.width; height: 1; color: "#344551" }
            Label {
                width: parent.width
                text: !mission.fresh ? qsTr("Follow-ups unavailable") : mission.inbox.state !== "active" ? qsTr("Follow-ups paused") : mission.items.length ? qsTr("Upcoming priorities") : qsTr("No pending follow-ups")
                color: "#9ce7e6"; font.weight: Font.DemiBold
            }
            Repeater {
                model: mission.items
                delegate: Column {
                    required property var modelData
                    width: body.width; spacing: 4
                    Label { width: parent.width; text: String(modelData.title || "").slice(0, 160) }
                    Label {
                        width: parent.width; color: "#a3bac8"; font.pixelSize: 12
                        text: modelData.due_at ? new Date(modelData.due_at).toLocaleString(Qt.locale(), "ddd d MMM, HH:mm") : qsTr("No deadline")
                    }
                }
            }
            Item {
                width: parent.width; height: 44
                Label {
                    anchors.verticalCenter: parent.verticalCenter; width: parent.width - 100
                    color: "#b3c6d2"; font.pixelSize: 13
                    text: qsTr("Voice: %1   ·   Battery: %2").arg(mission.status.voice || qsTr("unknown")).arg(typeof mission.status.readings?.battery === "number" ? mission.status.readings.battery + "%" : "—")
                }
                ActionButton { anchors.right: parent.right; text: qsTr("Dismiss"); onClicked: mission.dismissed() }
            }
        }
    }
}
