# JARVIS-OS Test Report

Snapshot date: `2026-12-27` (HEAD `7ba9deee`). Only executed checks are listed as passed. Historical reports in `.100x/` conflict with each other and are recorded as-is without rounding up.

Related records: [STATUS.md](STATUS.md), [KNOWN_ISSUES.md](KNOWN_ISSUES.md), and [SECURITY.md](SECURITY.md).

## 2026-12-28 — Full isolated deterministic suite (HEAD `33df4dcc` + integration work)

Command: `.venv/bin/python -m pytest -q --tb=line -rf` from `/home/gopi/JARVIS-OS`.

Result: **`3617 passed, 23 skipped, 175 subtests passed, 0 failed`** in ~111 s.
Tests are hermetic by default: `tests/conftest.py` isolates `JARVIS_PROACTIVE_ROOT` and removes `HYPRLAND_INSTANCE_SIGNATURE`, so the suite never reads owner routine state or dispatches actions to a live Hyprland/Omarchy session.

Fixes required to reach this baseline (all in-repo, no live service restarts):
- Imported `proactive_allowed` in `voice/daemon.py`; guarded uninitialized proactive DB in `voice/background.py`; removed the interruption gate from silent OS-alert memory injection.
- Made intermediate parent directories private in `widgets/store.py:_safe_dir`, closing a world-readable state directory bug.
- Registered `web_chat` in `control/tools.py` (`TOOL_SCHEMAS`, `Executor._tool_web_chat`, `describe`) and `harness/tool_tiers.py` (canonical live cap 51); gated `web_chat:send`/`ask` as tier-2 confirmation (`control/security.py`).
- Classified legacy `system_control_extension` category actions in `control/security.py:get_admin_tier`.
- Repaired stale fixtures in `tests/` (budget scope, config root, memory transcript authorization, power receipt generation, live deployment, composio API key, protocol framing), and restored broken `shell/Briefing.qml`/`shell/Widgets.qml` edits to the canonical HEAD versions.

Additional executed checks (read-only / isolated):
- `/usr/lib/qt6/bin/qmllint -I . shell/*.qml widgets/*.qml`: no syntax errors (Quickshell-specific import warnings only).
- `python -m department_agents.youtube_production create/report/plan` in isolated HOME: created episode, produced forecast and planned target date.
- `python -m connectors.companion --help` and `Executor._tool_web_chat(action='list')`: succeeded.
- `python -m voice.audition` reported `eSpeak NG is unavailable` without generating audio; audition samples remain ungenerated.

Automated isolation proves deterministic behavior only. Live desktop, physical audio, authenticated connectors, cloud host, soak and owner-acceptance gates from Section 24 remain separate.

## 2026-12-28 — First execution-safety candidate

Base `7ba9deee`, working-tree behavior fingerprint `42bd9f436301e0d97a2d646b89ab60b451e536771b888ba1af4edfca912be8ad`. The installed release was `20261227-7ba9deee`, not the candidate. No deployment or physical audio trial. The following supersedes the older contradictory results only for the cases exercised.

| Boundary | Test and observation |
|---|---|
| AT-07, AT-15, AT-16 | In isolated HOME/XDG directories, `bin/control workflow register`, `review`, `run`, `stop`, `resume`, `history` executed battery → uptime once. The battery result matched BAT0 in sysfs (34%, charging). Wrong digest, stopped state, pre-stop review after resume, and replay all failed. Stop does not terminate an already dispatched operation. |
| AT-02, AT-05 | Read-only installed voice status reported connected and listening. A separate candidate `ControlServer` with `SharedToolExecutor` and `UnifiedSkills` returned a verified battery reading, cached the same request, and rejected a changed target using that ID. No microphone capture or provider call was initiated by the trial. |
| AT-08 | Separate `bin/memory --json` processes stored, retrieved, corrected, inspected, exported, erased and purged an isolated project decision. Only the corrected decision appeared in export; after erase, search and export were empty. Database and export modes were 0600. |
| AT-14, AT-15 | The installed API agent returned transport health only. The candidate held and declined synthetic Gmail send and Calendar delete requests. No external account writes; authorized positive paths used test doubles. |
| AT-04, AT-10 | The native store rejected a stale reopen and a newer unsolicited update after dismissal; an explicit newer reopen succeeded. Qt rendered a live battery reading offscreen. The follow-up CLI with the unit's environment and simulated clock delivered nothing at 13:00, 14:50 or 14:59 IST, one notice at 15:00 and no duplicate at 15:10. Not a compositor or discipline acceptance trial. |

Focused Python run: 468 passed plus 38 subtests. After correcting transcript fixtures, 12 focused approval cases passed. `scripts/behavior_gate.py`: 311 passed, source unchanged. `scripts/evaluate_memory.py --strict`: all four fixture checks passed. Qt 6 offscreen `tests/widget_canvas/tst_widgets.qml`: 21 passed. Counts overlap; they are not a release percentage. Full hands-free, live authenticated connector, cloud, stability and distribution gates remain open.

## 1. Checks Executed on 2026-12-27

| Check | Scope / Command | Result | Duration / Exit |
|---|---|---|---|
| AST and internal imports | Non-test `*.py` across top-level packages | `0` syntax errors, `0` missing internal imports | Pass (read-only) |
| Isolated unit and contract tests | See exact command below | `72 passed, 5 subtests passed` | `1.08s`, `EXIT=0` |

Exact pytest command run in an isolated temp directory (no repo mutation, no live API or service calls):

```bash
TMP_AUDIT=$(mktemp -d)
PYTHONDONTWRITEBYTECODE=1 HOME="$TMP_AUDIT/home" XDG_CONFIG_HOME="$TMP_AUDIT/cfg" \
  XDG_DATA_HOME="$TMP_AUDIT/data" XDG_STATE_HOME="$TMP_AUDIT/state" \
  .venv/bin/python -m pytest -q -p no:cacheprovider --basetemp="$TMP_AUDIT/pt" \
  tests/test_config.py::test_default_config \
  tests/test_config.py::test_load_from_toml \
  tests/behavior/test_task_events.py \
  tests/test_connectors/test_google_connector.py \
  tests/test_connectors/test_github_connector.py \
  tests/test_control/test_execution_bus_controls.py
```

These tests do not cover voice, Quickshell UI, live connectors, privileged actions, or end-to-end flows.

## 2. Contradictory Historical `.100x/` Voice Reports

Three artifacts in `.100x/` disagree. Ordered by file modification time (`mtime`):

| Order | File | `mtime` (epoch / UTC) | Reported Outcome |
|---|---|---|---|
| 1 (oldest) | `.100x/voice-runtime-validation.md:40` | `1798376296` / `2026-12-27T12:58:16Z` | Claims `525` focused voice tests + `309` behavior tests passed. |
| 2 (middle) | `.100x/native-voice-behavior.json:3-6,527-561` | `1798376591` / `2026-12-27T13:03:11Z` | **`passed: false`**, `pytest_exit_code: 1`, `collected_tests: 309`. `RELIABILITY-RELEASE-1` failed; `VOICE-MUTE-1` passed. |
| 3 (newest) | `.100x/FINAL-VOICE-STATUS.md:17-34` (same claim in `COMPLETION-SUMMARY.md`, `VERIFICATION-COMPLETE.md`, `voice-core-finished.md`, `voice-core-completion.md`) | `1798376874` / `2026-12-27T13:07:54Z` | Claims `522` focused tests passed (`3` confirmation-transcript failures) + `308` behavior tests passed (`1` `echo.active` fixture failure). |

**The four disputed tests (must be re-run in an isolated temp env):**
1. `tests/behavior/test_reliability_release.py::test_persisted_handoff_interrupt_fence_and_receipt_bound_approval` (`RELIABILITY-RELEASE-1` failed in `native-voice-behavior.json`).
2. `tests/test_control/test_voice_control_boundary.py::test_confirmation_uses_transcript_and_original_receipt[False]`
3. `tests/test_control/test_voice_control_boundary.py::test_confirmation_uses_transcript_and_original_receipt[True]`
4. `tests/test_control/test_voice_control_boundary.py::test_audio_only_decision_uses_bound_control_confirmation`

On disk, `voice/daemon.py:3911` checks `if hasattr(echo, 'check_health') and echo.active and not await echo.check_health():`, which short-circuits safely for `SimpleNamespace(sync_microphone_mute=sync)` in `tests/test_microphone_mute_sync.py:97` (`VOICE-MUTE-1` passed in `native-voice-behavior.json`). The three confirmation failures trace to `voice/daemon.py:1582-1586` (`_confirmation_final()`), line `2596` (`_input_finished`), and lines `2987,3030`, where `test_voice_control_boundary.py` sends `SimpleNamespace(text=...)` without `finished`.

Note: None of these 309 or 525 voice tests were re-executed during this audit.

## 3. Verification Ledger and Historical Memory Eval

- **`verify/ledger.tsv` (3 lines, 2 data rows):**
  - `waived-voice-persona-py` (`waived`, commit `ea9974f8`, `voice/persona.py`).
  - `barge-in-default` (`holds`, commit `ea9974f8`, `voice/config.py`).
  - Zero ledger entries exist for CORTEX, MEMORY, VISION, CONTROL, DISCIPLINE, NEXUS, GUARDIAN, connectors, workflows, systemd, UI, or soak tests.
- **Historical memory eval:** `knowledge-base/PROJECT-LESSONS.md:289` notes a false-recall baseline failure on synthetic memory evaluation. `evaluate_memory.py` was not re-run.
- **Tier-4 static predictions (not executed):** `tests_e2e/test_tier4_acceptance.py` invokes checks that conflict with the current tree: `validate_agents_claude_sync` (L227; `AGENTS.md` diverges from `CLAUDE.md`), `validate_no_stray_root_files` (L228; `final.txt`, `final-status.txt`, `ponytail_done.txt` exist), and `validate_issue_inventory` / `validate_issue_inventory_traceability` (L247-248; `docs/ISSUE_INVENTORY.md` is missing).

## 4. Live Runtime Telemetry (2026-12-27, Read-Only)

| Signal | Measured Value | Source / Caveat |
|---|---|---|
| Live voice model | `gemini-3.8-live` (`voice=Aoede`), connected | `journalctl --user -u jarvis-voice --since 22:45:00` |
| `speech_to_audio_ms` (live, `n=5`) | `767`, `8503` (turn-6 stall), `7762` (turn-12 stall), `227`, `522` | Journal log; not p50/p95/p99 and not device drain |
| Historical pre-candidate close-to-provider-audio (`n=3`) | `112`, `271`, `539 ms` | `.100x/voice-runtime-baseline.md:12`; pre-candidate only |
| PipeWire AEC (PID `48278`) | Active (`links_verified=True`), nodes `jarvis_aec_8565c344{,_reference,_capture}` + `jarvis-microphone` | `journalctl` + `pw-cli ls Node` (supersedes stale `.100x` PID `563927` `AEC inactive`) |
| Default speaker sink | `HiFi__Speaker__sink`: `Volume: 1.00 [MUTED]` | `wpctl get-volume` |
| Default mic source | `HiFi__Mic1__source`: `[vol: 0.37]` | `wpctl status` |
| RAM (total `7.4 GiB`) | `4.0 GiB` used / `3.4 GiB` avail (t0); `3.9 GiB` / `3.6 GiB` (t1) | `free -h`; swap `14 GiB` (`11 MiB` used) |
| Daemon RSS / CPU | `jarvis-voice` `646 MiB` (peak `662k KiB`, `8–19%` spikes); `quickshell` `284 MiB` (`12.1%`, spikes `14–19%`); dual `omarchy-healer` `236 MiB`; `Hyprland` `158 MiB` (`10.5–12.3%` spikes) | `ps` / cgroup; excludes IDE and browser |
| Display | `eDP-1` `1920x1080@60.056Hz`, `scale: 1.5` (`1280x720` logical), modes `[60.06Hz, 40.04Hz]`, `reserved: [0, 32, 0, 0]` | `hyprctl monitors -j` |
| Layer stack | L0 bg, L2 top (`omarchy-bar`, `omarchy-dock`, `jarvis.widgets`, `omarchy-dynamic-island`, `jarvis.voice`), **L3 overlay empty** | `hyprctl layers` |
| Disk | `/` LUKS+btrfs `475G`: `98G` used, `377G` avail (`21%`); `/boot` `2.0G` (`1.6G` avail) | `df -hT` |

## 5. Not Verified

- Physical audio capture, playback, barge-in, double-talk, speaker echo, mic distance, and Telugu/Telglish/English recordings (0 owner auditions).
- GUI click-through, DPI changes, fullscreen overlay yielding, multi-monitor behavior (only one `60.056 Hz` panel attached), and idle-vs-active frame pacing.
- Wi-Fi throughput on `wlo1`, plus `vainfo`, `vulkaninfo`, `glxinfo`, and `crontab` (tools missing).
- Full 309-test behavior suite, full 525-test voice suite, `tests_e2e/` (invokes `install.sh`, 300s suite), `behavior_gate.py`, and `evaluate_memory.py`.
- Live external API quotas, billing/Tier 1 status, OAuth Testing-vs-Production status (`ai.google.dev`, Groq, NVIDIA NIM, vidIQ, YouTube), Google AI Pro/OCI eligibility, and live model checks beyond `gemini-3.8-live`.
- Secret/token file contents (`.env`, `credentials.env`, `google_tokens.json`, `~/keys .md`, `~/chatgpt-promo code.md`) and full git-history secret scan.
- `/dev/jarvis` kernel driver source (`CAP_SYS_ADMIN` enforcement).
- Deep line-by-line source audits of the 5 external reference repos (metadata/trees/licenses only; none cloned or built), `control/askpass_dialog.py`, `control/vision.py` handler authz, and `~/.local/share/jarvis-runtime/{needle,whistle}` contents.

## 6. 2026-12-29 — Control-feature verification checklist

`[x]` means the check was executed. A `FAIL` result remains ticked so the checklist records completion without hiding the issue.

- [x] Focused control and skills tests: `68 passed`.
- [x] Full regression: `.venv/bin/python -m pytest tests/ -q --ignore=tests_e2e` — `3,738 passed, 23 skipped, 172 subtests passed` — **PASS**.
- [x] Behavior gate: `.venv/bin/python scripts/behavior_gate.py --report /tmp/jarvis-final-behavior.json` — `311 passed` — **PASS**.
- [x] Memory evaluation: `.venv/bin/python scripts/evaluate_memory.py --report /tmp/jarvis-final-memory.json` — quality checks passed — **PASS**.
- [x] All E2E tiers: `.venv/bin/python -m pytest tests_e2e/ -q` — `178 passed, 1 skipped` — **PASS**.
- [x] Runtime preflight: `jarvis check`, `jarvis status`, `jarvis task list` — commands exited `0`; task provider list still reports no available provider and one blocked task — **PARTIAL**.
- [x] Silent pipeline: previous `jarvis send` returned dispatch-only and `jarvis say` had no approved provider route; this remains an external-provider gap.
- [x] Direct control reads and intent: volume read passed; `set volume to 65 percent` resolved.
- [x] Must-not-break volume check: output `65% → 70% → 65%`; both changes returned verified readback — **PASS**.
- [x] Capability catalog smoke: `282` total, `259` executable, `23` restricted, `0` missing dependencies.
- [ ] Physical microphone, speaker playback, barge-in, echo, and multilingual voice checks — not run.
- [ ] Destructive or irreversible controls: shutdown, reboot, package mutation, service mutation, workspace/window mutation, and Bluetooth mutation — intentionally not run.
- [x] Destructive-control dry-runs: shutdown/reboot were held for spoken confirmation; package install and workspace switch dry-ran; service restart was held; no mutation executed.
- [x] Qt/QML offscreen suites — `qmltestrunner` unavailable on this host — **SKIPPED**.
- [x] Reversible mute test: microphone muted/unmuted and output muted/unmuted, each with verified readback; both restored to unmuted — **PASS**.

Open code/test failures are resolved. Remaining gaps are physical microphone/playback/barge-in/multilingual checks, Qt/QML acceptance because `qmltestrunner` is unavailable, destructive host controls, and external planner/provider availability.
- [x] Reboot log diagnosis: previous boot records `omarchy-system shutdown`/systemd poweroff at 16:27; later voice confirmation turns log “Proceed with reboot” as AMBIGUOUS. Fixed explicit reboot/restart confirmation matching; no reboot executed during verification.
- [x] Session startup race: previous/current boot `jarvis-session.service` failed because `jarvis-shell.service` was not active at the first check. Added a bounded 10-second readiness retry and a startup-race regression test.
- [x] Confirmation/power/session regressions: NLU confirmation cases `89 passed, 72 deselected`; `tests/test_skills/test_system_power.py tests/test_cli_power.py` `23 passed`; session startup race test `1 passed`; `bash -n bin/jarvis-session` passed.
- [ ] Live installed release activation: `~/.local/share/jarvis-runtime/current` resolves to a separate release snapshot, not this checkout; repository-only fix is not deployed to that release.
