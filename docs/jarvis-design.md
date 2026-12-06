# Jarvis Voice-First OS Redesign

## High-Level Overview
Complete redesign of omarchy into Jarvis - a fully voice-first OS.

The current OS-level extension is the proposed [multi-agent architecture and epistemic monitoring plan](designs/agentic-os-architecture.md), integrated into the [Omarchy-to-JARVIS ISO roadmap](OMARCHY_TO_JARVIS_ISO_ROADMAP.md). This voice-first overview is not an implementation-status report or authorization to modify the system.

## Redesign Philosophy
Voice-first interaction, with trusted desktop/CLI paths retained for accessibility, recovery and sensitive authentication. Voice is not the sole security boundary.

## Design Principles
- Correctness over convenience
- Performance-conscious design
- Maintainable code structure
- No deadweight code

## Phased build plan

Use the [single numbered roadmap](OMARCHY_TO_JARVIS_ISO_ROADMAP.md#5-step-by-step-build-plan) for implementation order, detailed steps and completion gates. Build and validate the integrated system within Omarchy first; the final phase builds, tests and releases the ISO.

1. Foundation and safety contracts.
2. Perception and OS awareness.
3. Shared knowledge and memory.
4. Central orchestrator and specialist agents.
5. Epistemic monitoring and retrieval.
6. Approved system administration.
7. Controlled learning and evolution.
8. Complete Omarchy and voice integration.
9. Hardening, packages and installer preparation.
10. ISO building, installation testing and release.

## OS-Level Agentic Extension

Extend the existing orchestrator, perception collectors, control boundary and shared knowledge infrastructure rather than replacing the runtime. The detailed plan defines task-level knowledge-gap detection, bounded retrieval, independently verified execution and controlled learning.

Each roadmap phase requires its own acceptance evidence before the next phase advances. Risky administrative actions require explicit, request-bound approval and appropriate OS authentication; observations and learned procedures do not authorize actions. Existing voice freezes and validation-only learning restrictions remain in force. Building an ISO does not establish installation or recovery success; those checks must pass inside the final phase before publication.
