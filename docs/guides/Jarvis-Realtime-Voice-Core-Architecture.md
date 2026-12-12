# Jarvis Realtime Voice Core: Architecture and Implementation Handoff

**Status:** Implementation-ready design; no repository changes made.  
**Audience:** Jarvis coding agents, domain reviewers, and integration lead.  
**Scope:** Human-like, hands-free turn-taking on the existing Jarvis runtime. This extends the earlier Voice Behavior Plan with engine contracts, timing, provider choices, failure handling, and release gates. Examples illustrate intent; they are not a list of magic words. The reference is observable conversational behavior and public APIs, not an attempt to reproduce another assistant's private implementation or voice.

## 1. Product contract

1. **When the user owns the floor, keep listening.** During a long story, offer an occasional soft, short acknowledgement at a safe gap, if useful. It conveys attention, not agreement, judgment, or permission. Never talk across the user's words or force them to repeat. Silence is preferable to a late acknowledgement.
2. **When Jarvis owns the floor, a listener acknowledgement is not a turn.** A brief, complete affirmative sound used only to follow along must not pause or restart playback, trigger a new response, cancel work, advance the conversation, or enter durable history.
3. **Yield to a genuine interruption.** Stop the current output quickly when the speaker takes the floor; keep the mic running. If a correction changes the answer, abandon the obsolete tail and reply from the corrected point. A tone-neutral “Okay, PR four” can help if it clarifies the change; generic filler is not required. For “wait” alone, yield and listen; do not immediately restart.
4. **Answer brief asides and resume when appropriate.** A compact side question may suspend the former point; answer it, then resume just the useful remainder once. A correction, stop, or new agenda invalidates it. Do not append a stale answer after an aside.
5. **Separate the conversational floor from work.** Respond while longer work runs elsewhere. Narrate only meaningful status, and label drafts, queued work, verified results, and unknown outcomes honestly. Conversation interruption never implicitly commits, reverses, or cancels external work.
6. **Delivery:** Telugu first with natural English technical terms; short by default, detailed on request. Work tone is professional and direct; reflective tone is warm and gives space; playful only when appropriate. Keep a consistent voice. Prefer smooth phrase boundaries to exaggerated pauses. Adapt based on explicit intent and context; do not infer emotions from pitch alone.
7. **Silence:** No idle re-engagement after a completed exchange. A tentative unfinished thought or unanswered direct conversational question can get one gentle check-in after 60 seconds, e.g. “Nenu inka vintunna. Time teesuko.” Then stay silent. User speech, a changed context, mute, or disconnect cancels the timer. No check-in for action confirmations that have expired. Normal replies never wait 60 seconds.
8. **Privacy and action boundaries:** Continue existing hands-free listening during an active session. Honor mic mute immediately and do not store raw audio by default. Keep existing action policy, confirmations, and tool receipts. A fragment, silence, or incidental “okay” does not authorize anything. Voice Registry, always-on expansion beyond current sessions, provider migration, and changes to protected voice assets are out of scope.

## 2. Reuse map and provider boundary

A read-only source spot-check against the local checkout at `dbd30c0` found the following modules. Revalidate the active branch and trace their call paths before edits; these locations do not prove runtime behavior or that a capability is enabled.

| Responsibility | Start looking here | Integration decision |
|---|---|---|
| Audio capture and echo reference | `voice/microphone.py`, `voice/speech.py`, echo modules in `voice/` | Retain the capture/device layer and current mute semantics. Capture must stay independent of playback. Reuse echo reference, pre-roll, and speech-boundary signals where supported. |
| Listener cues and turn policy | `voice/acknowledgements.py`, `voice/interaction.py` | Extend the existing decision path. Do not add a second classifier in the playback callback or run two acknowledgement owners. |
| Provider transport and coordination | `voice/daemon.py` | Existing code contains automatic activity settings, explicit activity start/end sends, and stream-end handling. Audit exactly which mode is active and which events make it onto the wire. Keep provider-specific events behind an adapter. |
| Output and delivery accounting | `voice/playback.py`, `voice/speech.py` | Reuse the sink, queue, and playback-reference boundary. Add or extend a generation fence at ingest, queue, and render. |
| Tone and background progress | `voice/persona.py`, `voice/progress.py`, `voice/background.py`, `voice/decision_router.py` | Put conversational and tool-domain decisions in their existing lanes. One voice arbiter owns what becomes audible. |
| Regression infrastructure | `tests/test_hie_contextual_ack.py`, `tests/test_hie_interaction.py`, `tests/test_hie_playback_fence.py`, `tests/test_hie_startup_interruption.py`, voice latency/responsiveness/reconnect and mute tests | Extend and replay existing fixtures first. Use black-box traces through the real boundaries; unit tests alone cannot prove speaker output was stopped. |

**Provider comparison, not a migration decision:**

- **Gemini Live:** Persistent streaming is useful for natural audio. Public docs describe automatic activity detection and explicit activity boundaries when automatic detection is disabled. Provider interruption may arrive after the local decision, so clear local playback immediately and ignore stale output. Treat `audioStreamEnd` as the transport's stream-end signal, not a synonym for user turn-end or a generic cancellation call. The inspected Jarvis source defaults to `gemini-3.8-live` and treats its thinking configuration differently from older models. Verify the runtime model, endpoint, and SDK; a source default does not establish the owner's live configuration. Google's [Gemini 3.8 Live model card](https://docs.cloud.google.com/gemini/platform/models/gemini/3-8-live) is a reference, not a reason to switch. See [Gemini Live capabilities](https://aistudio.google.com/docs/live-api/capabilities) and [Gemini Live API reference](https://ai.google.dev/api/live).
- **OpenAI Realtime:** Public docs describe server and semantic VAD options, and Realtime conversation cancellation and truncation. This is a useful architectural reference for separating generation from what the listener heard, not evidence of how ChatGPT Voice works internally. See [Realtime VAD](https://developers.openai.com/api/docs/guides/realtime-vad) and [Realtime conversations](https://developers.openai.com/api/docs/guides/realtime-conversations). No second provider is needed for the first release.
- **Critical distinction:** Suppressing a response after raw audio was sent is not the same as keeping the acknowledgement out of the response model. If raw mic audio is streamed indiscriminately to a speech-to-speech LLM, we cannot truthfully make that guarantee. Use an outbound gate: quarantine candidate overlap audio locally, make the floor decision, flush pre-roll and forward only admitted speech. If a separate speech service is used for classification/transcription, say exactly where audio is sent; prefer local features or a small local recognizer for these short decisions. In a provider mode that cannot support input ownership safely, label it compatibility mode and do not declare the strict gate shipped.
- **Context correction:** Local fencing is mandatory independent of provider support. If the provider adds an unheard assistant tail to context and offers no appropriate truncation contract, reconcile from the local committed transcript in a fresh/reseeded session when necessary, without replaying action events. Test that tradeoff instead of assuming provider parity.

## 3. Component layout and ownership

```text
MIC (continuous) -> echo / VAD / rolling pre-roll -> local speech evidence
                                                         |
                                                Turn Governor
                                    _________/            |            \\_________
                                   /                      |                      \\
               acknowledgement-only lane        admitted user turn        control lane
               local cue / no model call       provider adapter          yield / cancel
                                   \\                      |                     /
                                    ---> Output Arbiter <-+---- Background Work/receipts
                                                  |
                                  playback fence -> device -> rendered watermark
                                                  |
                             turn ledger (semantic turns and audible checkpoints)
```

**Turn Governor** is a single serial reducer/coordinator, driven by monotonic timestamps. Audio hardware callbacks must not wait for classification, network, file writes, or locks held by provider tasks. Bounded input/output queues carry events to the owning tasks; publish an overflow metric and degrade safely rather than letting delayed audio play later. During user speech, drop speculative acknowledgements first. Treat a user hard stop as high-priority control, even if a queue is full.

**Output Arbiter** has one audible owner per device: answer, acknowledgement, check-in, or status. Primary answers and the user's current floor beat incidental status. Cues/status can be dropped without loss. Route every audible path, including cached acknowledgement clips and fallback TTS, through the arbiter and the same echo reference. Live controls (mute, stop, disconnect) preempt every path. Never stack two TTS streams.

**Background Work** publishes typed progress/receipts bound to a task ID, owning intent, and visibility policy. It cannot directly play audio, and a renderer cannot issue privileged tools. Keep task cancellation separate from speech cancellation, explicit when needed. Existing action approval and result-verification gates remain authoritative.

### Internal event contract

Use existing equivalents where present. These are logical types, not mandatory filenames:

| Field or event | Required purpose |
|---|---|
| `session_epoch` | Increment on reconnect/reset; reject events from the previous connection. |
| `utterance_id`, `audio_span`, `t_mono`, `source` | Identify a bounded mic candidate and its real timing. Order reducer events and detect duplicates; do not persist raw audio. |
| `SpeechStart / Partial / Gap / SpeechEnd` | Classify with evidence instead of treating raw VAD as intent. Distinguish recognition revision from a final span. |
| `Backchannel / TakeFloor / Hold / Ignore / Ambiguous` | Distinguish semantic floor ownership from transport activity. Keep candidates revisable until committed. |
| `turn_id`, `intent_revision`, `generation_id` | One turn may have revisions; any obsolete output/event must fail its fence even after provider cancellation arrives late. |
| `PlaybackCommitted` | Record a device-confirmed rendered count/time where available, or a conservative clip/phrase watermark. Do not treat queued text as heard. |
| `WorkEvent(task_id, intent_revision, state)` | Deduplicate progress, keep verified receipts, and suppress obsolete narration. |
| `PromptAwaiting / CheckInDue / Mute / Reset` | Timer ownership and higher-priority device/permission state. |

Keep conversational state, provider connection state, and work state distinct. Example reducer phases: `QUIET`, `USER_HAS_FLOOR`, `THINKING_PAUSE`, `ASSISTANT_HAS_FLOOR`, `OVERLAP_PENDING`, `AWAITING_ANSWER`. Mute and connection health are orthogonal, not alternative floor states.

### Transition rules

| Current state + evidence | Required transition |
|---|---|
| Jarvis speaking + short overlap starts | Hold mic candidate locally. Keep current playback for a plausible acknowledgement. Do not emit provider activity start just from energy. |
| Candidate ends as acknowledgement only | Discard candidate, keep same generation and playback position; no answer, model event, cancellation, or durable memory. |
| Candidate extends into real speech or explicit stop | Commit floor take once; fence old output immediately; retain leading audio from pre-roll and continue listening. |
| Candidate uncertain | Use a tightly bounded local decision window; if speech keeps going or looks intentional, favor listening. If needed, gently duck at a phrase boundary, not an unconditional pause for every “mm.” Never auto-resume after explicit stop. |
| User owns floor + safe short gap | Optionally emit one local cue within budget. If user resumes before it starts, drop it. If user resumes during it, cancel/fade cue quickly without stealing the turn. |
| User clearly finishes a request | End admitted activity and generate promptly. For incomplete semantics, stay listening even through a brief gap. |
| Unfinished pause or direct unanswered question hits 60s | Recheck owner, mute, current task and timer generation atomically; at most one check-in, then quiet. Complete idle does not create this timer. |
| Muted, disconnected, or reset | Cancel unsent cues and timers; discard pending input and stale output. Resume under a fresh epoch; do not replay orphaned responses or side effects. |

## 4. Acknowledgement engine and real-time change of direction

### User acknowledgement while Jarvis speaks

Use combined evidence: who owns the floor, timing/placement, speech duration, continuation, addressee cues, recognized intent and contextual fit. Short affirmation used as a listener cue is different from an answer to a question or a true correction beginning with an affirmation. Treat “mm”, “sare”, “okay”, and Telugu/English/Hindi variants as examples or features, never sufficient labels. Learn calibration from labeled utterances and false-interrupt recordings; make thresholds configurable and versioned. A person who says neither of those words can still acknowledge or interrupt.

Use a bounded volatile overlap buffer with leading pre-roll; never continuously hold committed audio. Begin forwarding when control takes the floor or substantive speech is admitted, not after the full sentence. An explicit `wait/stop` event should stop quickly even before the user has finished explaining. On low certainty, favor retaining content over discarding speech; fail closed for external actions. Background speech without evidence the user is addressing Jarvis does not become a command. This is acoustic/turn judgment, not speaker identification or authentication.

### Jarvis acknowledgement while the user speaks

Use a small set of approved, neutral in-voice cues if available; otherwise use a cheap, measured local rendering route or stay silent. No model roundtrip for an incidental “mm-hm.” Never train or imitate someone's voice from unapproved recordings. Cues are optional: choose a gap after a clause or substantial listening, cancel if the speaker has restarted, impose a cooldown, and suppress when the speaker is upset, requested silence, is issuing an action, or is already pausing for a reply. Use quiet intensity, no repeated loops, no affirmation of content. Do not enable provider-generated proactive replies and a local cue owner simultaneously.

### Cancel, reconcile, and restart

1. **Reserve the floor:** immediately set old generation `G` obsolete and increment the intent revision when the new semantics warrant it. Do this before any provider RPC.
2. **Stop what the user hears:** stop future frame enqueues for `G`, clear that generation from the local queue, stop/fade active output, and take an accurate rendered watermark. If the provider owns audio buffers, also exercise the documented output-clear path. Keep mic and echo capture alive.
3. **Notify the provider asynchronously:** request cancellation/clear/truncation where supported. Bound retries and ignore late packets even if provider reports success. In strict mode do not admit the overlap until the local decision grants the floor; for a real interruption, replay retained onset audio once and avoid duplicate activity boundaries.
4. **Commit the next semantic turn:** use the user's latest words with retained context. A correction replaces only what it refers to, preserves other constraints, and must not claim an action was changed if it already happened. An aside can save a lightweight continuation: remaining goal, last audible checkpoint, revision, and expiry, not raw remaining PCM. Resume at most once if still relevant.
5. **Avoid repeated output and side effects:** accept new output only for the current epoch/turn/generation. Old tool receipts still update their own tasks accurately, but must not read themselves out over the user's new conversation. Never replay a send, deletion, or payment when reconnecting or regenerating. If the outcome is uncertain, check first.

Examples:
- Jarvis is mid-explanation. the owner softly says “sare” and stops: playback continues, same generation, zero response-model events for that span.
- The owner says “sare… kaani short ga cheppu”: the continuation makes it a real interruption; Jarvis stops the current version and gives a shorter explanation without repeating the old intro.
- The owner: “PR five kaadu, four.” Jarvis stops and replies with PR four. A later PR five result is not spoken as the current answer.
- The owner: “Lint ante?” Jarvis answers briefly and resumes only the next useful point if still relevant.
- The owner: “Wait.” Jarvis goes quiet. No “Okay? Should I continue?” loop. A subsequent question or an explicit “continue” determines the next action.

## 5. Timing, buffering, and performance

Initial engineering targets are **defaults to tune on the owner's hardware**, not measured performance or production promises. Report p50/p95 and false-interruption rates separately on speaker and headset; never average away bad cases.

| Boundary | Starting target or control |
|---|---|
| Audio capture | Reuse current frame format and native rate; resample only at adapter boundary. A 10–20 ms processing frame is a reasonable starting point if hardware supports it. |
| Leading audio retention | Start with ~250 ms pre-roll and bound the overlap quarantine; tune from missed-first-word and ACK false-positive recordings. Never keep it after disposition or mute. |
| Confirmed stop → last old sound at the device | Target p95 ≤100 ms after local decision, plus report actual speech onset → silence separately (initial target p95 ≤300 ms for clear barge-in). Network cancellation is not counted as device silence. |
| Ambiguous overlap | Starting budget 150–300 ms from overlap onset for the first local decision; clear substantive evidence, stalled classifier, or an overrun should not create permanent talk-over. Test clipped first words separately. |
| End of clear short turn → first meaningful audible response | Initial p95 goal ≤1.2 s on a healthy connection in the test setup, report hardware/network and measure the real answer separately from cached cues. Do not wait the full ambiguity window after a clearly ended turn. |
| Endpoint timing | As a starting tuning range, a clear short turn may close after ~250–450 ms of silence. Allow longer semantic pauses for incomplete clauses; do not let an unfinished pause generate an answer. Measure missed and early endpoints. |
| Optional assistant backchannel | Start with a short cue ≤400 ms, no more than once every ~8 s, only in a safe gap and after meaningful listening. Use at most one pending cue. Measure and tune; safe silence wins. |
| Gentle check-in | Exactly one at/after 60 s in an unresolved eligible turn, not after a completed conversation and never as consent. Use fake-clock tests around the boundary. |

Instrument VAD onset, decision, provider-send admission, provider first output, first meaningful rendered sample, and last stale rendered sample, plus overflow, suppressed cues, stale chunks, double endpoints, and recovery time. Use monotonic times, opaque IDs, mode and verdict counters; do not include raw audio or transcripts in default logs. Compare before/after using the same recordings, audio device, volume, provider configuration, and network class. Do not ring-buffer indefinitely, add a network call on the overlap hot path, or hide answer lag behind a fast local acknowledgement.

## 6. Degradation, safety, and rollout flags

- **Echo and microphone:** replay synthetic and consented local clips with Jarvis audible; echo must not become a user command or self-interruption. Mute immediately blocks new input and drops unsent audio; keep the UI indicator truthful. Use the existing hardware path and reference signal. Do not rely on VAD alone for semantic control.
- **Recognition failure:** if speech evidence is unavailable, continue listening and stay quiet for unclear audio rather than sending every fragment to the response model under the strict-mode label. For intelligible but ambiguous requests, ask one focused question. Surface degraded behavior where useful, not after every utterance.
- **Network/model failure:** on timeout, 429, or disconnect, keep local stop/mute responsive; use existing bounded backoff and fallback. Reset connection epoch, safely recover committed context, discard pending old audio, and do not duplicate side effects. Preserve long-running tasks separately. If the voice route is genuinely unavailable, say so once through an available fallback instead of claiming continued listening.
- **Playback failure:** discard transient status, reconcile the rendered watermark conservatively, and do not resume a stale frame queue. Every renderer, including fallback voices, must obey the same fence.
- **Actions:** typed approval references the specific action and payload revision. If Jarvis just asked a consequential yes/no, do not globally discard all short replies; route clear answers to the existing verification/approval mechanism only when that mechanism accepts them, with no inference from a casual acknowledgement. If a correction changes target or scope, invalidate stale approval and re-request under existing policy.
- **Learning:** collect consented, redacted fixtures for misses, user corrections and false interruptions. Tune a versioned policy behind a flag with replay and human review. Do not silently train on raw sessions, lower permission rules, or let the model rewrite the voice core at runtime.
- **Rollout:** first observe locally without changing routing, then enable the local arbiter and output fence behind a flag, then trial strict input gating with one supported Gemini Live adapter. Keep rollback instant and preserve the current provider config by default until tests pass. Compatibility mode must not claim zero forwarding. The same flag must not leave two arbiters active.

## 7. Acceptance matrix and verification

Use a fake clock and deterministic input traces, a fake provider that records exact outgoing events and emits late chunks, a sink that records actual rendered or simulated rendered frames, and then physical full-duplex tests. Assertions must cover both what was sent and what the user heard. For the zero-forward case, inspect the provider boundary (audio frames and activity/semantic events), not just the transcript UI.

| ID | Scenario | Pass criteria |
|---|---|---|
| V01 | Jarvis speaks; short listener cue ends normally | No pause, cancellation, response creation, memory entry, or response-model audio/event for that candidate in gated mode; original generation continues. |
| V02 | Same cue followed by a correction or new question | Admit the substantive turn once; keep its onset; fence old output; commit latest intent without repeating the obsolete answer. |
| V03 | Clear “wait” during a chunk; provider cancel arrives late | Old output ends within budget; no late frames are rendered; Jarvis waits without guessing or auto-resuming. |
| V04 | Short aside during an explanation | Answer the aside and resume only the useful next point once; do not resume if agenda changed. |
| V05 | User tells a long story with natural gaps | Optional quiet cue only at a safe gap; no stealing the turn, no repeated filler, and nothing is clipped if the user restarts. |
| V06 | Complete silence; mid-thought silence; pending ordinary question | No check-in for completed exchange; one check-in only for eligible unresolved state at/after 60s; race at 59.9–60.1s suppresses cue when the user resumes. |
| V07 | “Okay” in a work/action confirmation | Incidental cue is not approval; explicit scoped response uses existing policy. Correction invalidates stale approval; no duplicate side effect. |
| V08 | Late chunks, duplicate events, reconnect mid-correction | One logical response at most; no stale output or duplicate tool execution; verified task state can recover independently. |
| V09 | Echo, TV chatter, nearby people, non-speech noise | No false commands or self-replies on fixtures; verify both directions with speakers, not just headphones. No speaker biometric inference. |
| V10 | Mute during overlap or status cue | Device/output and outbound route honor their configured mute controls; no buffered input or stale cue leaks after unmute. |
| V11 | Work, sadness/reflective tone, casual humor; Telugu-English switching | Same personality with context-appropriate expression, clear pace, brief defaults, detailed when requested; no repeated “okay,” choppy cuts, or forced empathy. |
| V12 | Long task while a new question arrives; old task completes | New question gets the floor; task receipts stay accurate, no stale progress narration, no claim of premature completion. |
| V13 | Timer boundary, overflow, provider outage, capture loss | No invented status, stale output, or action replay; bounded recovery and useful fallback. |
| V14 | Clear completed request vs hesitation with incomplete phrase | Prompt useful audio for the former; wait for completion for the latter. Report first meaningful answer latency separately from any cue. |

**Release evidence:** run the upstream behavior gate and voice regressions under the repo's supported Python versions; replay all V01–V14 fixtures; attach a redacted metrics comparison; run speaker/headset smoke tests with current continuous listening and real interruption. Work and main-branch approvals remain unchanged. A cloud-only pass is not evidence of physical microphone/speaker behavior. A model change is not a prerequisite or a substitute for these tests.

## 8. Coding-agent orchestration and delivery order

The lead owns scope, integration, and evidence; do not give the entire project to one coder. Work in isolated branches or worktrees. Each specialist finishes with an independent same-domain reviewer, who reproduces regressions, verifies system constraints, and sends concrete findings back for fixes and a retest. Reviewers do not approve their own implementation.

| Track | Specialist owns | Independent review gate |
|---|---|---|
| A. Front-end timing and floor policy | Map the current hot path, local evidence, overlap quarantine, ack vs turn decisions, silence clock | Verify V01, V02, V05, V06, V09, V14 including exact upstream events and ambiguous overlaps. |
| B. Audio playback and provider adapter | Device fence, cancellation, acknowledged/rendered boundary, provider-specific admission and teardown | Verify V03, V08, V10, V13 with late packets, restart and real speaker measurement; verify only one output owner. |
| C. Conversation and work coordination | Tone/prosody, corrected intent, aside continuation, status arbitration, unchanged confirmation | Verify V04, V07, V11, V12 plus staged receipts and cancellation of narration only. |
| D. Integration and verification | Fixture labels and baseline, cross-track contracts, real-device matrix, flag and rollback | Fresh end-to-end reviewer runs the combined release gates and lists what was not verified. |

1. **Inventory:** pin the active checkout and actual model/SDK, read repo guidance and existing tests, instrument baseline captures, and record current interop. Confirm which process owns capture, VAD, TTS, tools, and timers. Do not edit protected settings or frozen assets without approval.
2. **Contract and tests first:** agree event IDs, phases, local admission and sink semantics; add failing tests for acknowledgement passthrough and stale audio before changing behavior. Track deadlines and no-LLM admission as separate gates.
3. **Build incrementally:** first output fence and local cue arbitration; next outbound admission and correction; then aside, one-minute rule, tone and progress. Keep each tranche testable; fix review failures before joining branches.
4. **Integrate and verify:** exercise current continuous voice path with fake provider and real microphone/speaker; compare baseline and candidate; document provider limitations and fallback. Stop if authentication, tool confirmation, task state, mute, or hands-free regress.
5. **Return:** list changed files, exact test commands/results, redacted event traces proving no forwarding and no stale audible output, p50/p95, supported provider path, rollback steps, and remaining blockers. Never claim the new behavior or another assistant's exact voice was reproduced without evidence.

**Done:** Jarvis can listen without stealing the turn, continue through harmless listener cues, pivot mid-sentence on real corrections, and speak naturally without breaking tools, continuous listening, or user control. A successful dry run alone does not meet the device gate.

## 9. Intent understanding and natural delivery are separate decisions

**Understand the request before choosing how to say the answer.** At turn commit, resolve (1) the speech act: ask, tell, correct, stop, request an action, or acknowledge; (2) the target and references such as “adi” or “the earlier one”; (3) constraints and what changed versus the previous turn; and (4) whether this is information, background work, or an action requiring policy checks. Use the interpreted words, recent committed context, and the user's explicit corrections. For code-switched or low-confidence speech, retain alternatives long enough to disambiguate. If uncertainty could change the answer or action, ask one short question. Avoid stating a guess as fact. Keep a reversible conversational assumption separate from permission to act.

**Choose delivery separately.** A style policy selects register, brevity, pace, pause density and warmth. Let explicit wording lead, then use context and optional acoustic cues such as speaking pace, hesitation, stress and intensity. These cues vary with the individual, language, hardware and environment. A calm/clipped/noisy voice is not a reliable emotion label. Leave the style neutral and attentive if signals conflict. Never diagnose, announce “you sound sad” as a fact, create a persistent mood or identity profile from audio, or let tone change the action or approval outcome. Explicit “short ga,” “Telugu lo,” or “just listen” should take priority. For sadness disclosed in words, a calm brief response or listening is often enough; do not force advice. Urgency calls for a shorter, clearer response, not a louder one.

**Use model and audio capabilities intentionally.** Give the response model the admitted utterance, relevant context, requested depth and a short delivery directive. Stream coherent clauses and pronounce Telugu-English terms naturally. Prefer the current voice and measured pacing controls where supported; where a provider ignores style controls, use wording and punctuation plus safe phrase segmentation, without changing voice providers by default. Do not aggressively time-stretch, fake emotion or add filler to imitate humanness. Have a native or fluent listener judge the actual recording, not the transcript alone.

**Additional gates:** (a) same words spoken in calm and urgent tones keep the same intent and tool/action decision; only delivery may change; (b) a misheard technical entity or “adi kaadu” correction resolves correctly without guessing; (c) neutral words with an ambiguous tone get a neutral, warm reply without an emotion claim; (d) Telugu-English mixed speech comes back natural at normal cadence on both headset and speakers; (e) identical intent and tone never override an explicit request for detail, silence or a specific language.
