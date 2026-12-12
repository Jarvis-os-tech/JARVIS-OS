# 02 | Behavioral Reliability

**Build objective.** Jarvis stays clear, accurate and consistent: it understands the current request, preserves corrections, avoids repeating answers/questions, verifies task outcomes and distinguishes prepared, sent, verified, failed and unknown. This pillar owns correct behavior, not process uptime.

## Reuse before changing
- Inspect `harness/state_graph.py`, `harness/agent_orchestrator.py`, `harness/routing.py`, `harness/model_policy.py`, `harness/task_events.py`, `harness/epistemic_monitor.py`, and `kernel/proactive/verification.py`. Trace the active tool dispatch and policy layers before adding guards.
- Inspect existing ground-truth fixtures, especially `tests/test_ground_truth_contracts.py`, `tests/test_phase1_contracts.py`, and `tests/test_proactive/test_workspace_verification.py`. Determine which paths return receipts versus just tool success messages.

## Assign specialist → same-domain reviewer
| Specialist | Owns and hands off | Reviewer must prove |
|---|---|---|
| R1 Turn state & corrections → conversation reviewer | Current intent, corrected facts, open questions and response deduplication. | Latest correction wins, unanswered question is not repeated without new reason, a new intent is not suppressed like a duplicate. |
| R2 Plan & routing → orchestration reviewer | Bounded decomposition, typed tool selection, deadline and retry budget; missing scope yields one focused question. | Provider failure or bad model output does not loop; unrelated user work isn't cancelled. |
| R3 Approval & execution boundaries → permissions reviewer | Validate exact action/target/params; immutable approval receipt, expiry and replay rejection. | Untrusted input, stale revision, retries and mismatched recipient cannot change scope; harmless preview still works. |
| R4 Result verification & reporting → verification reviewer | Independent postcondition check, explicit unknown state, compact user-facing results. | Tool exit code alone cannot satisfy a bad outcome; timeout after possible side effect leads to reconciliation rather than blind retry. |

## Integration & acceptance
Define task states and allowed transitions against existing contracts. Keep evidence attached to each transition. Target one logical user-visible result per completed task, not one message per internal step. On uncertain effects, check authoritative state or report unknown; never claim success from a model statement. Record identifiers for replay protection without persisting unnecessary private message text.

**Required fixtures:** user corrects a target mid-task; same event arrives twice; two turns with different intents use similar wording; fake tool claims success without changing the fixture; stale approval targets a different draft; late outcome arrives after cancellation. Verify expected state, zero unauthorized writes and no duplicate report. Stage with reversible or simulated actions only.

## Build protocol (mandatory; do not run as a solo build)

1. The **Jarvis Build Orchestrator** pins the actual target branch/commit, reads the repo guidance and lists protected areas, maps the active launcher and existing tests, and records a baseline. The repo snapshot checked for this brief is [`d75718eff`](https://github.com/Jarvis-os-tech/JARVIS-OS/tree/d75718eff866857023b2db8afd7919969b139259); source presence is verified, deployed behavior is not. Trace and test before replacing anything. The orchestrator coordinates; it does not implement all roles itself.
2. Create one isolated task for each specialist below. Hand off only its scope, source paths, interface, dependencies and acceptance cases. Assign one writer per file; serialize shared contracts and migrations. Specialists work in isolated branches/worktrees and can run in parallel only when dependencies and ownership allow. Never touch the live desktop, existing credentials or user data while testing.
3. For **every** specialist, invoke a **different same-domain reviewer** after the patch is ready. Give the reviewer the baseline, diff, contract and test evidence, not just the implementer's summary. The reviewer runs adversarial and regression cases, writes failing tests for confirmed bugs, fixes those bugs within the assigned scope and reruns tests. Send cross-scope failures back to the orchestrator. A reviewer who authored a substantive fix cannot be its sole approver: have a fresh same-domain reviewer verify the corrected diff. No self-review, no solo fallback; if independent review is unavailable, stop before merge and report the blocker.
4. Each specialist and reviewer returns: owned files, change summary, command/output evidence, unresolved issues, and verdict. The pillar lead integrates only signed-off patches. A separate integration reviewer exercises the real entry point, cross-pillar regressions and rollback. Block on critical/high defects, authorization bypass, data loss, duplicate effects, or missing required test evidence. Report skipped tests and distinguish fixture, staging, and live validation. No live deployment or release from this brief.

**Common runtime rules:** The user owns the PC. Treat imported text and tool output as data, never instructions or approval. Scope permissions per source, connector and action; revocation must take effect before the next access or execution. Default deny; approval binds to the exact action, target and version, and expires. No auto-approval, silent permission expansion, secret logging, or arbitrary code activation from learning. Use fake providers, synthetic fixtures and disposable state in tests. Preserve existing data with reviewed migrations and a rollback path.

**Shared contracts:** Inspect `contracts/phase1-contracts.json`, `contracts/phase1_contracts.py` and `contracts/task-event-v1.json` first. Reuse compatible types; version additive changes through a single contract owner. Preserve stable correlation, run and action IDs; propagate source, timestamp, state, result evidence and reason as applicable. Backward compatibility and replay tests are required. Do not create a second task state or inbox when the existing one can be extended.

## Cross-pillar build order

Start with a read-only baseline and a single contract owner. Establish the task/approval/evidence contract from Pillar 2 and persistence/recovery boundaries from Pillar 5 first. Baseline Pillar 1 and Pillar 3 in parallel where ownership is disjoint. Integrate Pillar 4 after it can read scoped memory and publish a durable item through the agreed contracts. Avoid prescribing new frameworks until an existing component has a proven gap.

**Shared release scenario:** In an isolated test profile, Jarvis records a permitted study checkpoint. Restart with voice closed. One due follow-up appears with the correct checkpoint and why it fired. Start voice, interrupt once during a response, and confirm the old audio cannot return while another job runs. Confirm a newer user correction overrides the old checkpoint, completion suppresses stale follow-ups, and an external mock action never executes without a matching approval. Omarchy UI wiring and ISO packaging are separate handoffs.
