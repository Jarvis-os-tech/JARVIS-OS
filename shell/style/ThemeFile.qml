import QtQuick
import Quickshell
import Quickshell.Io
import "../StateColors.js" as StateColors

Item {
    id: root
    property var colors: ({})

    FileView {
        path: Quickshell.env("HOME") + "/.local/state/omarchy/current/theme/colors.toml"
        watchChanges: true
        printErrors: false
        onFileChanged: reload()
        onLoaded: root.colors = StateColors.parseThemeColors(text())
        onLoadFailed: root.colors = ({})
    }
}
