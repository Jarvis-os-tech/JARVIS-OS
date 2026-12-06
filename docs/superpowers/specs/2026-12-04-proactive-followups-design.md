# Proactive Jarvis: saved follow-ups

Build a voice-independent, local follow-up worker alongside the existing proactive runtime. A user can save a goal and an exact checkpoint, edit the checkpoint, snooze, complete or cancel a follow-up. When due, a background worker creates one persistent inbox item with the latest saved checkpoint, or asks for it when missing. It honors the existing pause/stop state and configured quiet hours and expires stale work.

Extending Jarvis's SQLite-backed runtime avoids a second agent and keeps scheduled work independent of the voice session. An in-voice-only callback is simpler but stops on voice exit. An external hosted scheduler works while the computer is off but adds deployment, authentication and private-data concerns. Use a separate local worker process; no new AI, external connectors, microphone permissions, or machine-specific setup is required.

The first end-to-end workflow is study resumption. CLI and a user-service template support development without modifying the live desktop. An optional generic desktop alert only signals that there is an item to read. The persistent inbox, not desktop-notification handoff, is the delivery record. Full Omarchy UI integration, new connectors, automatic retries of external actions, and ISO remain outside this change.
