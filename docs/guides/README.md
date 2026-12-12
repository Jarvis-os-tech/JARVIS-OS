# JARVIS OS guides

[Roadmap and progress](https://github.com/Jarvis-os-tech/JARVIS-OS/issues/7) · [Engineering plan](../OMARCHY_TO_JARVIS_ISO_ROADMAP.md) · [Agent architecture](../designs/agentic-os-architecture.md)

Start with the question you need to answer. The numbers in the five guide filenames identify topics, **not** the order of development. The roadmap sets the order: prove the system on Omarchy before building a standalone image.

| Question | Guide | Roadmap stages |
|---|---|---|
| How do services recover without repeating work? | [System Stability](05-Jarvis-System-Stability.md) | 01 Safe Start · 09 Release Readiness |
| When should JARVIS notice a change or stay quiet? | [Proactive Awareness](04-Jarvis-Proactive-Awareness.md) | 02 Desktop Context · 04 Agent Teams |
| What may JARVIS remember, correct or forget? | [Memory & Learning](03-Jarvis-Memory-and-Learning.md) | 03 Private Memory · 07 Skill Review |
| How do we know an action really happened? | [Behavioral Reliability](02-Jarvis-Behavioral-Reliability.md) | 04 Agent Teams · 05 Fact Checks · 06 Trusted Actions |
| What should a spoken interaction feel like? | [Voice Behavior Plan](Jarvis-Voice-Behavior-Plan.md) | 08 Voice & Desktop |
| How do we test turn-taking and interruption? | [Natural Voice](01-Jarvis-Natural-Voice.md) | 08 Voice & Desktop |
| How should JARVIS phrase a reply or handle a correction? | [Conversation Design Research](Jarvis-Native-Conversation-Design-Research.md) | 05 Fact Checks · 08 Voice & Desktop |
| How do audio, cancellation and provider sessions fit together? | [Realtime Voice Core](Jarvis-Realtime-Voice-Core-Architecture.md) | 08 Voice & Desktop · 09 Release Readiness |
| How does the shell coexist with ordinary applications and the status bar? | [Live Shell Master Guide](Jarvis-Live-Shell-Master-Guide.md) | 08 Voice & Desktop · 09 Release Readiness |

## Using the guides

- Treat these as design references, not reports of shipped behavior. Recheck dated file paths, service names and test counts against the target branch. The engineering plan governs sequencing and the existing Omarchy session remains the integration target.
- Conversation cues do not authenticate users. Speaker enrollment is deferred. These documents do not authorize changes to protected voice components, settings, permissions or the active desktop.
- For a change, open one issue under the matching milestone. Link the guide section, state what users should observe, and attach test evidence and rollback instructions to the pull request. Keep private conversations, session IDs and machine data out of public reports.

The supplied Markdown files retain their original filenames and research citations. Personal names in user examples have been generalized for publication.

JARVIS-OS by JARVIS-OS Contributors, adapted from Founder OS by Adam M. Adamek (Impact Brussels ASBL). [License and attribution](../../README.md#license).
