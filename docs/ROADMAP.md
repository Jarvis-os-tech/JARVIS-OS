# JARVIS-OS Reconciled Roadmap

- **Snapshot:** 2026-12-29, HEAD `8c60547d` (branch `starting-phase`, branched from `JARVIS-OS`)
- **Basis:** Merges `MASTER_PROMPT_Professional.md` Phases 0–9 with the `omp` Final Master Build Plan (JSONL `L79–L80`, 14 phases labeled `0–13`). Keeps safety/permissions ahead of voice tool calls and preserves all Section 24–27 requirements.
- **Existing reference:** [OMARCHY_TO_JARVIS_ISO_ROADMAP.md](OMARCHY_TO_JARVIS_ISO_ROADMAP.md) remains untouched as a separate Omarchy-boundary guide (it contains stale links).

---

## 1. Release Sequence (12 Phases, `P0`–`P11`, `V1`–`V4`)

```mermaid
flowchart LR
    P0["P0: Audit, Errata & Baseline"] --> P1["P1: Core Spine (CORTEX + GUARDIAN)"]
    P1 --> P2["P2: Voice Core (AT-02, AT-05)"]
    P1 --> P3["P3: Persistent Memory (AT-08)"]
    P2 --> P4["P4: OS Control, Vision & Cursor (AT-07)"]
    P3 --> P4
    P4 --> P5["P5: AVIE Shell & OpenUI (AT-03, AT-04, AT-11)"]
    P5 --> P6["P6: Sound, Motion & Optical Core (AT-12)"]
    P3 --> P7["P7: NEXUS & Creator Ops (AT-09, AT-14)"]
    P6 --> P8["P8: Routine, PREDICT & Discipline (AT-01, AT-10)"]
    P7 --> P8
    P8 --> P9["P9: Specialists & Learned Workflows (AT-06)"]
    P9 --> P10["P10: Cloud Node & Mobile PWA (AT-13)"]
    P9 --> P11["P11: Hardening, Soak & Packaging (AT-15..AT-19)"]
    P10 -. "if unblocked" .-> P11
```

### V1 — Trusted Foundation and Voice

| Phase | Merges (Spec / `omp`) | Deliverables & Gate | Starting Status |
|---|---|---|---|
| **P0: Audit, Spec v1.1 Errata, and Baseline** | Spec P0 / `omp` P0 | Live host/repo/audio audit, `BUADive` + `JARVIS-OS` license checks (3 references excluded and NOCA/OpenSky superseded per `D-05`), `INR 0` API check, 20 files indexed in `docs/` (`README.md`), `AT-01`–`AT-19` map, `AGENTS.md` synced with `CLAUDE.md` (done), runtime release snapshot deployed (`20261229T215751Z-pillar5-multitask`). **Gate:** owner signs off on the 6 decisions in [DECISIONS.md](DECISIONS.md). | In Development |
| **P1: Core Spine (`CORTEX` + `GUARDIAN`)** | Spec P1 / `omp` P2 + Priority #5 | Fix P0 security defects (`gmail_send_draft` + `calendar_delete_*` gates, fail-closed `get_admin_tier()`, remove DAG self-signing, sanitize `privileged.py` env + drop root `chmod 644` + add `"mask"` snapshot + preserve mic mute, expand redaction, `chmod 600` `pairing_credentials.json`). Add unified task envelope + 9 states, `AUTONOMY_MODE`, approval binding/TTL, `INR 0` budget/quota gate, Unix-socket `SO_PEERCRED` + `NoNewPrivileges=true`, global cloud-independent `emergency_stop` (core `StopController` / `evaluate_control_mode` / `ObservationState` added in `control/execution_policy.py` and `shell/ExecutionAirlock.qml`), and 1 deterministic launchable E2E path. | Blocked |
| **P2: Voice Core** | Spec P3 / `omp` P1 | Re-run the 4 conflicting `.100x/` voice tests in temp env. Diagnose turns 6 and 12 stalls (`8.5 s`/`7.8 s`), resolve `GOOGLE_API_KEY` vs `GEMINI_API_KEY` precedence and empty `NVIDIA_NIM_API_KEY_2..5`, and unmute speaker for testing. Add missing `wake-model` or update standby path, fix `config.toml.example`, and decide offline TTS. Add Telugu ASR, pronunciation dict, and 6 modes (`Quiet`, `DND`, `Recording`, `Meeting`, `Gaming`, `Privacy`). Capture English, Telugu, and Telglish clips for owner audition. **Gate:** `AT-02`, `AT-05`. | Blocked |
| **P3: Persistent Memory** | Spec P1 / `omp` P3 | Add `memory export`, contradiction explanation, creator entity links (sponsor → collab → video → asset → approval → invoice → payment), remove Windows `msvcrt` helper, verify restart persistence and deletion, and add honest manual assistant import/export. **Gate:** `AT-08`. | Implemented |

### V2 — Control, Vision, and Visual Experience

| Phase | Merges (Spec / `omp`) | Deliverables & Gate | Starting Status |
|---|---|---|---|
| **P4: OS Control, Vision, and Visible Cursor** | Spec P4 / `omp` P4–P5 | Replace `std::system()` in `vision_ctrl.cpp`. Add AT-SPI2/D-Bus adapter, Playwright browser control, Telugu Tesseract (`tel`), and Linux polkit/lockscreen/protected-app bounds. Add bounded retries/timeouts, click-through software AI cursor overlay, shared-input yielding indicator, and global `emergency_stop` wired across voice, control, and DAGs (aborting in-flight threads). **Gate:** `AT-07`. | Prototype |
| **P5: AVIE Shell, OpenUI, and Design System** | Spec P2 / `omp` P6 | Fix OpenUI `reopen=True` (`widgets.py:60`, `daemon.py:2497`), `Image`-in-`Stack` (`openui_bridge.py:425-428`), and `store.py:218-235` path bypass. Enforce `16 KiB` cap and explicit HTML/QML/JS rejection. Stop QML subprocess polling storms and add Telugu font fallback (`Noto Sans Telugu`). Move `jarvis.voice` to L3 `overlay` with fullscreen yield, add `OrbitOverlay` click-through mask, unify Omarchy theme tokens, wire `SUPER+H`/`SUPER+SHIFT+S`/`jarvis-canvas`, and add `reducedMotion`. Flag multi-monitor unverified unless 2nd panel exists. **Gate:** `AT-03`, `AT-04`, `AT-11`. | Prototype |
| **P6: Sound, Motion, and Optical Core** | Spec P2 / `omp` P7 | Replace or scale down the unwired 156k-particle Three.js orb for Iris Xe. Wire `complete.wav`/`notice.wav` and remaining Sec 18 cues onto a shared AV timeline (`bin/voice-toggle` plays `wake`/`standby.wav`). Fix `48→24 kHz` chime and `FillerConfig` path, connect per-channel volume and `Quiet`/`DND`/`Recording` suppression, build audio/font license register, suspend idle animations, and measure frame pacing at `60.056 Hz`. **Gate:** `AT-12`. | Prototype |

### V3 — Creator Ops, Proactivity, and Workflows

| Phase | Merges (Spec / `omp`) | Deliverables & Gate | Starting Status |
|---|---|---|---|
| **P7: `NEXUS` and Creator/Business Ops** | Spec P5 / `omp` P8–P9 | Live connector auth/expiry/quota/last-sync reporting. Narrow `mail.google.com` scope. Add Gmail `threads.get`, incremental sync, sponsor/conflict extraction, and draft-only reply. Add Drive/Sheets/GitHub writes where authorized, YouTube Data + Reporting API bulk CTR job, vidIQ MCP (`≤150` free credits/mo cap), configurable `UPLOAD_CADENCE_DAYS`, and 11-stage pipeline (`IDEA`–`ANALYSIS`). **Gate:** `AT-09`, `AT-14`. | Implemented |
| **P8: Routine, `PREDICT`, `RESEARCH`, and Discipline** | Spec P6 / `omp` P10 | Unify split `proactive/` packages. Implement `13:00–14:50` personal window, `14:50` prep, `15:00` briefing, and `15:10` focus check. Add `DISCIPLINE_MODE`, YouTube-research guard, reversible interventions with unsaved-work/recording/meeting/emergency protections, `PREDICT` (conflicts, editing time, thumbnails, invoices, disk, alt plans), duration learning, and routine-grounded startup briefing. **Gate:** `AT-01`, `AT-10`. | Not Started |
| **P9: Bounded Specialists and Learned Workflows** | Spec P8 / `omp` P11 | Shared-infra routing with Groq/NIM/local fallbacks and cost/quota tracking (`AT-06`). 8–9 bounded specialist roles. Nondestructive FFmpeg/Remotion editing and intro skills respecting pre-cut constraints. Secret-free versioned semantic workflow recorder (inspect, edit, delete, cancel, replay, verify). **Gate:** `AT-06`. | Prototype |

### V4 — Cloud and Production Release

| Phase | Merges (Spec / `omp`) | Deliverables & Gate | Starting Status |
|---|---|---|---|
| **P10: Cloud Node and Mobile PWA** | Spec P7 / `omp` P12 | Gated on owner cloud-DB decision and verified `INR 0` host (OCI Always Free / CF Workers / GH Actions tradeoffs). Add heartbeats, encrypted transport, offline queue, conflict handling, idempotency, sleep/resume, local-only continuity, and scoped mobile PWA (no unrestricted public desktop endpoints). Stays honestly `Blocked` otherwise. **Gate:** `AT-13`. | Not Started |
| **P11: Hardening, Soak, and Packaging** | Spec P9 / `omp` P13 | Prompt-injection test suite, log redaction verification, OS keyring migration, and 6 resource profiles. Real hardware perf report (shell vs model RAM, sample sizes, versions), accessibility audit, and duration-disclosed soak test. Fix `PKGBUILD` (`pkgrel`, real checksums), `requirements.txt`, and Tier-4 validators (`docs/ISSUE_INVENTORY.md` exists; reconcile with `docs/KNOWN_ISSUES.md`). Add clean uninstall/migration/rollback and Linux-safe Sec 26–27 overnight handover plus `shutdown -h +1`. **Gate:** `AT-15`–`AT-19`. | In Development |

### Review Gates (Interactive vs Overnight)

Per Spec Sec 23 (`L550`): **Interactive** sessions require owner review of the running UI and actual voice samples before locking their direction. **Overnight** sessions keep reversible work moving using established baselines, preserve alternatives, and record owner acceptance as pending. Auth and `INR 0` spend gates apply in both modes.

### Immediate Phase 0 / V1 Sequence

1. Owner sign-off on the 6 open decisions ([DECISIONS.md](DECISIONS.md)) and Spec v1.1 errata ([PROJECT_SPEC.md](PROJECT_SPEC.md#spec-errata-pending-owner-sign-off)).
2. P0 security fixes in repo, tested (destructive Google gates, fail-open tier, DAG self-signing, `privileged.py` leaks/chmod/mask/mic-mute, redaction, `chmod 600` `pairing_credentials.json`). *(Syncing `AGENTS.md` with `CLAUDE.md` is done.)*
3. Runtime stabilization (owner-approved): stop duplicate `omarchy-healer`, unmute speaker for tests, fix `GOOGLE_API_KEY` vs `GEMINI_API_KEY` and empty `NVIDIA_NIM_API_KEY_2..5`, remove QML polling storms. *(Release snapshot `20261229T215751Z-pillar5-multitask` is deployed; re-verify live.)*
4. Voice truth pass: re-run the 4 conflicting `.100x/` tests in temp env, inspect turns 6/12 stalls, fix 3 OpenUI bugs, wire global `emergency_stop`.
5. Memory + 1 E2E path: add `memory export`, contradiction explanation, 1 launchable E2E workflow, populate `verify/ledger.tsv` and finish Sec 25 records.

---

## 2. Acceptance Test Phase Mapping (`AT-01`–`AT-19`)

| AT | Name | Target Phase | Current Status | Primary Blocker / Gap |
|---|---|---|---|---|
| `AT-01` | STARTUP | P8 | Blocked | No routine-grounded startup briefing or startup sound |
| `AT-02` | HANDS-FREE | P2 | Blocked | Unwired global `emergency_stop`, missing `wake-model`, speaker muted, confirmation-test conflict |
| `AT-03` | TRANSPARENCY | P5 | Blocked | `jarvis.voice` on L2 not L3, no blur/fullscreen yield, `OrbitOverlay` click-through, single `1280x720` panel |
| `AT-04` | VISUAL INTELLIGENCE | P5 | Blocked | `reopen=True`, `Image`-in-`Stack` blocked, `store.py` path bypass, 0 live trials |
| `AT-05` | VOICE | P2 | Blocked | 0 bilingual/noise/recording trials, no Telugu ASR/pronunciation dict/offline TTS/DND, schema drift |
| `AT-06` | ROUTING AND BUDGET | P9 (gate in P1) | Blocked | No Groq/NIM/local fallback in `model_routes.py`, no `INR 0`/quota gate, unverified model IDs |
| `AT-07` | CONTROL | P4 | Blocked | No visible AI cursor, AT-SPI2, Playwright, or yield indicator |
| `AT-08` | MEMORY | P3 | Implemented | No `export`, creator entity graph, or contradiction explainer |
| `AT-09` | SPONSORSHIP | P7 | Blocked | No Gmail `threads.get`/sync/sponsor extractor. `gmail_send_draft` is ungated |
| `AT-10` | DISCIPLINE | P8 | Not Started | Entire Sec 10 Discipline Protocol absent |
| `AT-11` | OPTICAL CORE | P5/P6 | Prototype | Three.js orb unwired, ignores `reducedMotion`, hardcoded colors |
| `AT-12` | SOUND/MOTION | P6 | Blocked | `complete`/`notice.wav` unused, chime rate mismatch, no AV timeline/DND suppression/license register |
| `AT-13` | CLOUD/MOBILE | P10 | Not Started | Zero cloud node or mobile PWA code; pending cloud-DB decision |
| `AT-14` | INTEGRATIONS | P7 | Requires Authorization | No YT/vidIQ, read-only Drive/Sheets/GH, expired 7d token, over-broad `mail.google.com` |
| `AT-15` | SECURITY | P1/P11 | Blocked | Ungated Google tools, fail-open tier, DAG self-signing, `privileged.py` leaks, redaction gaps |
| `AT-16` | RECOVERY | P1/P11 | Blocked | In-flight DAGs unabortable, no cloud sync/idempotency tests |
| `AT-17` | PERFORMANCE | P6/P11 | Blocked | No idle-vs-active or frame-pacing suite |
| `AT-18` | STABILITY | P11 | Not Started | 0 soak entries in `verify/ledger.tsv` |
| `AT-19` | PACKAGING | P11 | Blocked | Stale `PKGBUILD` (`pkgrel=13` vs `-14`, `sha256sums=('SKIP')`), incomplete `requirements.txt`, failing Tier-4 validators |

---

## 3. Delta vs `omp` Final Master Build Plan (JSONL `L79`–`L80`)

Note: `omp` JSONL `L79` stopped mid-line (`stopReason=error`). `L80` (`parentId=56d73d83`, `stopReason=stop`) continues the text directly. It defines 14 phases labeled `0–13` (`V1`: 0–3, `V2`: 4–7, `V3`: 8–11, `V4`: 12–13).

**Improvements kept from `omp`:**

- Removed all 9 Windows relics (`pywinauto`, DXGI, UAC, dual-cursor claim, Windows `shutdown`).
- Fixed `PERSONAL_TIME` overlap (`13:00–14:50` before `14:50` prep).
- Dropped the `100 Hz` target.
- Added clean uninstall (preserving user data), config migration, update, and rollback.
- Deferred Cloud (`P12`) honestly as `Blocked`.

**Risky omissions/softenings restored in this roadmap:**

- `omp` put Voice before Core+Permissions. This roadmap puts `CORTEX + GUARDIAN` (`P1`) before Voice tool calls (`P2`).
- `omp` omitted all 12 Section 25 project record files, Git checkpoint rules, and the ban on global completion percentages.
- `omp` omitted all of Sections 26–27 (overnight rules, `MORNING_REPORT.md`, shutdown safety checklist).
- `omp` stripped accessibility, detailed `AT-01`–`AT-19` pass/fail clauses and negative tests, `DONE` criteria, and phase-to-AT mapping.
- `omp` omitted OpenUI security gates (`16 KiB`, no HTML/QML/JS, `widget_id`/`revision`/`reopen`, runtime-assets `Image`), `Do Not Disturb` voice mode, and the pronunciation dictionary. It also dropped approval invalidation/TTL, `AUTONOMY_MODE`, OS keyring, task envelope/9 states, secret exclusion from learned workflows, vidIQ cost caveat, AI-chat import/anti-scraping rules, download-size warnings, and `no LangGraph` / `no cloud database` / `no GSAP`.
