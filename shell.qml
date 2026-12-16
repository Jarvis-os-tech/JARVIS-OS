import Quickshell
import "shell" as JarvisShell

JarvisShell.Desktop {
    ownsSession: Quickshell.env("XDG_SESSION_DESKTOP") === "JARVIS-DE"
}
