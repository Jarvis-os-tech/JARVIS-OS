---
name: Bug report
about: Create a report to help us improve JARVIS-OS
title: '[BUG] '
labels: bug
assignees: ''
---

**Describe the bug**
A clear and concise description of what the bug is.

**To Reproduce**
Steps to reproduce the behavior:
1. Run `jarvis doctor` to check system health
2. Execute command: `jarvis say "..."` or `jarvis task submit spec.json`
3. Observe error

**Expected behavior**
A clear and concise description of what you expected to happen.

**Environment**
- OS: [e.g. Omarchy / Arch Linux]
- Kernel: `uname -r` (should be linux-jarvisos)
- PipeWire version (`pipewire --version`):
- Python version (`python3 --version`):
- Voice model: [e.g. gemini-3.8-live]

**Logs**
Attach relevant logs:
- `jarvis logs` (voice daemon)
- `jarvis monitor status` (system monitor)
- `journalctl --user -u jarvis-voice.service -u jarvis-os-bridge.service`

**Additional context**
Any other context, screenshots, or configuration details.