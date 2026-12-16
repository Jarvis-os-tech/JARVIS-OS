# JARVIS OS — source and live CLI audit, 2026-12-13

## Repair status — 2026-12-13

**Phase 1 foundation gate passed on the live CLI.** The earlier audio timeout was no longer present when checked in the voice session running since 14:40 IST. `jarvis-voice status --check` verified the microphone, and `jarvis control framework execute audio.streams` found `jarvis-microphone`. Across live samples, accepted speech turns rose from 7 to 14 and provider audio from 374,402 to 1,369,926 bytes. JARVIS reported both listening and speaking. No further restart or settings change was needed. These observations do not identify the earlier stall's cause or prove speaker audibility.

`jarvis task validate /dev/stdin` admitted a user metadata read without executing it and rejected malformed JSON, administrative scope and terminal execution. The protected-kernel removal preview was refused; both installed kernels were listed. The safe-copy restoration is recorded in `knowledge-base/PROJECT-LESSONS.md` under “Phase 1: use installed package facts and separate admission from execution.” This gate does not certify deployment or the ISO.

| Audit items | Checkout changes | Live CLI evidence and limits |
|---|---|---|
| 1–2 | Read-only doctor, visible audio probe failures and service command errors | `jarvis status` showed both services active and enabled. `jarvis doctor --check-only --json` passed 10 checks, with no temporary or persistent issues and no repairs. |
| 3–4 | Composio stops fallback at submission. LinkedIn holds unconfirmed drafts. One presenter displays the original pairing PNG; an older timeout cannot dismiss a replacement. | Connector help loaded. Invalid pairing session rejected with exit 2. No provider submission or credential-bearing QR scan. |
| 5–6 | API tools have one department owner. Configured orchestrators can supply policy; writes, learning and proposals remain denied by default. Power aliases share the daemon's approval receipt. | `jarvis control list` exposed 60 tools. `jarvis power status` found no pending action; confirm without one exited 1, `-y` exited 2. No grants, power action or daemon deployment. |
| 7–8 | Desktop check and palette use the widget controller. Launch supervision and ISO staging share one shell entry and locker. | Checkout `bin/jarvis-de --check` initially returned 255; after repair both it and `jarvis widgets status` returned `ok` and `visible`. Missing live authority was rejected. No new desktop session or ISO boot. |
| 9–10 | YouTube rejects malformed result envelopes. Framework discovery rebuilds each scan and authorizes the selected tool. | Framework CLI listed 89 tools, returned two kernels, and rejected an unknown schema. Separate CLI processes do not prove same-instance rediscovery. No live YouTube query. |
| 11 | Removed the byte-identical `0-jarvis-void.png` and approved caches. | Kept `0-jarvis-arc.png`, recovery trees and public API candidates. No evidence authorizes deleting the latter. |

The findings below describe the **pre-repair snapshot**. The checkout has not replaced the running daemon or installed DE package.

**What this repo does:** JARVIS connects a voice daemon, desktop controls, memory, department agents and a Quickshell desktop for one Linux user. A working checkout CLI, a running installed service and a usable packaged desktop are three different things. This audit assumes one interactive desktop session with several background services, not a multi-tenant server.

## Reading the evidence

This is the **before-repair baseline**. Lines refer to that snapshot. Live means the named path answered, not that every feature in that directory worked. Wired means a production caller or launcher exists. Unwired means no production caller found for that path; shadowed means an earlier branch takes the call. A helper need not have its own entry point. A conditional defect is based on source, not an assertion that it happened on this machine.

- The workspace CLI reported **production** for the managed voice service. It runs from `~/.local/share/jarvis-runtime/current`, not directly from the checkout. `scripts/install.sh:33–51` copies a fresh runtime; editing a source file does not update the running daemon.
- `jarvis status` showed voice and monitor active and enabled. `jarvis-voice status --json` showed standby, disconnected, not listening, with microphone state unknown. Standby is not proof of a fault or a successful conversation. `voice/microphone.py:51–76` checks the actual tagged stream, not the system default.
- `jarvis doctor --check-only --json`: 10 dependency checks, no listed issues and zero repairs. The text report nevertheless claimed repairs, unmuted audio and flushed databases. This is not end-to-end readiness.
- `jarvis control list`: 60 tools. `jarvis control framework list`: 89 framework entries. The managed daemon reported 330 tools. These are different registries, not counts to add or subtract. A manifest or registration is not execution proof.
- Static inventory: 28 visible project directories excluding bytecode cache; 401 unique non-test Python sources parsed, 40 file aliases in the selected inventory. Of 78 Python files without an inbound static import, many are entry points, subprocesses, plugin modules or compatibility exports. **No entire directory is proven dead.**

## Folder map

| Folder | Classification | Evidence and boundary |
|---|---|---|
| `bin/` | Live; failures masked | `cli` dispatches status, control, widgets, memory, mode and task. See 1–2. |
| `config/` | Input, not executable | `scripts/install.sh` reads the config example and parsing dependencies. Settings are not proof the associated feature is enabled. |
| `connectors/` | Wired; conditional failure | Composio adapter and department integrations. SDK fallback and MCP status defects, see 3. No provider writes attempted. |
| `contracts/` | Shared definitions | Consumed by `control/` and `filesystem/`. Schemas and request types need no daemon. |
| `control/` | Live; mixed | `system_query` returned local time, `hypr_query` returned three workspaces. `jarvis bridge status` returned network, Bluetooth and USB state. Several alternate helpers lack consumers. |
| `department_agents/` | Wired; one shadowed route | `skills/domains/{linkedin,workspace,youtube_production,orchestration}.py` and `memory/bridge.py:177–185` reach the six departments. API skill routing is not specialist orchestration; see 5. |
| `display_server/` | Launch configuration | `bin/de:71` selects `hypr/jarvis-desktop.lua`, not `minimal.lua`. Packaged entry gaps in 7. |
| `docs/` | Reference | Roadmaps and past live reports are not current status. |
| `filesystem/` | Wired library | Consumed by control, skills, voice and `task_runner.py`. No file edits through JARVIS attempted. |
| `harness/` | Wired; validation live | `jarvis task validate /dev/stdin` accepted one read-only step and returned `executed: false`. No autonomous worker execution inferred. |
| `jarvis_framework/` | Live; repeat-discovery risk | Control bridge listed and executed framework tools; see 10. |
| `jarvis_plugins/` | Live dynamic loading | `packages.kernels` returned two installed kernel packages; `packages.info` resolved the JARVIS kernel. Plugin decorators are reached through discovery, not ordinary imports. |
| `kernel/` | Wired infrastructure | IPC, policy, configuration and desktop observers serve many callers. Package metadata does not establish `/dev/jarvis` device behavior. |
| `knowledge-base/` | Engineering reference | Project lessons and decisions; not a runtime memory store. |
| `learning/` | Wired plus standalone | Harness, kernel and skills consume learning components. `os_ingestion.py:176` is a standalone entry, not proof of automatic ingestion. |
| `memory/` | Live, isolated storage | `jarvis memory --json stats` initialized and reported an empty isolated repository-local store. Existing personal history, recall quality and vault sync not assessed. |
| `mobile/` | Wired; conflicting presenters | Desktop pairing path calls the QR generator and presents a second payload; see 4. |
| `packaging/` | Build and deployment inputs | Desktop package, VM and voice ISO are distinct paths; see 7–8. No build or boot attempted. |
| `scripts/` | Mixed entry points | Mode and power status answered. Pair and connect help loaded only. Installer, release, evaluations and migration tools are not always-on components. |
| `shell/` | Wired; variant-dependent | `shell.qml` → `shell/Desktop.qml` → `HudPreview.qml` → `WidgetCanvas.qml`. Island, Orbit and Vision PiP have plugin entry points; ADA is staged separately. Live widget IPC does not identify every rendered panel. |
| `skill_manifests/` | Declarative, wired | 37 manifests consumed by `skills/skills.py:472–483,668–719`. Registration validates adapter names, not department ownership. |
| `skills/` | Wired; partial | Shared validation, adapter dispatch and domain handlers. API branch shadowed and power CLI incompatible with receipt contract; see 5–6. |
| `systemd/` | Live subset | Voice and monitor active and enabled. Alias links are not empty implementations. Other services not all independently exercised. |
| `tests/`, `tests_e2e/` | Non-runtime | Reference evidence only. No test files created or executed. |
| `voice/` | Status IPC live | Daemon replied in standby. No wake, listening, microphone change, model turn or audible response attempted. |
| `widgets/` | Live IPC; some unwired helpers | `jarvis widgets status` returned `ok: true`. Backend routes shell calls at `backend.py:407–458`; inspector and preview protocol are distinct paths. |
| `youtube_brain/` | Wired; conditional failure | `skill_manifests/yt-brain.json` → `domain.py` → `client.py`, with bus and SQLite paths; see 9. |

Root launchers and aliases: `agent.py`, `run.sh`, `agent_orchestrator.py`, `task_runner.py`, `sitecustomize.py` and `shell.qml` have entry or compatibility roles. `scripts/jarvis_*.py` aliases resolve to the shorter implementation names. `control/parsing_worker.py`, `skills/overlay_client.py`, `voice/needle_worker.py`, `voice/whistle_worker.py` and `harness/_hermes_gateway_worker.py` have subprocess callers. These are not evidence of a standalone task-worker service.

Hidden/support directories: `.github/workflows` contains CI and self-heal automation; `.git` is repository metadata. `.venv`, `.ci-python`, `.ci-venv312`, `.ci-venv313`, `.ci-uv-cache`, `.mypy_cache`, `.pytest_cache`, `.ruff_cache` and `__pycache__` support local tooling. `.ci-verify`, `.p0-check.*`, `.review-orchestration.*` and `.v-*` are separate local work areas, not product modules. Preserve checkpoints; no cleanup inferred from names.

## Repair order

### Must fix

1. **Doctor can change the running desktop without an explicit repair request.** `control/__main__.py:43–48`, `control/diagnostics.py:719–744,850–891,899`. Default repair can unmute inputs, restart services, change permissions and vacuum databases. Its clean text report claims actions even in check-only mode. Make repairs explicit, reject contradictory flags, report only what was checked. Never delete advisory locks on age: `scripts/mode.py:154–159` holds a file lock; `control/diagnostics.py:148–185` treats age as abandonment. Otherwise troubleshooting can change privacy settings or break mutual exclusion.
2. **Service failures look successful.** `bin/cli:71–134` ignores failed service commands. With the real CLI pointed at an unavailable session runtime and bus, both units appeared inactive/disabled and the command exited 0. Distinguish unknown from inactive and propagate failures. Otherwise operators and automation trust a fabricated state.
3. **External effects can be replayed.** `connectors/composio.py:826–839,994–1028` can retry via MCP after SDK submission throws, even when the provider completed the write. Stop fallback once submission starts and require reconciliation. `:356–383,979–991` also needs to distinguish MCP tool errors and failed status probes from success or confirmed disconnection. Otherwise a message could be duplicated or a failed operation reported complete.
4. **Pairing has two payload owners.** `scripts/pair.py:137–140,207–220` presents the session-bearing payload. `mobile/mobile_pairing.py:23–51` then presents the same widget ID with a different payload lacking `pair_session` or just the session string. Use one private presenter with an acknowledged receipt. Otherwise the displayed QR may not complete the intended session.

### Should fix

5. **API department routing is shadowed.** The CLI department owns all five `api_anything_*` names (`department_agents/cli_agent/agents.py:27–41`) and returns first (`skills/skills.py:1039–1045`). The API wrapper also defaults to plain dispatch (`department_agents/api_agent/orchestrator.py:445–470`). Assign one owner and bind a real orchestrator without bypassing validation. Otherwise direct connector execution can be mistaken for multi-agent work.
6. **CLI power approval cannot complete.** `scripts/power.py:48–67,77–91` supplies a boolean or no receipt. `skills/system_power.py:138–143,168–177` rejects both. Approval state is local to one process. Use the existing trusted receipt owner; never treat `-y` as a receipt. Otherwise the advertised path remains unusable. No power operation was triggered.
7. **Desktop launch and palette differ by mode.** `bin/de:10,45–81` creates intent only for a new session, but `bin/live-setup:35–44` requires it for attachment. The packaged compositor config omits the preview palette shortcut; `SessionBar.qml` is registered but not instantiated. Give attachment a supervised lifecycle and bind the packaged palette command. Otherwise an existing-session launch may abort or users may have no local palette entry.
8. **ISO shell routing and lock assets disagree.** `packaging/iso/voice/setup.py:196` opens `Desktop.qml`; `widgets/backend.py:368–437` expects a recognized shell entry and authority. `packaging/iso/voice/stage:5–12` omits the launcher and lock configuration targeted by `shell/HudPreview.qml:566–571`. Use a single supervised entry and stage locker dependencies together. Otherwise widgets can go to another shell and locking can fail.
9. **YouTube Brain can report an error as zero results.** `youtube_brain/client.py:79–83,197–201` defaults missing collections to empty, even for an error-only bus response. Validate the result shape and propagate errors so a failed index is distinguishable from a legitimate empty search.
10. **Plugin discovery is not repeatable.** `jarvis_framework/dispatcher.py:37–66` clears the registry but skips modules already loaded on the instance. Make discovery ownership and registry lifetime agree. Otherwise a second discovery can lose tools even though a fresh CLI process lists them.

### Nice to have

11. **Decide ownership of unused alternatives before deletion.** No production calls found to `control/package_manager.py:7` (active path: `control/privileged.py:183`), `control/admin_execution.py:24`, `control/admin_verification.py:30`, `widgets/inspector_launcher.py:9` or `widgets/protocol.py:51–114`. Treat these as candidates, not proof of unused public APIs. Check external clients and intended contracts before removing or exposing them. In particular, do not wire an alternate privileged path just to increase usage.

Abstract methods in `memory/store.py`, typing protocols in `skills/domains/memory.py`, framework base classes and re-export modules are not equivalent to unimplemented features. A `pass` or a missing import edge is not a deletion criterion.

**Verdict:** The core CLI, desktop IPC and package discovery work on the sampled paths. Repair trust in diagnostics and service results first, then external-action safety and ownership, before expanding multi-agent execution. No broad deletion is justified.

**Not checked:** Production data, private payloads, third-party writes, host repairs, service restarts, privileged changes, UI rendering, ISO/VM boot and continuous voice operation. Verification rule: real JARVIS CLI only; inspect output and exit code, fix, repeat. No test files, suites or synthetic harnesses.
