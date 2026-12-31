import QtQuick

// Holds one island view at its own target size, centered in the island.
// Because the view never resizes with the spring, the morphing shape reveals
// it instead of squashing it; pure opacity + scale transitions stay smooth
// without per-frame offscreen blur shaders.
Item {
  id: slot

  property bool active: false
  readonly property bool reducedMotion: parent && parent.reducedMotion === true

  // Centered, but on whole device pixels (the parent says how big one is),
  // so text and edges inside don't land between pixels.
  readonly property real dpr: parent && parent.dpr > 0 ? parent.dpr : 1
  x: parent ? Math.round((parent.width - width) / 2 * dpr) / dpr : 0
  y: parent ? Math.round((parent.height - height) / 2 * dpr) / dpr : 0
  opacity: active ? 1 : 0
  scale: active ? 1 : 0.92
  visible: opacity > 0.01
  enabled: active

  Behavior on opacity {
    enabled: !slot.reducedMotion
    NumberAnimation {
      duration: slot.active ? 140 : 90
      easing.type: Easing.OutCubic
    }
  }

  Behavior on scale {
    enabled: !slot.reducedMotion
    NumberAnimation {
      duration: slot.active ? 190 : 100
      easing.type: slot.active ? Easing.OutBack : Easing.InCubic
      easing.overshoot: 1.05
    }
  }
}
