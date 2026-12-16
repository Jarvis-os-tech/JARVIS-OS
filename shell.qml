//@ pragma UseQApplication
import Quickshell
import "shell" as JarvisShell

JarvisShell.Desktop {
    omarchyDesktop: Quickshell.env("JARVIS_OMARCHY_DESKTOP") === "1"
    ownsSession: omarchyDesktop || Quickshell.env("XDG_SESSION_DESKTOP") === "JARVIS-DE"
}
