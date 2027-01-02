pragma Singleton
import QtQuick
import "../StateColors.js" as StateColors

QtObject {
    id: root

    property bool reduceMotion: false
    readonly property var easeOut: [0.23, 1.0, 0.32, 1.0, 1.0, 1.0]

    property var themeColors: ({})
    property Loader themeLoader: Loader {
        source: "ThemeFile.qml"
        onLoaded: {
            root.themeColors = item.colors
            item.colorsChanged.connect(() => root.themeColors = item.colors)
        }
    }

    readonly property color accent: themeColors.accent || "#00e5ff"
    readonly property color background: themeColors.background || "#070c14"
    readonly property color foreground: themeColors.foreground || "#d8f6ff"
    readonly property color urgent: themeColors.red || "#ff3b5c"
    readonly property color surface: Qt.alpha(background, 0.94)
    readonly property color mutedText: themeColors.muted || themeColors.dark_foreground || "#8b99ae"
    readonly property color outline: Qt.alpha(foreground, 0.24)
    readonly property color warning: themeColors.yellow || "#ffd600"
    readonly property color info: themeColors.blue || accent
    readonly property color secondary: themeColors.magenta || "#c4a6ff"
    readonly property var voiceColors: StateColors.themePalette(themeColors)

    function duration(ms) {
        var value = Number(ms);
        if (reduceMotion || !isFinite(value) || value <= 0)
            return 0;
        return Math.min(300, Math.round(value));
    }
}
