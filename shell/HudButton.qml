import QtQuick

Rectangle {
  id: control
  required property string label
  property color ink: "#59ede3"
  signal activated()
  height: 34
  radius: 9
  color: Qt.alpha(ink, pointer.pressed ? 0.34 : pointer.containsMouse ? 0.21 : 0.08)
  border.color: Qt.alpha(ink, pointer.containsMouse ? 0.8 : 0.32)
  Accessible.role: Accessible.Button
  Accessible.name: label
  Accessible.onPressAction: activated()
  Text {
    anchors.centerIn: parent
    text: control.label
    font.family: "Inter"
    font.pixelSize: 12
    font.weight: Font.DemiBold
    color: control.ink
  }
  MouseArea {
    id: pointer
    anchors.fill: parent
    hoverEnabled: true
    cursorShape: Qt.PointingHandCursor
    onClicked: control.activated()
  }
}
