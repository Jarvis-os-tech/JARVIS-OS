pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Window
import "../qml" as Native

Window {
    id: preview
    readonly property var args: Qt.application.arguments.slice(-3)
    readonly property var cards: JSON.parse(args[1])
    visible: Qt.platform.pluginName === "offscreen"
    width: 980
    height: board.height
    property bool captured: false
    onFrameSwapped: {
        if (captured) return
        captured = true
        Qt.callLater(() => board.grabToImage(result => Qt.exit(result.saveToFile(args[2]) ? 0 : 1)))
    }

    Rectangle {
        id: board
        width: preview.width
        height: content.height + 64
        gradient: Gradient {
            GradientStop { position: 0; color: "#0b2931" }
            GradientStop { position: 1; color: "#040e18" }
        }
        Column {
            id: content
            x: 32; y: 32
            width: parent.width - 64
            spacing: 20
            Row {
                spacing: 12
                Row {
                    height: 22
                    spacing: 3
                    Repeater {
                        model: [6, 14, 22, 11, 17, 8]
                        Rectangle {
                            required property int modelData
                            anchors.verticalCenter: parent.verticalCenter
                            width: 3; height: modelData; radius: 2; color: "#59ede3"
                        }
                    }
                }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: "OPENUI    /    VOICE PREVIEW"
                    font.family: "monospace"; font.letterSpacing: 2; font.pixelSize: 12
                    color: "#81e7df"
                }
            }
            Text {
                width: parent.width
                text: preview.args[0]
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
                font.family: "Inter"; font.pixelSize: 28; font.weight: Font.DemiBold
                color: "#efffff"
            }
            Row {
                width: parent.width
                spacing: 16
                Repeater {
                    model: Math.min(preview.cards.length, 2)
                    Column {
                        id: lane
                        required property int index
                        spacing: 16
                        width: preview.cards.length > 1 ? (content.width - 16) / 2 : content.width
                        Repeater {
                            model: preview.cards.filter((card, i) => i % 2 === lane.index)
                            Native.WidgetCard {
                                required property var modelData
                                width: lane.width
                                widget: modelData
                            }
                        }
                    }
                }
            }
        }
    }
}
