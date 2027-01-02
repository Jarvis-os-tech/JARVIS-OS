pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "style" as Theme

Rectangle {
    id: card
    property var widget: ({id: "", kind: "text", title: "", data: {}})
    property var savedState: ({})
    property bool compact: false
    property var readings: ({})
    property string feedback: ""
    readonly property var widgetData: widget.data || ({})
    readonly property color accent: widget.pinned ? Theme.Style.secondary : Theme.Style.accent
    signal raised()
    signal moved(real x, real y)
    signal dismissRequested()
    signal pinToggled()
    signal stateEdited(var values)
    signal submitted(string prompt, var values)
    readonly property bool hovered: hover.hovered
    HoverHandler { id: hover }
    // A passive grab leaves the press with the button, scroll view or drag handle.
    Item {
        anchors.fill: parent
        z: 1
        PointHandler {
            onActiveChanged: if (active) Qt.callLater(card.raised)
        }
    }
    MouseArea {
        anchors.fill: parent
        onWheel: wheel => wheel.accepted = true
    }

    radius: 16
    color: Theme.Style.surface
    border.color: Qt.alpha(accent, hovered ? 0.66 : 0.35)
    implicitWidth: compact ? 220 : 420
    implicitHeight: compact ? 92 : 66 + body.implicitHeight

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: compact ? 10 : 14
        spacing: compact ? 4 : 10
        RowLayout {
            Layout.fillWidth: true
            Layout.preferredHeight: card.compact ? 18 : 28
            spacing: 8
            MouseArea {
                id: grip
                visible: !card.compact
                Layout.fillWidth: true
                Layout.preferredHeight: 28
                hoverEnabled: true
                cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
                property point offset
                onPressed: mouse => offset = Qt.point(mouse.x, mouse.y)
                onPositionChanged: mouse => {
                    if (pressed) card.moved(card.x + mouse.x - offset.x, card.y + mouse.y - offset.y)
                }
                Grid {
                    anchors.verticalCenter: parent.verticalCenter
                    x: 6
                    columns: 2
                    spacing: 3
                    Repeater {
                        model: 6
                        Rectangle {
                            width: 3; height: 3; radius: 1.5
                            color: grip.containsMouse ? card.accent : Theme.Style.mutedText
                        }
                    }
                }
                Text {
                    anchors.left: parent.left
                    anchors.leftMargin: 34
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    text: card.widget.title || "JARVIS"
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    color: grip.containsMouse ? card.accent : Theme.Style.foreground
                    font.family: "Inter"
                    font.pixelSize: 15
                    font.weight: Font.DemiBold
                }
            }
            Text {
                text: card.feedback || (card.widget.pinned ? "PINNED"
                    : card.widget.section ? ""
                    : card.widget.kind === "text" ? "NOTE"
                    : card.widget.kind === "view" && card.widgetData.layout?.children?.every(node => node.type === "toggle")
                        ? "CHECKLIST" : card.widget.kind.toUpperCase())
                textFormat: Text.PlainText
                color: card.accent
                font.family: "monospace"
                font.pixelSize: 9
                font.letterSpacing: 1.2
            }
            ActionButton {
                visible: !card.compact
                text: card.widget.pinned ? "Unpin" : "Pin"
                implicitHeight: 28
                primary: !!card.widget.pinned
                onClicked: card.pinToggled()
            }
            ActionButton {
                visible: !card.compact
                text: "Close"
                implicitHeight: 28
                onClicked: card.dismissRequested()
            }
        }
        Flickable {
            id: viewport
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: 0
            contentWidth: width
            contentHeight: body.implicitHeight
            flickableDirection: Flickable.VerticalFlick
            boundsBehavior: Flickable.StopAtBounds
            interactive: contentHeight > height
            clip: true
            ScrollBar.vertical: ScrollBar {
                policy: viewport.interactive ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff
            }
            Loader {
                id: body
                width: Math.max(0, viewport.width - 10)
                sourceComponent: card.compact ? compactBody
                    : card.widget.kind === "live" ? liveBody
                    : card.widget.kind === "view" ? viewBody
                    : card.widget.kind === "table" ? tableBody
                    : card.widget.kind === "chart" ? chartBody
                    : card.widget.kind === "progress" ? progressBody
                    : ["image", "pip"].includes(card.widget.kind) ? imageBody
                    : textBody
            }
        }
    }

    Component {
        id: compactBody
        Column {
            spacing: 4
            Text {
                width: parent.width
                text: card.widget.kind === "view" ? previewText(card.widgetData.layout)
                    : card.widget.kind === "table" ? (card.widgetData.columns || []).join(" · ")
                    : card.widget.kind === "live" ? (card.widgetData.meters || []).join(" · ")
                    : String(card.widgetData.text || card.widgetData.caption || "")
                textFormat: Text.PlainText
                elide: Text.ElideRight
                maximumLineCount: 1
                color: Theme.Style.mutedText
                font.family: "Inter"
                font.pixelSize: 12
            }
            Text {
                text: card.widget.id
                textFormat: Text.PlainText
                color: "#58b7b4"
                font.family: "monospace"
                font.pixelSize: 10
                elide: Text.ElideRight
                maximumLineCount: 1
            }
        }
    }

    function previewText(node) {
        if (!node || typeof node !== "object") return ""
        if (node.type === "text" || node.type === "heading" || node.type === "label") return String(node.text || node.label || "")
        if (Array.isArray(node.children)) {
            for (const child of node.children) {
                const text = previewText(child)
                if (text) return text
            }
        }
        return ""
    }

    Component {
        id: liveBody
        LiveMeters {
            meters: card.widgetData.meters
            readings: card.readings
        }
    }

    Component {
        id: viewBody
        GeneratedView {
            width: parent.width
            specification: card.widgetData
            savedState: card.savedState
            onStateEdited: values => card.stateEdited(values)
            onSubmitted: (prompt, values) => card.submitted(prompt, values)
            onDismissRequested: card.dismissRequested()
        }
    }

    Component {
        id: textBody
        Column {
            spacing: 10
            Text {
                width: parent.width
                text: String(card.widgetData.text || "")
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                lineHeight: 1.3
                color: Theme.Style.foreground
                font.family: "Inter"
                font.pixelSize: 14
            }
            Repeater {
                model: card.widgetData.actions || []
                ActionButton {
                    required property var modelData
                    width: parent.width
                    text: modelData.label || modelData.action
                    primary: !!modelData.primary
                    onClicked: card.submitted(modelData.prompt || modelData.action, card.savedState)
                }
            }
        }
    }

    Component {
        id: tableBody
        Column {
            id: table
            spacing: 4
            readonly property real cellWidth: Math.max(20, (width + 8) / Math.max(1, (card.widgetData.columns || []).length) - 8)
            Row {
                spacing: 8
                Repeater {
                    model: card.widgetData.columns || []
                    Text {
                        required property var modelData
                        text: String(modelData)
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        width: table.cellWidth
                        color: Theme.Style.accent
                        font.family: "monospace"
                        font.pixelSize: 11
                        font.bold: true
                    }
                }
            }
            Repeater {
                model: card.widgetData.rows || []
                delegate: Row {
                    id: tableRow
                    required property var modelData
                    spacing: 8
                    Repeater {
                        model: tableRow.modelData
                        Text {
                            required property var modelData
                            text: String(modelData)
                            textFormat: Text.PlainText
                            elide: Text.ElideRight
                            width: table.cellWidth
                            color: Theme.Style.foreground
                            font.family: "monospace"
                            font.pixelSize: 11
                        }
                    }
                }
            }
        }
    }

    Component {
        id: chartBody
        Column {
            id: chart
            spacing: 6
            readonly property real maxValue: Math.max(1, Math.max.apply(null, card.widgetData.values || [1]))
            RowLayout {
                anchors.horizontalCenter: parent.horizontalCenter
                spacing: 6
                Repeater {
                    model: card.widgetData.values || []
                    Rectangle {
                        required property real modelData
                        Layout.preferredWidth: Math.min(18, (chart.width + 6) / card.widgetData.values.length - 6)
                        Layout.preferredHeight: Math.max(4, 130 * Number(modelData) / chart.maxValue)
                        Layout.alignment: Qt.AlignBottom
                        radius: 4
                            color: Theme.Style.accent
                    }
                }
            }
            Text {
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                anchors.horizontalCenter: parent.horizontalCenter
                text: (card.widgetData.labels || []).join("  ·  ") + (card.widgetData.unit ? " " + card.widgetData.unit : "")
                textFormat: Text.PlainText
                elide: Text.ElideRight
                maximumLineCount: 1
                color: Theme.Style.mutedText
                font.pixelSize: 10
            }
        }
    }

    Component {
        id: progressBody
        Column {
            spacing: 8
            Text {
                width: parent.width
                text: String(card.widgetData.text || "")
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                color: Theme.Style.foreground
                font.pixelSize: 13
            }
            Rectangle {
                width: parent.width
                height: 8
                radius: 4
                color: "#243e4c"
                Rectangle {
                    height: parent.height
                    radius: parent.radius
                    color: Theme.Style.accent
                    width: parent.width * Math.max(0, Math.min(1, Number(card.widgetData.value || 0) / Math.max(1, Number(card.widgetData.maximum || 100))))
                }
            }
        }
    }

    Component {
        id: imageBody
        Column {
            spacing: 6
            Image {
                width: parent.width
                height: 180
                fillMode: Image.PreserveAspectFit
                source: card.widgetData.source || ""
                asynchronous: true
            }
            Text {
                visible: !!card.widgetData.caption
                width: parent.width
                wrapMode: Text.Wrap
                text: String(card.widgetData.caption || "")
                textFormat: Text.PlainText
                color: Theme.Style.mutedText
                font.pixelSize: 12
            }
        }
    }
}
