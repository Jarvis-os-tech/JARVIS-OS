# JARVIS OS guides

[Roadmap and progress](https://github.com/Jarvis-os-tech/JARVIS-OS/issues/7) · [Engineering plan](../OMARCHY_TO_JARVIS_ISO_ROADMAP.md) · [Agent architecture](../designs/agentic-os-architecture.md)

The roadmap sets the order: integrate JARVIS into the existing Omarchy session, prove voice and recovery on the target laptop, then harden additive distribution. A standalone image is not the product goal.

| Question | Guide | Roadmap stages |
|---|---|---|
| How do services recover without repeating work? | [System Stability](05-Jarvis-System-Stability.md) | 0 Baseline · 7 Host Hardening |
| When should JARVIS notice a change or stay quiet? | [Proactive Awareness](04-Jarvis-Proactive-Awareness.md) | 6 Optional Modalities |
| What may JARVIS remember, correct or forget? | [Memory & Learning](03-Jarvis-Memory-and-Learning.md) | 5 Projects & Memory |
| How do we know an action really happened? | [Behavioral Reliability](02-Jarvis-Behavioral-Reliability.md) | 3 Task Contract · 4 Scoped Actions |
| What should a spoken interaction feel like? | [Voice Behavior Plan](Jarvis-Voice-Behavior-Plan.md) | 2 Real-Time Voice |
| How do we test turn-taking and interruption? | [Natural Voice](01-Jarvis-Natural-Voice.md) | 2 Real-Time Voice |
| How should JARVIS phrase a reply or handle a correction? | [Conversation Design Research](Jarvis-Native-Conversation-Design-Research.md) | 2 Real-Time Voice · 3 Task Contract |
| How do audio, cancellation and provider sessions fit together? | [Realtime Voice Core](Jarvis-Realtime-Voice-Core-Architecture.md) | 2 Real-Time Voice · 7 Host Hardening |
| How does the shell coexist with ordinary applications and the status bar? | [Live Shell Master Guide](Jarvis-Live-Shell-Master-Guide.md) | 1 Shell Integration · 7 Host Hardening |

## Using the guides

- Treat these as design references, not reports of shipped behavior. Recheck dated file paths, service names and test counts against the target branch. The engineering plan governs sequencing and the existing Omarchy session remains the integration target.
- Conversation cues do not authenticate users. Speaker enrollment is deferred. These documents do not authorize changes to protected voice components, settings, permissions or the active desktop.
- For a change, open one issue under the matching milestone. Link the guide section, state what users should observe, and attach test evidence and rollback instructions to the pull request. Keep private conversations, session IDs and machine data out of public reports.

The supplied Markdown files retain their original filenames and research citations. Personal names in user examples have been generalized for publication.

JARVIS-OS by JARVIS-OS Contributors, adapted from Founder OS by Adam M. Adamek (Impact Brussels ASBL). [License and attribution](../../README.md#license).
