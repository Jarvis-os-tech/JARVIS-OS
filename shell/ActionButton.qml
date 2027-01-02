import QtQuick
import QtQuick.Controls
import "style" as Theme

Button {
    id: button
    property bool primary: false
    implicitHeight: 44
    implicitWidth: Math.max(44, label.implicitWidth + 24)
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    Accessible.name: text
    contentItem: Text {
        id: label
        text: button.text
        textFormat: Text.PlainText
        elide: Text.ElideRight
        font.pixelSize: 13
        font.family: "Inter"
        color: button.enabled ? Theme.Style.foreground : Theme.Style.mutedText
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
    }
    background: Rectangle {
        radius: 6
        color: button.down || button.hovered || button.primary
            ? Qt.alpha(Theme.Style.accent, button.down ? 0.32 : button.hovered ? 0.24 : 0.18)
            : Theme.Style.surface
        border.width: button.visualFocus ? 2 : 1
        border.color: button.visualFocus ? Theme.Style.foreground : button.hovered || button.primary ? Theme.Style.accent : Theme.Style.outline
        opacity: button.enabled ? 1 : 0.6
    }
}
