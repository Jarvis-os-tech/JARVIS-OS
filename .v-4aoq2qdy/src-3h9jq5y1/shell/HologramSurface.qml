import QtQuick

Canvas {
    id: surface

    property color accent: "#82FFF3"
    property color fill: "#F0052023"
    property color edgeColor: Qt.darker(accent, 1.7)

    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()
    onAccentChanged: requestPaint()
    onFillChanged: requestPaint()
    onEdgeColorChanged: requestPaint()

    onPaint: {
        const context = getContext("2d")
        context.reset()
        const cut = Math.min(16, width / 2, height / 2)
        const right = width - 1
        const bottom = height - 1
        context.beginPath()
        context.moveTo(cut, 1)
        context.lineTo(right - cut, 1)
        context.lineTo(right, cut)
        context.lineTo(right, bottom - cut)
        context.lineTo(right - cut, bottom)
        context.lineTo(cut, bottom)
        context.lineTo(1, bottom - cut)
        context.lineTo(1, cut)
        context.closePath()
        const gradient = context.createLinearGradient(0, 0, right, bottom)
        gradient.addColorStop(0, fill)
        gradient.addColorStop(1, "#F5020C10")
        context.fillStyle = gradient
        context.fill()
        context.strokeStyle = edgeColor
        context.lineWidth = 1
        context.stroke()
        const highlight = context.createLinearGradient(cut, 0, right - cut, 0)
        highlight.addColorStop(0, "transparent")
        highlight.addColorStop(0.5, accent)
        highlight.addColorStop(1, "transparent")
        context.fillStyle = highlight
        context.fillRect(cut, 1, right - 2 * cut, 2)
    }
}
