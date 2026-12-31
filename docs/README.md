# JARVIS-OS Documentation Index

This directory holds the 12 project record files defined in Section 25 of `MASTER_PROMPT_Professional.md`, plus operational records, runbooks, and reference docs (**20 files total** including this index).

- **Snapshot date:** 2026-12-29
- **Repository HEAD:** `8c60547d` (branch `starting-phase`, branched from `JARVIS-OS`)
- **Canonical location:** `docs/`. Keeping all project records here keeps the repository root clean for `validate_no_stray_root_files`; see [DECISIONS.md](DECISIONS.md#2-canonical-record-location).

> **Note:** Several historical records were originally drafted against the 2026-12-27 audit. Check each document's own snapshot header before treating its status as current.

## Reading Order

Start with 1–5 to understand scope, gaps, and open decisions before changing code.

1. [BUILD_GUIDE.md](BUILD_GUIDE.md) — **Full visual build guide** (9 Mermaid architecture, state, sequence, layer, ER, routine, security, RAM, and phase diagrams plus P0–P11 steps).
2. [PROJECT_SPEC.md](PROJECT_SPEC.md) — Consolidated requirements (Sections 01–28), acceptance criteria (`AT-01`–`AT-19`), and spec errata pending owner sign-off.
3. [STATUS.md](STATUS.md) — Current module states and exact next actions.
4. [DECISIONS.md](DECISIONS.md) — Recorded architectural choices, reversible assumptions, and the 6 open owner decisions.
5. [ARCHITECTURE.md](ARCHITECTURE.md) — Implemented runtime vs target architecture, data flow, hardware limits, and gaps.
6. [ROADMAP.md](ROADMAP.md) — Reconciled 12-phase build plan (`P0`–`P11`, `V1`–`V4`), `AT-01`–`AT-19` mapping, and delta vs the `omp` plan.
7. [SECURITY.md](SECURITY.md) — Permission model, credential boundaries, P0 defects, and recovery controls.
8. [KNOWN_ISSUES.md](KNOWN_ISSUES.md) — Reproducible defects and ranked blockers (`P0`/`P1`/`P2`).
9. [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md) — Tokens, layer stack, OpenUI contract, Optical Core, motion, sound, and accessibility gaps.
10. [INTEGRATIONS.md](INTEGRATIONS.md) — Connector capabilities, OAuth scopes, quotas, and `INR 0` feasibility.
11. [TEST_REPORT.md](TEST_REPORT.md) — Executed checks, `.100x/` voice test conflicts, and unverified areas.
12. [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) — Dependency, asset, font, and Section 04 reference-repo provenance.
13. [MORNING_REPORT.md](MORNING_REPORT.md) — Handover template and overnight run record schema (Section 27).
14. [REDESIGN_CHECKLIST.md](REDESIGN_CHECKLIST.md) — Trackable to-do checklist converting BUADive, ITACHI, Roamies, and Jarvis-I patterns into phased JARVIS-OS implementation tasks.
15. [ISSUE_INVENTORY.md](ISSUE_INVENTORY.md) — Observed failures, severities, affected paths, remediations, and verification boundaries.

## Reference Docs & Guides

| File | Purpose | Known Drift |
|---|---|---|
| [TESTING_GUIDE.md](TESTING_GUIDE.md) | Required build-to-verification sequence for every JARVIS feature, including targeted tests, runtime checks, CLI exercises, and repository gates. | None. |
| [RUNBOOK_RELEASE_ROLLBACK.md](RUNBOOK_RELEASE_ROLLBACK.md) | Standalone release, rollback, and DB snapshot restore procedures (`harness/release_manager.py`, `scripts/release.py`). | None. |
| [JARVIS-STACK-SETUP.md](JARVIS-STACK-SETUP.md) | Converts a generic desktop stack into the live Omarchy, Hyprland, Quickshell, PipeWire, and systemd setup. | Line 23 says `harness/model_routes.py` routes Groq and NIM; code calls `google.genai` `v1beta` only. Line 22 claims `SO_PEERCRED` across IPC sockets and `NoNewPrivileges=true`, which several units and sockets do not implement. |
| [OMARCHY_TO_JARVIS_ISO_ROADMAP.md](OMARCHY_TO_JARVIS_ISO_ROADMAP.md) | Omarchy integration invariants and layer boundaries (non-ISO scope). | Links to missing `/home/gopi/Jarvis/docs/prd.md` and 3 historical docs. (`docs/ISSUE_INVENTORY.md` now exists.) |

## Related Repo Files

- `../CLAUDE.md` — Canonical repository guidance.
- `../AGENTS.md` — Synchronized with `../CLAUDE.md`.
- `../contracts/` — 5 draft contracts marked `approval: pending`, plus `openui-visual-only.yaml`.
- `../verify/ledger.tsv` — Tracks verified claims and waivers.
