# Project lessons

## 2026-11-04 — Keep memory layers and vault organization distinct from inferred knowledge

Outcome: installed a six-layer memory manager, typed user memories, scoped recall/replacement/forgetting, dated event and procedure records, and a separate organized Obsidian vault. Preserved 2,530 conversation messages and 334 historical agent notes. Removed 2,184 generated topic notes from the active vault by replacing the legacy export with six numbered sections; a repeat sync created no changes and all managed links resolved. Previous vault folders and generated clutter were moved to Trash, with database/configuration backups retained.

Lesson: conversation history, user instructions, current facts, procedures and shared-agent proposals need separate authority and lifecycle rules. Do not fabricate personal facts to fill empty folders or claim user-described procedures are verified. Keep ephemeral working context out of the vault. Fix the exporter as well as the files so cleanup persists. Preserve a deliberately stopped voice service during an offline-certified release update.

Sources: `docs/organized-memory-system.md`, `jarvis_memory/manager.py`, `jarvis_memory/categories.py`, `jarvis_memory/vault_layout.py`, `tests/test_memory/test_organized_memory.py`. Installed checks: 172 memory tests plus 81 subtests and 167 required behavior checks. Voice endpoint/microphone acceptance remains unclaimed while the service is stopped.

## 2026-11-04 — Evaluate memory ranking without confusing fixtures with model quality

Outcome: built an isolated synthetic evaluation of lexical, vector, weighted and RRF retrieval with 16 query probes and nine passing lifecycle checks. Fixed-vector hybrid and RRF rankings tied; project-scoped entries could enter general recall, and no-answer probes returned topical passages. Read-only runtime status showed lexical retrieval active, semantic embeddings disabled, structured capture enabled and model extraction stopped. No live memories, retrieval configuration or UI were changed.

Lesson: evaluate answerable recall, forbidden-state leakage and answerability separately. A nonempty related passage is not evidence of an answer. Report fixed-vector experiments as ranking/integration probes, not embedding-model accuracy. Freeze a compatible baseline that records existing failures and detects new regressions; do not promote RRF merely because it is fashionable.

Sources: `docs/memory-quality-evaluation.md`, `jarvis_memory/evaluation.py`, `tests/fixtures/memory_quality/cases.json`, `JARVIS OS DOCS/MEMORY-QUALITY-EVIDENCE-2026-11-04.json`, `JARVIS OS DOCS/MEMORY-QUALITY-RUNTIME-STATUS-2026-11-04.json`.

## 2026-11-04 — Keep provider failures visible but silent

Outcome: journal correlation showed that the apparent second voice during Gemini failures was JARVIS's cached `reply_unavailable.pcm` fallback, not the system healer. Seven fallback clips were queued between 08:59:41 and 09:02:42 while the live session repeatedly failed its opening handshake. The shared reply-notice gate now suppresses both waiting and unavailable recordings while retaining `last_error`, status and journal evidence. Forty focused voice checks passed, and the restarted service reconnected to Gemini with microphone input available.

Lesson: failure reporting should not introduce a second voice that can overlap a recovering live provider. Keep transport failures observable in the UI and logs; reserve speech for the authoritative conversational response.

Sources: `voice_layer/daemon.py`, `tests/test_reply_guard.py`, user journal for `jarvis-voice.service` on 2026-11-04 08:59–09:09 IST.

## 2026-11-04 — Verify floating task cards through the compositor

Outcome: deployed the task-event release after 148 installed-environment checks. The shell required a restart to load the changed plugin after rescans kept serving its prior handler. A live temporary-file task produced a verified completed card, and the compositor reported visible floating widget layers. The test card and file were removed; the voice connection and previous system microphone mute were verified.

Lesson: a hidden main canvas does not mean floating cards are absent. Check the actual presentation surface, and wait for the replacement audio source before restoring its mute setting after a voice restart.

Sources: `scripts/prepare_task_events_release.py`, `scripts/deploy_task_events_release.py`, `JARVIS OS DOCS/TASK-EVENTS-DEPLOYMENT-2026-11-04.json`, `JARVIS OS DOCS/TASK-EVENTS-LIVE-CHECK-2026-11-04.json`.

## 2026-11-03 — Verify convergence reports against authoritative source paths

Outcome: review of the supplied dual-codebase report found current-source mismatches: the active JARVIS OS checkout already has the Island UI and PipeWire WebRTC AEC; OMA's native WebRTC wrapper enables gain while explicitly disabling AEC; current memory fusion uses a weighted blend; model-backed fact extraction already exists.

Lesson: before planning a package import or framework replacement, inspect the current entry point, implementation and configuration path. Track source presence, configured use, tested behavior and installed readiness separately. Compare improvements on the same held-out task set.

Sources: `ui/omarchy-jarvis-island/Island.qml`, `bin/jarvis-voice`, `voice_layer/echo.py`, `jarvis_memory/hybrid.py`, `jarvis_memory/extractor.py`, `jarvis_memory/bridge.py`; `/home/g0pi/Projects/JARVIS-OMA/audio/plugins/native/webrtc_gain.cpp`; [analysis](../JARVIS%20OS%20DOCS/INSTAGRAM-CAPABILITY-SYNTHESIS-2026-11-03.md).

Capture note: the requested `capture-learning` skill was not found in the available skill catalog or searched project paths. This dated, sourced entry records the outcome directly; no runtime learning rules were activated.

## 2026-11-03 — Select upstream mechanisms against existing capabilities

Outcome: the OpenVoiceOS/Huw Prosser review selected standalone number/date parsing and Fury's separated UI/tool/transcript, interruption and session concepts. Existing Vosk and Spotify connector references mean those upstream wrappers need a specific demonstrated gap. The old OVOS Piper plugin redirects to a successor; jarvis-mlx declares itself outdated and Apple-specific. Fury and Spotify CLI root listings did not establish a reuse license.

Lesson: check the current upstream README, dependency overlap, platform fit and licensing before importing an appealing assistant stack. Preserve source links and distinguish interface concepts from code approved for reuse.

Sources: [selection record](../JARVIS%20OS%20DOCS/SELECTIVE-UPSTREAM-REUSE-2026-11-03.md), [Piper migration](https://github.com/OpenVoiceOS/ovos-tts-plugin-piper), [Fury sessions](https://github.com/huwprosser/fury-sdk/blob/main/docs/sessions.md), [jarvis-mlx](https://github.com/huwprosser/jarvis-mlx).

## 2026-11-03 — Verify interfaces and dependency declarations after collection

Outcome: screened 431 repository entries and collected 12 licensed OVOS references. Static inspection found that the CueLight wrapper imports an EOT template absent from the collected plugin-manager source despite apparently sufficient version constraints. The date parser imports additional OVOS/calendar dependencies. The corrections plugin catches timeout exceptions without passing a timeout to its substitution call.

Lesson: a compatible-looking version number, standalone README description, or mocked timeout test is insufficient evidence for production adoption. Check actual imported symbols, dynamic dependency files and where execution is bounded. Keep experiments out of the live voice path until their specific contracts are demonstrated.

Source: [collection review and pinned evidence](../JARVIS%20OS%20DOCS/upstream-sources/2026-11-03/README.md). Verification checked source integrity and syntax only; no upstream runtime was installed or tested.

## 2026-11-03 — Preserve multimodal input when adding optional widgets

Outcome: restored the original JARVIS attachment bar after an optional text-only canvas field had taken over its adapter. Fixed close cleanup, missing voice-vision imports and missing-input error reporting; retained the prior installed release. Focused tests passed and the original 600 × 50 input window was verified through the running service. A user-approved screen-vision check produced fresh frames and restored off mode.

Lesson: an optional UI extension must preserve the existing entry point's capabilities, including attachments and cleanup. Test both the preferred and fallback paths, and distinguish local preview capture from cloud interpretation. Preserve standby/mute settings during deployment. Verify hardware through a host-visible channel; restricted `/dev` visibility is not proof that a webcam is absent.

Source: [repair and verification record](../JARVIS%20OS%20DOCS/INPUT-BAR-AND-VISION-REPAIR-2026-11-03.md), `skills/skills.py`, `voice_layer/daemon.py`, `voice_layer/ipc.py`, `tests/test_widget_canvas.py`, `tests/test_vision_runtime.py`.

## 2026-11-03 — Make behavior certification stricter than ordinary test success

Outcome: built eight named behavior contracts with 49 passing checks, required in CI and standard source-release builds. Seeded failures, skips, expected failures, missing cases and cleanup errors were rejected. The attachment contracts exposed binary audio being decoded as text; the source now forwards audio bytes with their media type. Twenty broader release checks also passed, with overlap in rollback coverage.

Lesson: a zero test-runner exit code alone is insufficient evidence that all required behaviors ran. Require complete per-case execution, fresh result evidence and a source fingerprint. Keep deterministic contracts separate from live device/provider acceptance, and state which release paths actually enforce the gate.

Sources: `scripts/behavior_gate.py`, `tests/behavior/contracts.json`, `tests/behavior/test_gate_enforcement.py`, `tests/behavior/test_multimodal_contracts.py`; [implementation and evidence](../JARVIS%20OS%20DOCS/BEHAVIOR-REGRESSION-GATE-2026-11-03.md). No live runtime release was changed during this outcome.

## 2026-11-03 — Treat parser output as evidence that needs domain validation

Outcome: integrated OVOS number/date spans into a bounded English pilot. Experiments found that number spans omit a spoken minus sign, date parsing guesses bare AM/PM, and relative-hour arithmetic can count wall time across DST. JARVIS now preserves signed source evidence, rejects ambiguous numeric controls and conflicting model arguments, flags unclear dates/zones, and resolves explicit durations as elapsed time. Temporal parsing runs in a cancellable process outside the audio loop.

Lesson: validate the entire typed phrase and its domain bounds, not just the first numeric result. Keep original transcript offsets, protect quoted/code/path data, require explicit timezone anchors, and measure cold imports before placing a parser on a voice path. A parsed scheduling candidate is not an executed task or universal scheduling authorization.

Sources: `jarvis_control/command_values.py`, `jarvis_control/parsing_service.py`, `voice_layer/local_speech.py`, `tests/behavior/test_command_parsing.py`; [implementation and saved evidence](../JARVIS%20OS%20DOCS/VOICE-COMMAND-PARSING-2026-11-03.md). Focused checks: 170 passed plus 12 subtests; expanded behavior gate: 125 passed. Source/dev environment changed; installed voice release was not deployed.

## 2026-11-03 — Certify the actual installed layout before activation

Outcome: after explicit deployment authorization, staged parsing over the existing `jarvis_voice` runtime, installed 28 additional dependency packages without upgrades, and passed 125 behavior checks under the installed Python 3.13 environment. The first candidate correctly failed for a missing test helper. The corrected candidate was activated atomically; three read-only running-service parser checks passed and standby/mute/vision settings were preserved.

Lesson: checkout tests and installed-runtime certification are distinct evidence. Preserve the installed package layout and unrelated release content, include test support needed for certification, and retain an expected-parent rollback target. State that additive shared dependencies remain after code rollback.

Source: `scripts/prepare_parsing_release.py`; [deployment and live evidence](../JARVIS%20OS%20DOCS/VOICE-COMMAND-PARSING-2026-11-03.md#authorized-deployment). Active release: `20261103T165256169577Z-command-parsing`; prior input/vision repair retained.

## 2026-11-03 — Present task state from a shared journal rather than result prose

Outcome: built a canonical schema and bounded persistent task presentation journal shared by filesystem receipts, UI snapshots and terminal notices. Model/worker responses remain unverified, cancellation requests remain nonterminal until confirmed, and delayed updates/acknowledgements cannot overwrite a newer result. Generic widgets cannot forge task-owned cards. A presentation failure leaves an admitted task admitted rather than encouraging resubmission.

Lesson: keep execution authority, transcript, presentation and notification acknowledgement distinct. Persist stream/revision/generation identity, retain pending outcomes under backpressure, and resync from current snapshots when replay history is bounded. Use an exclusive presenter lease before inferring that an in-memory task vanished after restart. Progress is measured data, never decorative percentages.

Sources: `contracts/task-event-v1.json`, `orchestration/task_events.py`, `orchestration/task_presentation.py`, `ui/jarvis_widgets/TaskEvents.js`; [implementation and evidence](../JARVIS%20OS%20DOCS/CONSISTENT-TASK-UI-EVENTS-2026-11-03.md). Final gate: 148 passed; broader existing checks: 86 passed plus 10 subtests; Qt suite: 16 passed. Built in source; installed runtime and shell were not changed.


## 2026-11-04 — Admit early interruptions through evidence gates

Outcome: removed the voice capture loop's unconditional first-350-ms playback interruption exclusion. Existing speech/VAD and playback-reference correlation checks still govern admission. Added synthetic startup acceptance, echo rejection and missing-reference scenarios; updated the obsolete holdoff assertion. Parent validation passed 59 focused voice checks and 7 selected daemon checks. A broader daemon run stalled and was stopped; installed runtime and hardware were not changed.

Lesson: a fixed startup blackout can discard a short correction even when the interruption detector has enough evidence. Preserve minimum evidence and echo rejection when removing a timing exclusion, and distinguish synthetic correlation tests from acoustic verification. Pause timing and semantic turn completion remain separate unfinished work.

Sources: `voice_layer/daemon.py`, `voice_layer/speech.py`, `tests/test_hie_startup_interruption.py`, `tests/test_interruptions.py`, `docs/human-interaction-engine-plan.md`. The requested capture-learning skill is absent from the available catalog and project search; this sourced append records the result directly.

## 2026-11-04 — Review agent fixes against lifecycle and deployment contracts

Outcome: lower-cost agents implemented the PC audit repairs; parent review corrected
expiry authority, historical sensitivity, overwrite rollback, pending receipt semantics,
and installer validation. The full suite passed 1,722 checks plus 149 subtests;
the final behavior gate passed 167 checks. Reloaded PC voice/bridge services were
active, Gemini reconnected, privacy settings were preserved, and the bridge bound
to loopback. Android code and the Hermes gateway were not restarted or changed by this repair.

Lesson: review full lifecycle behavior after a narrow fix. Restricted classification
must cover old snapshots, admitted execution can outlive a response deadline, and
installer success requires a complete importable payload before publishing its pointer.
A checkout-based service can be valid development mode; validate the configured mode
instead of treating all checkout paths as deployment failures.

Sources: `docs/pc-audit-fixes-2026-11-04.md`, `tests/test_filesystem_audit_regressions.py`,
`tests/test_memory/test_audit_memory_regressions.py`, `tests/test_device_execution_admission.py`,
`tests/test_device_bridge_security.py`, `tests/test_installation.py`.


## 2026-11-04 — Keep human interaction presentation grounded and preserve microphone identity

Outcome: built the six-stage HIE V1 in the source checkout: 1.2-second default pause tolerance, early interruption evidence gates, contextual admitted-work acknowledgements with copied deferred arguments, idle event-grounded progress, native delivery guidance and sparse narrative listening cues. Buffered the first 80 ms of listening-cue microphone input for echo comparison; matched echo becomes silence and distinct speech is replayed with turn flags preserved. An independent playback epoch cancels listening audio without invalidating microphone generations. Final checks: 258 focused voice tests passed with no failures/skips; the existing required behavior gate passed 201 checks with an unchanged-source fingerprint. CLI dependency/config check passed. No installed release, service or existing profile was changed.

Lesson: action-specific acknowledgement needs execution admission, not transcript hints; deferred presentation must carry arguments and turn identity. Listening feedback must share output priority while preserving input PCM and boundaries through cancellation. Read progress snapshots off the audio loop, suppress stale/absent task updates and keep foreground tool calls free of synthetic conversation turns. A longer fixed pause is not semantic understanding; prompt coverage is not audible expressive-speech acceptance.

Sources: `voice_layer/daemon.py`, `voice_layer/playback.py`, `voice_layer/interaction.py`, `voice_layer/progress.py`, `voice_layer/persona.py`, `tests/test_hie_pipeline.py`, `tests/test_hie_playback_fence.py`, `tests/behavior/contracts.json`, `JARVIS OS DOCS/HIE-BEHAVIOR-GATE-2026-11-04.json`, `JARVIS OS DOCS/HIE-VERIFICATION-2026-11-04.json`, `docs/human-interaction-engine-plan.md`. The capture-learning skill is absent from the available catalog/project paths; this sourced append records the actual outcome directly.


## 2026-11-04 — Revalidate progress after waiting for the voice transport

Outcome: read-only HIE review reran 82 focused checks successfully and reproduced a stale-progress race with the real LiveVoice send lock. A running snapshot was selected, the task changed to completed while delivery waited for the lock, and the eventual provider payload still said background work was underway. No application fix was made in this review. No confirmed new buffer-loss or playback-epoch defect was found; a speculative stale acoustic-reference concern was withdrawn because retained reference also covers legitimate room echo tails.

Lesson: privacy checks under a transport lock do not refresh task facts selected before that lock. Bind a progress delivery to task identity/revision and revalidate its state immediately before dispatch. Ordinary passing tests do not prove this wait-window behavior.

Sources: `voice_layer/progress.py:124`, `voice_layer/daemon.py:858`, real-lock synthetic provider reproduction during this review; `tests/test_hie_progress.py`, `tests/test_hie_pipeline.py`, `tests/test_hie_playback_fence.py`. Live audio and the full repository suite were not verified. The capture-learning skill remains absent from the available catalog; this append records the sourced outcome directly.


## 2026-11-04 — Fence task progress at dispatch and verify interrupted deployments

Outcome: fixed the reviewed progress race by carrying immutable task identity/revision into the locked delivery path and re-reading its current journal snapshot before speech authorization. Revision-only changes refresh waiting tokens without repeating delivered notices. The regression first failed five stale cases; final checks passed 49 focused tests and 209 required gate checks with certified source intact. Deployed through the existing checkout-mode voice service restart. An interrupted deployment command omitted its report; read-only verification confirmed new PID 53309, active service, current source, Gemini connection, control and AEC. The helper had exited. The replacement AEC inherited the physical microphone mute; no unmute, UI restart, bridge restart or release-pointer switch was performed.

Lesson: a revision fence must refresh undelivered tokens even when the spoken state is unchanged. After an interrupted deployment, inspect actual process identity and service state before repeating a mutation. Preserve physical privacy signals rather than assuming an old virtual microphone's mute flag represents the underlying device.

Sources: `voice_layer/progress.py`, `voice_layer/daemon.py`, `tests/test_hie_progress.py`, `JARVIS OS DOCS/HIE-FIX-BEHAVIOR-GATE-2026-11-04.json`, `JARVIS OS DOCS/HIE-FIX-DEPLOYMENT-2026-11-04.json`; systemd/voice IPC/PipeWire/journal verification after the 2026-11-04 18:14 IST restart. Live acoustic behavior was not tested. Capture-learning remains unavailable; this dated source-backed append records the observed outcome.


## 2026-11-04 — Check physical and virtual microphone mute independently

Outcome: user reported no voice response after deployment. Live status showed Gemini connected but JARVIS's AEC source remained muted; the physical default microphone was already unmuted. Unmuted only the active JARVIS AEC source, then confirmed its mute was false, listening was true, four user turns were admitted and provider audio bytes increased from 162240 to 201120. No application source, physical microphone setting or service restart was needed. Speaker audibility was not verified.

Lesson: a virtual AEC source can retain a mute inherited at creation after the physical microphone is later unmuted. Diagnose both layers; a connected cloud session does not establish working microphone input. Do not automatically synchronize mute states without a defined privacy policy.

Sources: voice IPC status and PipeWire mute probes for `jarvis_aec_6c22a21f` during this repair. Capture-learning is unavailable; this append records the observed outcome.


## 2026-11-04 — Verify active timing overrides before claiming listening cues work

Outcome: user reported listening cues absent. Active config retained400ms turn closure while the cue needed400ms quiet +670ms audio +100ms margin, making it unreachable. Backed up and corrected the active profile to1.2s; reduced only the cue's quiet tail to460ms with a20ms fade and validated cache integrity. Small acknowledgement and native delivery refinements passed120 focused checks and209 required gate checks. Reload preserved standby via a temporarily muted startup; final read-only status later showed connected/listening, AEC unmuted, original autostart/greeting restored and1.2s configured. Audible cue occurrence remains unverified until a new narrative test.

Lesson: source defaults and synthetic timing tests do not establish the active profile's feasibility. Compare minimum quiet time, complete clip duration and safety margin against the actual endpoint. Preserve standby during deployment rather than waiting forever for a standby profile to report idle. Prefer removing empty audio tail and redundant promises over adding speech models or relaxing echo evidence thresholds.

Sources: `voice_layer/daemon.py`, `voice_layer/acknowledgements.py`, `voice_layer/persona.py`, `voice_layer/assets/ack_short_hmm.pcm`, `voice_layer/assets/acknowledgements.json`, `tests/test_situational_acknowledgements.py`, `JARVIS OS DOCS/VOICE-POLISH-BEHAVIOR-GATE-2026-11-04.json`, `JARVIS OS DOCS/LISTENING-CUE-PROFILE-FIX-2026-11-04.json`. Capture-learning remains unavailable; this append records the observed outcome.


## 2026-11-04 — Freeze the approved PC voice baseline without disturbing runtime

Outcome: at the user's request, froze 122 PC voice source/test/asset/entry-point paths and compatibility links with a hash manifest and local read-only permissions. Five source directories are non-writable; generated bytecode caches remain writable. The verifier preserves the existing internal compatibility asset link but rejects unexpected redirects, changes, additions and removals. Root CLAUDE.md and its AGENTS.md mirror require explicit user authorization for voice changes; CI and the existing evolution manifest guard use the recorded boundary. Five focused lock tests and 214 required behavior checks passed. CLI dependency/config validation passed. No service restart, runtime profile change or microphone change occurred.

Lesson: reuse the existing voice-lock manifest interface, protect real source plus compatibility paths, and pin legitimate internal links instead of rejecting or copying them. Keep mutable caches and shared application code out of a source freeze. Read-only modes protect local accidental writes; hashes and policy carry the baseline across Git clones, which do not preserve those permission bits. An owner-reversible lock is not a security boundary against the machine owner.

Sources: `audio/.voice_lock.json`, `scripts/verify_voice_lock.py`, `tests/test_voice_lock.py`, `AGENTS.md`, `CLAUDE.md`, `.github/workflows/ci.yml`, `JARVIS OS DOCS/VOICE-LOCK-BEHAVIOR-GATE-2026-11-04.json`, `JARVIS OS DOCS/VOICE-SUBSYSTEM-LOCK-2026-11-04.json`. Capture-learning is unavailable; this append records the actual sourced outcome.

## 2026-11-04 — Extract voice without carrying the application or bypassing its freeze

Outcome: explicitly requested standalone copy created under `universal-voice/` while preserving the locked PC baseline. Reused voice streaming, speech gating, interruption, playback, acknowledgement assets, wake listening and event-progress presentation; removed mandatory memory/desktop/vision/task dependencies and rejected unattached tool calls. Configuration, IPC, greeting markers and service name are independent; removed legacy socket-link creation. Built a wheel and source archive with attribution. 68 source checks and 68 checks against an isolated wheel passed; local dependency/VAD and shell preflights passed. Original voice-lock verification passed before and after. No service, microphone or original profile changed.

Lesson: portability requires tracing runtime paths and startup imports, not only copying source. A compatibility socket alias can silently interfere with the original even after renaming the package. Separate Linux distribution compatibility by prerequisites from tested distro/hardware support; an isolated wheel test does not establish a fresh dependency installation or live audio quality.

Sources: `universal-voice/README.md`, `universal-voice/VERIFICATION.json`, `universal-voice/tests/test_portable.py`, `universal-voice/ORIGIN.json`, `universal-voice/dist/SHA256SUMS`. Cross-distribution VMs and live cloud/audio remain untested. Capture-learning is unavailable; this append records the sourced outcome directly.

## 2026-11-04 — Lock both voice copies while preserving the selected system default

Outcome: user explicitly selected keeping the current full JARVIS system voice and locking both copies. Original baseline verifier passed; froze 77 standalone source, asset, test, packaging and distribution files with an independent checksum manifest, verifier and read-only permissions. Added matching agent freeze rules to both instruction mirrors. Both verifiers and source permission checks passed; 68 standalone regressions passed after locking. Existing full voice service was active and cloud connected; its system microphone was muted and was left unchanged. No voice service replacement, restart or audio setting change was performed.

Lesson: a standalone voice extraction does not carry the full assistant's desktop tools. Confirm which runtime should remain the default before substituting one for the other. A code freeze should preserve privacy state and maintain separate manifests rather than regenerating an already approved baseline.

Sources: `universal-voice/.voice_lock.json`, `universal-voice/scripts/verify_voice_lock.py`, `AGENTS.md`, `CLAUDE.md`, existing voice IPC and systemd inspection during this task. Capture-learning remains unavailable; this sourced append records the outcome. Live acoustic behavior was not tested; owner-reversible permissions are an accidental-edit guard.

## 2026-11-04 — Default to EGM for its supported design/document workflows

Outcome: installed egm@egm 0.1.0 and read its bundled Codex integration, execution constraints and skill descriptions. At the user's request, saved global and matching project instruction routing for brainstorming, design drafting, document review, resolution, documentation bootstrap and drift reporting. Ordinary implementation and small bug fixes retain the normal workflow. Both voice baseline checks passed; protected files and runtime settings were untouched.

Lesson: a design plugin is not an inference model or a universal coding mode. Persist task-specific routing, resolve installed skill paths dynamically, preserve real approval/isolation requirements and do not claim workflow execution merely from installation. A fresh session is recommended by the plugin for skill discovery.

Sources: installed `egm` bundle `docs/codex.md`, `resources/execution_instructions.md`, `skills/*/SKILL.md`; global Codex AGENTS.md and project CLAUDE.md/AGENTS.md. End-to-end Goldfish reviews were not run. Capture-learning remains unavailable; this dated append records the sourced outcome.

## 2026-11-04 — Test both frozen voice copies and distinguish distribution locks from local locks

Outcome: read-only audit using EGM drift-report plus existing executable tests passed 501 system voice tests, 214 overlapping required behavior-gate checks and 68 standalone checks. Both source-lock verifiers, source/archive byte comparisons, distribution hashes and dependency/VAD preflights passed. Restricted-environment runs stalled or timed out; host reruns completed without test edits. Runtime initially showed a provider handshake retry, then a connected provider with AEC active; the system microphone remained muted. No source, profile, service or mute changes were made.

Lesson: a local freeze created after packaging does not travel with the older archive/wheel. The downloadable standalone source matches the protected code, but its archive omits the later manifest/verifier/instruction files. Record that distribution gap instead of claiming extracted copies are locked. Automated tests and provider connection do not establish real-room listening cues, barge-in latency or voice quality.

Sources: `docs/voice-audit-2026-11-04/VOICE-TEST-REPORT.md`, `docs/voice-audit-2026-11-04/2026-11-04_DRIFT_REPORT.md`, saved JUnit and gate evidence in that directory; read-only service snapshots. Fresh installations, distro VMs and live audio remain untested. Capture-learning is unavailable; this append records the sourced outcome.

## 2026-11-04 — Mirror physical microphone mute transitions to the owned AEC source

Outcome: user authorized a specific unmute repair. Live state reproduced physical default input unmuted while JARVIS's AEC input remained muted despite a connected provider. Added transition-based synchronization to the existing microphone monitor, scoped to its echo owner's resolved physical source and private AEC. Independent AEC mutes persist when physical mute is unchanged; invalid/unknown state does not unmute. Fifteen new regressions, 516 full voice checks and 229 required gate checks passed. Restarted only the existing voice service; it reconnected with private input unmuted and no input error. Physical settings and saved config were unchanged. Authorized source hashes were recorded and read-only locks restored; standalone copy unchanged.

Lesson: initialization-only mute propagation is insufficient after a physical mute/unmute cycle. Follow observed physical transitions rather than continuously forcing virtual input to match, and preserve the last observation until a write succeeds. Track the actual source, not whatever later becomes the system default. Software regression and ready microphone state still do not prove audible conversation.

Sources: `docs/voice-unmute-repair-2026-11-04.md`, its source patch, `tests/test_microphone_mute_sync.py`, `JARVIS OS DOCS/VOICE-UNMUTE-BEHAVIOR-2026-11-04.json`, `JARVIS OS DOCS/VOICE-UNMUTE-DEPLOYMENT-2026-11-04.json`. Capture-learning remains unavailable; this append records the sourced outcome.

## 2026-11-04 — Separate whole-OS Harness² intent from research-only implementation

Outcome: reviewed the Antigravity system architecture map with fresh-context EGM zoom-out, comprehension, design, structural, style and intermediate zoom-out reviewers. Found open gaps in protected voice exclusions, runtime isolation, release authority/recovery, OS benchmarks, incident contracts and privacy. Existing learning suite passed 62 tests; both voice locks passed before/after. No deployment or source repair performed.

Lesson: Git worktrees isolate source trees, not host service effects. A research-instruction evaluator and successful fixtures do not certify whole-OS self-repair. Start with one sanitized incident producing an evaluated advisory proposal; define separate non-research candidate and recovery contracts before production mutation. Installed crash/healer notifications offer click-to-launch flows, not proof of an automatic evaluation pipeline.

Sources: `docs/harness2-review-2026-11-04/consolidated_review_report.md` and adjacent reviewer reports; `learning/refinement.py`, `learning/trials.py`, `learning/evidence.py`, `orchestration/release_manager.py`; installed `/usr/bin/omarchy-crash-watch` and external healer notification/playbook source. The capture-learning skill is absent in this checkout; this append records the sourced outcome. No implementation plan existed, so EGM Stage9 was explicitly not run; no convergence or runtime safety claim.

## 2026-11-04 — Establish Harness² contracts before live OS integration

Outcome: after the user instructed proceeding through the six-phase sequence, established the workspace architecture baseline with protected voice observation-only access, typed incident/proposal contracts, full-revision idempotency, single-owner job states and phase-specific acceptance obligations. Applied ten review fixes at the documentation level; production and Antigravity source artifacts unchanged.

Lesson: healer symptom IDs are fingerprint-derived and may recur; use occurrence identity for incident ingestion. Its incidents table does not expose direct structured service observations, so do not invent state from status/title or copy raw trace_json. An exporter must avoid MemoryStore initialization because it creates/configures database state. Written boundaries do not close runtime isolation, clean-install or recovery findings.

Sources: `docs/harness2-review-2026-11-04/architecture.md`, `goldfish_review_report.md`; read-only `/home/g0pi/Projects/omarchy-healer/src/omarchy_healer/models.py`, `memory.py`, `probes.py`. Capture-learning skill absent; this append records the sourced outcome.

## 2026-11-04 — Build OS contracts without importing the live voice runtime

Outcome: implemented learning/os_contracts.py as an independent standard-library validation CLI/API. It enforces fixture-only typed incidents, baseline/time checks, immutable revisions, evaluator-bound identities, evidence-supported advisory proposals and protected-path screening. Added 58 contract checks; all 120 learning tests passed with zero skips. Both voice locks passed before/after; no existing runtime entry point, service or dependency changed.

Lesson: canonical incident revisions must include baseline and timestamps, while run reuse must additionally bind evaluator/fixture identities. Reject nested duplicate keys and numeric overflow before hashing JSON. Path screening must reject symlinks, hardlinks and directory scopes; it is still only a point-in-time check and cannot replace enforcement at a future writer. Future limits should be explicitly marked unenforced until a worker actually exists.

Sources: learning/os_contracts.py; tests/test_learning/test_os_contracts.py; docs/harness2-review-2026-11-04/phase1-build.md and phase1-tests.xml. Real incident ingestion, job durability, VM containment and deployment/recovery remain later work. Capture-learning skill absent; this append records the sourced outcome.

## 2026-11-05 — Import healer occurrences as historical metadata without inventing observations

Outcome: built learning/os_ingestion.py for explicit one-occurrence read-only SQLite imports into private separate state. Real metadata has unknown service identity/state and empty evidence; Phase 1 parsing stays fixture-only unless the importer explicitly enables the profile. Source-instance/path/device/inode and row-metadata binding prevent silent replacement/reuse; baseline revisions and reopen duplicates are persisted atomically under one writer lease. All 146 learning tests passed (26 new ingestion checks), both voice locks passed, and a real recent healer occurrence returned ingested then duplicate using temporary state. No incident/schema mutation, voice repair or service operation was issued.

Lesson: use an explicit read transaction to retain one WAL snapshot across schema and occurrence reads. Read-only SQLite may still maintain WAL shared-memory bookkeeping and require host filesystem access; do not claim every live sidecar byte is unchanged. The source's recurring symptom ID and raw trace are not an occurrence identity or reliable structured current-state evidence. Keep typed historical metadata separate from fixture evaluation and disable real-record proposal verdicts until independently implemented.

Sources: learning/os_ingestion.py; learning/os_contracts.py; tests/test_learning/test_os_ingestion.py; docs/harness2-review-2026-11-04/phase2-build.md, phase2-tests.xml, phase2-live-check.json; read-only external healer memory.py schema inspection. Restricted full-suite collection stalled and was interrupted; final host rerun passed 146 tests in 8.78 seconds. Capture-learning skill absent; this append records the sourced outcome. Automatic polling, voice wiring, current-service probes, execution isolation and deployment/recovery remain unimplemented.

## 2026-11-15 — Verify retry and repeat-run behavior before enabling memory maintenance

Outcome: reviewed the local JARVIS OS changes against the recorded upstream commit `4713691`. Temporary-vault checks showed that repeat compaction removed substantive details from the active daily note and that a failed note append still advanced the sync cursor. A temporary voice configuration also reproduced a startup error when the new decision settings were present.

Lesson: make compaction idempotent, advance a persistence cursor only after the corresponding write succeeds, and load new configuration sections through the same typed path as existing settings. Exercise these paths with disposable data before enabling scheduled maintenance.

Sources: `scripts/midnight_summary_sync.py`, `departments/memory/agents/a5_day_rollover_compactor.py`, `departments/memory/department.py`, `voice_layer/config.py` and temporary-data review checks. The capture-learning skill was unavailable in the installed and repository skill paths, so this entry records the findings directly.

## 2026-11-15 — Give memory maintenance a single owner for each file

Outcome: repaired the Memory Department's rollover, session sync, scoped recall integration, and pruning. The agent's notes now live under `Memory Department/Conversations`. The existing exporter retains its own files. Recorded history sync writes the note and its progress marker together, including when the first run occurs after midnight. Temporary-vault checks confirmed retry, repeat compaction, transcript retention, and alternate-vault isolation.

Lesson: keep a durable progress marker in the same atomic write as the content it represents. Apply scope and deletion through one memory store, and keep transcript maintenance from re-promoting historical text into remembered facts.

Sources: `departments/memory/department.py`, `departments/memory/agents/a5_day_rollover_compactor.py`, `departments/memory/tests/test_memory_department.py`, `scripts/midnight_summary_sync.py`, and isolated alternate-vault verification. The capture-learning skill was unavailable, so this entry records the result directly.

## 2026-11-15 — Validate memory stability through retries and worker shutdown

Outcome: hardened the six Memory Department agents and the legacy memory adapter. The graph filters expired and superseded nodes, consolidation regenerates agent-owned fact notes after a failed write, reflection deduplicates its rules, and diagnostic capture redacts credential fields. The legacy adapter now uses the shared bounded worker. Isolated checks exercised tool routing, worker shutdown, and repeat midnight sync against an alternate vault.

Lesson: preserve a stable initial sync cutoff across retries, derive file projections from committed records, and exercise the real worker lifecycle alongside unit tests. Generated rules and agent notes need stable identities and their own write boundaries.

Sources: `departments/memory/tests/test_memory_department.py`, `departments/memory/db.py`, `jarvis_memory/skills.py`, `tests/test_memory/test_memory_worker.py`, and the disposable DesktopSkills and midnight-sync check. The capture-learning skill was unavailable, so this entry records the result directly.

## 2026-11-15 — Verify outcomes at the action boundary

Outcome: buffered voice classifications now reach the Live tool path, and classified confirmation requests block tool execution for the initial turn. Close App reports the window or tab operation's result. Package removal aggregates results across managers. Review cards expose the working Diff action, and widget expiry preserves milliseconds.

Lesson: a classification or dispatch acknowledgment does not establish that a tool ran. Test the actual handoff and retain failures when multiple backends contribute to one result.

Sources: `voice_layer/daemon.py`, `tests/test_gemini_decisions.py`, `tests/test_control/test_privileged_and_security.py`, and the WidgetModel expiry assertions. The capture-learning skill was unavailable.

## 2026-11-15 — Retry desktop submissions before execution starts

Outcome: the control worker now retries only rejected submissions, and shutdown drains active work before releasing the owned camera. In an isolated checkout with local sockets, the behavior gate passed 224 checks and the full suite passed 2,160 tests with 15 skips and 149 subtests. That full run preceded the final camera shutdown change, which passed 15 focused control and concurrency tests. The synthetic memory evaluation reported no baseline regressions and still failed the false-recall check.

Lesson: an admitted tool can change the desktop before raising an error. Retry only when submission itself fails. Drain the worker pool before closing resources an active operation can reopen.

Sources: `jarvis_control/skills.py`, `tests/test_control/test_skills.py`, and the isolated test runs. The capture-learning skill was unavailable.

## 2026-11-16 — Verify desktop repairs at their runtime boundaries

Outcome: repaired desktop voice confirmation and offline classification, file-write conflict handling and Trash recovery, memory sync cursors and evidence filtering, package removal outcomes, release readiness and source fingerprints, evolution cards, stale voice status, and installer packaging. Lower-cost independent reviewers checked the file, release, and memory changes. The final isolated suite passed 2,170 tests and 149 subtests with 15 skips. The behavior gate passed 224 checks when run on its own. The synthetic memory benchmark passed with zero baseline regressions. Phone and mobile work was deferred.

Lesson: verify failure paths through the real local entry point. Keep a file conflict check close to replacement and record which writers honor its lock. Run the required behavior gate separately when a concurrent run fails to produce evidence.

Sources: `tests/test_control/test_voice_control_boundary.py`, `tests/test_filesystem_and_task_runner.py`, `tests/test_release_switching.py`, `departments/memory/tests/test_memory_department.py`, `scripts/behavior_gate.py`, and disposable checkout test results. The capture-learning skill was unavailable.

## 2026-11-16 — Preserve entry and socket ownership during desktop recovery

Outcome: a lower-cost agent review found that an existing daily memory note did not repair its stale rollover marker, and task verification followed symlink targets instead of checking the operated-on entry. Fixed both, including dangling-link verification. Desktop control servers now refuse to replace live listeners or ordinary files, bind before handing sockets to asyncio, and compare device/inode ownership before cleanup. The independent runtime reviewer identified the replacement-path shutdown case; it was fixed and covered for core, voice control, and speak sockets. The final disposable desktop suite passed 2,105 tests and 150 subtests, with 15 optional/runtime skips and 91 phone/mobile-related tests deselected.

Lesson: a pathname is not an ownership identity. Verify the entry an action actually changed, and never let startup or cleanup remove another server's socket. Recover persistent progress markers even when their corresponding output already exists. Preserve repository symlinks when building isolated test snapshots.

Sources: `core/ipc.py`, `voice_layer/ipc.py`, `filesystem/task_runner.py`, `departments/memory/agents/a5_day_rollover_compactor.py`, their regression tests, and `/tmp/jarvis-desktop-audit-ujyf8b0h/.review/suite-final.log`. Phone/mobile code and deployment were excluded; optional integrations and live desktop/cloud behavior remain unverified. The capture-learning skill was unavailable, so this entry records the sourced outcome directly.

## 2026-11-16 — Verify optional desktop connectors without claiming a live connection

Outcome: continued desktop validation after additional YouTube Brain integration changes appeared. A lower-cost reviewer repaired its hardcoded home path, SQLite URI escaping, bus error propagation, missing-note handling, bounded results/content, and bus setup deadline. The parent removed duplicate unconditional connection claims and required observed status before reporting availability. Integration tests now use a temporary SQLite database and the real asynchronous connector rather than personal notes. The final current-source desktop suite passed 2,116 tests and 150 subtests, with 15 optional/runtime skips and 91 phone/mobile-related tests deselected.

Lesson: a declared tool or readable archive does not prove that a live worker or capture pipeline is connected. Keep test fixtures isolated while exercising the real asynchronous boundary, and preserve unsuccessful connector responses instead of turning missing content into success.

Sources: `connectors/yt_brain.py`, `voice_layer/persona.py`, `voice_layer/daemon.py`, `tests/test_yt_brain.py`, `tests/test_yt_brain_persona.py`, and the disposable desktop verification run. Upstream worker response shape was checked read-only in `/home/g0pi/jarvis-yt-brain/yt_brain/jarvis_yt_brain_worker.py`. No phone/mobile modifications or deployment. Capture-learning remains unavailable; this append records the sourced outcome.

Final gate evidence for this continuation: the unchanged final source snapshot passed all 224 required behavior checks (`passed=true`, `source_unchanged=true`). These deterministic checks do not establish live microphone, cloud-provider, desktop-display, or external YouTube worker acceptance.

## 2026-11-16 — Use one desktop-entry inventory across launch routes

Outcome: fixed a case-sensitive legacy app lookup and made DesktopSkills consume the existing XDG desktop_paths/read_desktop discovery helpers. Nested desktop entries are now included and a hidden user override cannot be resurrected by a system entry. Regression coverage includes Antigravity capitalization, separation from Antigravity IDE, nested entries, hidden overrides, failure-loop limits, and worker timing. Isolated focused verification passed 56 tests and 11 subtests.

Lesson: multiple launch routes must agree on entry identity and precedence. A working executable does not make every spoken spelling a valid desktop ID. Bound failed retries and measure queue and handler time without logging file contents.

Sources: `skills/skills.py`, `jarvis_control/tools.py`, `tests/test_antigravity_launch.py`, `tests/test_desktop_tool_failure_loop.py`. The earlier file-action delay remains unattributed; no live action was replayed. Capture-learning is unavailable, so this append records the outcome directly.

## 2026-11-16 — Ground agent inventory in system discovery

Outcome: the live tool catalog now exposes system agent discovery directly, and the voice prompt routes agent inventory questions to it. The orchestration selector recognizes plural “agents.” Focused orchestration and persona checks passed.

Lesson: an inventory question needs the current agent catalog. A list of jobs answers a different question, and an installed command provides no evidence of sign-in.

Sources: `orchestration/tool_tiers.py`, `voice_layer/persona.py`, and `tests/test_orchestration.py`. The capture-learning skill was unavailable. The installed runtime and live microphone were unverified.

## 2026-11-16 — Include native departments in agent discovery

Outcome: the agent lookup now includes the LinkedIn and Memory rosters alongside local command availability. Focused orchestration and persona tests verified 12 LinkedIn agents and six Memory agents.

Lesson: agent inventory should account for internal specialists as well as external delegates. A roster alone does not establish runtime readiness.

Sources: `skills/domains/orchestration.py`, `voice_layer/persona.py`, and `tests/test_orchestration.py`. The capture-learning skill was unavailable. Deployment and live voice were unverified.

## 2026-11-16 — Register teams in the JARVIS agent catalog

Outcome: JARVIS returns one agent list with department membership on native and pipeline entries. The list includes 12 LinkedIn, six Memory, five YouTube Brain, and eight local command entries. Focused routing and catalog tests passed.

Lesson: use department membership as catalog metadata and keep execution behind the owning workflow. Recording a pipeline stage in the inventory leaves its health unverified.

Sources: `skills/domains/orchestration.py`, `skills/domains/yt_brain.py`, `tests/test_orchestration.py`, and the five stages in the adjacent YouTube Brain project's `yt_brain/main.py`. The capture-learning skill was unavailable.

## 2026-11-17 — Keep voice responsive while department work runs

Outcome: synchronous LinkedIn operations now use a dedicated worker. Voice requests for drafts, sprint plans, and profile audits return a tracked background task receipt, and the main voice can give one factual status reply when an action lacks completion evidence. A regression test held a synchronous draft open while a second voice turn completed. The focused voice, interruption, background delivery, and task suites passed 125 tests.

Lesson: moving execution off the audio event loop keeps capture alive, while returning a task receipt releases the conversational turn. Reuse the task runner for status and idle delivery, and keep confirmation-bound actions out of automatic background admission.

Sources: `voice_layer/daemon.py`, `jarvis_control/skills.py`, `skills/domains/linkedin.py`, `filesystem/task_runner.py`, `tests/test_daemon.py`, and the JARVIS Voice service journal. Capture-learning was unavailable. Live microphone conversation and NVIDIA authentication were not exercised.

## 2026-11-17 — Recover missing voice replies without speculative acknowledgements

Outcome: the voice journal showed local “okay,” “sure,” and “hmm” clips followed by new speech turns before reply audio, and a provider reply that recovered only after an empty turn boundary. Ordinary turns now wait for actual reply audio or admitted work. A transcribed turn that stalls can request one spoken answer without replaying tools. All 154 focused checks passed. After restart, the journal recorded two microphone turns with provider audio beginning in roughly one second. Live stall recovery was not induced.

Lesson: a local acknowledgement does not establish that a reply reached playback. Check upload, provider audio, and turn transitions separately. Bound recovery to one attempt per recognized turn and keep it clear of tools in flight.

Sources: JARVIS Voice service journal, `voice_layer/daemon.py`, `tests/test_daemon.py`, `tests/test_gemini_decisions.py`, and `tests/test_spoken_fillers.py`. The capture-learning skill was unavailable.

## 2026-11-17 — Verify low-cost LinkedIn drafts against source facts

The live LinkedIn drafting workflow reached the review queue using the configured primary NVIDIA model alone after agents were fixed to honor their supplied client configuration. The draft invented activity counts, which were removed in review. An authenticity check does not verify factual claims. Sources: the department regression tests and review card `post_20261117_085823_f7`.

## 2026-11-17 — Publish approved images through the LinkedIn department

The Content Scheduler now hands an approved image to the LinkedIn publishing tool as a structured upload, and the department records the returned post ID. The department regression test confirms that approving a published draft again does not trigger another upload or post.

## 2026-11-17 — Route LinkedIn work through the department

The voice persona routes LinkedIn work through the department even when Hermes is absent. The tool catalog exposes post lookup through the department using the connector's `post_id` argument. Sources: `voice_layer/persona.py`, `skill_manifests/linkedin-department.json`, and the focused routing tests.

## 2026-11-17 — Use API Anything for other online services

Voice routing now selects mapped API Anything operations for non-LinkedIn online services. Removing the competing generic platform action instruction keeps the selected route consistent with the existing authorization flow. Sources: `voice_layer/persona.py`, `voice_layer/daemon.py`, and `tests/test_system_persona.py`.

## 2026-11-17 — Preserve sync checkpoints during vault maintenance

The vault pruner now preserves notes that carry session sync checkpoints and keeps index prose intact when cleaning standalone links. The legacy conversations folder also rejects symlinks. The Memory suite passed 198 tests and 87 subtests. A disposable DesktopSkills run verified session sync, replay protection, prune preview, remember, and recall. Sources: `departments/memory/tests/test_memory_department.py` and the disposable DesktopSkills check.

## 2026-11-17 — Keep simultaneous YouTube Brain requests on the live worker

Six parallel reads produced one live reply before the connector assigned unique broker client IDs. After the change, all six used the worker, and live note retrieval passed. A readable SQLite archive now has its own status. Sources: `connectors/yt_brain.py`, `tests/test_yt_brain.py`, and the live read-only smoke check.

## 2026-11-17 — Bound Google Workspace agents by service

The Google Workspace department now owns six agents for Gmail, Calendar, Tasks, Drive, Docs, and Sheets. Every existing Google tool has exactly one service owner or belongs to the department control plane, and off-service dispatch is rejected before the connector runs. JARVIS agent discovery and voice routing now identify Google Workspace as a native department. Forty-one focused offline checks passed, and the local connection check reported Gmail, Calendar, Tasks, and read-only Drive, Docs, and Sheets authorization.

Lesson: reuse the connector as the transport boundary and enforce service ownership above it with immutable allowlists. Capability isolation over one shared OAuth grant is not separate credential isolation.

Sources: `departments/google_workspace/`, `skills/domains/workspace.py`, `skills/domains/orchestration.py`, `voice_layer/persona.py`, and `tests/test_google_workspace_department.py`. No live Google content was read or changed.

## 2026-11-17 — Deploy agent catalogs before testing voice answers

The voice journal showed `list_system_agents` executing successfully while the active service still ran the November 5 managed release, which only returned local command agents. The tested department catalog had remained in the workspace. A prepared release now installs the catalog and Google department through the atomic runtime switch. The restarted voice service connected successfully, and its active package reports 38 registered agents: 12 LinkedIn, six Memory, five YouTube Brain, six Google Workspace, one Update agent, and eight local agents.

Lesson: a passing workspace test does not establish live voice behavior when systemd starts an installed release. Verify the active release path and execute the catalog from that package after activation.

Sources: the JARVIS Voice journal, `systemd/jarvis-voice.service`, `scripts/prepare_google_workspace_release.py`, and the post-activation `list_system_agents` check.

Live acceptance: a typed request was sent through the running voice session. JARVIS invoked `list_system_agents`, began response audio in about 1.5 seconds, and answered that 38 agents are registered with the correct department counts, including six Google Workspace agents. No runtime error appeared during the inventory call.

## 2026-11-20 — Standardize JARVIS Prompting Style into Cross-Runtime Skill

Standardized the Omarchy-derived prompt design invariants into a dedicated, cross-runtime skill `jarvis-prompt-style` located at `~/.agents/skills/jarvis-prompt-style/SKILL.md`. Symlinked the skill across Antigravity (`~/.gemini/config/skills/`), Claude Code (`~/.claude/skills/`), and the JARVIS workspace (`skills/jarvis-prompt-style`).

The skill provides 6 production prompt templates (Crash Forensics, Safe Customization, Zero-Polling Components, Native App Scaffolding, Idempotent Migrations, and Zero-Filler Voice Persona) and enforces the negative constraints matrix prohibiting affirmative filler, unverified root cause speculation, polling loops, raw numeric animation durations, and direct modifications to `/usr/share/omarchy`.

Verified that Claude's dynamic skill selector hook (`~/.claude/hooks/dynamic_skill_selector.py`) and Antigravity discover and select `jarvis-prompt-style` automatically.

Sources: `~/.agents/skills/jarvis-prompt-style/SKILL.md`, `knowledge-base/OMARCHY-PROMPT-STYLE-GUIDE.md`.

## 2026-11-22 — Reuse semantic browser bindings for ultrafast decisions

JARVIS now exposes a bounded Gemini Decision browser loop through its existing CUA semantic tab binding. Each fresh observation produces one locally validated click, caller-owned text entry, or stop decision; sign-in, CAPTCHA, payment, generation, and publishing surfaces require a handoff. The external Jev browser runtime was not installed because JARVIS already owns the safer visible browser transport.

A live CLI fixture test verified the requested URL, selected and clicked one link, re-observed the changed page, and confirmed the final heading. The focused GUI, CLI, workflow, and Gemini suites passed 125 tests and seven subtests.

Lesson: reuse decision-space indexing and single-use actions, but keep browser identity, payloads, safety policy, and execution inside the host system.

Sources: `skills/browser_decision.py`, `skills/gui_control.py`, `jarvis_control/__main__.py`, and `tests/fixtures/browser_decision/`.

## 2026-11-22 — Resolve browser targets within their operation

The browser runner now executes the same candidate it validated for the selected operation. A regression test places a button before a text field, then verifies text entry followed by a click on a newly observed page. Each decision also receives recent action history. A model stop is reported as unverified because the model's choice alone cannot establish completion.

Sources: `skills/browser_decision.py` and `tests/test_skills/test_browser_decision.py`.

## 2026-11-22 — Validate multi-step plans against the live skill registry

The background task runner previously hard-coded ten file and LinkedIn tools, so valid department and desktop steps were rejected before execution. It now accepts any enabled skill whose arguments match its manifest, while rejecting recursive task controls and confirmation-gated system actions. Sequential failure and ground-truth checks remain in force.

A live three-step run completed application discovery, assistant status, and memory status in order. The focused validation, safety-policy, and browser tests passed six checks.

Sources: `filesystem/task_runner.py`, `skill_manifests/task-runner.json`, `jarvis_control/execution_policy.py`, and `tests/test_filesystem_and_task_runner.py`.


## 2026-11-22 — Verify release summaries at the action boundary

Describe browser completion and safety by what the runtime checks. The decision loop returns an unverified model stop, and its sensitive-page handoff scans exposed element labels. Report those limits and distinguish environment-blocked tests from product failures when reviewing commit readiness.

Sources: `skills/browser_decision.py` and the focused `tests/test_self_healer.py` run, where Unix socket creation was denied by the execution environment.

## 2026-11-22 — Flush Gemini input when the local speech gate closes

The local speech gate stops sending frames after its closing frame. With automatic voice activity detection, the sender now flushes that stream after the last frame. Explicit detection retains its activity-end signal. The voice daemon also keeps microphone mute and gain under user control and forwards local content through attachments instead of path mentions in typed input.

The focused suite passed 24 tests. After restarting the workspace service, the journal recorded a typed diagnostic reply and a microphone turn with provider audio. A separate prerecorded probe timed out in both detection modes, so intermittent provider or input failures remain possible.

Browser handoff remains a heuristic over the available snapshot. The browser can verify a supplied heading independently of the model's stop decision. The StateGraph routes through ordered stages with bounded retries, and temporal fact history remains subject to an explicit store clear.

Sources: `voice_layer/daemon.py`, `skills/browser_decision.py`, `orchestration/state_graph.py`, `jarvis_memory/store.py`, focused regression tests, and the `jarvis-voice.service` journal.

## 2026-11-22 — Verify widget support at the shell entry point

Python can prepare a 3D widget and the card has a 3D renderer, but the shell model rejects the kind before the renderer is reached. The focused Python run passed 34 tests and 10 subtests with a writable temporary runtime directory. Add presentation-boundary coverage when fixing the mismatch.

Sources: `ui/jarvis_widgets/backend.py`, `ui/jarvis_widgets/WidgetModel.js`, `ui/jarvis_widgets/WidgetCard.qml`, and `tests/test_e2e_3d_widget.py`.

## 2026-11-22 — Test Quickshell imports and sockets on the real launch path

The JARVIS HUD preview shares the existing card renderer. Quickshell rejected sibling imports when launched from inside `ui/jarvis_shell/`. A thin entry point under `ui/` made both component directories available. The live Omarchy smoke test exercised socket acknowledgments, the five-card cap, pinning, overflow restoration, palette toggling, and dismissal. Add direct click-through and keyboard focus checks before switching login sessions.

Sources: `ui/JarvisHudPreview.qml`, `ui/jarvis_shell/HudPreview.qml`, `ui/jarvis_shell/WidgetCanvas.qml`, and live Omarchy preview verification.

## 2026-11-22 — Match the Omarchy fallback to the shell canvas

Omarchy applies the wallpaper before running its theme-set hooks. On a JARVIS theme switch that exposes the wallpaper while the theme-aware shell maps its window. Both JARVIS fallback backgrounds now match the shell color, with the original images backed up. Verified that the running service was active and that the applied background matches the replacement.

Sources: `/usr/share/omarchy/bin/omarchy-theme-set`, the installed JARVIS theme hook, and `ui/jarvis_shell/Shell.qml`.

## 2026-11-22 — Route the installed theme to the shared HUD

The JARVIS theme service used its own launcher and was still rendering the original shell. Its launcher now loads the shared HUD in theme-aware mode. A real Wayland test in an isolated instance verified hiding and showing with theme changes, reading live-style voice state, and mounting a widget using the same event sender as the standalone HUD.

Sources: `ui/JarvisTheme.qml`, `ui/jarvis_shell/launch.sh`, and `ui/jarvis_shell/HudPreview.qml`.

## 2026-11-22 — Verify real-time widgets through the controller and shell together

A live Wayland test sent a generated form through the Python controller, updated the same ID, and read the new state back. Two ordered events from the real task store updated one progress card. Test the managed voice service separately because it imports its own installed controller.

Sources: `ui/jarvis_widgets/backend.py`, `ui/jarvis_shell/HudPreview.qml`, `ui/jarvis_shell/WidgetCanvas.qml`, and the isolated Wayland test.

## 2026-11-22 — Sample HUD telemetry only while the card is mounted

The System load card reuses the existing CPU counter and available-memory parsers, with a two-second timer inside the loaded component. The running Wayland HUD returned measured CPU and memory percentages for the mounted card. Keep telemetry collection in the presentation lifecycle when the readings serve only that card.

Sources: `ui/jarvis_shell/SystemTelemetry.qml`, `ui/jarvis_shell/HologramCard.qml`, `ui/omarchy-jarvis-island/ReactiveModel.js`, and the live HUD status check.

## 2026-11-22 — Verify app staging against compositor state

The app stage launches a selected desktop entry and dispatches window actions against a selected live window address. A temporary terminal test confirmed creation, parking in the vault, and restoring onto a regular workspace. The command receipt reports dispatch requested. The live window list verifies the result.

Sources: `ui/jarvis_shell/ApplicationStage.qml`, `ui/jarvis_shell/CommandPalette.qml`, and the live Wayland terminal test.

## 2026-11-22 — Keep palette selection tied to a stable target

App search and window results can change while the palette is open. The highlighted row now follows a desktop entry ID or window address, never a mutable list index. Enter opens the selected app or focuses the selected window. Parking and restoring remain separate controls.

Source: `ui/jarvis_shell/CommandPalette.qml`.

## 2026-11-22 — Keep native controls synchronized with their owning services

The JARVIS HUD audio and media cards read PipeWire and MPRIS state directly. Live HUD status confirmed mounted cards, default audio endpoint levels and mute state, and media player capabilities. Volume sliders preserve mute, and media controls gate actions by capability.

Sources: `ui/jarvis_shell/AudioControls.qml`, `ui/jarvis_shell/MediaControls.qml`, and the live JARVIS HUD status check.

## 2026-11-22 — Verify device controls from live service state

The mounted Device controls card read Wi-Fi and Bluetooth state through Quickshell and the default backlight level through brightnessctl. The live HUD confirmed all three readings without changing device settings. The brightness reader runs only while the card is mounted, and the slider coalesces updates before writing.

Sources: `ui/jarvis_shell/DeviceControls.qml` and the live JARVIS HUD status check.

## 2026-11-22 — Package the standalone session around its real launch path

The Arch package includes the login entry, compositor config, HUD root and imported components, and lock helper. The extracted package's launcher passed the installed Hyprland config verifier. A separate Wayland test registered notifications on a private D-Bus session and verified that a replacement retained one history entry. Verify full login and authentication on a separate session before changing the primary login configuration.

Sources: `packaging/PKGBUILD`, `packaging/build-jarvis-de`, `ui/jarvis_shell/NotificationCenter.qml`, the extracted package check, and the private D-Bus test.

## 2026-11-23 — Separate provider synthesis from deployed conversation playback

An Antigravity experiment showed Fish Audio synthesis and added a speech-queue route in the JARVIS workspace. Six focused tests passed. The installed voice release did not contain the new client, and the fallback test exercised cooldown and cue stripping without calling the daemon playback path. A provider audio file or helper test is insufficient evidence of a microphone-to-speaker conversation.

Sources: `voice_layer/fish_speaker.py`, `voice_layer/daemon.py`, `tests/test_fish_speaker.py`, and the installed release inventory.

## 2026-11-23 — Verify Fish key failover and announcement playback at the queue

The Fish client accepts numbered credentials, deduplicates them, and skips credentials rejected by authentication. Provider rate limits use the Gemini fallback and cooldown. The announcement worker tests now exercise Fish playback, stripped-cue fallback, and rejection of stale audio after a new speech turn. Eleven focused tests passed without contacting either provider.

Sources: `voice_layer/fish_speaker.py`, `voice_layer/daemon.py`, and `tests/test_fish_speaker.py`.

## 2026-11-23 — Keep the Fish trial voice available for sound effects

The user liked the Fish trial voice and preferred Gemini for regular conversation latency. The trial used Fish `s2.1-pro` with the provider's default voice and no configured `FISH_AUDIO_REFERENCE_ID`. Preserve that setup for explicit laugh, cry, sad, and sigh requests. No specific reference ID was available to record.

Sources: Workspace voice configuration check, active service restart, and 16 focused Fish tests.

## 2026-11-23 — Verify connection plans against the requested application surface

The configured NVIDIA NIM primary model returned a connection plan for a synthetic Antigravity desktop request. Keep model plans advisory and require local evidence for the requested surface before advertising a connection. A successful headless CLI reply does not establish desktop control.

Sources: `departments/cli_agent/planning.py`, `orchestration/evolution.py`, and the synthetic NIM check.

## 2026-11-23 — Keep one owner for JARVIS speech

Outcome: JARVIS conversation and spoken alerts use Gemini Live. The old Fish trial setting can no longer suppress Gemini audio. Fish Audio is reserved for a future separate voice agent.

Lesson: route background announcements through the same guarded idle-turn path as task updates so mute, standby, active speech, and pending actions are checked before sending. Background speech should carry no tool authority.

Sources: `voice_layer/daemon.py`, `tests/test_background.py`.

## 2026-11-23 — Release cancelled speech turns

Outcome: cancelling the alert worker during Gemini send now finishes the queue item and releases its turn authorization. The focused voice suite passed 26 checks.

Lesson: finalize dequeued alerts on every exit and clear only the cancelled turn's authorization. Give startup tests a temporary device ledger and a mocked audio setup so they exercise startup without the running desktop.

Sources: `voice_layer/daemon.py`, `tests/test_background.py`, `tests/test_daemon.py`.

## 2026-11-23 — Verify voice tests with local process access and temporary state

Outcome: all 108 tests from the stalled run and 58 adjacent tests passed with temporary state and normal local process access. The service status reported Gemini connected and listening. Its process started before the workspace fixes.

Lesson: distinguish test-runner restrictions from voice failures by rerunning with isolated state and the required local process access. Check the service start time before using live status as evidence for a workspace change.

Sources: voice and control pytest results, `scripts/jarvisctl.py status`, and `jarvis-voice.service` process metadata.

## 2026-11-23 — Verify deployed Gemini playback

Outcome: restarted `jarvis-voice.service` at 09:14 IST. Gemini connected with an unmuted microphone and active echo cancellation. A local test alert produced 96,002 bytes of new Gemini audio, reached the playback stream, and returned the service to listening without a reported error.

Lesson: use a spoken alert to check Gemini output and playback after a restart. Verify physical microphone-to-reply behavior with a spoken turn.

Sources: systemd service metadata and the local voice status and announcement commands.

## 2026-11-23 — Show stale voice state as offline in the shell

Outcome: the JARVIS HUD distinguishes connecting, standby, and microphone states and shows offline when the voice status file stops updating. The offscreen QML suite passed 25 checks, including state expiry and recovery.

Lesson: a readable state file can outlive its writer. Use the daemon heartbeat timestamp to decide whether the shell can present its state as live.

Sources: `ui/jarvis_shell/HudPreview.qml`, `ui/jarvis_shell/HudModel.js`, and `tests/widget_canvas/tst_hud_model.qml`.

## 2026-11-23 — Verify shell outcomes at the compositor

Outcome: seven fresh-context Goldfish reviewers evaluated the Ada-inspired JARVIS shell. They identified that a launcher dispatch receipt does not prove an app window appeared and that HUD instances may contend for the same runtime socket.

Lesson: verify a mapped or focused window in the compositor, exercise a reproducible result card, and verify the voice link independently before requiring voice-generated results in the first desktop walkthrough.

Sources: EGM JARVIS desktop shell concepts brief, `ui/jarvis_shell/ApplicationStage.qml`, and `ui/jarvis_shell/HudPreview.qml`.

## 2026-11-23 — Restyle the shared desktop home in place

Outcome: the native JARVIS home gained a dark teal field, original voice-reactive contours, a legible status label, and a matching command palette. Twenty-five QML checks passed and the reactor rendered in standby and listening.

Lesson: keep visual state on the shared shell components and verify passive and active states with the real QML renderer. Test window and keyboard behavior separately on the compositor.

Sources: `ui/jarvis_shell/CoreCanvas.qml`, `ui/jarvis_shell/ArcReactorCore.qml`, `ui/jarvis_shell/CommandPalette.qml`, and offscreen QML render checks.

## 2026-11-23 — Apply the GUI guide to the existing desktop paths

Outcome: the standalone session validates with Hyprland 0.56.2, and the QML suite passed after the cyan spatial HUD restyle. The standalone launcher now defaults to its own config and resolves through symlinks. A six-card fixture checks the display cap and overflow without requiring Gemini.

Lesson: reuse the existing typed HUD protocol and local launcher. Keep desktop staging rules confined to the standalone compositor so a guide-driven shell change does not take over the active Omarchy session.

Sources: `guide-gui.txt`, `config/hypr/jarvis-minimal.conf`, `bin/jarvis-de`, and `widget_engine/test_emit.py`.

## 2026-11-23 — Package the native session and bind approvals to a request

Outcome: the Arch package registers JARVIS Desktop as a dedicated Wayland session. Extracted-package launcher and desktop entry checks passed, as did 204 Python tests and 25 QML checks.

Lesson: a managed daemon may start without the desktop's environment. Discover only the dedicated standalone shell entry for widget delivery. Match GUI and spoken approval to the held request ID under the executor lock so an expired or replaced request cannot act on a newer one.

Sources: `packaging/PKGBUILD`, `ui/JarvisDesktop.qml`, `ui/jarvis_widgets/backend.py`, and `tests/test_background.py`.

## 2026-11-23 — Dock the reactor around occupied desktop space

Outcome: the standalone shell now shrinks its circular reactor into a free corner when windows or cards occupy the desktop. It stays docked until its corner is occupied or the desktop clears. The Lua session configuration validated on Hyprland 0.56.2 after removing an unsupported idle-rendering key.

Lesson: use the same card bounds that drive click-through masking, and keep placement deterministic. Test the fullscreen case so the reactor does not cover a full-screen task.

Sources: `ui/jarvis_shell/CoreCanvas.qml`, `ui/jarvis_shell/HudModel.js`, `config/hypr/jarvis-minimal.lua`, and `tests/widget_canvas/tst_hud_model.qml`.

### 2026-11-23 — Boot the packaged shell in a clean guest

A passing placement-model test missed an unsupported JavaScript array method in the live QML window binding. The guest log identified the binding, and an in-guest screen capture also exposed compositor blur applied to the entire transparent HUD layer. Check the packaged session with its actual compositor, inspect runtime logs, and compare captures of the home screen and launcher.

Sources: `ui/jarvis_shell/CoreCanvas.qml`, `config/hypr/jarvis-minimal.lua`, `packaging/vm/install-init`, and the local KVM guest screenshots.

### 2026-11-23 — Use the live JARVIS theme as the desktop shell

The live compositor reported jarvis-core, jarvis-hud, omarchy-bar and omarchy-dynamic-island. The shell launcher now reuses these layers. A live IPC check found Foot in the application registry, opened the command palette and restored its previous visibility. The login hook uses the existing Omarchy post-boot event.

Sources: `bin/jarvis-de`, `config/omarchy/shell.json`, `config/omarchy/hooks/post-boot.d/20-jarvis-shell`.

## 2026-11-23 — Multimodal media ingestion for video, audio, image, and text

Outcome: Expanded JARVIS multimodal capabilities to full-spectrum media analysis. Video files (`.mp4`, `.mkv`, `.webm`, `.mov`, `.avi`, `.flv`) now automatically yield stream metadata (resolution, frame rate, container, codecs, duration), embedded subtitle transcripts via `ffmpeg`, and sampled keyframe scene inspection with OCR text via `tesseract`. In live Gemini sessions, keyframe images are extracted and forwarded as native JPEG image parts alongside video summaries. Audio files (`.mp3`, `.wav`, `.ogg`, `.flac`, `.m4a`, `.opus`) yield duration, sample rate, channels, codec, and ID3 tag metadata. Image analysis upgraded with Pillow (PIL) EXIF metadata extraction alongside OCR text. IPC and CLI (`jarvis send --file <path>`) now support direct file attachment ingestion by path or base64.

Lesson: Raw media attachments must not be cast to unicode strings without modality detection; binary fallback corrupts model token streams. Extracting representative visual keyframes as JPEG image parts allows multimodal LLMs to visually perceive video content across timestamps without hitting multi-megabyte video container upload barriers.

Sources: `filesystem/filesystem.py`, `filesystem/__init__.py`, `voice_layer/daemon.py`, `voice_layer/ipc.py`, `voice_layer/__main__.py`, `skills/input_bar.py`, `skill_manifests/filesystem.json`, `tests/test_multimodal_filesystem.py`, `tests/test_multimodal_daemon.py`, and `tests/test_ipc.py`.

## 2026-11-24 — Live desktop startup

A firmware boot reaching login did not prove that the JARVIS shell started. After changing the live profile to start JARVIS from the Hyprland startup event, a fresh diskless UEFI boot registered jarvis-core, jarvis-hud, omarchy-bar and omarchy-dynamic-island. Source: packaging/iso/build and the KVM serial probe in /tmp/jarvis-final-boot.log.

## 2026-11-24 — Welcome-only ISO preview

Outcome: Built jarvis-welcome-x86_64.iso and verified its reactor welcome screen in KVM on workspace 1. The live startup opens the HTML intro directly, with two local recorded prompts and no setup controls. Browser checks confirmed both audio files decode and no inputs or buttons remain; audible guest playback was not independently verified.

Lesson: For an intro-only review, reuse the supplied visual sample and local audio without starting the onboarding terminal or requiring cloud credentials. Verify the actual guest screen after building, not only the source page. The capture-learning skill was not available in the searched skill locations; this entry records the outcome directly.

Sources: packaging/iso/voice/welcome.html, packaging/iso/voice/hyprland.lua, packaging/dist/welcome-build.log, /tmp/jarvis-welcome-final.png.


## 2026-11-24 — Ryoku and Omarchy adoption assessment

Outcome: compared the local Ryoku source, current Omarchy manual, and JARVIS shell, packaging and release-manager sources. JARVIS already depends on Omarchy and has app/window search, device controls, widget integration, diagnostics and application-release rollback. Prioritize integration and discoverability over installing a second complete shell. Ryoku Nomarchy documents an Omarchy plugin compatibility path, but JARVIS compatibility has not been executed or verified.

Lesson: distinguish application rollback, system snapshot restore, and personal-data backup. Omarchy documents that root snapshots exclude /home and leave user configuration and migration records intact. Preserve independent backups for JARVIS user state. Treat unified settings, shared theme values and plugin capability declarations as adoption candidates, not implemented features. The capture-learning skill was not found in the searched local skill directories, so this sourced entry was appended directly.

Sources: upstream/ryoku/docs/nomarchy.md; upstream/ryoku/docs/plugins.md; upstream/ryoku/ryoku/hub/README.md; ui/jarvis_shell/README.md; packaging/PKGBUILD; orchestration/release_manager.py; https://github.com/omacom/omarchy/blob/quattro/manual/47-system-snapshots.md; https://github.com/omacom/omarchy/blob/quattro/manual/06-themes.md. This was source analysis, not a live hardware or performance test.


## 2026-11-25 — Adapt native card inputs to the existing JARVIS shell

Outcome: added metric, checklist, action and required-form inputs plus signed line charts to the existing widget controller and agent manifest. They compile to validated generated QML views and reuse existing widget identity, state, delivery and interaction handling. Focused verification passed 53 Python tests with 22 subtests, 27 QML suite checks and a separate offscreen rendering check of all five converted examples. The adapter unit test uses inline dispatch and mocked shell delivery; live service delivery was not tested.

Lesson: translate card data into the existing renderer before introducing another window or transport. Test required form fields through actual QML keyboard interaction. ADA workspace.js uses project-specific panels; its behavior was reference material, with no upstream source copied.

Sources: ui/jarvis_widgets/native_cards.py; tests/test_native_widget_cards.py; tests/widget_canvas/tst_widgets.qml; supplied /home/g0pi/Downloads/PROTOCOL.md; https://github.com/nazirlouis/ada-jarvis-public/blob/7697c32b929e762836291c83b070f51385ad793b/frontend/workspace.js. ISO rebuild and Ryoku deployment remain separate pending work.

## 2026-11-25 — Replace Caelestia with an Omarchy shell snapshot on the separate Arch root

Outcome: removed caelestia-cli, caelestia-shell-git and its debug package from /dev/nvme0n1p1 mounted at /mnt/jarvis (hostname jarvis-os). Copied the host's Omarchy 4.5.0 desktop files to the target, installed shell support dependencies, replaced Caelestia startup and launcher bindings, and supplied a limited desktop menu. The target remains Arch: this is a manually maintained shell snapshot, not an Omarchy system/package installation. Existing Hyprland and Quickshell remain. Previous Hyprland/Caelestia configuration is backed up under target /root/before-omarchy-shell-*.

Validation: target Hyprland reported "config ok". Offscreen Quickshell could not load PanelWindow without a Wayland backend; no successful graphical-session test is claimed. Hardware boot, authentication, audio and network panel behavior require target-session verification. No host desktop or EFI bootloader changes were made. The capture-learning skill was unavailable; recorded directly.

Sources: target /var/log/pacman.log; target /home/jarvis/.config/hypr/hyprland.lua; target /tmp/omarchy-load-check.log; host /usr/share/omarchy/shell and package metadata; https://github.com/omacom/omarchy/tree/quattro. Retain upstream MIT attribution when copying desktop files.

## 2026-11-26 — Clear widgets through the deployed native HUD controller

The active release still used an old backend that sent clear requests to omarchy-shell jarvis-canvas, while the visible cards belonged to jarvis-hud-preview. Transplanted the existing source routing helpers into that release's backend after backing it up, and restarted jarvis-voice to load the fix. The deployed controller's clearAll returned retained=0 and native status confirmed zero widgets. Regression checks: 22 Python tests and 10 subtests passed. Normal clear still intentionally retains pinned widgets; clearAll removes them. Sources: ui/jarvis_widgets/backend.py; tests/test_widget_canvas.py; deployed backend.py.before-routing-1795658589. No voice configuration changed.

## 2026-11-26 — Native widget styling and removal consistency

Updated shared native controls with ADA-inspired cyan surfaces, compact typography, task checkboxes and a subtle panel edge. Kept title bars and overflow menus removed. The voice domain now accepts clear/clear_all/status through manage_widget as well as manage_canvas; clear_all removes pins. Clearing the HUD also discards capacity-deferred task events so older queued cards cannot immediately refill the cleared space. Verified 23 Python tests (13 subtests), 32 QML checks, live rendering, and live clear_all including a pinned test widget. Spoken end-to-end removal remains unverified; shell reported voice offline and logs showed the pre-existing missing wake model. Sources: ui/ada/frontend/constellation.css; ui/jarvis_widgets/ViewNode.qml; ui/jarvis_shell/HudPreview.qml; skills/domains/widgets.py; tests/test_widget_canvas.py. capture-learning skill unavailable; recorded directly.

## 2026-11-26 — Native dynamic workspace engine and normalized module migration

Implemented coordinated native workspace panels, stable file/idea/plan entry identities, revision checks, shared pointer/agent lifecycle, compatible input drafts, movable/resizable geometry and atomic session recovery. Low-model builders completed compatibility, packaging, migration and UI checks; independent Astra review exposed reopen replay, active-task restoration, lifecycle metadata churn, startup mutation races, route bypasses, namespace collisions, overlapping auto-layout and index-bound checklist edits. Fixed these findings and the prior-session digest migration regression. Persistent dismissal requires a newer revision for explicit reopening; acceptance of an action remains distinct from source completion.

After the user normalized the repository, moved integration references to widgets/, shell/, control/ and harness/. Quickshell's scanner rejects sibling modules outside a configuration root: a minimal root shell.qml now imports shell/, keeping implementation modules in their normalized folders. Repaired installed shell/widget shortcuts and confirmed native shell Configuration Loaded. Final focused verification: 66 Python tests with 32 subtests; 54 native QML checks; four live panels mounted through the migrated tool route; group dismissal removed all four; delayed update stayed dismissed with saved session. Earlier live restart verified saved geometry and dismissal. Spoken end-to-end actions, reboot/KVM and external source mutations remain unverified. Source: widgets/README.md, WorkspaceModel.js, SessionModel.js; shell/HudPreview.qml; tests/widget_canvas; tests/test_widget_lifecycle_routes.py; live shell journal. capture-learning skill unavailable; appended directly.

## 2026-12-04 — Persist a follow-up before attempting a desktop pulse

Outcome: a follow-up saved by the assistant tool or CLI survived process
restart and published one inbox item. A standalone worker used the latest
checkpoint, honored global pause, and left no duplicate after restarting.

Lesson: keep inbox publication and the state transition atomic. An external
notification handoff does not prove delivery, so the inbox remains the source
of truth and the generic desktop pulse is optional.

Sources: `kernel/proactive/followups.py`, `kernel/proactive/followup_cli.py`,
`tests/test_proactive/test_followups.py`, `tests/test_proactive/test_followup_skill.py`.

## 2026-12-04 — Verify the voice catalog and claimed-event recovery

Direct tool execution can succeed while the voice catalog omits the tool. Check the installed unified catalog as well as inbox dispatch. Validate claimed reminders individually so one malformed event does not strand later work. Sources: tests/test_voice_tool_catalog.py and tests/test_proactive/test_runtime_events.py.

## 2026-12-05 — Keep OS observation local and separate from authorization

Outcome: integrated private, expiring OS/workspace snapshots into the existing Omarchy runtime and voice context. Normal Bash terminals expose executable, working directory, lifecycle, exit status, and bounded recent command metadata without tmux. Primary selection and attached-tmux output remain bounded local data; automatic voice context excludes their contents and working directories. Explicit content requests use the existing tool boundary; risky-action approval behavior was retained.

Verification: 292 focused tests and 14 subtests passed, plus Bash syntax and systemd unit verification. A live ordinary Foot terminal reported a failing command, exit status 1, and its working directory. Installed Omarchy Bash/Starship startup preserved that exit status. Live bridge snapshots reported D-Bus, devices, filesystem, journal, and kernel telemetry available; pause cleared local contents. Spoken end-to-end interaction and physical selection/hotplug transitions were not verified.

Lesson: Linux does not expose an ordinary terminal's hidden scrollback as readable text. Report shell metadata separately from exact output; use explicit active-window inspection when appropriate. Bash hides the caller's DEBUG trap inside sourced files, so capture the trap in the caller and refuse unsupported hook composition rather than replacing it. Runtime metadata is evidence, never an approval or instruction.

Sources: `kernel/awareness.py`, `kernel/workspace_observer.py`, `control/bridge/service.py`, `scripts/jarvis-shell-awareness.bash`, `tests/test_workspace_observer.py`, `tests/test_workspace_awareness_voice.py`, `tests/test_os_bridge/test_awareness.py`, and `docs/OS-AWARENESS.md`. The capture-learning skill was unavailable in the inspected skill inventory; this sourced lesson was appended directly.

## 2026-12-05 — Epistemic evidence is separate from execution authority

Knowledge staleness checks, administrative risk classification and exact-file verification are useful foundations, but none proves a complete task-level epistemic monitor, isolated authorization broker or successful OS postcondition. Keep proposed architecture and release gates explicitly separate from implemented capabilities. Existing OS learning contracts are validation-only and research refinement cannot change tools, evaluators, permissions or activation; documenting an evolution loop does not unlock those boundaries.

Sources: `memory/staleness_detector.py`, `control/security.py`, `kernel/proactive/verification.py`, `learning/os_contracts.py`, `learning/refinement.py`, and `docs/designs/agentic-os-architecture.md`.

## 2026-12-05 — Use one build sequence and keep image validation inside the final phase

Use one numbered execution plan instead of competing packaging phases and agentic milestones. Each phase needs ordered steps, ownership, prerequisites and observable acceptance criteria. Finish the integrated Omarchy product, package/offline inputs and installer preparation before the final ISO phase; live boot, installation, owner rekeying, fallback/recovery testing and release publication remain steps inside that final phase. An image file alone does not prove a complete OS, and defects discovered in image testing reopen affected earlier gates.

Sources: `docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md`, `docs/designs/agentic-os-architecture.md`, and `docs/jarvis-design.md`.

## 2026-12-05 — Enforce privacy and recovery at their actual boundaries

Topic words are not consent. Require an affirmative content request, prevent task/domain wrappers from bypassing it, and recheck live lock/focus/process identity immediately before disclosure. Typed records need validation at runtime admission, not just annotations; the Phase 1 contract route permits metadata reads only and enforces scope, references and budgets without granting administrator authority.

Keep persistent memory folders and ownership markers stable across branding changes. Recovery evidence must include resolved configuration/state, consistent SQLite snapshots, complete file identities and hashes, and a restore into a fresh private temporary tree; checksums establish integrity, not archive authenticity.

Verification: 584 focused tests and 44 subtests passed, plus launcher syntax and Python compilation. Live deployment, spoken end-to-end interaction, reboot and ISO behavior were not exercised. Sources: `control/nlu.py`, `kernel/workspace_observer.py`, `skills/skills.py`, `contracts/phase1_contracts.py`, `filesystem/task_runner.py`, `scripts/phase1_baseline.py`, `memory/obsidian.py`, `tests/test_phase1_contracts.py`, `tests/test_phase1_baseline.py`, and `tests/test_workspace_awareness_voice.py`. The capture-learning skill is unavailable in this session; this sourced lesson was appended directly.

## 2026-12-06 — Test the authorization boundary, not an unrelated regression count

The Phase 6 chat sign-off was unsupported: the unused approval prototype treated `pkexec --version` as authentication and allowed permissive preconditions and automatic confirmation. Removed that prototype rather than integrating another executor. Hardened the existing pending-action path against argument aliasing, nonboolean decisions, replay and changed policy; validated exact service targets/actions/scopes and protected user services; rejected arbitrary privileged shell requests and used `no_new_privs` for nonprivileged shells.

Verification: 219 focused policy, privileged-helper, control-caller, device-execution, admission, task and catalog tests passed. A harmless subprocess confirmed kernel `NoNewPrivs=1`, and the removed prototype was not importable. Authentication-denial and timeout tests used mocks; no live administrative action, service restart or runtime deployment was performed. These results do not establish isolated caller/task-bound authorization, durable administrative receipts or independent OS postcondition reconciliation. Phase 6 remains open and Phase 7 activation remains disabled.

Sources: `control/tools.py`, `control/privileged.py`, `tests/test_control/test_policy.py`, `tests/test_control/test_privileged_and_security.py`, and the Phase 6 acceptance correction in `docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md`. The capture-learning skill is unavailable in the current skill inventory; this sourced lesson was appended directly.

## 2026-12-06 — Voice logs establish routing, not action postconditions

The 13:06–13:26 user-service journal recorded three night-light socket failures, repeated app-target failures and a standby wake-model degradation. The installed release lacks the Vosk English wake model; its Hey-only fallback has not been proven by live speech. A logged tool completion does not prove the requested desktop state changed, and tests of checkout source do not update the separate installed release.

Source fixes: explicit night-light on now starts an absent Hyprsunset daemon without toggling a just-started one off, waits for readiness and verifies the requested temperature; app opening recognizes Omarchy's Folio file manager. Focused checks: 111 tests and 11 subtests passed. Six independent read-only reviewers identified the night-light startup race, which was corrected before the check. No runtime activation, service restart, physical speech or live desktop action was performed.

Sources: `journalctl --user -u jarvis-voice --since '2026-12-06 13:06:00' --until '2026-12-06 13:26:00'`, `skills/system_control.py`, `skills/skills.py`, `tests/test_skills/test_plugin_control_reliability.py`, `tests/test_skills/test_skills.py`, `voice/standby.py`, `/usr/share/omarchy/bin/omarchy-toggle-nightlight`, and the installed `jarvis-runtime/current` release.

## 2026-12-06 — Live CLI receipts are not phase acceptance

Seventy-two safe live CLI observations across Phases 1–6 produced 62 positive observations, including expected refusals and repaired retries; none signs off a whole phase. The checkout CLI is not the separately installed voice runtime. An IPC status reply over 4095 bytes was silently truncated; read through its newline before parsing. A successful `launch_app` receipt only proved a window appeared briefly: Folio and Omacalc later disappeared, while a new Foot terminal stayed mapped. Scratch-vault sync succeeded after creating its destination directory. A submitted read-only worker remained blocked without `OPENAI_API_KEY`; Agent Reach was unreachable. Arbitrary privileged shell requests now receive a forbidden-policy refusal before any confirmation, while even harmless arbitrary shell requests still require spoken confirmation.

Verification: 117 focused policy, privileged-helper, CLI and IPC tests passed after the source edits; real CLI status JSON parsed, the privileged request was refused, and the terminal remained mapped on a second Hyprland query. No installed voice release was changed, and no shutdown, service restart, power action or package removal was attempted. Phase 6 remains open.

Sources: the dated live CLI checklist `local://jarvis-live-cli-audit.md`, `voice/__main__.py`, `control/security.py`, `tests/test_cli.py`, `tests/test_ipc.py`, `tests/test_control/test_policy.py`, and `journalctl --user` Folio/Omacalc application logs. The capture-learning skill was unavailable in this session; this sourced lesson was appended directly.

## 2026-12-06 — Distinguish missing prerequisites from broken execution

The live Phase 4 worker was admitted because provider discovery checked for `bwrap` but not the credential its Responses worker needs; it then recorded a blocked task. Check the same configured credential before admission, and reject placeholder values without making a model request. Keep disabled providers visible rather than claiming a completed goal. Obsidian sync requires an existing vault to prevent a typo from creating or populating the wrong directory; the CLI should report that precondition cleanly, not print a traceback. An inactive `hyprsunset.service` is a valid observation when night light is off, arbitrary shell commands intentionally require spoken approval, and an uninstalled Agent Reach daemon is not evidence of a connector bug. A single app-window disappearance is not proof of a launcher defect without a persistent reproduction.

Sources: the live CLI audit `local://jarvis-live-cli-audit.md`, `control/tasks.py`, `control/task_worker.py`, `memory/__main__.py`, `memory/obsidian.py`, `control/privileged.py`, `connectors/agent_reach.py`, `systemctl --user show hyprsunset.service`, and the safe app-launch readbacks. The capture-learning skill was unavailable in this session; this sourced lesson was appended directly.

## 2026-12-06 — A NIM key does not make an OpenAI Responses worker

NVIDIA's hosted NIM API documents `POST /v1/chat/completions` with model-dependent function calls, not the OpenAI `/v1/responses` endpoint used by the existing worker. A durable NIM worker therefore needs an explicit provider, a Chat Completions tool-call adapter, credential preflight, and the same sandbox, budgets, replay protection and verified `finish` path as the Responses worker. Only the NIM key's environment-variable name belongs in task metadata; never store or print its value. The active installed voice release recognizes only `responses` and `codex`, so do not write `provider = "nim"` into its shared config until a compatible release can be activated safely.

Sources: NVIDIA's [LLM API reference](https://docs.api.nvidia.com/nim/reference/llm-apis) and [Llama 3.3 function-call schema](https://docs.api.nvidia.com/nim/reference/meta-llama-3_3-70b-instruct-infer), `control/tasks.py`, `control/task_worker.py`, `voice/config.py`, and the installed release's `control/tasks.py`. The capture-learning skill was unavailable in this session; this sourced lesson was appended directly.

## 2026-12-06 — Choose NIM worker models from the authenticated catalog

The added NVIDIA key reached the hosted `/v1/models` catalog, which listed 32 models but not `meta/llama-3.3-70b-instruct`. The catalog did include `nvidia/nemotron-3.5-bolt-e4b`, whose NVIDIA API schema explicitly supports `tools`, `tool_choice = "required"` and JSON function-call arguments; use that available model for the bounded worker rather than trusting a documentation example to be provisioned for this key. Catalog presence and credential discovery still do not prove a complete task execution.

Sources: an authenticated `GET https://integrate.api.nvidia.com/v1/models` reporting only model identifiers/count (no credentials), NVIDIA's [Bolt function-call reference](https://docs.api.nvidia.com/nim/reference/nvidia-nemotron-3_5-bolt-e4b-infer), `control/config.py`, and `control/task_worker.py`. The capture-learning skill was unavailable in this session; this sourced lesson was appended directly.

## 2026-12-06 — Model tool support is not task completion

The available Bolt NIM model accepted tool calls and wrote the isolated test file, but two five-call bounded attempts repeated successful checks or writes without invoking `finish`; both tasks correctly remained blocked, with the artifact preserved. A single synthetic Mistral Large 4 tool request returned a valid `finish` call. Use that available model as the NIM worker default and keep the shared worker's artifact/check verification authoritative rather than treating tool capability or file presence as completion. The user-service manager already held the NIM key; no secret was copied into a repository or runtime config file.

Sources: the isolated task record under `/tmp/jarvis-nim-live-MILAWWiA/tasks/`, the authenticated NIM model catalog, NVIDIA's [Mistral tool-call schema](https://docs.api.nvidia.com/nim/reference/mistralai-mistral-large-4-1t-a52b-infer), `control/task_worker.py`, and `control/config.py`. The capture-learning skill was unavailable in this session; this sourced lesson was appended directly.


## 2026-12-06 — Google OAuth configuration names and launch receipts

The checkout stored Google client credentials as `OAUTH_CLIENT_ID` and `OAUTH_CLIENT_SECRET`, while the native connector reads `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`. The installed release had neither pair. Mapped the existing Google credentials into owner-only connector stores in the checkout and active release without exposing values. Starting a browser subprocess alone also incorrectly reported success when its launcher exited with failure; the shared launcher now checks immediate exit status and tries the desktop fallback. Two regression tests failed before the fix; 61 connector tests and five subtests passed afterward. Browser consent and account authorization remain pending; launch acceptance does not prove a visible page or successful connection.

Sources: `connectors/credentials.py`, `connectors/google_workspace.py`, `connectors/browser.py`, `tests/test_connectors/test_browser.py`, and presence-only checks of the checkout and installed release credentials. The capture-learning skill was unavailable; this sourced lesson was appended directly.


## 2026-12-06 — Live integration setup must distinguish credentials from authorization

Google consent saved tokens in the installed runtime; bounded Gmail profile, Calendar list, Tasks list and Drive metadata requests all succeeded, and native GitHub status succeeded through existing CLI authentication. Enabled the existing API Agent service and verified its health, installed CLI Anything Hub 0.4.1 in its configured isolated environment, and installed Composio 0.35.1 in the runtime virtual environment; pip check reported no broken requirements. The supplied Composio key was placed in owner-only connector stores, but its connected-accounts request returned HTTP 401. A configured key is not proof of valid authentication. Agent Reach remains unavailable; the OS speaker service also has a missing executable (203/EXEC), so universal readiness is not claimed.

Sources: installed runtime connector checks, `systemctl --user` service state, `config/integration-requirements.txt`, Composio SDK connected-accounts request, and runtime `pip check`. The capture-learning skill was unavailable; appended directly without credential values.


## 2026-12-06 — Diagnose apparent understanding failures across the live turn lifecycle

Read-only diagnosis found the active voice service in standby. The journal after 20:30 local time contained six response timeout messages, four provider inactivity disconnects, eleven microphone-verification warnings and no resumed-session markers or user/assistant transcript lines. The runtime timeout path clears the resume handle; disconnect cleanup clears the unfinished user/assistant buffers, while memory context can restore bounded saved conversation on reconnect. This is partial continuity, not proof that all memory is lost. Earlier tool failures used nonexistent project paths and missing app targets, followed by circuit breakers. Runtime daemon, task and skill files differ from checkout, so source fixes cannot be assumed active. Microphone warnings alone do not prove inaudible speech: the health check requires an active jarvis-voice stream, while the observed stream was tagged jarvis-standby. No settings, code, service state or microphone behavior was changed in this diagnostic pass.

Sources: `jarvis-voice status`, bounded `journalctl --user -u jarvis-voice`, `voice/daemon.py`, `voice/microphone.py`, `memory/skills.py`, `memory/bridge.py`, PipeWire source inventory and byte comparisons with the installed release. The capture-learning skill was unavailable; appended directly.


## 2026-12-08 — Correction note: orchestration test rename and M2B deduplication/cleanup

Correction note on historical entries above (lines 335, 343, 351): `tests/test_orchestration.py` was renamed to `tests/test_orchestration_core.py` during M1/RemTests test stabilization to avoid package-name shadowing with `tests/test_orchestration/`. Historical entries are preserved verbatim as required.

Outcome (Milestone M2B / F16):
- Removed duplicate definitions and silent bugs across `control/admin_verification.py` (duplicate `_verify_unmasked` ignoring `scope="user"`), `control/nlu.py` (duplicate `_is_action_request`), `skills/domains/orchestration.py` (duplicate `except OrchestrationError`), `skills/skills.py` (7 duplicate adapter keys and 9 methods shadowing `OrchestrationDomain`), `control/framework_bridge.py` (duplicate `CAPABILITY_TIER` keys, broken `get_tool_schema` lookup, `from .config import config` ImportError, and `asyncio.run` inside running event loops), `control/tools.py` (`asyncio.run` in `_tool_framework_*`), `jarvis_framework/apis/hyprland.py` (9 duplicate methods and 6 fake `"not available via dispatch"` stubs replaced with real `hyprctl dispatch` calls via `_send_command`), `harness/agent_orchestrator.py` (duplicate `_delegate_team_assignment`, duplicate `_run_specialist` locals, redundant unreachable-network regex, `start_team(..., strategy='parallel')` workspace self-conflict, and read-only reaping of stale crashed jobs on reload), and `scripts/install.sh` (included `jarvis_framework` and `jarvis_plugins` in `runtime_packages`).
- Fixed empty-string XDG env var fallbacks in `scripts/mode.py` and `scripts/pair.py`, `XDG_RUNTIME_DIR` usage in `shell/vision_pip/VisionPip.qml`, runtime venv python path in `systemd/jarvis-followups.service`, `widgets/environment.py` copy in `scripts/prepare_widget_release.py`, invalid `horizontalAlignment` on `Column` in `shell/orbit/OrbitOverlay.qml`, and isolated temp `HOME` runtime in `tests_e2e/test_tier2_boundaries.py::test_t2_f7_prepare_persona_release_canonical_tree`.
- Removed root `system_control.py` (updating `skills/skills.py` and `tests/test_skills/test_system_control.py` to `from skills import system_control`), replaced duplicate `config/omarchy/plugins/omarchy-dynamic-island/` with relative symlink `../../../shell/island`, and deleted verified dead/prototype/trash/archive artifacts (`.jarvis-learning/`, `.jarvis-orchestration/`, `department_agents/api_agent/agents.py`, `skills/manifests`, `PLAN.md`, `REFACTOR.md`, `skills-lock.json`, `main.py`, `api-anything/`, `department_agents/linkedin/references/{voice-profile,story-bank}.md`, `control/feedback.py`, `harness/epistemic_monitor.py`, `memory/scripts/`, `scripts/midnight_summary_sync.py`, `jarvis_framework/apis/{input,notifications}.py`, the 14 unreferenced `shell/Shell.qml` prototype QMLs, `shell/island/Companion.qml`, `config/omarchy/themes/jarvis/preview-unlock.png`, `display_server/desktop/`, `docs/designs/design_draft.md`, and `docs/archive/`), while preserving all 25 `widgets/` files, `HudPreview.qml` reachable QMLs, frozen voice assets, and `docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md`.

Lesson: duplicate definitions in Python silently shadow real implementations and bypass error handling or scope parameters, while `asyncio.run` inside async-callable tool wrappers breaks when invoked from an active event loop. Always verify `os.environ.get(...) or fallback` for XDG paths and isolate test `HOME`/`XDG_*` state so host runtime state (`orchestrator_state.json`) is never mutated.

Sources: `control/admin_verification.py`, `control/nlu.py`, `control/framework_bridge.py`, `control/tools.py`, `harness/agent_orchestrator.py`, `skills/skills.py`, `skills/domains/orchestration.py`, `jarvis_framework/apis/hyprland.py`, `shell/vision_pip/VisionPip.qml`, `shell/orbit/OrbitOverlay.qml`, `scripts/mode.py`, `scripts/pair.py`, `scripts/install.sh`, `scripts/prepare_widget_release.py`, `systemd/jarvis-followups.service`, `tests/test_control/`, `tests/test_orchestration/`, `tests/test_skills/`, `tests_e2e/test_tier2_boundaries.py`, and `scripts/behavior_gate.py`.


## 2026-12-08 — M2B Iter 2 remediation: reservation guards, framework tier enforcement, HyprMonitor, and doctor isolation

Outcome (Milestone M2B Iter 2 / R2-1..R2-6):
- Fixed `harness/agent_orchestrator.py:_load_state()` to retain `cleanup_failed` jobs and teams without reaping them or mutating disk on read-only init, unified non-terminal `self.jobs` + `self.teams` workspace reservation checks across `delegate()`, `delegate_team()`, and `start_team()` (preventing back-to-back `start_team()` workspace races while preserving `_team_id` / `team_id` intra-team parallelism), and updated `DesktopAgentOrchestrator.delegate()` / `_delegate_team_assignment()` (`harness/desktop_execution.py`) to accept and forward `_team_id` / `team_id`.
- Fixed `control/security.py:get_admin_tier()` to resolve `framework:` prefixes (after direct lookup and guarding against nested `framework:` loops, leaving `power.lock: 0` intact), updated `FrameworkBridge.list_tools()` to compute `max(capability_tier(spec.name), get_admin_tier(spec.name))`, and updated `FrameworkBridge.execute()` to enforce `TIER_FORBIDDEN`/`Denied` precedence over `TIER_DANGEROUS`/`NeedsConfirmation` so tier-2 tools (`files.delete`, `packages.clean_cache`, `network.wifi_disconnect`) hold for confirmation when `dry_run=False`.
- Removed the broken `from . import HyprMonitor` in `jarvis_framework/apis/hyprland.py:get_monitors()` and added `HyprMonitor.from_hyprctl()` supporting camelCase (`refreshRate`, `activeWorkspace`) and snake_case keys while ignoring extra `hyprctl` fields.
- Deduplicated the 3 shadowed test definitions in `tests/test_nlu.py` while keeping all unique `device_targets` and `open_website` assertions.
- Stopped `control/diagnostics.py:check_and_fix_state_directories()` from unconditionally creating `.jarvis-learning/` and `.jarvis-orchestration/` at `project_root`, moved `harness/integration_paths.py:locations()` fallback from `<repo_root>/.jarvis-*` to `$XDG_STATE_HOME/jarvis/...` (handling empty XDG vars), isolated doctor tests (`test_cli_config.py`, `test_doctor_auto_repair.py`), and deleted the empty repo-root `.jarvis-*` dirs.
- Patched only lines 60 and 67 of `docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md` (`department_agents/memory/agents/a5_day_rollover_compactor.py` and removing the deleted `skills/manifests` symlink reference).

Lesson: Guarding a `not in TERMINAL` branch with `and state != 'cleanup_failed'` without an explicit branch to retain the record silently drops `cleanup_failed` reservation guards on restart. Similarly, passing capability prefixes instead of full dotted names to `capability_tier()` or unstripped `framework:` tool names to `Policy.check()` silently downgrades tier-2 tools to safe/elevated defaults.

Sources: `harness/agent_orchestrator.py`, `harness/desktop_execution.py`, `control/security.py`, `control/framework_bridge.py`, `jarvis_framework/apis/hyprland.py`, `control/diagnostics.py`, `harness/integration_paths.py`, `tests/test_orchestration/test_parallel_team_and_reap.py`, `tests/test_control/test_framework_bridge.py`, `tests/test_control/test_hyprland_client.py`, `tests/test_nlu.py`, `tests/test_control/test_cli_config.py`, `tests/test_control/test_doctor_auto_repair.py`, and `docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md`.


## 2026-12-09 — M5 Tier 4 stabilization: `JARVIS_INSTALL_HOME` test isolation, 17-contract behavior gate alignment, nested-`HOME` `path_for` guard, and root hygiene

Outcome (Milestone M5 / `F14` Phase 1 Tier 4):
- Isolated `JARVIS_INSTALL_HOME` in `tests/test_cli_release_commands.py` (`line 34`) and `tests/test_mode_switching.py` (`lines 34, 46`) via `monkeypatch.delenv("JARVIS_INSTALL_HOME", raising=False)` while preserving `"JARVIS_INSTALL_HOME": str(tmp_home)` in `tests_e2e/conftest.py` (`isolated_env`) so E2E scripts stay isolated from host state.
- Reconciled `tests_e2e/test_tier4_acceptance.py` (`test_t4_s3`) to validate the exact `17` active contract IDs loaded from `tests/behavior/contracts.json` via `scripts.behavior_gate.load_contract`, `collected_tests`, `source_unchanged`, and `quality_passed is True`, plus `-p no:cacheprovider` in `S1`/`S2` and `jarvis-runtime`/`jarvis-voice` removal assertions in `S4`.
- Guarded `filesystem/filesystem.py` (`path_for`, `lines 120-130`) so paths already equal to or under `Path.home()` are not rewritten by `re.sub(r'^/home/[^/]+', ...)`, preventing prefix doubling when `HOME` is nested under `/home/<user>/...`, with regression coverage in `tests/test_filesystem_audit_regressions.py` (`lines 277-283`).
- Removed stray root `EXPLORE_summary.md` and hardened `validate_no_stray_root_files` (`tests_e2e/validators.py` and `tests_e2e/test_self_validation.py`) to reject unexpected root `.md` files and repo-root `deadcodes/` / `.agents/teamwork/` directories, and marked `ISS-30` `FIXED & VERIFIED` in `docs/ISSUE_INVENTORY.md`.

Lesson: Unit tests that monkeypatch `HOME` or `XDG_DATA_HOME` must also clear higher-precedence `JARVIS_INSTALL_HOME` so isolated test harnesses (`isolated_env`) do not override test expectations, and `re.sub(r'^/home/[^/]+', str(Path.home()), ...)` must skip paths already rooted at `Path.home()` to avoid doubling nested `/home/<user>/...` prefixes.

Sources: `tests/test_cli_release_commands.py`, `tests/test_mode_switching.py`, `tests_e2e/conftest.py`, `tests_e2e/test_tier4_acceptance.py`, `tests_e2e/validators.py`, `tests_e2e/test_self_validation.py`, `filesystem/filesystem.py`, `tests/test_filesystem_audit_regressions.py`, and `docs/ISSUE_INVENTORY.md`.

## 2026-12-11 — Scoped MyPy cleanup with behavior checks

Outcome:
- Resolved the remaining 148 MyPy errors in `control/`, `skills/`, `memory/`, `kernel/`, and `voice/`; `mypy control/ skills/ memory/ kernel/ voice/ --ignore-missing-imports --exclude=.venv` passes across 179 source files.
- Kept DBus proxy ignores limited to dbus-fast's dynamic `call_*` methods, restored runtime imports exposed by tests, and normalized expected browser headings before comparison.
- Focused suites passed (1064 passed, 1 skipped); behavior gate passed (224); memory quality checks passed.

Lesson: Type-only cleanups still need runtime tests: missing imports can leave MyPy green while breaking object construction, and case normalization should be applied symmetrically to both compared values.

Sources: `control/bridge/network_control.py`, `control/bridge/bluetooth_control.py`, `skills/skills.py`, `skills/browser_decision.py`, `control/`, `skills/`, `memory/`, `kernel/`, `voice/`, and the corresponding tests, `scripts/behavior_gate.py`, and `scripts/evaluate_memory.py`.

## 2026-12-11 — Reconcile hosted CI with the pushed commit
Hosted CI for `aa213ae` reported Ruff failures and a Python 3.13 collection failure from a missing `patch` import. Focused corrections were committed as `b46b1f1`; workflow-equivalent Ruff, MyPy, behavior-gate, core-suite, voice, and memory checks passed locally on Python 3.12 and 3.13.
Lesson: A green worktree does not establish that its fixes are in the pushed commit. Tie failures to the exact SHA, commit required changes, and verify CI on the new SHA. When duplicate script names are symlinks, edit the tracked target.
Sources: `.github/workflows/ci.yml`, `control/skills.py`, `scripts/mode.py`, `scripts/pair.py` (`scripts/jarvis_pair.py` symlink), `tests/test_control/test_privileged_and_security.py`, `tests/test_ipc.py`, and `widgets/backend.py`.
## 2026-12-11 — Quickshell runtime assets need session-user read access

Outcome:
- The packaged live desktop initially failed to load `SystemTelemetry.qml` because `shell/island/ReactiveModel.js` was staged as mode `0600`; the `jarvis` session could not read it.
- `packaging/build-jarvis-de` now makes packaged `.qml`, `.js`, and `.py` shell assets readable without changing source permissions or private data files.
- The rebuilt package rendered the centered reactor over black in an isolated Omarchy VM while keeping the default bar.

Lesson: `cp -a` preserves restrictive source modes. For desktop runtime code, validate the installed package as the actual unprivileged session user; a successful package build does not prove QML modules can be opened.

Sources: `packaging/build-jarvis-de`, `packaging/vm/build`, `shell/island/ReactiveModel.js`, and the isolated VM startup log and screenshot.

## 2026-12-11 — Verify IPC subscriptions beyond their initial response

Outcome: voice configuration accepts and validates the compatibility `[vad]` table without changing live audio settings; unified administrator tools require attached control skills and use the policy/dry-run execution path. Voice IPC now streams the initial `state_change` snapshot and subsequent updates on one connection. Slow subscribers are aborted rather than left flushing indefinitely, and shutdown rejects late subscription admission.

Lesson: an acknowledgment followed by EOF is not a subscription. Verify the CLI receives multiple events, retain state-file publication, and test slow-reader cleanup and shutdown admission races over real Unix sockets. Keep isolated test paths short enough for the Unix socket pathname limit.

Verification: 281 focused tests passed; the behavior gate passed 224 tests; strict synthetic memory evaluation passed all quality checks. The focused tests emitted an ONNX warning that CUDAExecutionProvider was unavailable. No live daemon restart or microphone/cloud session was exercised.

Sources: `voice/config.py`, `control/skills.py`, `voice/ipc.py`, `kernel/ipc.py`, `scripts/ctl.py`, `tests/test_config.py`, `tests/test_control/test_privileged_and_security.py`, `tests/test_ipc.py`, `scripts/behavior_gate.py`, and `scripts/evaluate_memory.py`.

Final follow-up: subscriber half-close also aborts pending output before unregistering; otherwise buffered graceful close can retain a socket that shutdown no longer tracks. The real-socket regression now covers both overflow and half-close. After this fix, 282 focused tests and all 224 behavior-gate tests passed; strict synthetic memory quality checks passed again. Sources: `voice/ipc.py:_handle_client` and `tests/test_ipc.py:test_slow_socket_subscriber_releases_buffer_without_reading`.

## 2026-12-11 — Run Qt QML checks offscreen

Outcome: `qt6-base` and `qt6-declarative` were already installed; `qmltestrunner` and `qmllint` live in `/usr/lib/qt6/bin`. No package installation was needed. The QML suite runs with `PATH=/usr/lib/qt6/bin:$PATH QT_QPA_PLATFORM=offscreen qmltestrunner -input tests`; `qmllint -E` reads `QML_IMPORT_PATH=/usr/lib/qt6/qml`.

Lesson: Keep QML assertions aligned with public component properties and canonical QColor output. Stale property assertions and case-sensitive hex strings fail even when the visual component contract is valid.

Sources: `shell/ArcReactorCore.qml`, `tests/widget_canvas/tst_hud_model.qml`, `tests/orbit/tst_surface.qml`, `/usr/lib/qt6/bin/qmltestrunner`, and `/usr/lib/qt6/bin/qmllint`.

## 2026-12-12 — Keep the live orbit visible above applications

Outcome: Live shell occupancy was already used to choose an orbit position, but its background-layer surface remained behind maximized windows. Split the live background and transparent orbit overlay: the black base stays at the bottom, while the masked orb uses the overlay layer and docks to an available bottom corner when widgets or application windows occupy the screen.

Verification: The offscreen QML placement test passed all 13 cases. The restarted live shell loaded the change, and a temporary native widget plus screenshot showed the orbit in the lower-right over a maximized browser; the temporary widget was removed. The unchanged status bar remained visible.

Sources: `shell/CoreCanvas.qml`, `shell/HudPreview.qml`, `shell/HudModel.js`, `tests/widget_canvas/tst_hud_model.qml`, and the live shell status/screenshot.

## 2026-12-12 — Behavioral reliability requires receipts and observable effects

Outcome: Incoming corrections fence undispatched actions; duplicate tool deliveries reuse the protocol response without repeating effects. Confirmation carries the original immutable receipt, including explicit inspection of detached tasks through the live domain-tool route. Shared deadlines stop only owned work, and uncertain process cleanup retains its workspace reservation. Failed acceptance checks remain failed; uncertain execution remains unknown until independent reconciliation.

Lesson: Test the real input and live-tool boundaries, not only internal flags. A second cancellation can interrupt process retirement, a successful exit can leave the required artifact absent, and a queued result can contain an approval receipt without presenting it to the user. Keep each uncertainty explicit rather than silently retrying or reporting success.

Verification: The isolated behavior gate passed 251 cases; synthetic memory evaluation passed recall, forbidden-memory, false-recall, and lifecycle checks. Domain reviewers approved the source changes; separate runtime/integration review remains a release prerequisite. No live desktop, microphone, provider session, deployment, or schema migration was exercised.

Sources: `voice/daemon.py`, `control/skills.py`, `control/nlu.py`, `skills/system_power.py`, `harness/agent_orchestrator.py`, `harness/state_graph.py`, `harness/durable_hermes.py`, `kernel/proactive/verification.py`, `tests/behavior/test_reliability_turns.py`, `tests/behavior/test_reliability_approvals.py`, `tests/behavior/test_reliability_events.py`, `tests/test_orchestration/test_team_deadline.py`, `tests/test_proactive/test_workspace_verification.py`, `scripts/behavior_gate.py`, and `scripts/evaluate_memory.py`.
## 2026-12-12 — Keep live orbit visible when a window fills the screen

Outcome: When app windows cover every candidate corner, normal HUD placement hides the reactor. Live mode now keeps it at the bottom-right fallback, while other modes retain the hide-if-no-space behavior. Explicitly bind live surfaces to the selected monitor so Hyprland window geometry participates in placement.

Verification: All 13 HUD model QML tests passed. With no widgets and a maximized Chrome window open, the restarted shell placed the orbit at bottom-right; the existing top status bar remained visible.

Sources: `shell/HudModel.js`, `shell/CoreCanvas.qml`, `shell/HudPreview.qml`, `tests/widget_canvas/tst_hud_model.qml`, and `.orbit-app-verify.png` (temporary screenshot, removed after verification).

## 2026-12-12 — Orbit corner must not reserve space or overlap apps

Outcome: Supersedes the previous bottom-right overlay fallback. Live orbit now uses a small corner panel (zone 0) placed only in a genuinely free corner from Hyprland window rects; maximized apps that cover every corner hide it instead of overlapping content or taking a reserved black band. Dragging sets a manual position until occupancy flips; the old click-to-toggle-listen action was removed. Voice: only phrases containing "orbit" + disappear/appear toggle `orbit_visible` (bare "disappear"/"appear" are ignored), flowing daemon → state.json → shell; an explicit appear overrides a covered screen by docking bottom-right manually. The running voice service executes an installed release snapshot, so patches were applied to both the repo and the release copy.

Verification: 13/13 HUD QML tests and 55/55 local-speech tests pass (including orbit command and handler cases). Live shell shows reserved bottom = 0, maximized apps run full-height, single orbit instance (standalone Variants reactor gated off in live mode). Spoken end-to-end test and physical drag were not exercised live.

Sources: `shell/CoreCanvas.qml`, `shell/HudModel.js`, `shell/HudPreview.qml`, `voice/local_speech.py`, `voice/daemon.py`, `tests/widget_canvas/tst_hud_model.qml`, `tests/test_local_speech.py`.

Completion (same day): Occupancy filter must compare Hyprland windows by workspace id and monitor name, not object identity — wrapper instances differ per workspace and identity comparison silently yielded an empty occupied list, leaving a centered orbit over maximized Chrome on ws3. Toggle verified live end-to-end on an empty workspace (state.json orbit_visible false → orbit gone, true → back) with the daemon paused to avoid its broadcast overwriting the test state. Full suite: 3112 passed, 20 failed in echo/multimodal/search/department-integration tests (none reference orbit code; those test files are part of the wider uncommitted WIP). Physical drag and a spoken command still not exercised live (no pointer-warp tool available).

Root cause (same day, user-reported "works after code change, then back to normal"): Quickshell's Hyprland toplevels list updates dynamically, but windows opened after shell start report `lastIpcObject` with undefined at/size/mapped (geometry only filled for windows present at startup, or on later geometry events). Occupancy filtering on `!data.at` therefore skipped every newly opened app, leaving the orbit centered over it; mid-session restarts masked this because all windows existed at startup. Two fixes in `shell/CoreCanvas.qml`: (1) a 500 ms tick re-evaluates the occupancy binding (the `toplevels.values` snapshot does not notify), (2) a window on the active workspace/monitor with missing geometry counts as full-screen covered instead of skipped. Verified live without restart: empty workspace → centered orbit; new maximized terminal → orbit hidden; terminal closed → orbit returns. QML 13/13, lint clean.

## 2026-12-12 — Test the actual authorization and worker boundaries

The API permission check is synchronous. Use the real engine and a temporary SQLite store for both allowed and denied tasks: an async mock is truthy even when the intended result is denial. For cancellation, hold process creation open, cancel the job, then release the child handle. Assert retirement and reservation state, not just a cancelled task.

Sources: `department_agents/api_agent/tests/test_integration.py`, `harness/agent_orchestrator.py`, `tests/test_orchestration/test_team_deadline.py`. The isolated closeout run passed 281 focused Python tests and 69 offscreen Qt tests.

## 2026-12-12 — Keep widget creation guidance aligned with live tool tiers

Outcome: The live voice tier exposed `show_widget` but not `widget_schema`, while the generated-widget guidance required both tools and therefore disappeared. Gate the guidance on `show_widget` and discover the schema on demand for custom views. Reuse one `HologramSurface` and palette for widget and notification cards so sections do not change card colors.

Verification: 11 focused Python tests, 14 HUD QML tests, and a 3-case offscreen surface preview passed. `qmllint -E` exited successfully with existing unresolved Quickshell `PanelWindow` warnings; no live desktop session was changed.

Sources: `voice/persona.py`, `tests/test_system_persona.py`, `shell/HologramSurface.qml`, `shell/HologramCard.qml`, `shell/NotificationCenter.qml`, `shell/qmldir`, and `tests/widget_canvas/tst_hud_model.qml`.

Final integration follow-up: Separate reviewers found and resolved two boundary defects: contextual approval preserves action/target order while allowing tool-prefixed assent, and confirmation execution uses the same deadline/interruption runner as other tools. A combined release fixture checks persisted checkpoint restart, one current notice, correction/completion suppression, stale-audio fencing while unrelated work continues, and receipt-only external execution. Final focused checks passed 694 cases (11 subtests); the behavior gate passed 254 contracts; synthetic memory quality passed all four checks.

Integration limit: The follow-up test reopens its persistent store rather than restarting the whole voice daemon; playback and the unrelated task remain deterministic doubles. No live desktop, audio device, provider session, deployment, or external action was run. Source/test work used the shared working tree, not isolated branches/worktrees; independent reviewers approved source and fixture evidence, but this does not establish a clean merge or release.

Sources: `control/nlu.py`, `voice/daemon.py`, `tests/test_nlu.py`, `tests/test_daemon.py`, `tests/behavior/test_reliability_release.py`, `tests/behavior/contracts.json`, and the independent R1–R4 and integration review reports.

## 2026-12-12 — Avoid live widget and notification collisions

Outcome: Matching card palettes do not prevent overlays from obscuring each other. The live JARVIS shell placed its notification over a right-side widget; notifications now choose the first free screen corner using the canvas's active widget bounds. If every corner is occupied, the current fallback is top-right.

Verification: The live Wayland shell created a widget and received a real D-Bus notification; an on-screen capture showed their shared chamfered surface and exposed the overlap. The follow-up placement check uses a free-corner candidate and runs against the active shell.

Sources: `shell/NotificationCenter.qml`, `shell/HudPreview.qml`, `shell/WidgetCanvas.qml`, `tests/widget_canvas/tst_hud_model.qml`.

## 2026-12-12 — Make clean-worktree checks independent of personal configuration

A new worktree does not include ignored credentials. Stubbing the Composio session alone did not exercise SDK discovery: both ambiguous and unrelated tool cases returned before the mocked search. Select the SDK path in the test fixture and retain the search-only assertion. Never copy a developer's environment file into a branch to make tests pass.

Sources: `connectors/composio.py` (`execute_platform_action`), `tests/test_ground_truth_contracts.py` and the isolated foundation integration run.

## 2026-12-12 — Distinguish live capability from desktop visibility

Standalone and theme modes both enable live data. Neither needs a second primary background or a second reactor. Gate live panels on the selected theme, track windows only on the primary overlay, and anchor a docked panel to just one edge per axis so top corners do not stretch to the bottom.

Sources: `shell/HudPreview.qml` (`liveMode`, `desktopVisible`, `primaryScreen`), `shell/CoreCanvas.qml` and `tests/widget_canvas/tst_hud_model.qml`.

## 2026-12-13 — Keep JARVIS launch separate from Omarchy session ownership

Launch the JARVIS shell explicitly in the current Hyprland session. Do not install Omarchy login hooks, replace its background, suspend its shell or bundle user session settings. Keep the standalone JARVIS desktop entry independent.

Sources: `bin/de`, `bin/live-setup`, `shell/launch.sh`, `packaging/build-jarvis-de` and `tests/test_live_session_startup.py`.

## 2026-12-13 — Start JARVIS Desktop from its own compositor config

The separate login must pass a JARVIS-owned Hyprland config explicitly and launch the live shell from that session. Do not source or edit the existing Omarchy config; gate Omarchy theme reads behind the explicit theme adapter.

Sources: `bin/de`, `display_server/hypr/jarvis-desktop.lua`, `shell/HudPreview.qml`, `packaging/build-jarvis-de` and the session startup tests.

## 2026-12-13 — Check the running shell before changing the HUD

The managed unit selected a different release from the checkout. Its `jarvis-session-bar` was visible while the native bar was hidden. Compare the service’s effective `ExecStart`, Quickshell config path and Hyprland layer PIDs before changing visuals. An existing Hyprland session needs the live widget route, not a second bar or Orbit.

Sources: `systemctl --user show jarvis-shell.service`, `qs list --all --json`, `hyprctl -j layers`, `shell.qml`, `shell/HudPreview.qml`, `bin/de`.

## 2026-12-13 — Separate queued work from evidence of output

Preserve explicitly selected launchers on reinstall. Active units alone can belong to an older release: compare process directories, stable PIDs and the voice socket owner. Queued PCM blocks input for echo control but does not establish speech. Even a successful drain cannot establish physical speaker volume.

Sources: `scripts/install.sh`, `harness/release_manager.py`, `voice/playback.py`, `tests/behavior/contracts.json` (`RUNTIME-1`, `PLAYBACK-1`).

## 2026-12-13 — Lint the tests included in a branch push

GitHub Actions run 49111519542 caught `PLW1510` in `tests/test_live_session_startup.py` outside the local lint selection. Use `check=False` when a test checks `returncode` itself, and lint the tracked tree before pushing.

## 2026-12-13 — Distinguish collector liveness from permission to share

Recheck the current window, shell, attached pane and snapshot before disclosure. A fresh heartbeat alone cannot prove an individual source is working. In a disposable Sway session, Foot and Bash reported the working directory and exit status without tmux; only a separately attached tmux pane supplied output. Changing focus, pausing or stopping the observer denied earlier reads. Lock states were staged, not a live desktop lock.

Sources: `kernel/workspace_observer.py`, `tests/test_workspace_awareness_voice.py`, `tests/test_os_bridge/test_awareness.py`, `tests/behavior/contracts.json` (`AWARENESS-1`), GitHub issues #8, #9 and #24.

## 2026-12-15 — Treat every provider request as a new disclosure

A typed tool loop sends the entire conversation again. Check the original workspace snapshot before every send, including after another tool runs. A request for terminal text does not authorize screen OCR, and missing active-window geometry must never widen a capture to the whole display.

Sources: `control/planner.py`, `control/nlu.py`, `tests/test_control/test_workspace_consent.py`, `tests/test_skills/test_awareness.py`.

## 2026-12-26 — Keep JARVIS voice-OS integration host-first

Outcome: aligned the product plan around adding a voice-first JARVIS layer to the existing Omarchy session. Reclassified standalone-session and ISO plans as historical proposals.

Lesson: separate the user-visible product goal from old packaging proposals. Preserve Omarchy's session ownership and make integration reversible; use physical-host voice acceptance as the release gate.

Sources: `Jarvis/docs/prd.md`, `JARVIS-OS/docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md`, `JARVIS-OS/docs/designs/agentic-os-architecture.md`.

## 2026-12-26 — Verify ownership at the point of change

An older phone observation cannot replace a newer preference, and an old worker's stop result cannot finish a newer attempt. Apply the same rule when uninstalling: compare installed files and links against the installation receipt, not a filename prefix.

Sources: `tests/test_memory/test_companion_memory.py`, `tests/test_control/test_task_provider_availability.py`, `tests/test_installation.py`.

## 2026-12-27 — Retire a companion without deleting history

Remove the companion transport and its entry points together. Keep existing device-tagged conversation history and deletion support so retiring a client does not erase user data.

Sources: `memory/bridge.py`, `scripts/install.sh`, `control/nlu.py`.

## 2026-12-27 — Separate input delivery from screen observation

Typing or executing a command does not authorize reading terminal scrollback or taking screenshots. Report dispatch separately from a verified application effect, and do not submit an existing terminal's unknown input buffer.

Sources: `control/tools.py`, `skills/system_control.py`, `tests/test_background.py`.

## 2026-12-27 — Keep typed planner credentials aligned with voice

When the control provider is not explicitly configured, use the voice provider and its key; a default OpenAI planner can make `jarvis say` unusable on a Gemini-only setup. Keep the provider-specific model default current and cover both inference and explicit override.

Sources: `voice/config.py`, `control/config.py`, `tests/test_config.py`.

## 2026-12-27 — Measure action dispatch separately from provider speech

The CLI imported SciPy before planning even when no audio needed resampling. Exact local requests can use the normal executor and its policy without building a provider prompt. For Live turns, a spoken preamble before a tool result is not the final answer. A speech-only recovery must not restart the silence deadline or repeat the action.

Sources: `control/planner.py`, `tests/test_control/test_cli_config.py`, `voice/fish_speaker.py`, `tests/test_reply_guard.py`.

## 2026-12-27 — Show verified voice task results without extra prompting

Expose the visual result tool in the first voice tool batch, then render a result card after a tool-backed or local action completes. Do not claim success for pending or unverified actions, duplicate a card the model already showed, or copy private screen and terminal reads into an unsolicited card. Verify through the active shell, not only unit tests.

Sources: `voice/daemon.py`, `harness/tool_tiers.py`, `tests/test_auto_openui_result.py`, `tests/test_voice_tool_catalog.py`.

## 2026-12-27 — Keep behavior contracts aligned with collected tests

When behavior tests are renamed or removed, stale node IDs make the gate fail before the contracts run. Update selectors to existing tests, then run the full gate. A result card meant to survive until user dismissal needs zero expiry, not merely a long timeout; verify both future-time pruning and explicit dismissal.

Sources: `tests/behavior/contracts.json`, `scripts/behavior_gate.py`, `voice/daemon.py`, `widgets/store.py`, `tests/test_native_widget_session.py`.

## 2026-12-27 — Keep spoken answers out of visual cards by default

Use speech for ordinary replies and routine action results. Create a widget only for an explicit on-screen request, or when the model chooses a visual because structured data benefits from one.

Sources: `voice/daemon.py`, `skill_manifests/widgets.json`, `tests/test_auto_openui_result.py`, `tests/test_voice_tool_catalog.py`.

## 2026-12-27 — Verify model-generated visuals through the live bridge

Test model-generated UI through the active voice tool, compiler, store revision, and shell visibility. Tool acceptance alone can hide unsupported component names or a stale widget revision. Read the aggregate CPU line from `/proc/stat`; per-core rows can exceed a small whole-file limit.

Sources: `voice/daemon.py`, `widgets/openui_bridge.py`, `skills/system_information.py`, `tests/test_openui_bridge.py`.

## 2026-12-27 — Prove the production adapter reaches the native store

An OpenUI function receipt can be mocked while its real adapter never writes a card. Exercise the adapter through the parser and actual widget store, then verify the live shell snapshot separately.

Sources: `skills/domains/widgets.py`, `widgets/openui_bridge.py`, `tests/test_openui_bridge.py`.

## 2026-12-27 — Separate VUI goals from conflicting desktop proposals

Keep useful requirements such as voice/visual separation, barge-in, and state return. Treat a copied architecture transcript as input, not approval: reconcile compositor, shell, and credential proposals against the active host roadmap and existing owners.

Sources: `integrations/openui-gui/text.txt`, `docs/guides/OPENUI-VUI-INTEGRATION.md`, `docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md`.

## 2026-12-27 — Keep spoken-language defaults separate from floor classification

Outcome: updated the native voice persona to prefer Telugu unless the user explicitly requests or clearly switches language, made response length follow requested depth, and stopped treating an isolated “hmm” as automatic confusion. The focused persona test passed (10 tests). No audio-turn classifier, provider gate, playback path, service or voice asset changed.

Lesson: prompt policy can guide wording, but it cannot prove whether an utterance is a listener cue, correction, or command. Do not broaden narrative backchannels to Telugu or code-switched speech until the existing native turn path supplies validated intent evidence and paired regressions.

Sources: `voice/persona.py`, `tests/test_system_persona.py`, `docs/guides/Jarvis-Realtime-Voice-Core-Architecture.md`, `docs/guides/Jarvis-Native-Conversation-Design-Research.md`.

## 2026-12-27 — Speak one bounded local notice after a failed voice reply

Outcome: kept the existing single no-tools retry for empty provider replies, then restored the cached `reply_unavailable` notice only after that retry cannot produce speech. The notice still respects mute, active speech, standby, and response-drop guards; the speculative waiting clip remains suppressed. Added regressions for empty replies and recovery-send failure.

Lesson: a connected provider and a retry request are not audible feedback. Keep the retry bounded and side-effect-free, then tell the user locally when no answer was delivered. Do not announce failure while the user is speaking or after a real answer.

Sources: `voice/daemon.py`, `tests/test_reply_guard.py`, `/home/gopi/jarvis-reference/OMA-JAR/voice_layer/voice_prd.txt` (failure handling and reuse existing components), `/home/gopi/jarvis-reference/OMA-JAR/voice_layer/omarchy_voice/coordinator.py` (one-shot reply recovery).

## 2026-12-27 — Do not count silent PCM as a delivered voice answer

Outcome: provider events with nonempty but all-zero PCM were marking JARVIS's reply as started even though playback accounting correctly classified the same data as silence. The handler now ignores those frames for reply state, so `turn_complete` keeps the one-shot no-tools recovery eligible. Updated provider fixtures to use audible samples and added a silent-provider regression. Focused voice checks passed 44 tests; memory evaluation passed all four checks. The required behavior gate had 308 passing checks and one unrelated pre-existing microphone-monitor fixture failure (`echo.active` missing).

Lesson: count provider bytes for transport telemetry, but count only non-silent PCM as a reply. OMA's coordinator confirms the useful pattern is one constrained recovery followed by reconnect, not replaying the user's action; JARVIS already owns that flow, so do not add a second coordinator.

Sources: `voice/daemon.py`, `voice/playback.py`, `tests/test_reply_guard.py`, `tests/test_action_speech_evidence.py`, `tests/behavior/test_reliability_turns.py`, `/home/gopi/jarvis-reference/OMA-JAR/voice_layer/voice_prd.txt`, `/home/gopi/jarvis-reference/OMA-JAR/voice_layer/omarchy_voice/coordinator.py`.

## 2026-12-27 — Separate JARVIS mute state from system input mute

Outcome: a live physical-microphone check found the voice service muted while the default PipeWire source was unmuted. After the owner authorized a bounded Gemini Live test, accepted speech and provider audio counters increased; the owner confirmed an ordinary answer was spoken and an explicit visual request produced a card that they closed. The native widget store was empty afterward and the service was re-muted. No transcript was read. The approved virtual-microphone replay and Sculta preview remain unverified because no recording or Sculta executable was available.

Lesson: a healthy default input and valid audio dependencies do not prove JARVIS is listening; check the service mute state and accepted-turn counters. Bound every live unmute, restore the original privacy state, and distinguish a real physical-mic trial from a replayable virtual-mic contract.

Sources: `contracts/openui-visual-only.yaml`, `voice/daemon.py`, `voice/microphone.py`, `skills/domains/widgets.py`, `widgets/openui_bridge.py`, `widgets/store.py`; redacted JARVIS status and widget-state checks during the 2026-12-27 live run.

## 2026-12-27 — Enable the existing echo-gated full-duplex path by default

Outcome: aligned the no-config `Config.barge_in` default with the existing voice config example, kept explicit `barge_in = false` intact, and added spoken aside/pause guidance to the native persona. The existing `SpokenInterruption` echo/VAD evidence gate remains unchanged. Focused voice tests passed 272 cases; the behavior gate had 308 passes and one unrelated microphone-monitor fixture failure; the isolated memory evaluation passed all four checks.

Lesson: full-duplex should be the session default only when local echo/VAD evidence still controls interruption. Prompt instructions can guide aside resumption, but they do not prove that the provider resumes exactly once; keep that marked partial until a deterministic end-to-end test and audio evidence exist.

Sources: `voice/config.py`, `voice/speech.py`, `voice/persona.py`, `tests/test_config.py`, `tests/test_system_persona.py`, `/home/gopi/jarvis-reference/OMA-JAR/voice_layer/voice_prd.txt`.

## 2026-12-27 — Distinguish lost recognition from application mute and output failure

The active service switched between muted and listening without a validator changing it. One accepted turn closed after 1,683 ms, uploaded, then cleared seven seconds later without a transcript. Other responses reached the provider-audio handler before local upload completion. Neither event proves what reached the speaker.

Keep early output provisional until the turn is settled, and keep clarification separate from permission to repeat an action. Verify the loaded process before attributing any observation to changed source.

Sources: redacted service and PipeWire observations in `.100x/voice-runtime-baseline.md` and `.100x/voice-runtime-validation.md`, `voice/daemon.py`, `voice/interaction.py`, `contracts/native-voice-core.yaml` (draft).

## 2026-12-28 — Verify workflow approval and cancellation at dispatch

A plan digest identifies reviewed content, not who authorized it. Consume the original control receipt before invoking a workflow and release the executor lock before workers call it. Check the persisted stop epoch after waiting for resources: a fast stop/resume must still fence old work. A late, pending or unverified step must not unlock dependent actions.

The isolated candidate completed a battery → uptime workflow against live sysfs, rejected stale and replayed reviews, and answered through a private voice control socket without opening a microphone. The installed service ran from a separate release. These checks do not establish acoustic acceptance or deployment. In voice tests, provide a final transcript for a positive confirmation and assert provisional speech is denied; never wait indefinitely for a handler that authorization may have rejected.

Sources: `control/dag_workflows.py`, `control/tools.py`, `tests/test_control/test_workflow_safety.py`, `tests/test_daemon.py`, `tests/behavior/test_reliability_approvals.py`, `docs/TEST_REPORT.md`.

## 2026-12-28 — Run session verification after release workers restart

The first P1 switch rolled back when `jarvis-session` checked voice and the OS bridge while systemd was still restarting them. Start the selected workers in a separate transaction before restarting the session check. Verify the successful exited oneshot separately from daemon PIDs and IPC ownership. Never overwrite a concurrent release: compare the active parent before promotion and retest inherited changes.

Sources: `harness/release_manager.py`, `bin/jarvis-session`, `tests/test_release_switching.py`, user journal for `jarvis-session.service` during the first P1 activation.

## 2026-12-28 — Verify action receipts and preserve stopped services

An earlier status report described undeployed control code as live. The installed manifest still identified `0cd7b96a299b`; the edited checkout had replaced durable worker and replay handling. Compare the release manifest, process working directories and cross-process journal evidence, not task checkboxes. A session restart can start a stopped microphone through `Wants=` even when the voice unit is disabled.

Sources: `control/tasks.py`, `tests/test_lifecycle_states.py`, `tests/test_release_switching.py`, `systemd/jarvis-session.service`, `harness/release_manager.py`.

## 2026-12-29 — Cross-domain testing requires runtime evidence, not dispatch acknowledgements

The repository-wide test run found 3,696 passing tests, 42 failures, 23 skips, and 172 passing subtests. The behavior gate failed 5 approval-policy cases; memory evaluation passed all quality checks. Domain failures clustered around forbidden-tier classification blocking confirmation and discovery, stale voice instruction/state/catalog contracts, a broken Noca test response queue, and filesystem no-op verification cases. Boundary tests also found missing `tests/test_ada_jarvis_frontend.py`, `shell/README.md`, `packaging/vm/install-init`, and `docs/ISSUE_INVENTORY.md`, plus a roadmap reference to the missing inventory. Runtime CLI checks passed `jarvis check`, `jarvis status`, and `jarvis task list`; `jarvis send` returned only `{"status":"sent"}` with no result evidence, while `jarvis say` failed because no route was approved for zero-INR use and the configured providers were unavailable.

Lesson: For every feature, run targeted and repository gates, then inspect the actual side effect or returned result. A successful dispatch acknowledgement is not runtime verification. Treat missing boundary fixtures and unavailable providers as explicit gaps, not passes.

Sources: `docs/TESTING_GUIDE.md`, full `pytest tests/ -q --ignore=tests_e2e`, `scripts/behavior_gate.py`, `scripts/evaluate_memory.py`, `tests_e2e/test_tier2_boundaries.py`, `tests_e2e/test_self_validation.py`, `jarvis check`, `jarvis status`, `jarvis task list`, `jarvis send`, and `jarvis say` run on 2026-12-29.

## 2026-12-29 — Direct control calls work while natural-language control coverage is incomplete

Runtime control testing covered 44 read-only capability calls across account, app, audio, Bluetooth, clipboard, desktop, display, hardware, input, media, network, package, process, service, system, and window-related domains: 39 passed and 5 returned non-success. Direct `system_control` read actions passed 12/12. A real volume test raised output from 65% to 70%, verified it, then restored 65%. `jarvis control intent --exec "set volume to 65 percent"` also passed.

The exact form `jarvis control "increase the volume"` is rejected because `control` requires a subcommand. `jarvis control intent` leaves “increase/turn volume up”, “show current volume”, “check system vitals”, “list running services”, “show battery state”, and “show current workspace” unresolved, while “set volume to 65 percent”, “show audio devices”, and “list bluetooth devices” resolve. `desktop.bindings` failed on invalid JSON control characters; `desktop.errors` returned `done` but the CLI classified it as incomplete. `notification.history` and `security.login_history` correctly stopped for spoken confirmation. The capability catalog reports 282 total, 259 executable, and 23 restricted. The voice service reports muted while `system_control mic_mute_get` reports the microphone unmuted.

Lesson: Test both the structured executor and the natural-language parser. A verified low-level control does not prove the user phrase resolves, and service-level mute state must agree with hardware mute state before claiming microphone privacy.

Sources: `docs/TESTING_GUIDE.md`, `control/system_control.py`, `control/capability_registry.py`, `control/cap_desktop.py`, `control/cli.py`, `jarvis control capabilities summary`, `jarvis control capabilities run`, `jarvis control call`, and `jarvis control intent` runtime checks on 2026-12-29.

## 2026-12-29 — Reversible mute controls pass; remaining acceptance layers still fail

The remaining E2E suites completed with 71 passed and 22 failed. Failures include policy safe-action classification, missing `docs/ISSUE_INVENTORY.md` and `packaging/vm/install-init`, AGENTS/CLAUDE drift, widget bundle mismatches, installed-runtime path assumptions, and nested full-suite regressions. Qt/QML suites were not run because `qmltestrunner` is unavailable. Direct controls muted and unmuted the microphone and output with verified readback, then restored both to unmuted; no playback or recording was started.

Lesson: Reversible control tests can prove state transitions without enabling a physical audio session. Keep physical voice, playback, and destructive acceptance checks separate from CLI state tests.

Sources: `docs/TEST_REPORT.md`, remaining `tests_e2e` suites, `jarvis control call system_control` mute tests, and QML runner probe on 2026-12-29.

## 2026-12-29 — Full regression and E2E suites green after contract fixes

The complete regression suite now passes: `3,738` tests passed, `23` skipped, and `172` subtests passed. The behavior gate passed `311` checks, memory quality passed, and all E2E tiers passed `178` tests with one intentional skip for the absent Ada frontend. The runtime smoke checks passed `jarvis check`, `jarvis status`, `jarvis task list`, volume readback, and typed volume intent parsing. Microphone/output mute transitions still pass with verified readback and were restored to unmuted.

The fixes preserved fail-closed unknown-action handling, added validated runtime registries for domain skills, stabilized redacted voice state persistence, corrected Noca/clipboard/filesystem/Hermes test contracts, aligned normalized packaging/widget paths, and added the required issue inventory.

Sources: final `pytest tests/ -q --ignore=tests_e2e`, final `pytest tests_e2e/ -q`, `scripts/behavior_gate.py`, `scripts/evaluate_memory.py`, `jarvis check`, `jarvis status`, `jarvis task list`, `jarvis control call`, and `jarvis control intent` on 2026-12-29.

## 2026-12-29 — Destructive paths are verified through gates and dry-runs

The remaining control paths were exercised without mutating the host: shutdown, reboot, and service restart stopped at spoken-confirmation gates; package installation and workspace switching passed dry-run validation; package, service, Bluetooth, desktop, and system-health read-only capabilities returned results. No destructive action executed, and no audio playback or recording started.

Lesson: “Test everything” means exercise the policy, schema, confirmation, and readback boundaries for irreversible controls unless the user supplies an exact target and an explicit mutation scope. A dry-run is evidence of routing, not proof of the real side effect.

Sources: `docs/TEST_REPORT.md`, `jarvis control call --dry-run`, `jarvis control capabilities run`, and `jarvis monitor --once --no-voice --quiet-audio --quiet-notify --json` on 2026-12-29.

## 2026-12-29 — Reboot confirmation logs showed ambiguous intent and an earlier poweroff

Journal evidence: at 16:27 the previous boot ran `/usr/share/omarchy/bin/omarchy-system shutdown --execute` and systemd-logind recorded a poweroff. Later reboot confirmation attempts logged `Confirmation decision AMBIGUOUS: 'Proceed with reboot.'`; the power manager held `restart the computer`, but confirmation matching did not equate `reboot` and `restart`. The CLI maps `jarvis reboot` to `restart` and its manager command maps restart to Omarchy reboot. Fixed confirmation matching to accept an affirmative phrase only when its stated power action matches the exact held action; negation still wins. Also added bounded readiness polling to `jarvis-session check` for the logged shell startup race.

Focused confirmation/power/session tests passed. The active installed runtime is a separate release snapshot; checkout changes are not live until that release is updated. No reboot was executed during verification.

Sources: previous/current boot systemd journal, `control/nlu.py`, `skills/system_power.py`, `scripts/jarvis_power.py`, `bin/cli`, `bin/jarvis-session`, and focused test runs on 2026-12-29.

## 2026-12-29 — Confirmation should accept one explicit matching reboot assent

The voice journal showed repeated “Proceed with reboot” attempts classified AMBIGUOUS because the pending action was named “restart the computer” and the contextual matcher required identical tokens. Updated the matcher so an explicit affirmative prefix plus the matching reboot/restart action confirms the original receipt once. Different actions remain ambiguous, and any negation still declines. Added a manager-level regression that confirms the held restart receipt and verifies the dispatched command is reboot, not poweroff.

Focused checks passed: 89 NLU confirmation cases, 23 power/CLI tests, and the session startup race test. The live installed release is a separate snapshot, so this checkout fix is not active there yet.

Sources: current/previous boot journals, `control/nlu.py`, `skills/system_power.py`, `tests/test_nlu.py`, `tests/test_skills/test_system_power.py`, and `tests/test_cli_power.py` on 2026-12-29.

## 2026-12-29 — Keep generated runtime skills bounded

JARVIS can persist and immediately discover `skill_`-prefixed aliases only for a low-risk read/open adapter allowlist. User manifests are loaded from a private, non-symlink XDG directory; generated Python is syntax-checked and staged separately without importing or executing it. Missing adapter commands are reported, while installation stays on the existing approval-gated path.

Focused skill, routing, and behavior tests passed; the memory evaluation passed. Sources: `skills/skills.py`, `skill_manifests/skill-builder.json`, `harness/tool_tiers.py`, `voice/daemon.py`, `voice/persona.py`, `tests/test_skills/test_skills.py`, and `tests/test_system_persona.py` on 2026-12-29.


## 2026-12-29 — Keep installed command routing and config schemas aligned with the active release

Runtime inspection found the voice service running from `jarvis-runtime/current` while user launchers resolved to the checkout. Installed launchers now select the active release; direct checkout calls remain usable for development. The release manager activated staged local snapshots, restarted active services only, and confirmed release identity and voice health. Listening was briefly enabled and stopped to verify prior mute state restoration; no acoustic command was supplied. Per `docs/TESTING_GUIDE.md`, muted `jarvis send` returned only a dispatch receipt and `jarvis say` failed the zero-INR provider gate. `jarvis-control intent --exec "list active workspaces"` returned two live workspaces while muted; display, system health, Bluetooth, and audio read-only intents also returned with exit 0.

## 2026-12-31 — Remove retired runtime paths instead of preserving dead wrappers

Outcome: removed the NOCA computer-control implementation after `jarvis computer` migrated to native Hyprland control, retired the unintegrated Ada web/CAD/Three.js prototype and its historical staging copy, removed the Fish Audio client that had no daemon playback path, and deleted two unreferenced sound cues. Kept the kernel policy helper and all other frozen voice assets.

Lesson: remove an obsolete feature end-to-end—runtime module, exports, packaging, tests, and active documentation—while preserving historical records and safety-boundary helpers. Keep regression checks narrow enough to allow only explicitly approved asset removals.

Sources: `bin/cli`, `control/hypr_shortcuts.py`, `voice/__init__.py`, `packaging/historical/iso/voice/stage`, `tests/test_voice_asset_lock.py`, and the matching component removals.

## 2026-12-31 — Keep one OpenUI implementation

Outcome: removed `integrations/openui-gui`, a standalone demo and copied backend/QML tree that its own README identified as non-production. The active OpenUI implementation remains in `widgets/` and `shell/`, with its production tests intact.

Lesson: when retiring duplicated feature code, verify the canonical runtime path and its tests first; retain the production implementation and remove only the disconnected demo copy and fixtures.

Sources: `integrations/openui-gui/README.md`, `widgets/openui_bridge.py`, `widgets/openui_lang.py`, `shell/Widgets.qml`, and current OpenUI tests.

The first live DND probe exposed a false readback: the CLI reported failure after toggling Omarchy DND, because its state query targeted a nonexistent flag. The state was restored using Omarchy shell IPC, then `system_control` was changed to use documented `isDnd`, `setDnd`, and `toggleDnd` methods. A live disabled → enabled → disabled cycle then passed verified readback.

The same startup logs showed three existing settings being ignored by the kernel config schema (`vad.vad_silence_duration_ms`, `standby.arming_delay`, `memory.obsidian_layout`). The schema now accepts and validates them, with a regression test proving values survive discovery and produce no unknown-key warning.

Lesson: Compare service process cwd, active release pointer, launcher resolution, and config schema—not just systemd `ActiveState`. For local uncommitted work, stage from the checkout and switch through rollback-protected activation; do not substitute a remote update that omits it. Test read-only live capabilities, and only run reversible state changes with exact readback and restoration; keep a muted microphone muted absent explicit consent.

Sources: `bin/_env.sh`, `bin/cli`, `bin/control`, `bin/voice`, `scripts/installation.py`, `harness/release_manager.py`, `kernel/config.py`, `control/system_control.py`, `tests/test_cli_release_commands.py`, `tests/test_control/test_system_control.py`, `tests/test_memory/test_config_discovery.py`, and 2026-12-29 runtime checks.
## 2026-12-30 — Focused terminal commands need shell-owned receipts

The voice tool previously opened another tmux session when the focused foot shell was not attached to tmux. Keep terminal execution bound to the focused window: an opt-in Bash hook stages one short-lived, one-shot request, verifies shell/window identity, lock state, and guardian generation before execution, preserves the readline draft, then returns only that command's bounded PTY output and exit status. No terminal/session fallback; attached tmux keeps its isolated-window path. Private output requires an explicit current focused-terminal read and is always untrusted data. Speech interruption stops assistant playback; it does not cancel a running shell command.

Focused terminal/voice tests passed: 4 real-Bash PTY cases and 1,219 other tests (1 skipped); the behavior gate passed 311 cases and strict memory evaluation passed. Runtime health is good, but the installed voice service remains muted; physical-microphone interruption was not tested. The checkout changes are not deployed.

Sources: `control/shell_terminal.py`, `scripts/jarvis-terminal.bash`, `control/tools.py`, `control/skills.py`, `voice/daemon.py`, `tests/test_shell_terminal.py`, `tests/test_direct_terminal_tools.py`, `tests/test_interruptions.py`, and 2026-12-30 test/runtime checks.
## 2026-12-30 — Bind reviewed-memory promotion to the current fact text

Outcome: the local JSONL store checks the expected reviewed text under its existing process and cross-process locks before persisting trusted provenance. The base `FactStore` adapter now rejects stale or mismatched text for legacy backends while preserving their `set_trust` contract; its separate list/write calls cannot guarantee atomicity. Two focused promotion tests passed against temporary stores and a legacy-style backend. No live memory was opened or changed.

Lesson: a review index alone is not a stable identity. Compare the exact reviewed text at the write boundary; use a backend transaction/lock for atomicity where available, and state the compatibility fallback's race limit.

Sources: `memory/store.py`, `tests/test_memory/test_temporal_self_heal.py`; `pytest -q tests/test_memory/test_temporal_self_heal.py -k 'promotion'` (2 passed).

## 2026-12-30 — Revalidate broad audit claims at the current safety boundary

Outcome: checked the supplied multi-pass audit against this checkout. Fixed verified gaps in filesystem mutation guards and bounds, credential and launcher parsing, API permission gates, privileged-output redaction, package source integrity, plugin and image path checks, and native vision subprocess handling. Several claims were stale in current code, including fail-open admin actions and automatic DAG/calendar trigger failures. No service, live memory, or camera was changed.

Verification: required behavior gate passed 311 cases; synthetic memory evaluation passed all four quality checks. Focused filesystem regressions (37), memory retrieval (10), connector credentials (4), privilege/policy checks (27), API permission tests (8), installer/CLI/vision tests (33 plus 6), and task-runner async regressions (3) passed. Native vision compiled with `g++ -fsyntax-only`; package source checksums verified.

Lesson: treat a broad audit as a list of hypotheses. Fix confirmed root causes with boundary tests, keep intentional limits explicit, and report unverified hardware, kernel-driver, runtime, and provider behavior rather than implying end-to-end acceptance.

Sources: `filesystem/filesystem.py`, `filesystem/task_runner.py`, `control/security.py`, `control/privileged.py`, `connectors/credentials.py`, `connectors/github.py`, `run.sh`, `kernel/desktop_session.py`, `skills/skills.py`, `skills/native/src/vision_ctrl.cpp`, `memory/retrieval.py`, `packaging/build-jarvis-de`, `packaging/PKGBUILD`; focused tests, `scripts/behavior_gate.py`, and `scripts/evaluate_memory.py`.

## 2026-12-30 — System-wide typing fallback (`ydotool` + rich-clipboard ASCII typing)
- **Source:** Live diagnosis of `jarvis-voice.service` (`journalctl --user`, `action_history` rows 35859–35862) and edits to `skills/system_control.py`, `control/tools.py`, `voice/daemon.py`, and `tests/test_skills/test_system_control.py`.
- **Facts:** Hyprland 0.57.2 exposes `zwp_virtual_keyboard_manager_v1`, `ydotool.service` runs on `/run/user/1000/.ydotool_socket` with `/dev/uinput` (`root:input 0660`, user in `input`), and `wtype`/`wl-copy`/`wl-paste` are installed.
- **Root causes found:**
  1. `skills/system_control.py` (`type_text`), `control/tools.py` (`_tool_type_text`), and `voice/daemon.py` (`_type_dictated_text`) lacked a `ydotool` fallback for XWayland windows or virtual-keyboard failures.
  2. `skills/system_control.py` refused to type printable ASCII into paste-preferred windows (browsers, Electron, `antigravity`, `code`) whenever the clipboard held rich/binary data.
  3. `voice/daemon.py` (`_type_dictated_text`) returned `True` when `wtype` failed as long as `wl-copy` existed.
  4. In live logs, `type_text` was also blocked by the NLU literal-typing gate (`20:53:33`, requiring an explicit `"type"` request matching the spoken text) and returned `status=blocked` in 28.5 ms (`20:55:22`).
- **Fix:** Added `ydotool` fallback (preferred on XWayland) in `skills/system_control.py`, `control/tools.py`, and `voice/daemon.py`; allowed printable single-line ASCII direct typing to preserve rich/binary clipboards (multiline/non-ASCII still require clipboard paste); made `_type_dictated_text` return `False` when neither `wtype` nor `ydotool` succeeds.
- **Deployment caveat:** The running `jarvis-voice.service` executes from `/home/gopi/.local/share/jarvis-runtime/releases/local-20261229T173305Z-dndfix`; refresh/redeploy the runtime release and restart `jarvis-voice.service` to pick up repo edits.
## 2026-12-30 — Bind file mutations to opened entries and keep connector keys out of child environments

Outcome: finished the follow-up audit with descriptor-relative, no-follow filesystem mutations and deterministic race regressions; Composio now passes its SDK key explicitly and no longer injects stored keys into the process environment; package capabilities distinguish read from install/remove/upgrade. GitHub OAuth binds port 0 before publishing its redirect URI, and existing user unit files remain protected from automatic overwrite.

Verification: 49 filesystem audit regressions, 6 focused filesystem integration cases, 5 TaskRunner async integrations, 19 Composio tests, 20 GitHub connector tests, 7 framework package tests, 18 supervision tests, 25 workflow safety tests, and the 311-case behavior gate passed. Service unit verification and package checksums passed.

Lesson: use opened directory/file descriptors and no-follow flags for mutation; pathname validation followed by a later reopen is not a race guarantee. Pass credentials through explicit SDK/API arguments, not ambient child-process environment. Keep timeout claims conservative when synchronous handlers cannot prove cancellation.

Limits: specialized file extractors still reopen paths, credential files are owner-only plaintext, and hard per-action workflow timeouts remain unavailable without a cancellation/side-effect-stopped contract. No live services or hardware were exercised.

Sources: `filesystem/filesystem.py`, `filesystem/task_runner.py`, `connectors/composio.py`, `connectors/github.py`, `jarvis_plugins/packages_tools.py`, `control/framework_bridge.py`, `systemd/voice.service`, and the focused tests plus `scripts/behavior_gate.py`.

## 2026-12-30 — Keep dictated input literal and pin specialized file reads

Outcome: Text-entry NLU now accepts natural write/enter/input verbs and the `input.type` alias only when the typed literal appears in the current utterance; Enter submission remains separately explicit. Dictation can load configured Groq/Gemini credentials, lets transcription auto-detect language, preserves the clipboard, and falls back to the project virtual-keyboard helper. Specialized filesystem readers and child inspectors now consume pinned file descriptors. Composio ignores credential placeholders, consumes late environment keys, and no longer relays raw MCP error bodies.

Verification: 272 NLU/control tests, 5 dictation tests, 25 credential/Composio tests, the 311-case behavior gate, and memory evaluation quality checks passed. The multimodal filesystem module had 12 passes and one existing failure: its no-path test expects reading the protected home directory.

Lesson: preserve exact spoken text and explicit submission intent at input boundaries; never claim typing succeeded just because a clipboard was written. Path validation followed by specialized path reopen is not a race guarantee; pass an opened descriptor through Python readers and child processes.

Limits: desktop focus/typing was not verified on live hardware. Owner-only credential files remain plaintext, and synchronous workflow handlers still lack a safe cancellation/side-effect-stopped contract.

Sources: `control/nlu.py`, `voice/daemon.py`, `filesystem/filesystem.py`, `connectors/credentials.py`, `connectors/composio.py`, `connectors/integration_status.py`, focused tests, `scripts/behavior_gate.py`, and `scripts/evaluate_memory.py`.

## 2026-12-30 — Use BugHunter skills without mistaking them for a source scanner

Outcome: Pinned Claude-BugHunter at `b9d91cba3c1c6de347f0c48ad7dbd8b045bb3b64` and installed it under a temporary project-local HOME. Its `cbh` CLI targets web engagements, so this pass used its LLM, race, and error-handling skills for static review and made no external probes. The review confirmed that `APIAnythingAdapter.start_service()` passes the entire parent environment to its child; a synthetic `COMPOSIO_API_KEY` was present in the mocked child environment. It also confirmed that DAG `timeout_ms` is checked after synchronous dispatch, not enforced as a cancellation deadline.

Lesson: distinguish candidate guidance from evidence. Report only the child-environment data flow as a secret-hygiene risk; no external exfiltration was demonstrated. Treat post-dispatch timeouts as ambiguous effects, not cancellation.

Limits: BugHunter does not provide repository SAST. No live API service or desktop action was started. Keep the review scoped to code evidence and mocked local checks.

Sources: BugHunter `README.md`, `INSTALL.md`, `SECURITY.md`, `docs/cbh-cli.md`, `hunt-llm-ai`, `hunt-race-condition`, `hunt-exceptional-conditions`, `triage-validation`; `department_agents/api_agent/engine/api_anything_adapter.py`, `department_agents/api_agent/orchestrator.py`, `connectors/api_anything.py`, `control/dag_workflows.py`, and the synthetic environment-inheritance check.

## 2026-12-30 — Limit child credentials and distinguish a deadline from rollback

Use the same allowlist for API Anything service and CLI environments. Removing only names that match a secret pattern misses unrelated keys and paths to credential files.

Start the step deadline when work enters the queue. A timed-out worker keeps its resource locks until it exits. Kill and reap owned shell commands, but treat other in-flight effects as unknown and block dependent actions.

Sources: `connectors/api_anything.py`, `department_agents/api_agent/tests/test_integration.py`, `control/dag_workflows.py`, `control/tools.py`, `tests/test_control/test_workflow_safety.py`. The 311-case behavior gate and all four strict memory checks passed.

## 2026-12-31 — Record the live Omarchy baseline before integration changes

Outcome: Starting Phase 0 read-only on the installed host. Source revision `4263ad1d6aa0d8ca0c77fb2de15e1ac12135ed4c` is on `starting-phase`; Omarchy 4.6.0-1, Hyprland 0.57.2-12, and Quickshell 0.3.2.r7.g2b4501a-15 are installed. The active Omarchy shell config contains the JARVIS widgets plugin; both user Omarchy post-boot and theme-set hooks start or stop `jarvis-shell.service` from the saved theme selection. `jarvis-shell`, widgets, OS bridge, and status services were active; `jarvis-voice.service` was loaded but inactive. No live desktop, audio, service, permission, or boot setting was changed.

Verification: full pytest collection was blocked by missing `google.genai`, `pyudev`, and `pytest_asyncio`; the behavior gate also failed because its configured `/usr/bin/python` lacks pytest. Memory evaluation passed all four quality checks. `git diff --check` reported trailing whitespace in `department_agents/api_agent/security/permissions.py` and extra EOF blank lines in two test files.

Limit: only the theme hook's start/stop requests were demonstrated with an isolated stub; a full package install, unit rollback, and live host disable were not exercised.

Sources: live `pacman -Q`, `uname -r`, `systemctl --user show`, `/home/gopi/.config/omarchy/shell.json`, `/home/gopi/.config/omarchy/hooks/post-boot.d/99-jarvis-shell`, `/home/gopi/.config/omarchy/hooks/theme-set.d/99-jarvis-shell`, `python -m pytest -q`, `python scripts/behavior_gate.py`, `python scripts/evaluate_memory.py --report /tmp/jarvis-memory-eval.json`, and `git diff --check`.

## 2026-12-31 — Phase 0: distinguish installed ownership from checkout and test state

Baseline: `starting-phase` at `2d5fec16b867c404a0422fa172f07af6b4e6df21`, 37 pre-existing worktree entries. Kernel `7.3.7-3-jarvisos1.0`, Omarchy `4.6.0-1`, Hyprland `0.57.2-12` on Wayland, UWSM `0.27.2-1`, Quickshell `0.3.2.r7.g2b4501a-15`. One Hyprland, one Quickshell and one Omarchy healer were visible. Display: 1920×1080 at 60.056 Hz, scale 1.5. No nonempty Hyprland configuration errors.

Ownership: `macshell` was selected. `jarvis.widgets` was installed but listed in `disabledPlugins`; the widgets daemon was running. Shell was inactive, voice disabled and inactive. The session oneshot was active/exited; bridge, status, awareness, followups, API and CLI agents were running. PipeWire `1:1.6.12-1` and WirePlumber `0.5.19-1` were running. Mic 38%, speaker muted at 0%. No recording stream appeared in either PipeWire or Pulse snapshots. This does not establish OMA ownership.

Recovery: the installed session unit wants voice and shell. The checkout unit omits voice from `Wants` but `bin/jarvis-session check` requires it. `jarvis disable` covers voice and monitor only. Both release links resolve under `releases/` (`local-20261229T173305Z-dndfix`, `local-20261229T172910Z-dnd`), neither revision matches HEAD, and the runtime lacks `installed.json`. Do not infer a complete disable or invent an ownership receipt.

Evidence: 49 isolated installation, release switching, stability and session checks passed using `.venv`; behavior gate 311 passed; strict fixture memory evaluation 4/4. The installed Omarchy hook dispatcher with copies of both user hooks and intercepted `systemctl` requested start, stop, restore and stop on missing selection. An isolated missing-receipt uninstall refused without changing the unit, panel receipt or runtime pointer. Live disable and rollback were not attempted. Phase 0 remains open for the deployed installation.

Sources: `pacman -Q`, `hyprctl`, `systemctl --user show` and `cat`, `wpctl`, `pw-dump`, `pactl`, user Omarchy `shell.json`, `theme.name`, `post-boot.d` and `theme-set.d` hooks; `systemd/jarvis-session.service`, `bin/cli`, `scripts/installation.py`, `tests/test_installation.py`, `tests/test_release_switching.py`, `tests/test_release_stability.py`, `tests/test_cli_power.py`, `scripts/behavior_gate.py`, `scripts/evaluate_memory.py`. GPT-5.6 Luna reviewed service ownership and GPT-6 Luna reviewed rollback evidence via tool-free OMP calls.

## 2026-12-31 — Separate offline voice readiness from acoustic acceptance

Outcome: Phase 2 isolated voice checks passed 79 tests; `voice --check` passed without opening audio or network. The packaged OpenWakeWord Hey Jarvis model initializes on CPU. The Vosk model directory is absent, so alternate local phrases degrade gracefully; no live microphone or wake recording was tested. Offline TTS remains intentionally disabled.

Lesson: a dependency/model readiness check proves neither acoustic quality nor physical mute, device-switch, lock, suspend, or network-loss behavior. Keep those acceptance tests on the target host and don't replace the disabled local voice without explicit voice-policy approval.

Sources: `voice/standby.py`, `voice/offline_speech.py`, `voice/__main__.py`, `tests/test_audio/test_standby.py`, `tests/test_voice_reconnect.py`, `tests/test_voice_reconnect_continuity.py`, and the isolated Phase 2 voice-test run.

## 2026-12-31 — Treat task batches as authoritative snapshots

Phase 3 review found a native task panel gap: an unseen task included in a current snapshot could be dropped when its per-task sequence was older than the global cursor. The cursor orders batches; per-task revisions and generations fence stale state.

Verification: 52 focused task/reconnect/UI tests and the 311-case behavior gate passed in isolated HOME. No live shell or service was used.

Sources: `widgets/TaskEvents.js`, `widgets/Widgets.qml`, `harness/task_presentation.py`, `harness/task_events.py`, `tests/behavior/test_task_panel.py`, `tests/behavior/test_task_events.py`.

## 2026-12-31 — Use rings, not jitter, for listening feedback

Listening now uses the blue state colour and animated concentric rings; thinking, speaking and alert/error use yellow, orange and red. Removed the listener-triggered force-feedback start and suppressed visual shake during listening while retaining thinking-state motion.

Verification: state-colour and haptic regression tests passed (4 total); focused Ruff passed. `qmltestrunner` is unavailable, so QML rendering was not visually verified.

Sources: `shell/StateColors.js`, `shell/Resonator.qml`, `shell/VoiceOrb.qml`, `shell/orbit/AuraFieldOrbit.qml`, `voice/daemon.py`, `tests/test_state_colors.py`, `tests/orbit/tst_orbit.qml`, `tests/test_daemon.py`.

## 2026-12-31 — Keep microphone mute separate from speech interruption

The orbit microphone toggle now gates capture without cancelling queued or active assistant playback. Keep explicit conversation interruption as a separate action.

Verification: 163 daemon, background-announcement, reconnect and physical-mute tests passed. No live microphone or speaker session was changed.

Sources: `voice/daemon.py` (`set_muted`), `shell/VoiceOrb.qml`, `bin/jarvis-voice-toggle`, `tests/test_daemon.py`, `tests/test_background.py`, `tests/test_voice_reconnect.py`, `tests/test_microphone_mute_sync.py`.

## 2026-12-31 — Distinguish agent transport from provider readiness

The API Agent and CLI Agent sockets returned healthy transport-only responses, and their user services were active. This does not prove model-backed work can run: `jarvis task list` reported Responses, Codex and NIM unavailable and one worker task blocked for a missing API key. API tools are routed through `DesktopSkills`; CLI Agent planning is advisory and used by evolution jobs. The voice service was active but muted.

Lesson: report service health separately from provider readiness and successful work. Do not run a provider-backed task merely to test health when it may incur cost or external effects.

Sources: read-only `systemctl --user show`, API/CLI local health requests, `bin/jarvis task list`, `skills/skills.py`, `skills/domains/api_anything.py`, `department_agents/cli_agent/service.py`, and `harness/evolution.py`.

## 2026-12-31 — Treat a project env symlink as the private config fallback

When the repository `.env` is a symlink, the shell loader should not follow it. Treat it as absent and load the standard owner-private JARVIS config env path directly; keep rejecting symlinked config env files.

Verification: focused shell-loader tests covered project-file precedence, the symlink fallback, and rejection of a symlinked user env file.

Sources: `bin/_env.sh`, `bin/cli`, `bin/control`, `bin/memory`, `bin/monitor`, `bin/vision`, `bin/voice`, `tests/test_shell_env.py`.

## 2026-12-31 — Verify streamed speech through the installed orbit

Checking queued audio alone missed the provider chunks dropped during mute. The running daemon and Omarchy plugin also still used the older release. Check both release paths, then toggle the microphone while new audio arrives and verify that the same sink drains it through turn completion.

Two isolated Quickshell clicks switched capture off and on without stopping synthetic playback. After activation, the daemon working directory and panel receipt matched the new release, one `jarvis.voice` layer was visible, and the microphone remained muted. Physical playback was not exercised.

Sources: `voice/daemon.py`, `voice/__main__.py`, `tests/test_hie_playback_fence.py`, `tests/test_interruptions.py`, `tests/orbit/tst_orbit.qml`, `omarchy-shell jarvis-canvas status`, `hyprctl -j layers`, `jarvis-voice status --json`.

## 2026-12-31 — Deployed typing/NLU/focus/clipboard fixes to live runtime release
- **Source:** `journalctl --user -u jarvis-voice.service` (`19:55:42`, `19:56:35`, `19:58:20`, `19:58:34`, `19:58:48`), `readlink -f ~/.local/share/jarvis-runtime/current`, and release smoke test.
- **Root cause:** The live service (`local-20261231T134929Z-orbit-mic`) still ran old Dec 11–29 versions of `control/nlu.py`, `control/tools.py`, `control/page_text.py`, `skills/system_control.py`, `skills/modal_healing.py`, `skills/ground_truth.py`, and `skills/action_verification.py`. Every `type_text` attempt was intercepted by the stale NLU gate requiring the literal word `"type"` (`status=conversational_intent_required`), while `ydotoold`, `/dev/uinput`, `wtype`, and clipboard tools were healthy.
- **Fix:** Cloned `local-20261231T134929Z-orbit-mic` via `cp -al` to `local-20261231T142943Z-typing-fix` (preserving the newer live `voice/daemon.py` and `.venv`), installed those 7 updated files plus missing dependency `control/shell_terminal.py` via `install -D -m 0644`, smoke-tested imports and NLU assertions, atomically switched `current`, and restarted `jarvis-voice.service` (PID `215618`).
- **Rollback:** Repoint `/home/gopi/.local/share/jarvis-runtime/current` back to `/home/gopi/.local/share/jarvis-runtime/releases/local-20261231T134929Z-orbit-mic` and restart `jarvis-voice.service`.

## 2026-12-31 — Let Omarchy own desktop services unless opted out

The island should integrate with Omarchy by default, not silently replace its notification and OSD services. Keep explicit takeover settings available and preserve saved opt-ins when filling missing settings.

Sources: `shell/island/Island.qml`, `shell/island/IslandModel.js`.

## 2026-12-31 — Route extension controls through one voice schema

Keep the legacy network/control actions and category-based audio, user-service, and media actions under one `system_control_extension` schema. Route category actions through the existing executor so user-service stop still requires confirmation; do not add a second live voice command.

Sources: `control/system_control_extension.py`, `control/security.py`, `control/tools.py`, `skills/system_extensions.py`, `skills/skills.py`, `skill_manifests/system-extensions.json`, `kernel/harness_config.py`, and the extension routing tests.

## 2026-12-31 — Keep developer credentials out of tests and failure output

Isolated `HOME`/XDG paths do not protect a test process if loaders still fall back to the checkout `.env`. In test mode, skip that fallback for voice and connector credentials/tokens, scrub ambient provider variables before tests load modules, and keep shell wrappers on private temporary config. Never print a full environment in assertion failures.

The complete workspace candidate was staged with `.env` and connector secrets excluded. Do not activate it until the exposed provider credential is rotated; no production service or user unit was changed.

Verification: 311 behavior-gate tests passed, memory quality passed, and Ruff/MyPy passed. The unfiltered suite had six failures outside the configured CI suites: three orchestration deadline tests, one shell PTY timeout, and two timeout-type assertions.

Sources: `tests/conftest.py`, `tests/test_config.py`, `tests/test_connectors/test_credentials.py`, `tests/test_connectors/test_composio_connector.py`, `voice/config.py`, `connectors/credentials.py`, `control/security.py`, `bin/_env.sh`, `scripts/behavior_gate.py`, and the sanitized isolated test run.

## 2026-12-31 — Exercise release boundaries from the extracted archive

Use real async streams for deadline tests: a stale reader double failed before process wait and was mistaken for provider failure. Test Bash readiness with an actual prompt, not the echoed setup line. Reject zero-budget work before it reaches an idle executor. Pin the frozen asset inventory independently of Git.

In isolated Quickshell, a drag moved the artwork but left the Wayland input region behind. Binding the region to the moving parent and button allowed a second drag, edge clamping and one microphone click at the new location. Headless testing does not sign off the laptop's acoustic or suspend behavior.

Sources: `tests/test_orchestration/test_team_deadline.py`, `tests/test_shell_terminal.py`, `tests/test_workers.py`, `tests/test_voice_asset_lock.py`, `shell/VoiceOrb.qml`, and the headless Sway pointer run.

## 2027-01-01 — Cancel owned workflow operations without claiming rollback
- **Lesson:** Stop and reap owned subprocess groups; check cancellation around bounded browser-driver calls and always clean up the driver, profile, and proxy. A click may already have changed the page, so report its effect as unknown and block dependent steps rather than claiming rollback.
- **Sources:** `control/privileged.py`, `control/cap_browser.py`, `control/tools.py`, `tests/test_control/test_privileged_and_security.py`, and `tests/test_control/test_cap_browser.py`.
- **Verification:** 93 focused tests, 4,144 full-suite tests, 311 behavior-gate tests, memory quality passed, Ruff passed, and MyPy passed after the final code edit.

## 2027-01-02 — Keep desktop startup and voice recovery independent

The user journal recorded four panel reloads before Omarchy was running, four voice stop timeouts and one monitor stop timeout. Two voice exits logged clean shutdown at the same ten-second deadline as systemd's kill. Allow the provider close handshake and local cleanup separate time. Verify panel readiness against the actual release, and keep unavailable memory or desktop observations from turning into a reconnect loop or a guessed workspace.

Sources: user journal for `jarvis-shell`, `jarvis-voice` and `jarvis-monitor`; `systemd/voice.service`, `tests/test_live_session_startup.py`, `tests/test_daemon.py`, `tests/test_system_monitor_cli.py`, `tests/test_control/test_ported_control_features.py`.

## 2027-01-02 — Match the reply language to the spoken default

The `en-US` speech setting did not override the shared persona's Telugu instruction. Default replies to English in `voice/persona.py` and keep explicit language requests separate from transcription hints. Sources: `voice/config.py`, `tests/test_system_persona.py`.

## 2027-01-02 — Verify installed services separately from packaged units

Release `local-20270102T022540Z-stability-en` passed 183 staged tests, 311 behavior checks and strict memory evaluation. `ReleaseManager.install_prepared_release` switched the running services and retained `local-20270101T141401Z-voice-drafts` for rollback. The installed voice unit is separate from the release: `systemctl --user show` confirmed the 20-second deadline from `jarvis-voice.service.d/timeout.conf`. `jarvis-de --check` confirmed the visible panel belonged to the new release. The installed Live configuration selected English without starting the microphone.

## 2027-01-02 — Separate direct address from standby and language history

The active voice journal showed uploaded turns classified as `listen` followed by `quiet`. In conversation, a settled name-only call needs a spoken response, not tool permission. Detect the current language rather than carrying a previous language request into later turns. Check mute separately: activation preserved the existing mute on `local-20270102T023900Z-conversation`.

Sources: `voice/interaction.py`, `voice/daemon.py`, `tests/test_reply_guard.py`, `tests/test_system_persona.py`, `jarvis-voice status --json`. The release passed 346 staged tests, 311 behavior checks and strict memory evaluation. Live spoken language was not independently verified.
