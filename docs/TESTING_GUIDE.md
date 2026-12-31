# JARVIS-OS Testing Guide

Use this sequence for every feature or behavior built in JARVIS-OS.

## 1. Run the narrow automated checks

Start with the tests that exercise the changed code:

```bash
.venv/bin/python -m pytest <relevant-test-files> -q
```

Keep install and runtime checks isolated with temporary `HOME` and `XDG_*` directories. Never weaken policy, confirmation, kernel ABI, or frozen voice-asset checks to make a test pass.

## 2. Check the runtime

From the repository root:

```bash
jarvis check
jarvis status
jarvis task list
```

## 3. Exercise the feature without a microphone

Use the CLI directly. Run the request through the live-session path and the typed-planner path when the feature crosses both paths:

```bash
jarvis send "<request that exercises the feature>"
jarvis say "<the equivalent typed request>"
```

Example:

```bash
jarvis send "Check my system vitals and list running services"
jarvis say "Check my system vitals and list running services"
```

Do not treat a zero exit code or launch receipt as proof. Inspect the returned result and verify the real side effect or state change.

## 4. Run repository gates

After the feature-specific checks pass:

```bash
.venv/bin/python -m pytest tests/ -q --ignore=tests_e2e
.venv/bin/python scripts/behavior_gate.py --report behavior-gate.json
.venv/bin/python scripts/evaluate_memory.py --report memory-eval.json
```

Run the relevant end-to-end boundary tests when the feature changes an external or runtime boundary:

```bash
.venv/bin/python -m pytest tests_e2e/test_tier2_boundaries.py tests_e2e/test_self_validation.py -q
```

## 5. Record the result

Document the commands run, observed outputs or state changes, failures, and any unverified physical-microphone or external-service checks. Never mark a feature verified from source existence, mocks, or an unobserved command dispatch.
