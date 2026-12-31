# JARVIS-OS Issue Inventory

This inventory records observed failures and their verification boundaries. Unresolved items remain explicit; this file does not claim a fix that has not passed its check. Development and testing perform zero host OS mutations outside `/home/gopi/JARVIS-OS`.

## ISS-01 — Unknown runtime actions rejected before registry resolution

- Severity: HIGH
- Affected path: `control/security.py`
- Evidence: Approval and domain-discovery tests reject declared runtime names as forbidden.
- Remediation: Pass the validated runtime registry to tier resolution without weakening the global unknown-action fail-closed fallback.
- Verification: `pytest -q tests/test_skills/test_skills.py tests/test_control/test_policy.py`

## ISS-02 — Approval receipts fail on synthetic control actions

- Severity: HIGH
- Affected path: `control/tools.py`
- Evidence: Confirmation tests receive no pending approval for declared test actions.
- Remediation: Preserve exact receipt binding while allowing validated declared actions to reach the approval path.
- Verification: `pytest -q tests/test_control/test_execution_bus_controls.py tests/test_control/test_policy.py`

## ISS-03 — Retired NOCA controller and tests

- Severity: MEDIUM
- Affected path: `bin/cli`, `control/hypr_shortcuts.py`
- Evidence: The computer command now dispatches to native Hyprland control; the old NOCA client had no production callers.
- Fix: Removed the unused NOCA implementation and legacy-only tests after migrating the CLI.
- Verification: `pytest -q tests/test_control/test_hypr_shortcuts.py`

## ISS-04 — Clipboard acceptance depends on a live Wayland selection

- Severity: MEDIUM
- Affected path: `control/cap_browser.py`
- Evidence: `wl-copy` can fail or time out when no selection owner is available.
- Remediation: Keep MIME readback fail-closed and isolate subprocesses in tests with stubs.
- Verification: `pytest -q tests/test_control/test_cap_browser.py`

## ISS-05 — Filesystem no-op mutation tests do not intercept the atomic path

- Severity: MEDIUM
- Affected path: `filesystem/filesystem.py`
- Evidence: No-op copy and move tests patch helpers that are not used by the tested branch.
- Remediation: Verify the actual atomic staging boundary and return an unverified receipt when the destination readback is absent.
- Verification: `pytest -q tests/test_skills/test_verified_workflows.py tests/test_filesystem_audit_regressions.py`

## ISS-06 — Voice discovery instruction wording drifted from its contract

- Severity: MEDIUM
- Affected path: `voice/daemon.py`
- Evidence: The prompt did not include the schema-first desktop discovery contract.
- Remediation: Keep the exact discovery schema and no-rediscovery rule in the generated instruction.
- Verification: `pytest -q tests/test_daemon.py tests/test_voice_tool_catalog.py`

## ISS-07 — Voice state persistence replaced stable state on partial updates

- Severity: HIGH
- Affected path: `voice/ipc.py`
- Evidence: A vision-only update discarded muted, standby, and provenance fields.
- Remediation: Merge only the redacted stable state fields and preserve prior values.
- Verification: `pytest -q tests/test_voice_reconnect.py`

## ISS-08 — Memory specialist declarations depend on an injected adapter

- Severity: MEDIUM
- Affected path: `memory/skills.py`
- Evidence: Voice catalog tests without a memory adapter cannot discover `recall_conversation`.
- Remediation: Construct the integration fixture with the memory adapter when testing the full catalog.
- Verification: `pytest -q tests/test_voice_tool_catalog.py tests/test_memory/`

## ISS-09 — Hermes fallback project root can ignore the supplied repository

- Severity: HIGH
- Affected path: `harness/integration_paths.py`
- Evidence: Fallback locations use the source file directory instead of the caller's repository argument.
- Remediation: Use the explicit repository argument while retaining private operator configuration precedence.
- Verification: `pytest -q tests/test_orchestration/test_hermes_setup.py`

## ISS-10 — Hermes memory path can leak state across isolated tests

- Severity: HIGH
- Affected path: `harness/hermes_setup.py`
- Evidence: Empty XDG state tests resolve a previous process path instead of the isolated HOME state path.
- Remediation: Resolve default state paths at call time from the current environment.
- Verification: `pytest -q tests/test_orchestration/test_hermes_setup.py`

## ISS-11 — Learning startup reserves an unconfigured zero-INR route

- Severity: HIGH
- Affected path: `learning/refinement.py`
- Evidence: A patched startup test reaches budget denial before the mocked live connection.
- Remediation: Supply an explicit private test route and keep production budget denial fail-closed.
- Verification: `pytest -q tests/test_learning/test_foundation.py tests/test_learning/test_refinement.py`

## ISS-12 — Task tools were classified as desktop by default

- Severity: MEDIUM
- Affected path: `harness/tool_tiers.py`
- Evidence: `task_submit`, `task_list`, `task_read`, `task_cancel`, and `task_resume` mapped to desktop.
- Remediation: Keep task status core-specific and classify other task tools as orchestration.
- Verification: `pytest -q tests/test_orchestration_core.py`

## ISS-13 — The test report recorded incomplete acceptance coverage

- Severity: LOW
- Affected path: `docs/TEST_REPORT.md`
- Evidence: Physical voice, QML, and destructive checks were not executable on the host.
- Remediation: Keep executed, failed, skipped, and unverified checks separately ticked.
- Verification: Read the current checklist and compare it with the executed command logs.

## ISS-14 — The reusable testing sequence needs persistent result tracking

- Severity: LOW
- Affected path: `docs/TESTING_GUIDE.md`
- Evidence: Feature checks require targeted, runtime, gate, and evidence stages.
- Remediation: Link every run to a dated checklist and record failures without marking them passed.
- Verification: `docs/TEST_REPORT.md` section 6.

## ISS-15 — Hyprland capability output was not normalized

- Severity: MEDIUM
- Affected path: `control/cap_desktop.py`
- Evidence: `desktop.bindings` emitted control characters and `desktop.errors` returned raw `done`.
- Remediation: Parse tolerant local JSON and return a verified structured error result.
- Verification: `jarvis control capabilities run desktop.bindings --target local` and `desktop.errors`.

## ISS-16 — Foundation startup test lacked a private budget route

- Severity: HIGH
- Affected path: `tests/test_learning/test_foundation.py`
- Evidence: The test used a mocked provider without configuring the zero-INR route file.
- Remediation: Create a mode-600 temporary route for the mocked model.
- Verification: `pytest -q tests/test_learning/test_foundation.py::test_enabled_startup_installs_pinned_bundle_without_real_devices`

## ISS-17 — Hermes path regression lacked isolated state evidence

- Severity: HIGH
- Affected path: `tests/test_orchestration/test_hermes_setup.py`
- Evidence: The empty XDG state case resolved a path from another temporary run.
- Remediation: Assert call-time HOME/XDG resolution and explicit integration overrides.
- Verification: `pytest -q tests/test_orchestration/test_hermes_setup.py`

## ISS-18 — Widget installation rewrites the manifest entry path

- Severity: MEDIUM
- Affected path: `scripts/install_widget_plugin.py`
- Evidence: Installed bytes differ from the repository manifest and point at a nested widget path.
- Remediation: Keep the published manifest and staged asset paths consistent with the canonical panel layout.
- Verification: `pytest -q tests_e2e/test_tier3_integration.py -k widget`

## ISS-19 — Widget manifest entry point disagrees with the installer

- Severity: MEDIUM
- Affected path: `widgets/manifest.json`
- Evidence: The source manifest names `Widgets.qml` while the installer rewrites it to `widgets/Widgets.qml`.
- Remediation: Choose one canonical entry point and use it in source, staging, and validation.
- Verification: `pytest -q tests_e2e/test_tier1_features.py tests_e2e/test_tier3_integration.py -k widget`

## ISS-20 — Staged widget assets do not match the E2E bundle contract

- Severity: MEDIUM
- Affected path: `widgets/Widgets.qml`
- Evidence: The staged tarball lacks assets expected by the E2E contract.
- Remediation: Align the bundle manifest and asset list with the normalized widget tree.
- Verification: `pytest -q tests_e2e/test_tier3_integration.py -k bundles`

## ISS-21 — VM installer contract is stored under a historical path

- Severity: MEDIUM
- Affected path: `packaging/historical/vm/install-init`
- Evidence: E2E tests look for `packaging/vm/install-init`, which is absent from the normalized tree.
- Remediation: Update the validator and acceptance tests to the canonical path, or restore an intentional compatibility entry.
- Verification: `pytest -q tests_e2e/test_tier1_features.py tests_e2e/test_tier3_integration.py -k vm`

## ISS-22 — E2E validators require a missing issue inventory

- Severity: HIGH
- Affected path: `tests_e2e/validators.py`
- Evidence: Tier 1, Tier 3, Tier 4, and roadmap checks require `docs/ISSUE_INVENTORY.md`.
- Remediation: Maintain the 24 baseline issue records with evidence, remediation, and verification fields.
- Verification: `pytest -q tests_e2e/test_tier1_features.py tests_e2e/test_tier3_integration.py tests_e2e/test_tier4_acceptance.py -k inventory`

## ISS-23 — Voice catalog test omitted the memory adapter

- Severity: MEDIUM
- Affected path: `tests/test_voice_tool_catalog.py`
- Evidence: The test expected memory specialist tools while constructing only control and desktop registries.
- Remediation: Include the memory registry in the full voice catalog fixture and close its worker.
- Verification: `pytest -q tests/test_voice_tool_catalog.py`

## ISS-24 — Desktop capability prompt test depended on brittle wording

- Severity: LOW
- Affected path: `tests/test_daemon.py`
- Evidence: The generated prompt lacked the schema-first discovery wording asserted by the test.
- Remediation: Keep the routing contract explicit in the prompt and test its required clauses.
- Verification: `pytest -q tests/test_daemon.py -k desktop_capability_instruction`
