pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Wayland
import "../widgets" as Widgets

PanelWindow {
    id: root

    property string feedback: ""
    property bool busy: false
    property var stage
    property bool ownsSession: false
    property string initialQuery: ""
    property string pendingAction: ""
    readonly property bool sessionMenu: ownsSession && lowerQuery === "session"
    readonly property string query: command.text.trim()
    readonly property string lowerQuery: query.toLowerCase()
    readonly property bool reservedCommand: /^(ask|windows|lock|log|confirm|show|audio|device|media|clear|dismiss|pin|unpin|notifications)(\s|$)/.test(lowerQuery)
        || (ownsSession && ["session", "restart", "shut down"].includes(lowerQuery))
    readonly property bool appSearch: !query || lowerQuery === "apps" || lowerQuery === "applications"
        || !reservedCommand
    readonly property bool windowSearch: query.toLowerCase() === "windows" || query.toLowerCase().startsWith("windows ")
    readonly property var matches: stage && appSearch ? stage.findApps(lowerQuery.startsWith("open ") ? query.slice(5) : ["apps", "applications", "open"].includes(lowerQuery) ? "" : query, stage.applications.length) : []
    readonly property var windows: stage && windowSearch ? stage.listWindows().filter(window => window.title.toLowerCase().includes(query.slice(8).toLowerCase())) : []
    readonly property var resultKeys: appSearch ? matches.map(app => app.id) : windows.map(window => window.address)
    property string selectedKey: ""
    onQueryChanged: selectedKey = ""

    signal appRequested(string id)
    signal windowRequested(string action, string address)
    signal submitted(string text)
    signal closeRequested()

    function selectResult(step) {
        if (busy || !resultKeys.length) return false
        const index = resultKeys.indexOf(selectedKey)
        const next = index === -1 ? (step > 0 ? 0 : resultKeys.length - 1)
            : Math.max(0, Math.min(resultKeys.length - 1, index + step))
        selectedKey = resultKeys[next]
        results.positionViewAtIndex(next, ListView.Contain)
        return true
    }

    function submit() {
        const value = command.text.trim()
        if (busy) return
        const selected = resultKeys.indexOf(selectedKey)
        if (selected >= 0) {
            if (appSearch) appRequested(matches[selected].id)
            else windowRequested("focus", windows[selected].address)
        } else if (value && appSearch && matches.length &&
                   [matches[0].id, matches[0].name].some(label => String(label).toLowerCase() === lowerQuery)) {
            appRequested(matches[0].id)
        } else if (value && appSearch && matches.length === 1) {
            appRequested(matches[0].id)
        } else if (value) {
            submitted(value)
        }
    }

    implicitWidth: Math.max(1, Math.min(560, screen ? screen.width - 32 : 560))
    implicitHeight: fields.implicitHeight + 36
    color: "transparent"
    exclusionMode: root.ownsSession ? ExclusionMode.Normal : ExclusionMode.Ignore
    WlrLayershell.namespace: "jarvis-command-palette"
    WlrLayershell.layer: WlrLayer.Overlay
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.Exclusive

    onBackingWindowVisibleChanged: if (backingWindowVisible) {
        if (sessionMenu) closeButton.forceActiveFocus()
        else command.forceActiveFocus()
    }
    onSessionMenuChanged: if (sessionMenu && backingWindowVisible) closeButton.forceActiveFocus()
    onPendingActionChanged: if (pendingAction && backingWindowVisible && sessionMenu) closeButton.forceActiveFocus()

    Rectangle {
        anchors.fill: parent
        radius: 8
        color: "#FA0C1626"
        border.color: "#00E5FF"

        Rectangle {
            x: 18
            width: 38
            height: 2
            color: "#82CFEA"
        }

        ColumnLayout {
            id: fields
            anchors.fill: parent
            anchors.margins: 18
            spacing: 10
            Keys.onEscapePressed: root.closeRequested()

            RowLayout {
                Layout.fillWidth: true

                Text {
                    Layout.fillWidth: true
                    text: root.sessionMenu ? qsTr("Session") : root.windowSearch ? qsTr("Windows") : root.ownsSession ? qsTr("Applications & commands") : qsTr("HUD commands")
                    color: "#F5F9FF"
                    font.pixelSize: 19
                    font.weight: Font.DemiBold
                    Accessible.role: Accessible.Heading
                    Accessible.name: text
                }

                Widgets.ActionButton {
                    id: closeButton
                    objectName: "palette-close"
                    text: qsTr("Close")
                    implicitHeight: 32
                    onClicked: root.closeRequested()
                }
            }

            RowLayout {
                Layout.fillWidth: true
                visible: !root.sessionMenu
                spacing: 8

                TextField {
                    id: command
                    objectName: "palette-command"
                    text: root.initialQuery
                    Layout.fillWidth: true
                    Layout.preferredHeight: 44
                    focus: true
                    maximumLength: 16000
                    readOnly: root.busy
                    selectByMouse: true
                    placeholderText: qsTr("Open an app, show windows, or ask JARVIS")
                    color: "#F5F9FF"
                    placeholderTextColor: "#ACBED0"
                    selectionColor: "#235B91"
                    font.pixelSize: 15
                    Accessible.name: qsTr("HUD command")
                    onAccepted: root.submit()
                    Keys.onDownPressed: event => { event.accepted = root.selectResult(1) }
                    Keys.onUpPressed: event => { event.accepted = root.selectResult(-1) }

                    background: Rectangle {
                        radius: 5
                        color: "#08101C"
                        border.color: command.activeFocus ? "#00E5FF" : "#405C78"
                    }
                }

                Widgets.ActionButton {
                    objectName: "palette-submit"
                    text: root.busy ? qsTr("Running…") : qsTr("Run")
                    primary: true
                    enabled: !root.busy && command.text.trim().length > 0
                    onClicked: root.submit()
                }
            }

            GridLayout {
                Layout.fillWidth: true
                columns: root.width >= 480 && root.screen?.height < 500 ? 4 : 2
                visible: !root.query
                Repeater {
                    model: [
                        {label: "System", command: "Show system"},
                        {label: "Audio", command: "Audio controls"},
                        {label: "Devices", command: "Device controls"},
                        {label: "Media", command: "Media controls"}
                    ]
                    Widgets.ActionButton {
                        required property var modelData
                        Layout.fillWidth: true
                        text: modelData.label
                        enabled: !root.busy
                        onClicked: root.submitted(modelData.command)
                    }
                }
            }

            GridLayout {
                Layout.fillWidth: true
                visible: root.sessionMenu && !root.pendingAction
                columns: 2
                Repeater {
                    model: ["Lock session", "Log out", "Restart", "Shut down"]
                    Widgets.ActionButton {
                        required property string modelData
                        Layout.fillWidth: true
                        text: modelData
                        enabled: !root.busy
                        onClicked: root.submitted(modelData)
                    }
                }
            }
            Widgets.ActionButton {
                Layout.fillWidth: true
                visible: !!root.pendingAction
                text: qsTr("Confirm %1").arg(root.pendingAction)
                onClicked: root.submitted("confirm " + root.pendingAction)
            }
            Text {
                visible: root.windowSearch && !root.windows.length
                color: "#C4D6DE"
                text: qsTr("No matching windows")
            }
            ListView {
                id: results
                Layout.fillWidth: true
                Layout.preferredHeight: Math.min(count * 50 - 6, Math.max(46, (root.screen?.height ?? 720) - 330), 294)
                visible: count > 0
                clip: true
                spacing: 6
                model: root.appSearch ? root.matches : root.windows
                ScrollBar.vertical: ScrollBar {}
                delegate: RowLayout {
                    id: windowRow
                    width: results.width - 12
                    required property var modelData
                    Widgets.ActionButton {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        enabled: !root.busy
                        primary: root.selectedKey === (windowRow.modelData.address || windowRow.modelData.id)
                        text: windowRow.modelData.title || windowRow.modelData.name
                        onClicked: root.appSearch ? root.appRequested(windowRow.modelData.id) : root.windowRequested("focus", windowRow.modelData.address)
                    }
                    Widgets.ActionButton {
                        visible: root.windowSearch
                        enabled: !root.busy
                        text: windowRow.modelData.parked ? "Restore" : "Park"
                        Accessible.name: text + " " + windowRow.modelData.title
                        onClicked: root.windowRequested(windowRow.modelData.parked ? "restore" : "park", windowRow.modelData.address)
                    }
                }
            }

            Text {
                Layout.fillWidth: true
                visible: root.feedback.length > 0
                text: root.feedback
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                maximumLineCount: 3
                elide: Text.ElideRight
                color: "#D2E5F4"
                font.pixelSize: 13
            }
        }
    }
}
