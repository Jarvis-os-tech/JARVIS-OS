import Quickshell
import "shell" as JarvisShell

ShellRoot {
  JarvisShell.VoiceOrb { id: orb; widgetRects: panel.rects }
  JarvisShell.Widgets { id: panel; readings: orb.status.readings || ({}) }
}
