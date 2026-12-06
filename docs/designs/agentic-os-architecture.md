# JARVIS OS multi-agent architecture and epistemic monitoring

**Status:** Proposed architecture and implementation plan; not a runtime capability declaration.  
**Date:** 2026-12-05  
**Scope:** Integrate with the existing Omarchy session first. Package the stabilized system before the standalone ISO release. Updating this plan does not authorize implementation, administrative actions, production activation, or changes to frozen voice components.

## Architectural boundaries

Linux remains the security boundary. JARVIS coordinates intelligence in userspace; the kernel supplies available telemetry and enforces OS permissions. Observation, belief, an action proposal, and authorization are distinct records. Neither model confidence nor a successful tool response proves that an action was authorized or achieved its goal.

Reuse the existing orchestration runtime, SQLite knowledge infrastructure, collectors and execution paths. Do not introduce a second scheduler, message platform, graph database, permanently running model per role, or unrestricted root shell.

```mermaid
flowchart TD
    U[User: voice, desktop, CLI] --> O[Central orchestrator]
    P[Perception collectors] -->|Permitted metadata and evidence| K[Scoped context and knowledge service]
    K --> O
    O <--> E[Epistemic monitor]
    E --> R[Retrieval worker]
    R --> K
    O --> A[Specialized controller agents]
    A -->|Typed action proposals| G[Policy and approval broker]
    U --> G
    G --> X[Least-privilege executors]
    X --> OS[Linux and Omarchy]
    OS --> P
    OS -->|Fresh postconditions| V[Independent outcome verifier]
    X -->|Execution receipts| V
    V --> O
    V --> L[Learning and evaluation]
    L -->|Validated knowledge only| K
```

## Roles and ownership

These are logical roles, not a requirement for a separate model or daemon for every row. A single integration owner must control changes to shared policy, authorization and schema boundaries.

| Role | Responsibility | Proposed home and authority |
|---|---|---|
| Central orchestrator | Interpret goals, build dependency-aware plans, assign workers, checkpoint progress, resolve disagreement and report outcomes | Extend `harness/`; cannot grant privileges or mark its own outcome verified |
| Perception | Read active workspace, ordinary-terminal metadata, permitted selections, service/device events and available kernel telemetry | Reuse `kernel/awareness.py`, `kernel/workspace_observer.py` and `control/bridge/`; read-only |
| System-control specialists | Propose operations for services/processes, packages, files/storage, networking and desktop controls | Reuse `control/` and registered skills; no unrestricted administrative shell |
| Knowledge steward | Enforce query scope, provenance, sensitivity, retention, revisions and conflict handling | Extend `memory/`; expose a mediated interface instead of unrestricted database access |
| Epistemic monitor | Evaluate required evidence, freshness, contradictions, capability limits and unknown outcomes | Task-level checks in `harness/`, reusing `memory/staleness_detector.py`; cannot bypass policy |
| Retrieval worker | Gather bounded local or permitted external evidence for an explicit gap | Existing retrieval/connectors through scoped tools; retrieved text is untrusted |
| Policy broker and executor | Independently classify risk, obtain approval, validate capabilities and perform narrow operations | Harden `control/`; use OS authentication and an appropriately isolated privileged helper |
| Outcome verifier | Compare independently specified postconditions with fresh OS observations | Extend verification beyond file checks; outside worker write authority |
| Learning worker | Produce scoped corrections, candidate procedures and evaluation cases from reviewed outcomes | Reuse `learning/`; no self-activation or permission changes |

Collectors and routine checks remain deterministic. Use smaller models for bounded specialist tasks and the stronger model for planning, ambiguity and review. Select available models through the existing routing configuration rather than hardcoding a provider name. Only task-relevant context goes to each worker.

## Shared context and knowledge contracts

Keep three storage classes behind one scoped interface:

- **Ephemeral context:** active workspace, shell state, selection and permitted output. Retain existing bounds and expiry. Lock, pause and unknown-lock handling clear captured contents. Do not automatically index, embed, summarize or upload raw contents.
- **Durable knowledge:** sourced facts, approved preferences, environment descriptions and validated procedures. Retain revisions, source relationships and temporal validity in the existing SQLite infrastructure.
- **Execution evidence:** task identity, action and approval references, execution receipts, verification results and corrections. Persist permitted decision summaries, not private reasoning traces or unrestricted terminal transcripts.

The following are proposed logical contracts; they do not imply that every field already exists in the runtime:

| Record | Required information |
|---|---|
| Observation | ID, source identity, schema version, scope, observed/expiry times, availability, sensitivity and permitted evidence reference |
| Knowledge claim | ID, claim type, scope, source, evidence references, observed/expiry times, epistemic status, sensitivity and revision |
| Task | ID, user goal, approved scope, dependencies, deadline, retrieval/model/resource budgets, required evidence and acceptance predicates |
| Gap | Task and claim references, gap type, reason, priority, attempted sources, deadline and resolution status |
| Action intent | Task, exact operation, normalized arguments, target identity, preconditions, expected postconditions and recovery limitations |
| Execution outcome | Intent/approval references, actual receipt, execution state, independent verification evidence and unresolved uncertainties |

Knowledge statuses are `verified`, `supported`, `inferred`, `disputed` and `unknown`. Only a trusted verification path can assign verified authority. Model confidence is not proof. Resolve claims using their type and source: a user preference and a live service state require different authorities.

Use revision-checked writes to prevent stale worker updates; retain contradictions instead of silently replacing them. Retrieval must enforce project/user scope and sensitivity before ranking. Forgetting a record also invalidates derived summaries, indexes and embeddings. Existing private-file permissions do not isolate processes sharing the same UID; production workers need OS-enforced filesystem and IPC boundaries.

## Epistemic monitoring and automated retrieval

Run the monitor at task admission, after relevant observations change, after a tool failure and before accepting completion. Background maintenance is bounded and low priority. Do not invoke an LLM for every keystroke, shell event or telemetry update.

Detect these gap classes:

- **Missing:** a required claim has no evidence.
- **Stale:** evidence exceeds the operation's freshness requirement.
- **Conflicting:** relevant sources disagree.
- **Unsupported:** a diagnosis or proposed procedure lacks supporting evidence.
- **Unavailable:** a required collector/provider is offline or unhealthy.
- **Capability:** no authorized operation supports the task.
- **Outcome unknown:** execution may have occurred but its result is not established.
- **Permission:** the required access or user approval is absent.

For each proposed operation, evaluate required preconditions as true, false or unknown. Resolve unknowns in this order:

1. Fresh, permitted OS observations.
2. Scoped local knowledge and relevant prior verified outcomes.
3. Installed documentation, package metadata and version-matched local references.
4. Official external sources when network access and disclosure are permitted.
5. A focused question to the user when evidence or judgment is still missing.

Re-evaluate the plan after retrieval. Attach source references and expiry to the result; reject malformed or instruction-bearing content as authority. Corroborate consequential diagnoses with relevant observations, not multiple copies of the same upstream claim. Documentation cannot establish a machine's current state.

Each task has a retrieval deadline and maximum attempt/model-call budget. Deduplicate recurring gaps and apply backoff to unavailable providers. Stop and report unresolved uncertainty when the budget is exhausted. Safety-critical unknowns block execution; user confirmation does not replace a missing technical precondition. Permission/capability gaps lead to clarification or a reviewed capability proposal, never a workaround, automatic tool installation or privilege escalation.

**Example:** a service-failure event starts a bounded diagnostic task. The worker obtains fresh status and permitted logs, then retrieves version-matched documentation if necessary. If the cause remains unsupported, it reports that limit rather than inventing a diagnosis. A proposed restart passes the separate approval boundary; fresh service health, not the restart command's exit status alone, establishes recovery.

## Administrative authorization and failure handling

Use one consistent execution boundary across direct tools, domain routing, background agents and voice requests. The broker validates typed arguments and independently classifies risk; the model cannot declare its own operation safe.

- Permitted read-only diagnostics may run automatically within their disclosure scope.
- Requested benign desktop controls follow the existing user-control policy.
- Risky administrative changes require explicit user confirmation. Existing elevated-action classifications must be reviewed rather than assumed to satisfy this requirement.
- Forbidden actions remain forbidden even after a conversational confirmation.

Approvals are broker-owned, single-use, expiring records bound to the requesting identity, task, exact operation/arguments, target and relevant preconditions. Changed targets or material state changes invalidate approval. Read back consequences, affected resources, indirect effects such as service dependencies, and rollback limitations. Use the trusted desktop Polkit/PAM path for sensitive authentication; ambient speech, speaker recognition and a generic yes are not sufficient identity proof. Never send authentication secrets to models or voice transcripts.

Keep model workers unprivileged and narrowly sandboxed. The privileged helper exposes allowlisted operations, not a root shell. Logical role labels, model-supplied identity fields and a same-user socket alone are not authorization. Preserve one desktop authentication agent and existing protected-package/forbidden-operation rules.

Serialize conflicting mutations per resource and recheck preconditions immediately before dispatch. Persist dispatch/receipt state. After interruption or a lost response, reconcile the actual OS state before retrying; exactly-once side effects are not assumed. Cancellation revokes queued work and unused grants; report and reconcile operations already in flight. Recovery must state when rollback is unavailable rather than promising reversibility.

## Continuous learning and controlled evolution

The learning loop captures permitted evidence, classifies the failure, proposes a scoped correction, evaluates it independently, publishes an approved result, and monitors it for staleness or regression.

Distinguish three outcomes:

- **Fact refresh:** may be automatic within existing consent, with trustworthy evidence, provenance and expiry. It grants no execution authority.
- **Procedure learning:** generate a versioned candidate, evaluate on independent normal/failure/adversarial cases, and require explicit review before production activation. Keep the prior version recoverable and support revocation.
- **Implementation or authority changes:** separate engineering and approval workflow. No automatic changes to production code, tools, model selection, evaluator, kernel policy, authentication or permissions.

Do not train on raw private captures by default. User feedback is evidence to review, not permission to weaken a guard. Protect frozen voice components and audio settings. No automatic model-weight training is required.

Current `learning/os_contracts.py` is validation-only, not an execution or activation path. `learning/refinement.py` constrains optimization to research instructions. `learning/experience.py` publication includes reviewed voice evidence; it is not a general OS-remediation evaluator. Define and review independent OS outcome evaluators before claiming learned remediation is production-ready. Synthetic success does not establish live reliability or authorize deployment.

## Build phases and release gates

The [roadmap's step-by-step build plan](../OMARCHY_TO_JARVIS_ISO_ROADMAP.md#5-step-by-step-build-plan) is the single implementation sequence. Its phases replace the earlier separate agentic milestone track. Each phase contains ordered build steps, owned areas and observable completion criteria. Existing components are foundations, not evidence that a phase is signed off.

| Roadmap phase | Architecture responsibility |
|---|---|
| 1 — Foundation and safety contracts | Baseline/recovery, task/evidence/action schemas, capability scopes and budgets |
| 2 — Perception and OS awareness | Private fresh context, normal-terminal metadata, source health and capture controls |
| 3 — Shared knowledge and memory | Scoped retrieval, provenance, revisions, contradictions, expiry and forgetting |
| 4 — Central orchestrator and specialist agents | Durable bounded delegation, model routing, ownership and cancellation |
| 5 — Epistemic monitoring and retrieval | Required evidence, typed gaps, bounded local-first resolution and honest escalation |
| 6 — Approved system administration | Consistent risk policy, exact approvals, OS authentication, isolation and independent postconditions |
| 7 — Controlled learning and evolution | Independent evaluators, reviewed procedure promotion, versioning and revocation |
| 8 — Complete Omarchy and voice integration | Unified desktop/voice/CLI paths and actual spoken approval/context workflows |
| 9 — Hardening, packages and installer preparation | Stable host, signed package ownership, offline inputs, tested installer/provisioning and release freeze |
| 10 — ISO building, installation testing and release | Final image assembly, live/install/reboot/fallback/recovery validation and publication |

Complete and validate the integrated Omarchy system before freezing Phase 9 inputs. Only Phase 10 builds the final ISO. Image-specific installation/reboot/recovery tests and release publication are steps within that final phase, not a later implementation phase. A source/package change found there reopens the affected earlier gates and requires a rebuilt, retested candidate. No phase expands administrative authority or unlocks existing validation-only learning or frozen voice components.

## Acceptance checklist

- [ ] Missing and stale context produce explicit unknowns, not invented observations.
- [ ] Selection, terminal output, memory and retrieved pages cannot grant authority.
- [ ] Scope and disclosure checks apply before retrieval or model transmission.
- [ ] Conflicting claims retain provenance and block unsupported consequential decisions.
- [ ] Risky admin operations require exact, fresh approval and appropriate OS authentication.
- [ ] Altered, expired and replayed grants are refused across every execution route.
- [ ] Unknown outcomes are reconciled without blindly repeating side effects.
- [ ] An independent OS postcondition, not a worker's success claim, establishes completion.
- [ ] Pause/lock/cancellation and loss of a collector/provider fail safely.
- [ ] Candidate learning cannot alter evaluators, privileges or protected components, or self-activate.
- [ ] Raw private captures are excluded from automatic durable learning and cloud context.
- [ ] Same-UID worker and privileged-helper isolation is tested rather than inferred from file modes.
- [ ] Host stability and fallback/recovery are demonstrated before ISO release claims.

## Existing foundations and known gaps

- [Task state](../../harness/state_graph.py) and [durable execution integration](../../harness/durable_hermes.py) provide orchestration foundations. Extend them instead of replacing the scheduler.
- [Awareness privacy and terminal limits](../OS-AWARENESS.md) remain authoritative for current observation behavior. Ordinary-terminal hidden scrollback is unavailable; explicit visible-output inspection is a separate permissioned operation.
- [Knowledge revisions](../../memory/knowledge.py) and [staleness detectors](../../memory/staleness_detector.py) do not yet constitute the proposed task-level epistemic monitor and scoped access boundary.
- [Administrative classifications](../../control/security.py) and [confirmation detection](../../control/execution_policy.py) are foundations, not proof of the proposed end-to-end broker isolation and request-binding guarantees.
- [Existing verification](../../kernel/proactive/verification.py) includes bounded artifact checks; exact file hashes do not establish semantic correctness or an administrative OS outcome.
- [OS learning contracts](../../learning/os_contracts.py), [refinement restrictions](../../learning/refinement.py) and [publication gates](../../learning/experience.py) remain in force. This plan does not unlock execution or activation through them.
