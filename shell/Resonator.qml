import QtQuick

Item {
  id: dial
  required property color accent
  required property bool active
  required property bool muted
  required property bool highlighted
  property bool listening: false
  property bool working: false
  property real level: 0.0
  property bool reducedMotion: false
  readonly property bool vibrating: !reducedMotion && !muted && working && !listening
  width: 300
  height: width

  // Listening uses the moving rings below instead of jitter.
  Timer {
    interval: 45
    repeat: true
    running: dial.vibrating && dial.visible
    property real clock: 0
    onTriggered: {
      clock += 0.045
      const s = Math.max(0.75, Math.min(1.4, dial.width / 160))
      const amp = dial.working
        ? 2.8 * s * (0.75 + 0.25 * Math.sin(clock * 8))
        : (1.8 + 0.9 * Math.min(1, dial.level)) * s
      body.vibeX = Math.sin(clock * (dial.working ? 92 : 54)) * amp
      body.vibeY = Math.cos(clock * (dial.working ? 81 : 49)) * amp * 0.8
    }
    onRunningChanged: if (!running) { body.vibeX = 0; body.vibeY = 0 }
  }

  Item {
    id: body
    anchors.fill: parent
    property real vibeX: 0
    property real vibeY: 0
    transform: Translate { x: body.vibeX; y: body.vibeY }

    // Paint the filaments only on state changes; animate the cached texture.
    Canvas {
      id: field
      anchors.fill: parent
      readonly property color ink: dial.accent
      onWidthChanged: requestPaint()
      onHeightChanged: requestPaint()
      onInkChanged: requestPaint()
      RotationAnimator on rotation {
        from: 0
        to: 360
        duration: 44000
        loops: Animation.Infinite
        running: dial.active && dial.visible
      }
      onPaint: {
        const c = getContext("2d")
        c.reset()
        c.translate(width / 2, height / 2)
        c.scale(width / 300, height / 300)
        const tau = Math.PI * 2
        const halo = c.createRadialGradient(0, 0, 8, 0, 0, 149)
        halo.addColorStop(0, "#041019")
        halo.addColorStop(0.46, Qt.alpha(ink, 0.13))
        halo.addColorStop(0.55, Qt.alpha(ink, 0.36))
        halo.addColorStop(0.75, Qt.alpha(ink, 0.06))
        halo.addColorStop(1, Qt.alpha(ink, 0))
        c.fillStyle = halo
        c.fillRect(-150, -150, 300, 300)
        for (let i = 0; i < 120; i++) {
          c.fillStyle = Qt.alpha(ink, i % 5 ? 0.32 : 0.9)
          c.fillRect(-0.6, -126, 1.2, i % 5 ? 3 : 8)
          c.rotate(tau / 120)
        }
        for (let i = 0; i < 4; i++) {
          c.beginPath()
          c.arc(0, 0, 112, 0.04, tau / 4 - 0.04)
          c.lineWidth = 1
          c.strokeStyle = Qt.alpha(ink, 0.56)
          c.stroke()
          c.beginPath()
          c.arc(0, 0, 104, 0.14, 0.54)
          c.lineWidth = 3
          c.strokeStyle = i % 2 ? "#d1baff" : ink
          c.stroke()
          c.rotate(tau / 4)
        }
        c.lineWidth = 0.85
        for (let i = 0; i < 42; i++) {
          c.strokeStyle = i < 27 ? Qt.alpha(ink, 0.54) : "#73dfcaff"
          c.beginPath()
          for (let j = 0; j <= 240; j++) {
            const t = j * tau / 240
            const r = 76 + 12 * Math.sin(3 * t + i * 0.12) + 8 * Math.cos(5 * t - i * 0.08)
            c.lineTo(r * Math.cos(t), r * Math.sin(t))
          }
          c.closePath()
          c.stroke()
        }
      }
    }

    Repeater {
      id: listeningRings
      model: dial.listening && !dial.reducedMotion ? 3 : 0
      delegate: Rectangle {
        id: ring
        required property int index
        anchors.centerIn: parent
        width: 48 * dial.width / 300
        height: width
        radius: width / 2
        color: "transparent"
        border.color: Qt.alpha(dial.accent, 0.7)
        border.width: Math.max(0.8, dial.width / 300)
        opacity: 0
        scale: 0.55
        SequentialAnimation {
          running: dial.listening && dial.visible && !dial.reducedMotion
          loops: Animation.Infinite
          PauseAnimation { duration: ring.index * 360 }
          ParallelAnimation {
            NumberAnimation {
              target: ring
              property: "scale"
              from: 0.55
              to: 2.45
              duration: 1500
              easing.type: Easing.OutCubic
            }
            NumberAnimation {
              target: ring
              property: "opacity"
              from: 0.65
              to: 0
              duration: 1500
            }
          }
        }
      }
    }

    Rectangle {
      anchors.centerIn: parent
      width: 98 * dial.width / 300
      height: width
      radius: width / 2
      color: "transparent"
      border.color: dial.accent
      opacity: 0.5
      SequentialAnimation on scale {
        running: dial.active && dial.visible
        loops: Animation.Infinite
        NumberAnimation { to: 1.12; duration: 1500; easing.type: Easing.InOutSine }
        NumberAnimation { to: 1; duration: 1500; easing.type: Easing.InOutSine }
      }
    }
    Rectangle {
      anchors.centerIn: parent
      width: 82 * dial.width / 300
      height: width
      radius: width / 2
      border.color: dial.accent
      color: dial.highlighted ? dial.accent : "#04171e"
      scale: dial.highlighted ? 1.08 : 1
      Behavior on scale { NumberAnimation { duration: 140 } }
      Canvas {
        anchors.centerIn: parent
        width: 42 * dial.width / 300
        height: 42 * dial.width / 300
        readonly property color ink: dial.highlighted ? "#04171e" : dial.accent
        readonly property bool crossed: dial.muted
        onInkChanged: requestPaint()
        onCrossedChanged: requestPaint()
        onPaint: {
          const c = getContext("2d")
          c.reset()
          c.scale(width / 42, height / 42)
          c.strokeStyle = ink
          c.lineWidth = 2.3
          c.lineCap = "round"
          c.beginPath()
          c.roundedRect(15, 5, 12, 21, 6, 6)
          c.moveTo(9, 20)
          c.arc(21, 20, 12, Math.PI, 0, true)
          c.moveTo(21, 32)
          c.lineTo(21, 37)
          c.moveTo(15, 37)
          c.lineTo(27, 37)
          if (crossed) {
            c.moveTo(5, 5)
            c.lineTo(37, 37)
          }
          c.stroke()
        }
      }
    }
  }
}
