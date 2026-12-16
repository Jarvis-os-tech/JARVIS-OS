pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Wayland
import Quickshell.Hyprland
import Quickshell.Networking
import Quickshell.Services.Pipewire
import Quickshell.Services.SystemTray
import Quickshell.Services.UPower

PanelWindow {
    id: bar
    signal paletteRequested(string query)
    signal audioRequested()
    property int notificationCount: 0
    property bool silenced: false
    readonly property var monitor: Hyprland.monitorFor(screen)
    readonly property int workspace: monitor?.activeWorkspace?.id ?? 1
    readonly property var sink: Pipewire.defaultAudioSink
    readonly property var battery: UPower.displayDevice
    readonly property var link: Networking.devices.values.find(device => device.connected)
    readonly property bool compact: width < 940
    signal notificationsRequested()
    anchors { top: true; left: true; right: true }
    implicitHeight: 40
    color: "#101D27"
    WlrLayershell.namespace: "jarvis-session-bar"
    WlrLayershell.layer: WlrLayer.Top

    SystemClock { id: clock; precision: SystemClock.Minutes }
    PwObjectTracker { objects: bar.sink ? [bar.sink] : [] }

    component BarButton: ToolButton {
        id: control
        hoverEnabled: true
        implicitHeight: 30
        implicitWidth: Math.max(28, contentItem.implicitWidth + 14)
        Accessible.name: text
        contentItem: Text {
            text: control.text
            textFormat: Text.PlainText
            color: control.checked || control.hovered || control.visualFocus ? "#84F1F3" : "#C4D6DE"
            font.pixelSize: 13
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }
        background: Rectangle {
            radius: 5
            color: control.checked ? "#104554" : control.hovered || control.visualFocus ? "#213540" : "transparent"
        }
    }
    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: bar.compact ? 6 : 16
        anchors.rightMargin: anchors.leftMargin
        spacing: bar.compact ? 2 : 6
        Text {
            visible: !bar.compact
            text: "JARVIS OS"
            font.letterSpacing: 1.8
            font.pixelSize: 12
            font.bold: true
            color: "#84F1F3"
        }
        BarButton { text: qsTr("Apps"); onClicked: bar.paletteRequested("") }
        BarButton { text: qsTr("Windows"); onClicked: bar.paletteRequested("Windows ") }
        BarButton { visible: !bar.compact; text: qsTr("Files"); onClicked: Quickshell.execDetached(["folio"]) }
        Rectangle { width: 1; height: 14; color: "#38505C" }
        Repeater {
            model: bar.width < 560 ? 0 : bar.compact ? 3 : 5
            BarButton {
                required property int index
                readonly property int number: index + 1 + Math.max(0, bar.workspace - (bar.compact ? 3 : 5))
                text: String(number)
                checked: bar.workspace === number
                Accessible.name: qsTr("Workspace %1").arg(number)
                onClicked: Hyprland.dispatch("hl.dsp.focus({ workspace = " + number + " })")
            }
        }
        Item { Layout.fillWidth: true }
        ListView {
            visible: bar.width >= 670 && count > 0
            Layout.preferredWidth: Math.min(contentWidth, bar.width * 0.14)
            Layout.preferredHeight: 30
            orientation: ListView.Horizontal
            clip: true
            model: SystemTray.items
            delegate: ToolButton {
                id: tray
                required property var modelData
                width: 28
                height: 30
                Accessible.name: modelData.title || modelData.id
                contentItem: Image { source: tray.modelData.icon; fillMode: Image.PreserveAspectFit }
                function openMenu() {
                    const point = mapToItem(bar.contentItem, 0, height)
                    modelData.display(bar, point.x, point.y)
                }
                onClicked: modelData.onlyMenu ? openMenu() : modelData.activate()
                TapHandler {
                    acceptedButtons: Qt.RightButton
                    onTapped: if (tray.modelData.hasMenu) tray.openMenu()
                }
            }
        }
        BarButton {
            visible: bar.width >= 670
            text: !bar.link ? qsTr("Network") : bar.link.type === DeviceType.Wifi ? qsTr("Wi-Fi") : qsTr("Wired")
            onClicked: Quickshell.execDetached(["foot", "-e", "nmtui"])
        }
        BarButton {
            visible: bar.width >= 500
            text: !bar.sink?.audio ? qsTr("Audio") : bar.sink.audio.muted ? qsTr("Muted") : qsTr("Vol %1%").arg(Math.round(bar.sink.audio.volume * 100))
            onClicked: bar.audioRequested()
        }
        Text {
            visible: bar.width >= 740 && !!bar.battery?.isPresent
            text: qsTr("Battery %1%").arg(Math.round((bar.battery?.percentage ?? 0) * 100))
            font.pixelSize: 13
            color: "#D6E8EF"
        }
        BarButton {
            text: (bar.silenced ? qsTr("Silent") : bar.compact ? qsTr("Alerts") : qsTr("Notifications")) + (bar.notificationCount ? " " + bar.notificationCount : "")
            onClicked: bar.notificationsRequested()
        }
        BarButton { text: qsTr("Session"); onClicked: bar.paletteRequested("Session") }
        Text { text: Qt.formatTime(clock.date, "HH:mm"); textFormat: Text.PlainText; font.pixelSize: 13; color: "#D6E8EF" }
    }
}
