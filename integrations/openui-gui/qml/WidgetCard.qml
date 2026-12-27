pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Rectangle {
    id: card
    property var widget: ({id: "", kind: "text", title: "", data: {}})
    property var savedState: ({})
    property bool compact: false
    property bool isActive: false
    readonly property var widgetData: widget.data || ({})
    readonly property string widgetKind: String(widget.kind || "text")
    readonly property color accent: widget.pinned ? "#d1baff" : (isActive ? "#82fff3" : "#59ede3")
    signal dismissRequested()
    signal pinToggled()
    signal stateEdited(var values)
    signal submitted(string prompt, var values)
    signal interacted(bool active)

    radius: 16
    color: "#e606151e"
    border.color: Qt.alpha(accent, isActive ? 0.7 : 0.35)
    implicitWidth: compact ? 220 : 420
    implicitHeight: compact ? 92 : Math.min(560, 84 + (body.item ? body.item.implicitHeight : 90))
    HoverHandler {
        id: hover
        onHoveredChanged: if (card.widget.id) card.interacted(hover.hovered)
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: compact ? 10 : 14
        spacing: compact ? 4 : 10
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Text {
                Layout.fillWidth: true
                text: card.widget.title || "JARVIS"
                textFormat: Text.PlainText
                elide: Text.ElideRight
                color: "#e5f7f3"
                font.family: "Inter"
                font.pixelSize: compact ? 12 : 15
                font.weight: Font.DemiBold
            }
            Text {
                text: card.widget.pinned ? "PINNED" : card.widgetKind.toUpperCase()
                color: card.accent
                font.family: "monospace"
                font.pixelSize: 9
                font.letterSpacing: 1.2
            }
            ActionButton {
                visible: !compact
                text: card.widget.pinned ? "Unpin" : "Pin"
                implicitHeight: 24
                implicitWidth: 56
                font.pixelSize: 10
                onClicked: card.pinToggled()
            }
            ActionButton {
                visible: !compact
                text: "Close"
                implicitHeight: 24
                implicitWidth: 56
                font.pixelSize: 10
                onClicked: card.dismissRequested()
            }
        }
        Loader {
            id: body
            Layout.fillWidth: true
            Layout.fillHeight: !compact
            sourceComponent: card.compact ? compactBody
                : card.widgetKind === "view" ? viewBody
                : card.widgetKind === "table" ? tableBody
                : card.widgetKind === "chart" ? chartBody
                : card.widgetKind === "progress" ? progressBody
                : card.widgetKind === "image" ? imageBody
                : textBody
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
                    : String(card.widgetData.text || card.widgetData.caption || "")
                textFormat: Text.PlainText
                elide: Text.ElideRight
                maximumLineCount: 1
                color: "#c5dce4"
                font.family: "Inter"
                font.pixelSize: 12
            }
            Text {
                text: card.widget.id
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
        id: actionsList
        Column {
            spacing: 8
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
        id: textBody
        Column {
            spacing: 10
            Text {
                width: parent.width
                text: String(card.widgetData.text || "")
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
                color: "#e5f7f3"
                font.family: "Inter"
                font.pixelSize: 14
            }
            Loader {
                width: parent.width
                active: Array.isArray(card.widgetData.actions) && card.widgetData.actions.length > 0
                sourceComponent: actionsList
            }
        }
    }

    Component {
        id: tableBody
        Column {
            id: table
            spacing: 9
            readonly property real cellWidth: Math.max(40, (card.width - 44) / Math.max(1, (card.widgetData.columns || []).length) - 8)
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
                        color: "#91fff6"
                        font.family: "monospace"
                        font.pixelSize: 12
                        font.bold: true
                    }
                }
            }
            Repeater {
                model: card.widgetData.rows || []
                delegate: Row {
                    required property var modelData
                    spacing: 8
                    Repeater {
                        model: modelData
                        Text {
                            required property var modelData
                            text: String(modelData)
                            textFormat: Text.PlainText
                            elide: Text.ElideRight
                            width: table.cellWidth
                            color: "#e5f7f3"
                            font.family: "monospace"
                            font.pixelSize: 12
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
            Row {
                width: parent.width
                Repeater {
                    model: card.widgetData.values || []
                    Item {
                        id: bar
                        required property int index
                        required property real modelData
                        width: chart.width / card.widgetData.values.length
                        height: 148
                        Rectangle {
                            id: fill
                            anchors.horizontalCenter: parent.horizontalCenter
                            anchors.bottom: parent.bottom
                            anchors.bottomMargin: 24
                            width: Math.min(36, parent.width * 0.64)
                            height: 100 * bar.modelData / chart.maxValue
                            radius: 5
                            color: "#59ede3"
                        }
                        Text {
                            anchors.bottom: fill.top
                            anchors.bottomMargin: 4
                            anchors.horizontalCenter: parent.horizontalCenter
                            text: bar.modelData + (card.widgetData.unit || "")
                            textFormat: Text.PlainText
                            color: "#e5f7f3"
                            font.pixelSize: 12
                        }
                        Text {
                            anchors.bottom: parent.bottom
                            width: parent.width
                            horizontalAlignment: Text.AlignHCenter
                            text: card.widgetData.labels[bar.index]
                            textFormat: Text.PlainText
                            elide: Text.ElideRight
                            color: "#90bdb8"
                            font.pixelSize: 11
                        }
                    }
                }
            }
        }
    }

    Component {
        id: progressBody
        Column {
            spacing: 8
            Text {
                text: String(card.widgetData.text || "")
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
                color: "#e5f7f3"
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
                    color: "#59ede3"
                    width: parent.width * Math.max(0, Math.min(1, Number(card.widgetData.value || 0) / Math.max(1, Number(card.widgetData.maximum || 100))))
                }
            }
            Loader {
                width: parent.width
                active: Array.isArray(card.widgetData.actions) && card.widgetData.actions.length > 0
                sourceComponent: actionsList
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
                text: String(card.widgetData.caption || "")
                textFormat: Text.PlainText
                color: "#c5dce4"
                font.pixelSize: 12
            }
            Loader {
                width: parent.width
                active: Array.isArray(card.widgetData.actions) && card.widgetData.actions.length > 0
                sourceComponent: actionsList
            }
        }
    }
}
