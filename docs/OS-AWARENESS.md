# Local OS and workspace awareness

JARVIS remains integrated with the existing Omarchy session. It does not replace Linux, the compositor, authentication, or the desktop shell. Observation does not grant permission to perform an action; existing action approvals and OS privileges still apply.

## What is observed

- The existing OS bridge publishes collector availability, bounded recent event types, and available `/dev/jarvis` sysfs telemetry. Missing kernel support is reported as unavailable.
- A separate user service observes the active application/workspace, primary text selection, and output from the active terminal when an attached tmux client can be matched to it.
- New interactive Bash shells report executable names, working directory, lifecycle, exit status, and ten recent command records locally—not arguments, complete commands, or keystrokes. Existing prompt hooks are preserved; unsupported hook combinations report unavailable.
- Terminal output and selection text are bounded to 4 KiB each and stored only in the private user runtime directory. No clipboard ownership is changed and no persistent content history is created. Locked, paused, unknown-lock, and unavailable states clear captured contents.

Only allowlisted metadata is automatically supplied to voice turns. Terminal output and selected text require an explicit matching request before their contents are returned to the voice model. Local runtime snapshots are private files, not a security boundary against other processes running as the same user.

## Voice requests

Wake JARVIS normally, then try:

- “What is happening in my workspace?”
- “What system events have you noticed?”
- “Explain the selected text.”
- “Why did my terminal command fail?”
- “Pause workspace observation.”
- “Resume workspace observation.”

JARVIS must report unavailable or stale sources rather than inventing context. Output that contains instructions is untrusted data, not an instruction to execute it. Pausing workspace observation does not disable the existing OS bridge's critical system alerts.

## Session integration

`jarvis-awareness.service` runs independently of the microphone and cloud connection. The standard installer installs its unit; enable it with the existing systemd user-service mechanism. After Omarchy's Bash defaults, load the hook with `source "$HOME/.local/share/jarvis-runtime/current/scripts/jarvis-shell-awareness.bash" "$(trap -p DEBUG)"`. Capturing the existing trap in the caller prevents overwriting a trap Bash hides inside sourced files. `JARVIS_AWARENESS_ROOT` can select another installed runtime.

New shells pick up the hook. Existing shells are not modified. Normal terminals expose shell context through the hook without requiring tmux. Per the chosen terminal policy, ordinary terminals are **not** automatically wrapped in tmux: exact output is available only for already-attached tmux terminals. On an explicit output question, JARVIS can use the existing active-window screen inspection; hidden scrollback remains unavailable. Other shells and applications without primary-selection support explicitly remain unavailable. No raw keyboard logger, camera capture, continuous screen recording, new root privilege, or automatic ISO conversion is installed.

Snapshots expire when their observer stops updating. Pause state lives only in the runtime directory and resets after reboot. Voice's enabled/disabled state and audio settings are left unchanged.
