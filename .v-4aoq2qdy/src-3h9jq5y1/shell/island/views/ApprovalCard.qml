import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

// Dedicated Approval Card for agent tool permissions.
Item {
  id: view

  property var island: null
  property var bridge: island ? island.bridge : null
  readonly property var request: bridge ? bridge.pendingApproval : null
  readonly property color surface: island ? island.surface : "#000000"
  readonly property color warning: island ? island.orangeColor : "#f59e0b"
  visible: request !== null

  Rectangle {
    anchors.fill: parent
    color: "transparent"

    ColumnLayout {
      anchors.fill: parent
      anchors.margins: island ? island.s(16) : 16
      spacing: island ? island.s(8) : 8

      // Warning header
      RowLayout {
        Layout.fillWidth: true
        spacing: island ? island.s(8) : 8

        Text {
          text: "󰀪"
          font.family: island ? island.fontFamily : "sans-serif"
          font.pixelSize: island ? island.f(18) : 18
          color: view.warning
        }

        Text {
          objectName: "approval-heading"
          Layout.fillWidth: true
          text: view.request && view.request.agent ? view.request.agent + " requests permission" : "Permission request"
          elide: Text.ElideRight
          textFormat: Text.PlainText
          renderType: Text.NativeRendering
          font.family: island ? island.textFamily : "sans-serif"
          font.pixelSize: island ? island.f(13) : 13
          font.weight: Font.Bold
          color: island ? island.fg : "#f8fafc"
        }
      }

      // Command snippet
      Rectangle {
        Layout.fillWidth: true
        Layout.preferredHeight: island ? island.s(38) : 38
        radius: island ? island.s(6) : 6
        color: Qt.rgba(view.surface.r, view.surface.g, view.surface.b, 0.7)
        border.color: Qt.rgba(view.warning.r, view.warning.g, view.warning.b, 0.4)

        RowLayout {
          anchors.fill: parent
          anchors.margins: island ? island.s(8) : 8
          spacing: island ? island.s(8) : 8

          Text {
            text: "󰅩"
            font.family: island ? island.fontFamily : "sans-serif"
            font.pixelSize: island ? island.f(13) : 13
            color: island ? island.fgDim : "#94a3b8"
          }

          Text {
            objectName: "approval-details"
            Layout.fillWidth: true
            text: view.request ? [view.request.tool, view.request.target].filter(Boolean).join(": ") || "Details unavailable" : ""
            textFormat: Text.PlainText
            renderType: Text.NativeRendering
            font.family: island ? island.fontFamily : "monospace"
            font.pixelSize: island ? island.f(11) : 11
            color: island ? island.fg : "#cbd5e1"
            elide: Text.ElideRight
          }
        }
      }

      // Dismissing the notice cannot approve or reject the request.
      RowLayout {
        Layout.fillWidth: true
        spacing: island ? island.s(8) : 8

        Text {
          Layout.fillWidth: true
          text: "Approve or deny in the requesting app."
          font.family: island ? island.textFamily : "sans-serif"
          font.pixelSize: island ? island.f(11) : 11
          color: island ? island.fg : "#f8fafc"
          wrapMode: Text.WordWrap
        }

        Button {
          objectName: "dismiss-approval"
          text: "Dismiss"
          onClicked: {
            view.bridge.pendingApproval = null
            if (island) island.collapse()
          }
        }
      }
    }
  }
}
