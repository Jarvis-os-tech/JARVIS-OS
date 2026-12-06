# Dead Codes Archive

Moved here during cleanup to keep the main repository clean while preserving history.

## Structure

```
deadcodes/
├── root_status_files/     # 18 status/summary/flag files from repo root
├── empty_dirs/            # 4 empty development directories
├── legacy_tests/          # 7 test files with legacy references
├── legacy_scripts/        # 18 legacy CLI/release/maintenance scripts
├── legacy_configs/        # (empty) legacy config files
└── legacy_refs/           # (empty) files with legacy JARVIS-OMA/voice_layer/jarvis_control refs
```

## root_status_files/ (18 files)

Status/summary/flag files from repo root that tracked historical milestones:
- AUDIT_SUMMARY.txt
- CODE_QUALITY_AUDIT.md
- COMPLETION.md
- COMPLETION_KERNEL_SETUP.md
- DELIVERED.md
- FINAL_SUMMARY.md
- FINAL_SUMMARY_KERNEL.md
- KERNEL_SETUP_COMPLETE.md
- OUTPUT_KERNEL_SETUP.md
- PONYTAIL_SUMMARY.md
- READY.md
- READY_KERNEL_SETUP.md
- RESULT.md
- SUMMARY_KERNEL_SETUP.md
- VERIFICATION_KERNEL.md
- project_structure_summary.md
- quality_fixes_summary.txt
- (kernel_setup_done.flag, FINAL_KERNEL_SETUP.md remain at root — git-tracked)

## empty_dirs/ (4 directories)

Empty development directories for JARVIS-OS integration:
- jarvis_framework/ — framework development (apis/, __pycache__/)
- jarvis_plugins/ — plugin development (__pycache__/)
- .jarvis-learning/ — learning system data (empty)
- .jarvis-orchestration/ — orchestration state (empty)

## legacy_tests/ (7 files)

Test files referencing legacy `voice_layer`, `jarvis_control`, `jarvis_oma`, `JARVIS-OMA`:
- test_ada_jarvis_frontend.py — checks for voice_layer changes
- test_cli.py — fallback to voice_layer/jarvis_control modules
- test_daemon.py — tests for voice_layer.daemon
- test_decoupling_verification.py — checks voice_layer symlink
- test_gemini_decisions.py — JARVIS-OMA integration tests
- test_installation.py — checks jarvis_control/voice_layer paths
- test_integration.py — voice_layer submodule imports

## legacy_scripts/ (18 files)

Legacy CLI/release/maintenance scripts with legacy references:
- ctl.py / jarvisctl.py — JARVIS-OMA daemon control plane
- mode.py / jarvis_mode.py — test/prod mode switching (voice_layer refs)
- prepare_persona_release.py — release prep (voice_layer/jarvis_control paths)
- prepare_widget_release.py — widget release prep
- pair.py / jarvis_pair.py — mobile pairing
- power.py / jarvis_power.py — system power (JARVIS-OMA refs)
- release.py / jarvis_release.py — release management
- ci_self_heal.py — CI self-healing
- midnight_summary_sync.py — midnight memory sync
- mobile_wireless.py — mobile bridge (jarvis_control import)
- standby-toggle / jarvis-standby-toggle — standby toggle
- generate_task_event_contract.py — contract generation (ui/jarvis_widgets path)
- install_widget_plugin.py — widget installer (skips widgets/inspector/)
- system_monitor.py — system monitoring
- publish_mobile_update.py — mobile update publishing

## legacy_configs/ (empty)

Reserved for legacy config files (none found at root level).

## legacy_refs/ (empty)

Reserved for files with legacy JARVIS-OMA/voice_layer/jarvis_control references that were NOT moved (still in active use):
- connectors/github.py — User-Agent: JARVIS-OMA
- memory/obsidian.py — JARVIS-OMA Memory folder name
- skills/ground_truth.py — JARVIS-OMA in docstring
- skills/system_control.py — JARVIS-OMA in docstring
- skills/gui_control.py — jarvis_control/wayland_pointer.py path
- harness/model_routes.py — jarvis_control in route description
- harness/release_manager.py — JARVIS-OMA git repo URL
- scripts/connect_composio.py — JARVIS-OMA in description
- scripts/shell-hook.sh/.fish — JARVIS-OMA references
- tests/test_memory/*.py — JARVIS-OMA Memory paths
- tests/test_control/test_*.py — jarvis_control in docstrings
- tests/test_yt_brain_persona.py — JARVIS-OMA reference

These remain in place because they are actively used by the running system. The legacy folder names in paths (JARVIS-OMA Memory) are data, not code.

## Restoration

To restore any file:
```bash
cp deadcodes/root_status_files/FILE.md .
cp -r deadcodes/empty_dirs/jarvis_framework .
cp deadcodes/legacy_scripts/ctl.py scripts/
# etc.
```

## Cleanup Date

2026-12-06 — Ponytail cleanup pass