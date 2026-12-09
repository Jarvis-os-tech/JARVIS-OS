# Jarvis CI repair loop

## First slice

The CI job installs Ubuntu's bubblewrap package and runs pytest with the Python
selected by setup-python. Proactive regression tests remain part of required
testing. The read-only follow-up job reproduces failed default-branch push
builds at the triggering commit, uses a fixed command, and attaches evidence.
A manual run can exercise the candidate branch. No fork PR contents are run in
the privileged workflow_run context. No write credentials, AI provider secrets,
networked repair agent, default-branch push or auto-merge are added.

Known bootstrap fixes can be emitted as a draft patch artifact. The report says
proposal_only, not healed. A clean report with no known repair is not evidence
that the original failure was fixed.

## Claude Ship-style next gate

Use the same general observe → repair → verify → review shape as
[Claude Ship](https://claude.com/resources/articles/introducing-claude-ship),
without assuming its private implementation:

1. Classify failures from the exact run and checkout SHA. Distinguish transient
   infrastructure, dependency/config errors, regression failures and protected
   changes. Cancellation or an unavailable runner is not a source defect.
2. Deduplicate by run SHA and failure fingerprint. Set a maximum of three
   distinct repair attempts and a job time budget. Stop early on repeated
   failures, permissions errors, unknown outcomes or no new evidence.
3. Repair in an isolated candidate checkout without push credentials. Limit file
   ownership and deny automated edits to tests, integrity gates, deploy rules,
   secrets and protected paths. Keep logs and repository text as untrusted data.
4. Run the original check unchanged, plus focused regression and full required
   checks on the exact candidate SHA. Never raise thresholds or skip a required
   check to make it pass. Use a separate same-domain reviewer for code fixes.
5. A trusted publisher may open or update a draft PR after the owner authorizes
   it. Keep repair and publication credentials separate. Do not auto-merge.
6. On exhaustion, attach the failure fingerprint and what was attempted, leave
   the original red result intact, and report what needs human review.

The baseline fixes and known-rule proposal are implemented in this patch.
General model-driven source repair, automated draft publication, and full
GitHub Actions verification are not part of the first slice.

## Verification of this candidate

- Both workflow files parsed as YAML.
- The repair-candidate, proactive runtime and follow-up tests passed (30 tests
  in an isolated Python 3.12 environment).
- The broader core suite stopped at collection because
  `tests/test_skills/test_jarvis_mode.py` imports missing
  `scripts.jarvis_mode`. Do not bypass that test; reconcile the supported
  mode entry point and its contract in a separate reviewed change.
- Existing Ruff failures and the hosted job matrix are not resolved or counted
  as passes by this patch.
