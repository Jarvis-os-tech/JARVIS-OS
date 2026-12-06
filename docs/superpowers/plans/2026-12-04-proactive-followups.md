# Proactive Jarvis Follow-ups Implementation Plan

> Use isolated checkout, focused failing tests, then integration verification.

**Goal:** Save a commitment and produce one actionable inbox item after a separate worker starts.
**Architecture:** A transactional SQLite follow-up store and worker share Jarvis's proactive root and control state. Separate CLI processes manage commitments and expose the durable inbox.
**Tech Stack:** Python standard library, SQLite, optional systemd user service.
**Spec:** docs/superpowers/specs/2026-12-04-proactive-followups-design.md

## Work
- Test and implement store commands, deadline transitions, read/ack, atomic delivery, and restart recovery.
- Add a CLI worker and service definition with no changes to the active install.
- Test subprocess restart, checkpoint freshness, no checkpoint, quiet hours, paused state, expiry, cancellation, and competing workers. Verify existing proactive tests.
