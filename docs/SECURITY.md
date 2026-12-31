# JARVIS-OS Security

Snapshot date: `2026-12-27` (HEAD `7ba9deee`). Zero secret values were read or printed during this audit.

This document is a **2026-12-27 audit snapshot**, not a current-branch security verdict. The current source has since added Google destructive-action classification, fail-closed unknown-action handling, reviewed-plan digest requirements, and sanitized environments in the inspected privileged runner. The findings below are historical until each is revalidated against current code and tests; do not treat this table alone as a release blocker list or as security sign-off. Related records: [KNOWN_ISSUES.md](KNOWN_ISSUES.md), [INTEGRATIONS.md](INTEGRATIONS.md), [STATUS.md](STATUS.md), and [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).

## 1. P0 defects (verified in source or host)

| ID | Issue | Location | Impact | Fix Direction |
|---|---|---|---|---|
| SEC-P0-1 | Ungated destructive Google tools | `connectors/google_workspace.py:451-454`, `department_agents/google_workspace/agents.py:24,29-30`, `skills/domains/workspace.py:88-89,117-118,130-131`, `skill_manifests/google-workspace.json:7,14,18` | `gmail_send_draft`, `calendar_delete_event`, and `calendar_delete_calendar` are absent from `DESTRUCTIVE_TOOL_NAMES` (`control/execution_policy.py:29-33`) and `SENSITIVE_ADMIN_ACTIONS` (`control/security.py:187-270`). They can run without execution-layer approval. | Add all three to both lists and require receipt-bound confirmation tests. |
| SEC-P0-2 | Fail-open `get_admin_tier()` | `control/security.py:273-303` | Unknown action names return `TIER_SAFE` (`0`). Any caller without an allowlist fails open. | Default unknown actions to deny or highest approval tier. |
| SEC-P0-3 | DAG approval self-signing bypass | `control/tools.py:5291-5301` | In `_tool_workflow_dag(action="execute")`, omitting `plan` and passing `actions` makes lines `5294-5296` create `target_plan`, compute `digest = store.digest(target_plan)`, and pass it to `execute_plan(..., approval_digest=digest, require_approval=True)`. Individual tools still hit `Policy.check` (`control/dag_workflows.py:512`), but the plan-level approval gate is bypassed. | Never mint an approval digest inside `execute`. Require a pre-approved owner digest. |
| SEC-P0-4 | Privileged env secret leak | `control/privileged.py:131-146,306-318,482` | Lines `131` (`sudo -A`) and `306` (`yay` building AUR PKGBUILDs) pass explicit `dict(os.environ)`. Line `482` (`setpriv --no-new-privs -- bash -c`) has no `env=`, so it inherits `os.environ` implicitly. | Pass `sanitized_subprocess_env()` / `child_env()` everywhere. |
| SEC-P0-5 | Root `chmod 644` and missing symlink check | `control/privileged.py:448-453` | `execute_modify_system_config` runs `cp tmp_name target_path && chmod 644 target_path` as root with no symlink check on `backup_path` or `target_path`. This can expose restricted `/etc/*` files or follow symlinks. | Preserve original mode/owner and reject symlinks with `O_NOFOLLOW` / realpath checks. |
| SEC-P0-6 | Raw privileged output logging and missing `"mask"` snapshot | `control/privileged.py:158,399` | Line `158` logs raw output without `redact_text()`. Line `399` sets `destructive = (action in ("stop", "disable"))`, omitting `"mask"` and skipping the pre-change Btrfs snapshot. | Redact all logged output and include `"mask"` in snapshot triggers. |

## 2. Trust boundaries and permission model

- Local vs external: Untrusted inputs include Gmail bodies, Drive/Sheets docs, web results, YouTube descriptions, and AUR PKGBUILDs. None carry structural taint tags today.
- Autonomy tiers: Spec Section 20 names `AUTONOMY_MODE` (`Observer`, `Balanced`, `Autonomous`), but no repo-wide action-class table maps tools to those modes. `kernel/proactive/policy.py` defines `AutonomyLevel L0-L5` for follow-ups only.
- Unconditional mic unmute: `control/privileged.py:124,178` calls `set_voice_listening_paused(False)` in `finally`, which unmutes a mic that the owner intentionally muted.
- Other execution risks:
  - `skills/native/bin/vision_ctrl` (`vision_ctrl.cpp:205,218`) calls `std::system("ffmpeg ...")`. Replace with `execvp`/argument arrays.
  - `control/task_worker.py:471` invokes Codex with `'approval_policy="never"'` inside `--sandbox workspace-write`.
  - `connectors/composio.py:28-36` mutates `os.environ` at module import.
  - `widgets/store.py:218-235` lets `show_widget(kind="image")` load any local absolute image path, bypassing `openui_bridge._check_image_path`. OpenUI also lacks an explicit HTML/QML/JS rejection detector (`widgets/openui_bridge.py`).

## 3. Credential storage and OS keyring

- Zero JARVIS OS keyring integration: `secret-tool`, `libsecret`, `KWallet`, and `keyring` are unused for JARVIS secrets (only referenced as prompt classes not to auto-click in `skills/modal_healing.py` and `kernel/harness_config.py`). Only the external `gh` CLI uses the OS keyring.
- Plaintext permissions (verified metadata only):
  - `0600` (good): `/home/gopi/.config/jarvis-voice/.env` (symlinked at `/home/gopi/JARVIS-OS/.env`), `~/.config/jarvis/keys`, `connectors/.secrets/credentials.env` (dir `0700`), `connectors/.secrets/google_tokens.json`, `~/.config/omarchy-google-drive/*/rclone.conf`.
  - `0644` (fix): `~/.config/jarvis/pairing_credentials.json` holds `auth_token` and is world-readable. `voice-config.json`, `config.toml`, and `~/.config/jarvis-voice/config.toml` are also `0644`.
- Stray home files (unread): `~/keys .md` (`976 B`) and `~/chatgpt-promo code.md` (`19 B`) exist outside the repo. Confirm whether they hold secrets and move or protect them.
- OAuth over-scoping: `google_tokens.json` holds `https://mail.google.com/` (full Gmail) and `https://www.googleapis.com/auth/calendar` (full RW). See [INTEGRATIONS.md](INTEGRATIONS.md).

## 4. IPC, systemd, `/dev/jarvis`, and D-Bus

`docs/JARVIS-STACK-SETUP.md:22` claims `SO_PEERCRED` across IPC sockets and `NoNewPrivileges=true` on systemd units. Source checks show gaps:

- `SO_PEERCRED` coverage: Present in `kernel/workspace_observer.py:314,383`, `control/vision_app.py:365`, `control/vision.py:158`, and `harness/release_manager.py:366`. **Missing** in `kernel/ipc.py` and `connectors/api_service.py`, which rely on `0600` socket permissions.
- Socket race and fragmentation: `kernel/ipc.py:47-48,87` creates the parent directory without explicit `0700` and runs `chmod(0600)` *after* `bind()`. Active sockets span `/run/user/1000/jarvis/{control.sock,widget-events.sock}`, `jarvis.sock`, `jarvis-voice-speak.sock`, and `jarvis-cli-agent/control.sock`.
- `NoNewPrivileges=false`: `systemd/voice.service:20`, `systemd/jarvis-voice.service:20`, `systemd/os-bridge.service:15`, and `systemd/jarvis-os-bridge.service:15` set `NoNewPrivileges=false`. Other units set `yes` or `true`.
- `/dev/jarvis` ioctls: Live node `/dev/jarvis` is `crw-rw---- 1 root jarvis 10, 261`, created by `/etc/udev/rules.d/99-jarvis.rules` (`MODE="0660", GROUP="jarvis"`). User `gopi` is in groups `jarvis`, `input`, and `wheel`. No `.rules`, `.policy`, `*dbus*.conf`, or `*sudoers*` files ship in the repo (`<=depth 4` plus `packaging/`). `kernel/jarvis_dev.py:254` `policy_check()` has **zero external callers**. Any process running as `gopi` can open `/dev/jarvis` `O_RDWR` and issue `IOC_POLICY_ADD/DEL/RESET` unless the kernel driver enforces `CAP_SYS_ADMIN` (unverified because driver source was not inspected).
- D-Bus policy and listener bugs: No custom `org.jarvis.*` D-Bus policy XML exists in `/etc/dbus-1/system.d/` and no polkit action ships in `/usr/share/polkit-1/actions/`. `control/bridge/dbus_listener.py:151` checks `"bluez" in (msg.sender or "")`, which misses real BlueZ signals because D-Bus senders are unique bus names (`:1.x`). Line `117` subscribes to `org.freedesktop.ScreenSaver.ActiveChanged` without sender checks, so another session client can spoof it.

## 5. Approval binding and emergency stop

**What works today:**
- `control/dag_workflows.py:275-283` `emergency_stop()` writes `policy.stopped=1` and bumps `epoch` in local SQLite (no cloud dependency), invalidating prior SHA-256 `digest(plan)` values.
- `control/tools.py:2377-2443` binds approvals to UUID `_pending_id`, enforces a `60s` expiry, clears before execution, and re-runs `policy.check()` for denials.

**Current limits:**
- Single global `_pending` slot: a new confirmation request overwrites an older one.
- `dag_workflows.py:275` is **not exposed** in `control/__main__.py`, `control/tools.py`, or `bin/cli`.
- `dag_workflows.py:503-512` checks the stop flag only *before* each action. In-flight `executor.call()` threads are not cancelled.
- Emergency stop is not verified as a global kill-switch across `jarvis-voice`, `os-bridge`, and active subprocesses.

## 6. Prompt injection and log redaction

- Prompt injection: Defenses between fetched mail/web/docs and tool execution rely on prompt warnings (`kernel/agent.py:1060,1071,1177,1196`, `control/tools.py:1173,4246`) and regex filters (`memory/policy.py:42-56`, `control/tools.py:107-143`). No structural provenance or taint blocking prevents untrusted text from steering tools.
- Log redaction gaps: `_CREDENTIAL` in `control/security.py:76-86` misses Gemini (`AIza`), Groq (`gsk_`), NIM (`nvapi-`), Slack (`xox*`), Stripe (`sk_live_`), and GitLab (`glpat-`). It also misses private-key blocks and JWTs. (`memory/policy.py:25-26` matches more of these.) `redact_text()` checks only `os.environ` values, missing `.env` and `credentials.env` secrets loaded via `connectors/credentials.py`.

## 7. Zero-cost, privacy, and licensing boundaries

- Free-tier training: Gemini's free tier allows Google to use inputs and outputs to improve models. Do not send private Gmail bodies or screen audio on free tier unless the owner accepts that policy.
- Multi-key rotation: Rotating across multiple free-tier keys risks provider ToS suspension.
- No continuous screen uploads: Keep screen capture explicit and on-demand (matches Spec Section 20) rather than streaming desktop frames continuously.
- Computer use (`D-05`): target the lightweight native Wayland/Hyprland approach from BUADive (`hyprctl`, `grim`, AT-SPI, and Wayland virtual input protocols) rather than running an X11 NOCA controller or OpenSky. Run as the regular desktop user on the same D-Bus session (never `sudo`), bind a global Stop shortcut before running tasks, and do not grant elevated access to `/dev/uinput`. See [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).

## 8. Recovery and rollback procedures

- Runtime rollback: Six release snapshots exist under `~/.local/share/jarvis-runtime/releases` (`331M` total). `bin/cli` exposes `rollback` and `releases`, though `~/.local/share/jarvis-runtime/{current,venv}` currently symlink straight into `/home/gopi/JARVIS-OS`. Repoint those symlinks to a snapshot before risky edits.
- System config changes: `control/privileged.py:91-102` wraps destructive changes in Btrfs pre-snapshots (once `"mask"` is added at line `399`).
- Deleted user files: `control/safe_trash.py` and memory's 7-day trash with tombstones (`memory/lifecycle.py:23-249`) support recovery.
- Pending shutdown cancel: Cancel a Linux timed shutdown with `shutdown -c`.
- Permission quick-fix (owner-run): `chmod 600 ~/.config/jarvis/pairing_credentials.json`.

## 9. Not verified

- Kernel module source for `jarvis.ko.zst` (whether `CAP_SYS_ADMIN` gates `IOC_POLICY_*`).
- Live exploit reproduction for `AT-15`.
- Full git-history secret scan.
- Contents of `.env`, `credentials.env`, `google_tokens.json`, `~/keys .md`, and `~/chatgpt-promo code.md` (intentionally unread).
- Handler authorization inside `control/vision.py`, `kernel/workspace_observer.py`, and `control/askpass_dialog.py`.
