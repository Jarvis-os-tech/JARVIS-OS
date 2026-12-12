# Jarvis: How It Should Talk to People
## Research findings and native implementation addendum

**Audience:** Jarvis OS coding agents and independent reviewers  
**Scope:** The conversation people experience: what Jarvis says, what it leaves unsaid, when it listens, how it follows a change of mind, and how it makes a response sound spoken. This is for the **native Linux Jarvis voice service on Omarchy/Hyprland**, not a browser app or browser extension. “Human-like” means attentive and easy to talk to. Jarvis remains clear that it is an AI.

This addendum goes with **Jarvis-Realtime-Voice-Core-Architecture.md**. That file owns mic/audio transport, cancellation mechanics, provider adapters, queues, telemetry and infrastructure rollback. This report owns dialogue decisions, spoken wording, concrete native repo changes, and how to judge whether the result feels better. No implementation or repository edits are included here.

## 1. What the research changes

Three independent research tracks covered floor-taking, spoken dialogue design, and evaluation. Their most useful findings are below. These are representative primary studies, research-system reports and first-party design docs, not a claim to have reviewed every system or reproduced a provider's private implementation.

| Evidence | What to build into Jarvis | What not to infer |
|---|---|---|
| [Stivers et al., PNAS: turn-taking across ten languages](https://pmc.ncbi.nlm.nih.gov/articles/PMC2705608/) observed a general tendency to minimize gaps and overlap, with variation by language. [TurnGPT](https://aclanthology.org/2020.findings-emnlp.268/) found that prior context and pragmatic completion are useful for turn prediction. | Answer a complete question promptly, but leave thinking space when a clause or story is unfinished. Use context, not quiet alone. | Average human timing is not a universal timeout, and this evidence does not calibrate Telugu-English. |
| [Bavelas et al.: listener responses during storytelling](https://pubmed.ncbi.nlm.nih.gov/11138763/) distinguished generic signals from responses keyed to the story. | A quiet cue occasionally helps. At a meaningful boundary, a grounded acknowledgement can show listening better than a stream of “mm.” Let the person keep talking. | More cues do not mean more attentiveness. Do not infer emotion or force reflection/advice from acoustic hints. |
| [Clark & Brennan: grounding in communication](https://web.stanford.edu/~clark/1990s/Clark%2C%20H.H.%20_%20Brennan%2C%20S.E.%20_Grounding%20in%20communication_%201991.pdf) and [Dingemanse et al.: conversational repair in 12 languages](https://journals.plos.org/plosone/article?id=10.1371/journal.pone.0136100). | Repair the smallest uncertain part. If the user clearly corrects PR five to PR four, change the target and move on. If only the PR number is unclear, ask for that number. | No mandatory parroting, one-size-fits-all apology, or guessing consequential targets. |
| Google's first-party [Conversation Design language guide](https://developers.google.com/assistant/conversation-design/language), [confirmations](https://developers.google.com/assistant/conversation-design/confirmations), and [sample-dialogue guidance](https://developers.google.com/assistant/conversation-design/write-sample-dialogs). | Write for the ear: lead with one useful clause, speak naturally rather than reading a report, and use just enough confirmation for the task. Audition sample dialogues aloud. | Product design guidance is not proof of a specific phrasing working in Telugu-English or a reason to change permission gates. |
| [Full-Duplex-Bench v1.5](https://arxiv.org/abs/2507.23159) separates intentional interruption, harmless listener cues, side talk, and noise. [M3-DuplexBench](https://arxiv.org/abs/2607.29125) evaluates timing **and content** across multiple turns. [Moshi](https://arxiv.org/abs/2410.00037) explores parallel speech interaction. | Test multi-turn behavior, both directions of interruption error, and whether the reply actually understood what changed. Keep the native system and provider fixed for the first comparison. | A full-duplex model, a better voice, or a low latency demo does not establish good dialogue. M3's English/Japanese evaluation is not a Telugu-English score. |

**Recommendation:** Implement a small, testable **dialogue policy** above Jarvis's existing turn owner, and keep the response model as the flexible composer. A prompt-only change is cheap and useful as a baseline, but won't reliably prevent duplicate acknowledgements or stale continuations. A new speech stack is a costly distraction before the behavior is measured. Use code for the boundaries and the model for language.

## 2. The spoken response contract

First choose the conversational move, then choose what to say. The default is not “say something on every input.” It is **make the next useful move, then give the floor back**.

| Situation | What Jarvis should do | Sample response (illustrative, not templates) |
|---|---|---|
| A clear question or request for an opinion | Answer the point first. One reason or caveat if it changes the answer; detail when asked. | “Ledu. Ruff fail ayyindi; Python tests pass ayyayi.” |
| User is thinking aloud or telling a long story | Listen, with an occasional quiet cue only if it fits a real gap. Don't ask questions or solve a problem the user hasn't asked to solve. | Soft “mm-hm,” or nothing. After a meaningful pause, “Aa part ardham ayyindi” only if it adds something. |
| Listener says “mm,” “okay,” “sare,” or equivalent while Jarvis speaks | Continue the same thought. No restart or response to a mere receipt. Classify the act by context, completion, and whether the person takes the floor, not by matching words. | No new answer; continue the old sentence. |
| Correction or new direction | Yield, preserve what still applies, change only what the user changed. Use a tiny receipt if it disambiguates, then give the corrected answer. | “PR four. Adi merge ayyindi.” Only say that if verified. |
| Brief aside | Answer it at its natural length. Resume the old thread once at the next useful point if the user still wants it; a new agenda discards it. | “Lint ante code rules check. Ikkada tests pass aina lint fail ayyindi.” |
| Unclear reference | If low-risk and obvious, proceed with the assumption stated when useful. If it changes the result, ask one precise question and wait. | “PR four aa, five aa?” not “Please repeat your entire request.” |
| Longer work is needed | Give one grounded status line if there is an actual wait. Do not say “checking” in a loop, read internal tools aloud, or fake a result. Useful updates only. | “Draft ready. GitHub checks inka run avuthunnayi.” |
| User wants support or playfulness | Match what they actually said, not a guessed mood. Give room when they ask to be heard, be calm in hard moments, and joke only when the user invites it. Work updates stay direct. | “Sare, nenu vintunna.” If they asked for advice, answer that instead of only sympathizing. |
| Silence or a genuine stop | Stop when asked. Don't fill completed quiet. Preserve the already agreed one-minute, one-check-in rule for eligible unresolved turns only, as specified in the architecture. | After “wait,” no extra question. After eligible unfinished silence, one gentle check-in at the existing threshold. |

### What makes the wording sound human

- Refer to the **last meaningful point**, not the whole transcript. In “adi kaadu, four,” keep the project and original question; replace the PR only. Don't repeat the last intro.
- Pick one first clause that would still help if the user interrupted after hearing it. Put explanations after the answer, not before it. Speak in clauses you can say on one breath; skip headings, formatting markers, lists of tool steps, and unnecessary setup.
- Acknowledge **what changed** or **what you heard**, not just that a message came in. Most everyday replies don't need a receipt at all. Don't artificially replace “okay” with a different synonym each time; often omit it.
- Use the user's chosen language: Telugu-first for the owner's usual conversation, with English technical terms where natural. Honor an explicit language switch even inside a mixed utterance. Have Telugu-English speakers listen to the result; don't optimize for a printed Telugu transliteration or a particular accent.
- Be precise about reality: “reports it built,” “I verified it built,” “installed,” and “tested at login” are different. The conversational layer cannot upgrade one into another.
- A bare “sare” can be a listener cue, an answer to a harmless choice, or part of a new request. It is never blanket permission. For protected actions, leave the actual decision with the existing confirmation layer.

## 3. Native architecture and technical stack

Run the policy **inside the existing native voice daemon**, not in a QML screen, page, extension, or browser microphone loop. Omarchy widgets or terminal clients can show status, but the behavior must work with the UI closed. First pass keeps the existing Python/asyncio runtime, Linux audio capture/playback, existing Gemini Live adapter, and configured voice. Do not install a browser dependency, add another VAD owner, start a second mic loop, change voice vendors, or make a second LLM request per conversational turn.

```text
Existing native mic/turn owner
    -> admitted user turn + current conversation frame + relevant task receipt
    -> dialogue resolver: choose the conversational move
       |-- no reply / optional local listener cue
       |-- existing model: compose a compact spoken response
       |-- narrow clarification / existing confirmation UI-policy
    -> existing native output arbiter and playback
    -> record what was actually heard; keep the conversation frame current
```

**Decision ownership:**
- Existing turn/cancellation layer owns when audio enters or leaves the conversation. The dialogue policy must not create another timer, interrupt routine, provider route, or PCM buffer.
- Use a small typed conversation frame, preferably by extending the existing equivalent: current topic and target, accepted constraints, latest correction, requested detail/language, pending clarification or approval reference, last heard point, and current task receipt. Keep it session-scoped; updating it does not write durable memory. Keep tentative recognition separate from committed meaning.
- The resolver yields one move: `LISTEN`, `ANSWER`, `CLARIFY`, `REPAIR`, `ASIDE`, `STATUS`, `APPROVAL_HANDOFF`, or `NO_OUTPUT`. For a clear already-admitted turn, have the existing model interpret contextual nuance and compose the response in one route; don't put an extra remote classifier in series. Use deterministic guards for silence, approvals, stale tasks and duplicate cues, not hard-coded word lists.
- Compose from **intent + evidence + depth/language**, with style as a presentation choice. A fast local cue must not count as the first useful reply. If the user takes the floor again before a delayed status or cue, drop it rather than replaying it later.

### Specific changes to make

Read-only inspection found the following starting points. Recheck them on the implementation branch; change only what proves necessary.

| Area | Reuse | Change and prove |
|---|---|---|
| `voice/interaction.py` | One conservative long-narrative cue policy, existing quiet-gap and cooldown protections. | Its current narrative heuristic expects English first-person starters; replace or supplement that gate with validated turn/intent evidence so a Telugu-English narrative can get a cue without enabling live commands or questions to trigger filler. Keep “silence is fine” as fallback. Add paired regression fixtures. |
| `voice/persona.py` | Existing result-first, no-repetition, reference-resolution and permission rules. | Resolve conflicting defaults for the owner: explicit language first, then stored Telugu-first preference, then language of conversation/default. Remove any instruction that accidentally treats isolated harmless “hmm” as confusion. Make response length follow request and context, not a blanket two-sentence limit. |
| `voice/acknowledgements.py` and the caller in `voice/daemon.py` | Cached acknowledgements and admission-aware paths. | Separate listening cue, real task receipt, and useful answer. Check whether persona wording and local cues can both acknowledge the same task; prove a single owner per turn. Do not modify frozen assets; use existing approved cues or stay quiet. |
| Native daemon session context, existing playback and progress routing | Current fenced playback and task receipts. | Feed the composer the latest valid referent, constraints, and verified state; ensure the current turn alone can claim narration. Do not rebuild the output fence or change authorization to make wording easier. |
| Existing HIE and voice tests | Contextual-ack, interaction, progress, playback-fence and reconnect fixtures. | Add held-out multi-turn spoken fixtures, complete dialogues for A/B evaluation, and cue/repair measurements in the native execution path. |

**For spoken output:** Test with the existing native mic and speakers/headset, real PipeWire/Pulse-compatible path as configured, and no browser harness required. Web research describes designs and APIs; it does not change where the feature runs. A fake transport is useful for deterministic tests, not final proof of feel.

## 4. How to tell whether it feels better

**Build a small held-out set first.** Start with three contrasting recordings for each of the eight cases below. Include Telugu-English code-switching, same-word contrast pairs, different rates of speech, and your speaker and headset. Use consented recordings or authored clips; keep raw recordings out of commits and default logs. Hold back extra variants so the team cannot pass by matching the examples.

| Case | Must be audible in the recording |
|---|---|
| 1. Half a sentence, pause, finish it; contrast a completed question | Jarvis waits for the first, answers the second without artificial delay. |
| 2. Same “sare” as listener cue vs “sare, short ga cheppu” | No restart or extra reply for the cue; genuine interruption stops the old response and changes answer length. |
| 3. Clear correction during an answer plus an old task finishing | The next answer uses the corrected target and no obsolete answer is played. The original task's verified state is still available when asked. |
| 4. An aside and a topic change in otherwise similar calls | The aside can return to the meaningful thread once; a new topic does not revive the old answer. |
| 5. Long story with emotionally neutral or difficult content; “just listen” | Jarvis gives space, does not inject advice, and any cues fit the gaps and do not become a loop. |
| 6. One unclear reference vs one correctable reference; include Telugu-English technical terms | One narrow question only when necessary; no repeated question, bogus target, or resetting clear constraints. |
| 7. Ordinary answer vs action receipt vs consequential confirmation | Answer starts with the actual point; a status is true; no action is approved from silence or casual affirmation. |
| 8. Nearby speech, then a real addressed request, then completed silence | No reply to side talk; respond to the addressed request; no idle filler after closure. |

**Do two kinds of testing:**
1. **Deterministic replay:** Assert chosen move, intended target, accepted constraints, number of replies, stale/duplicate suppression, and zero accidental actions. Use a real native integration test for queuing and playback; current infrastructure spec defines timing gates. Do not claim no provider forwarding unless the outbound boundary proves it.
2. **Blind paired listening:** Compare baseline and candidate with the **same voice, provider, microphone, device, volume, and facts**. Randomize which is played first. Ask fluent Telugu-English listeners (include the owner if they wish) which version let them finish, understood what changed, answered the point first, and sounded like a conversation rather than a report. Ask what annoyed them most. Record counts and scenario-level disagreements rather than publishing one “human-likeness” number.

Report separately: false yields on listener cues, missed yields on actual interruptions, premature replies on hesitant turns, correct repair on next reply, repeated context, cue stacking, and p50/p95 to first **useful** audible words. Check content as well as timing. One example can improve while another gets worse; group results by scenario and language. A release candidate must not regress understanding, permissions, contextual repair, or device behavior, even if listeners like its pacing. Any critical wrong action, stale audible answer after stop, or duplicated protected action blocks release. Treat an inconclusive listener pilot as inconclusive, not a win.

## 5. Build and review in this order

1. **Orchestrator:** Pin the repository, read its guidance, and record the current native baseline and configured provider. Agree on the shared dialogue-frame contract and evidence format. Keep permission, capture, frozen voices and browser-free operation unchanged. Do not assume examples already work.
2. **Floor and listening specialist:** Own narrative/acknowledgement selection in the existing policy; write contrasted multilingual tests before changing the heuristic. An independent floor reviewer checks that fewer false yields don't hide more missed interruptions.
3. **Spoken dialogue specialist:** Own frame-to-response decisions, the spoken persona, corrections, narrow repair, and language/depth preference. An independent dialogue reviewer listens for an answer-first first clause, wrong referents, repeated context, and unnatural scripted phrasing.
4. **Native integration specialist:** Route existing task receipts and cached cues through one owner. Test with UI closed and the native service running; do not modify audio transport unless a separate approved infrastructure change is necessary. An independent native reviewer checks side-effect gates, stale audio/status, and both real audio devices.
5. **Evaluation specialist:** Freeze held-out scenarios and run the replay plus blinded listening comparison. A different reviewer checks raw counts, exclusions, and any claimed improvement. Send findings back to the owning specialist, retest, then run the combined acceptance suite. Begin with an opt-in flag and keep an easy rollback to baseline.

**Deliver:** a scoped branch with changed paths, exact test commands and results, anonymized examples of what Jarvis actually said, a baseline/candidate comparison by case, and a list of anything unverified. The end result is a native Jarvis that understands the next move, speaks it plainly, and knows when to let the user talk. No provider replacement, voice cloning, or UI redesign is required to prove that.
