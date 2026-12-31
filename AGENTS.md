# JARVIS-OS — Agent Instructions

`CLAUDE.md` is the canonical master. Keep `AGENTS.md` synchronized with it.

JARVIS-OS is a voice-first personal AI operating system for Linux, spanning voice interaction, desktop control, persistent memory, and autonomous orchestration. If the starting point is unclear, use the roadmap; see `docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md`.

## Operating principles

1. Verify before asserting: inspect files, command outputs, kernel UAPI headers, and test results before claiming system state.
2. Preserve voice and security invariants: never weaken policy/confirmation gates (`control/tools.py`, `control/security.py`), never bypass `/dev/jarvis` ABI contracts (`kernel/jarvis_dev.py`), and never alter frozen voice assets (`voice/assets/`) or voice settings unless explicitly authorized.
3. Keep fixes self-contained inside the repository: never mutate host OS files outside `/home/gopi/JARVIS-OS` during development or testing; use isolated temporary `HOME`/`XDG_*` directories for install/runtime tests.
4. Ask before assuming on ambiguous irreversible actions; prefer the smallest change that fully resolves the root cause.
5. Validate downstream behavior end-to-end: run unit tests, `scripts/behavior_gate.py`, and `scripts/evaluate_memory.py` after changes.
6. Keep documentation and schemas synchronized with the normalized layout (`voice/`, `control/`, `memory/`, `kernel/`, `harness/`, `shell/`, `widgets/`, `connectors/`, `department_agents/`, `skills/`, `scripts/`, `config/`, `systemd/`, `bin/`).
7. Protect secrets and credentials: never commit `.env` files, API keys, tokens, or PII into source, logs, or tests.

Read `knowledge-base/` before substantive work. After a real outcome, append a dated, sourced lesson to the relevant `knowledge-base/` file; append, never overwrite.

## Licensing and attribution

Content CC-BY-4.0; code Apache-2.0. Preserve attribution: **JARVIS-OS by JARVIS-OS Contributors, adapted from Founder OS by Adam M. Adamek (Impact Brussels ASBL)**.

## Default EGM workflow — user preference, 2026-11-04

Use the installed `egm@egm` plugin by default for substantial feature planning, architecture, design specifications and its supported document workflows. This is the user's standing request to use EGM for those tasks. Discover the installed skill path from current plugin metadata/inventory rather than hardcoding a cache version, then read its SKILL.md and referenced Codex integration instructions before applying it.

Route by task:
- Explore requirements, ideas and trade-offs: `egm-brainstorm`.
- Write an agreed design/specification: `egm-draft`.
- Review a design document: `egm-review`; use `egm-review-loop` when an iterative review-and-resolution loop is requested or fits the task.
- Resolve Goldfish review findings: `egm-resolve`.
- Bootstrap directory documentation: `egm-bootstrap`.
- Check design/README consistency against implementation: `egm-drift-report`.

Use only the relevant workflow; do not run every stage for every request. Ordinary implementation, small clear bug fixes, commands and unrelated tasks keep the normal workflow. EGM is a design/document workflow, not a replacement model or a requirement to modify production code. Follow its explicit approval gates during design; leave the design workflow before separately authorized implementation. Do not invent automatic activation or simulate unavailable skills.

For Goldfish reviews, use actual fresh-context native subagents (`fork_turns: "none"` where supported), wait for completion and report isolation/tool limitations honestly. Never simulate independent reviewers in the parent. User and repository restrictions still apply: no EGM step unlocks protected code, changes voice settings, or overrides the voice subsystem freezes.

## Dynamic Skill & Plugin Auto-Selector Mechanism

To ensure skills and plugins are automatically selected and invoked based on user prompts without requiring explicit `/skill-name` invocation:

1. **Prompt Submission Hook**: Configured in `~/.claude/settings.json` under `UserPromptSubmit`, the hook runs `${HOME}/.claude/hooks/dynamic_skill_selector.py` for every user message.
2. **Intent & Trigger Matching**: The selector script dynamically scans all installed skills in `~/.claude/skills/` (frontmatter descriptions, explicit triggers, and keyword overlap), scores them against the user's prompt text, and selects the best matching skill.
3. **Context Injection & Auto-Invocation**: When a match is found, the selector injects an `additionalContext` instruction into the turn. Claude Code receives this system instruction and automatically dispatches `Skill({ skill: '<matched_skill>' })` to execute the appropriate workflow seamlessly.
