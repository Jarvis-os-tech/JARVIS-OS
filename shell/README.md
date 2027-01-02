# JARVIS shell

The live desktop surface is the existing Omarchy Quickshell session. JARVIS contributes native QML panels under `shell/` and `widgets/`; packaging stages them into the installed JARVIS desktop release.

`jarvis-theme-setup` registers `jarvis.widgets` and `omarchy-dynamic-island`. The island source in `shell/island` is the MIT-licensed Omarchy plugin with the black notch, quick controls and voice waveform. The JARVIS orbit and cards come from `widgets/Widgets.qml`. Neither plugin starts a second shell or enables microphone capture.
