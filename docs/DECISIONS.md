# JARVIS-OS Decisions Log

- **Snapshot:** 2026-12-29, HEAD `8c60547d` (branch `starting-phase`, branched from `JARVIS-OS`)
- **Rule:** Record material choices, reversible assumptions, and open decisions requiring owner sign-off. Do not silently treat open decisions as resolved.

---

## 1. Material choices evidenced in repo and spec

| ID | Decision | Status | Evidence / Rationale |
|---|---|---|---|
| `D-01` | Run on Omarchy/Hyprland/Quickshell/PipeWire. Drop Windows composition and standalone ISO | Adopted | `docs/JARVIS-STACK-SETUP.md`, `docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md`, Spec Sec 22. Avoids competing compositor/shell. |
| `D-02` | Python stdlib + `asyncio` daemons with Unix-socket IPC, D-Bus, and systemd user units. No LangGraph or prototype FastAPI service | Adopted | `harness/state_graph.py` replaces LangGraph; the isolated Ada web prototype has been retired. |
| `D-03` | Local-first SQLite memory + packed cosine vectors + lexical fallback + Obsidian mirror (`~/JARVIS-OMA-Vault`) | Adopted | `memory/{continuous,vector_store,hybrid,obsidian}.py`. Avoids extra DB daemon on `7.4 GiB` RAM. |
| `D-04` | Native real-time voice (`gemini-3.8-live`, `Aoede`) replaces local-TTS-first assumption | Spec Baseline (audition pending) | Spec Sec 02 `L50`. Live PID `48278` connects to `gemini-3.8-live`. Permanent voice still requires owner audition. |
| `D-05` | Use [BUADive](https://github.com/AliSharjeell/BUADive) (`MIT`, native Linux/Wayland/Hyprland) as the lightweight computer-use reference instead of NVIDIA NOCA and OpenSky. Keep the previously excluded `AGPL-3.0`/Windows-only references out of the runtime. | Adopted | BUADive uses `hyprctl`, `grim`, Wayland virtual input protocols, and AT-SPI — matching Omarchy directly without a separate X11 controller. NOCA and OpenSky are superseded. See [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md). |
| `D-06` | Retire the unintegrated Ada web prototype and its bundled Three.js renderer | Adopted | It was not part of the live Quickshell shell, and its browser/CAD/printing stack duplicated the native desktop surface. |
| `D-07` | Put Core+Permissions (`P1`) ahead of Voice tool calls (`P2`) in the reconciled roadmap | Proposed baseline | Differs from `omp` Voice-first order so we fix P0 ungated Google tools, fail-open tier, and DAG self-signing before expanding autonomy. |
| `D-08` | Preserve historical setup context, but keep active implementation and setup claims synchronized with the repository | Adopted | Historical host snapshots remain dated; references to retired code and current paths are maintained. |
| `D-10` | Remove retired standalone GUI prototypes and unused runtime components | Adopted | Removed the Ada web/CAD prototype and duplicate `integrations/openui-gui` demo bundle; production OpenUI remains in `widgets/` and `shell/`. Also removed NOCA after native Hyprland migration, the unwired Fish Audio client, and two unreferenced WAV cues. Keep `/dev/jarvis` policy helpers and active voice assets intact. |

---

## 2. Canonical record location

**Decision (`D-09`):** Place all 12 Section 25 project records in `docs/` rather than the repository root.

**Why:**

1. Spec Section 25 (`L604-615`) names the 12 files without specifying a directory.
2. `tests_e2e/test_tier4_acceptance.py:228` enforces `validate_no_stray_root_files`. Adding 12 Markdown files at repo root would add clutter and risk validator failures.
3. Existing docs (`docs/JARVIS-STACK-SETUP.md`, `docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md`) already live under `docs/`.

Owner confirmation is bundled into Spec v1.1 Errata (below).

---

## 3. Recorded reversible assumptions

| ID | Assumption | Revisit Trigger |
|---|---|---|
| `A-01` | `OWNER_TIMEZONE` stays `Asia/Kolkata` (matches OS `timedatectl`, IST `+0530`). | Owner relocates or changes timezone. |
| `A-02` | `PERSONAL_TIME` shifts to `13:00-14:50` so `WORK_PREPARATION_TIME` (`14:50`) no longer fires inside personal time. | Owner confirms preferred window (`O-06`). |
| `A-03` | Live runtime should switch from dev-repo symlinks (`~/.local/share/jarvis-runtime/{current,venv}`) to immutable release snapshots (`releases/`). | Owner prefers live-edit symlink workflow during dev. |
| `A-04` | Existing `~/.config/jarvis-voice/config.toml` and `config/config.toml.example` schema mismatch is fixed to match `voice/config.py`, not vice versa. | Installer or external tool requires `[agent]/[audio]/[vad]` keys. |
| `A-05` | `verify/ledger.tsv` continues tracking verified claims. `docs/TEST_REPORT.md` summarizes executed evidence. | Owner mandates a single consolidated ledger format. |
| `A-06` | `docs/ISSUE_INVENTORY.md` now exists on disk and is indexed in `docs/README.md`; reconcile its contents with `docs/KNOWN_ISSUES.md` and keep Tier-4 validator aligned. | Next Tier-4 validator or doc audit run. |

---

## 4. Open owner decisions (pending explicit sign-off)

None of the 6 groups below may be assumed resolved. Foundational bug fixes and Phase 1 safety primitives (`control/execution_policy.py`, `shell/ExecutionAirlock.qml`) have started on branch `starting-phase`, but policy-sensitive behavior governed by `O-01`–`O-06` stays open until signed off by the owner.

### `O-01`: Execution profile and auto-shutdown

- Default `EXECUTION_PROFILE`: `Interactive` or `Overnight`?
- Is `SHUTDOWN_AFTER_OVERNIGHT` per-run opt-in (`L90`) or standing authorization (`L674`)?
- Confirm replacing Windows `shutdown /s /t 60 /c "..."` (`L676`) with Linux `shutdown -h +1 "..."` (cancellable via `shutdown -c`).
- Clarify boundary between overnight `project-scoped` installs/restarts/packaging (`L629`) and forbidden `unapproved privileged system changes` (`L633`).

### `O-02`: Strict `INR 0` cap, privacy, and multi-key rotation

- Enforce a hard stop on all paid billing/credits (including Google AI Pro `$10/mo` cloud credits if claiming requires linking a billing card)?
- Accept that Gemini free tier allows Google to use inputs/outputs to improve models, or block private mail and screen audio from free-tier Gemini calls?
- Stop multi-key rotation (`GEMINI_API_KEY_1..3`, `NVIDIA_NIM_API_KEY_1..5`) to avoid free-tier ToS suspension risk?
- Note: `NVIDIA_NIM_API_KEY_2..5` are empty (`len=0`). Confirm cleanup and `GOOGLE_API_KEY` vs `GEMINI_API_KEY` precedence.

### `O-03`: Voice stack, latency SLA, and offline TTS

- Keep `gemini-3.8-live` (`Aoede`) as `PRIMARY` after owner auditions real English, Telugu, and Telglish recordings?
- Resolve offline TTS: `voice/offline_speech.py:11-13` (`OfflineSpeech.synthesize`) still returns `b""` (`"disabled per user policy"` — the recent fix only hardened JSON parsing in `result_text()`), whereas Spec Sec 02/13 requires local fallback speech (`piper`, `espeak-ng`, or `kokoro`).
- Reconcile latency targets: Spec Sec 14 (`0.5–1.5 s` first audio, `100–200 ms` cancel, `1–3 s` context-aware) vs `omp` / `contracts/native-voice-core.yaml:60-62` (`p50 <=800 ms`, `p95 <=1,200 ms`, confirmed stop `p95 <=100 ms`, speech onset `p95 <=300 ms`).
- Approve or revise `voice/config.py` barge-in thresholds (`0.018`/`0.40` vs `config.toml.example` `0.004`/`0.45`).

### `O-04`: UI, OpenUI, display, and RAM budget scope

- Active Omarchy theme (`colors.toml`) vs fixed Spec Sec 16 palette? Clarify `/dev/jarvis` ioctl scope.
- OpenUI trigger rule: explicit `"show me"` only (`L391`) vs auto-cards for briefings and `AT-04` (`L564`)?
- External image rule: keep runtime-assets-only (`L393`) or approve a bounded fetch/cache/SSRF pipeline for sourced portraits and product images? May the 14-node `view_schema` catalog expand for `Image`-in-`Stack`, maps, timelines, and charts?
- Confirm single `60.056 Hz` panel (`eDP-1`, `1280x720` logical) — drop `100 Hz` (`L487`) and flag `AT-03` multi-monitor unverified?
- Move `jarvis.voice` from Layer 2 (`top`) to Layer 3 (`overlay`)?
- RAM budget `<500 MB` idle: shell-only (`quickshell` currently `284 MiB`, fits) or shell + `jarvis-voice` (`284 + 646 MiB = 930 MiB`, impossible without major shrink)? Also decide whether to defer heavy local models (`ollama`, `llama.cpp`, Chatterbox, CosyVoice).

### `O-05`: Cloud database and remote access (`AT-13`)

- Keep `no cloud database` (Sec 22 `L508`) and hold `AT-13` honestly as `Blocked`?
- Or approve a `INR 0` free-tier tradeoff:
  - **OCI Always Free:** 2 OCPUs / 12 GB ARM VPS, requires CC verification and regional capacity.
  - **Cloudflare Workers:** 100k req/day, 5 crons, `10 ms` CPU cap (too small for Python/heavy parsing).
  - **GitHub Actions:** 2,000 min/mo private, `10–60+ min` cron delay (unreliable for `14:50`/`15:00` IST).
- If approved, specify which data may leave the laptop and mobile PWA auth/transport.

### `O-06`: Autonomy, discipline, and connector scopes

- Define action-class mapping for `Observer`, `Balanced`, and `Autonomous`, plus approval TTL/invalidation hash rules (Spec Sec 20).
- Default `DISCIPLINE_MODE`, allowed reversible interventions, `13:00–14:50` personal window, and editable `UPLOAD_CADENCE_DAYS` (initially `3`).
- Connector scopes: narrow `https://mail.google.com/` to read/draft-only? Approve OAuth scopes for YouTube Data + Reporting API (bulk CTR jobs), Sheets/Drive writes, GitHub writes, and vidIQ MCP (`150` free credits/mo, no REST API).
- Confirm AI-chat continuity method for Gemini/NVIDIA/others (manual export/import only vs API vs narrowly scoped extension).
- Confirm `Spec v1.1 Errata` in [PROJECT_SPEC.md](PROJECT_SPEC.md#spec-errata-pending-owner-sign-off), canonical `docs/` record layout (`D-09`), and P0–P11 build order (`D-07`).
