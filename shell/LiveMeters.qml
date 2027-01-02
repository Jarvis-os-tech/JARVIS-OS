pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "Assistant.js" as Assistant
import "style" as Theme

Column {
    id: root
    required property var meters
    required property var readings
    spacing: 8

    Repeater {
        model: root.meters
        delegate: RowLayout {
            id: meter
            required property string modelData
            readonly property var raw: root.readings[modelData]
            readonly property real level: Assistant.percent(raw)
            readonly property bool status: modelData === "audio" || modelData === "network"
            readonly property bool available: status ? typeof raw === "string" && raw.length > 0 : level >= 0
            readonly property color ink: !available ? Theme.Style.mutedText : modelData === "memory" ? Theme.Style.secondary
                : (modelData === "battery" && level < 20) || raw === "link down" ? Theme.Style.warning : Theme.Style.accent
            width: root.width
            height: 28
            spacing: 12
            Text {
                Layout.preferredWidth: 84
                text: meter.modelData === "cpu" ? "CPU" : meter.modelData[0].toUpperCase() + meter.modelData.slice(1)
                textFormat: Text.PlainText
                color: Theme.Style.mutedText
                font.family: "Inter"
                font.pixelSize: 13
            }
            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: meter.status || !meter.available ? 1 : 5
                radius: 3
                color: Theme.Style.outline
                Rectangle {
                    width: parent.width * Math.max(0, meter.level) / 100
                    height: parent.height
                    radius: parent.radius
                    color: meter.ink
                }
            }
            Text {
                Layout.preferredWidth: 94
                horizontalAlignment: Text.AlignRight
                text: !meter.available ? "Unavailable" : meter.status ? meter.raw : Math.round(meter.level) + "%"
                textFormat: Text.PlainText
                elide: Text.ElideRight
                color: meter.ink
                font.family: "monospace"
                font.pixelSize: 13
                font.weight: Font.Medium
            }
        }
    }
}
