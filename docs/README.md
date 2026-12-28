# JARVIS-OS Documentation Index

This directory holds the 12 project record files defined in Section 25 of `MASTER_PROMPT_Professional.md`, plus 2 existing reference docs.

- **Snapshot date:** 2026-12-27
- **Repository HEAD:** `7ba9deee` (branch `JARVIS-OS`)
- **Audit mode:** Read-only snapshot. Creating these records did not change code, configs, running services, or secrets.
- **Canonical location:** `docs/`. Keeping all 12 records here keeps the repository root clean for `validate_no_stray_root_files`; see [DECISIONS.md](DECISIONS.md#2-canonical-record-location).

> **Note:** Several docs in this set are drafted in parallel against the same 2026-12-27 audit. No module is `Functionally Verified` end-to-end as of this snapshot.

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

## Existing Reference Docs (Not Modified)

| File | Purpose | Known Drift |
|---|---|---|
| [JARVIS-STACK-SETUP.md](JARVIS-STACK-SETUP.md) | Converts a generic desktop stack into the live Omarchy, Hyprland, Quickshell, PipeWire, and systemd setup. | Line 23 says `harness/model_routes.py` routes Groq and NIM; code calls `google.genai` `v1beta` only. Line 22 claims `SO_PEERCRED` across IPC sockets and `NoNewPrivileges=true`, which several units and sockets do not implement. |
| [OMARCHY_TO_JARVIS_ISO_ROADMAP.md](OMARCHY_TO_JARVIS_ISO_ROADMAP.md) | Omarchy integration invariants and layer boundaries (non-ISO scope). | Links to missing `/home/gopi/Jarvis/docs/prd.md`, `docs/ISSUE_INVENTORY.md`, and 3 historical docs. |

## Related Repo Files

- `../CLAUDE.md` — Active repository guidance.
- `../AGENTS.md` — Known out of sync with `CLAUDE.md` and `bin/cli`; see [KNOWN_ISSUES.md](KNOWN_ISSUES.md).
- `../contracts/` — 5 draft contracts marked `approval: pending`, plus `openui-visual-only.yaml`.
- `../verify/ledger.tsv` — Contains 2 entries (`waived-voice-persona-py`, `barge-in-default`).
