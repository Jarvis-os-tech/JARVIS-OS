import Quickshell

ShellRoot {
  VoiceOrb { id: orb; widgetRects: panel.rects }
  Widgets { id: panel; readings: orb.status.readings || ({}) }
}
