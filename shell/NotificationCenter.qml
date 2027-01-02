pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Wayland
import Quickshell.Services.Notifications
import "style" as Theme

Scope {
    id: center

    property bool active: false
    property bool historyOpen: false
    property var recent: []
    property var banner: null
    property var occupiedBounds: []
    readonly property int count: recent.length

    function receive(notification) {
        if (!recent.includes(notification)) {
            notification.tracked = true
            notification.closed.connect(() => {
                center.recent = center.recent.filter(item => item !== notification)
                if (center.banner === notification) center.banner = null
            })
        }
        recent = [notification].concat(recent.filter(item => item !== notification))
        if (recent.length > 16) {
            const evicted = recent.slice(16)
            recent = recent.slice(0, 16)
            for (const item of evicted) item.dismiss()
        }
        banner = notification
        bannerTimer.restart()
    }

    function toggleHistory() {
        if (active) historyOpen = !historyOpen
    }
    function notificationPlacement(width, height, panelWidth, panelHeight, occupied) {
        const inset = 16
        const right = Math.max(inset, width - panelWidth - inset)
        const bottom = Math.max(inset, height - panelHeight - inset)
        const corners = [
            {x: right, y: inset},
            {x: inset, y: inset},
            {x: right, y: bottom},
            {x: inset, y: bottom}
        ]
        const free = corners.find(candidate => !(occupied || []).some(rect =>
            candidate.x < rect.x + rect.width && candidate.x + panelWidth > rect.x &&
            candidate.y < rect.y + rect.height && candidate.y + panelHeight > rect.y))
        return free || corners[0]
    }
    readonly property var position: notificationPlacement(
        panel.screen ? panel.screen.width : 360,
        panel.screen ? panel.screen.height : 720,
        panel.implicitWidth, panel.implicitHeight, center.occupiedBounds)

    LazyLoader {
        active: center.active
        NotificationServer {
            bodyMarkupSupported: false
            bodyHyperlinksSupported: false
            actionsSupported: true
            onNotification: notification => center.receive(notification)
        }
    }

    Timer {
        id: bannerTimer
        interval: 5000
        onTriggered: center.banner = null
    }

    PanelWindow {
        id: panel
        visible: center.active && (center.historyOpen || !!center.banner)
        anchors { top: true; left: true }
        margins { top: center.position.y; left: center.position.x }
        implicitWidth: Math.max(1, Math.min(360, screen ? screen.width - 32 : 360))
        implicitHeight: center.historyOpen ? Math.min(460, screen ? screen.height - 32 : 460)
            : Math.min(230, notificationContent.implicitHeight + 20)
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.namespace: "jarvis-notifications"
        WlrLayershell.layer: WlrLayer.Top
        WlrLayershell.keyboardFocus: WlrKeyboardFocus.OnDemand
        color: "transparent"

        Rectangle {
            anchors.fill: parent
            radius: 16
            color: Theme.Style.surface
            border.color: Qt.alpha(Theme.Style.accent, 0.5)
        }

        ScrollView {
            anchors.fill: parent
            anchors.margins: 10
            contentWidth: availableWidth
            contentHeight: notificationContent.implicitHeight
            clip: true

            ColumnLayout {
                id: notificationContent
                width: parent.width
                spacing: 8

                RowLayout {
                    Layout.fillWidth: true
                    visible: center.historyOpen
                    Text {
                        Layout.fillWidth: true
                        text: center.count ? "Notifications" : "No notifications"
                        textFormat: Text.PlainText
                        color: Theme.Style.foreground
                        font.weight: Font.DemiBold
                    }
                    ActionButton {
                        text: "Close"
                        onClicked: center.historyOpen = false
                    }
                }

                Repeater {
                    model: center.historyOpen ? center.recent : center.banner ? [center.banner] : []

                    ColumnLayout {
                        id: row
                        required property var modelData
                        Layout.fillWidth: true

                        RowLayout {
                            Layout.fillWidth: true
                            Text {
                                Layout.fillWidth: true
                                text: String(row.modelData.summary || row.modelData.appName || "Notification").slice(0, 180)
                                textFormat: Text.PlainText
                                elide: Text.ElideRight
                                color: Theme.Style.foreground
                                font.weight: Font.DemiBold
                            }
                            ActionButton {
                                text: "Dismiss"
                                implicitHeight: 32
                                onClicked: row.modelData.dismiss()
                            }
                        }

                        Text {
                            Layout.fillWidth: true
                            text: String(row.modelData.body || "").slice(0, 500)
                            textFormat: Text.PlainText
                            wrapMode: Text.Wrap
                            maximumLineCount: 4
                            elide: Text.ElideRight
                            color: Theme.Style.mutedText
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            Repeater {
                                model: (row.modelData.actions || []).slice(0, 2)
                                ActionButton {
                                    required property var modelData
                                    text: String(modelData.text || "Open").slice(0, 18)
                                    implicitHeight: 32
                                    onClicked: modelData.invoke()
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
