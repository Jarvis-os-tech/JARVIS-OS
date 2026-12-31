# Runbook: Release, Rollback, and DB Snapshot Restore

Scope: standalone JARVIS-OS runtime managed by `harness/release_manager.py` and `scripts/release.py`. Do not run live production deploys from test environments; use an isolated `--root` and temporary `HOME`/`XDG_*` directories for smoke tests.

## 1. Pre-checks

```bash
# Inspect active and historical releases (does not modify state)
python3 scripts/release.py list
python3 scripts/release.py check

# Check current service state and pointer health
ls -la "${XDG_DATA_HOME:-$HOME/.local/share}/jarvis-runtime/current" \
       "${XDG_DATA_HOME:-$HOME/.local/share}/jarvis-runtime/previous"
systemctl --user status jarvis-voice.service jarvis-session.service --no-pager

# Confirm disk space before snapshotting databases and staging a release
df -h "${XDG_DATA_HOME:-$HOME/.local/share}" "${XDG_STATE_HOME:-$HOME/.local/state}"

# Confirm configs parse cleanly (release activation fails naming the broken path)
python3 -c "from harness.release_manager import ReleaseManager; print(len(ReleaseManager()._state_databases()))"
```

Verify:
- `current` and `previous` are **symlinks**, not real directories. A real directory at `current` or `previous` stops switching with an explicit error and is never deleted.
- No other release operation holds `.release-switch.lock`.

## 2. Staged Upgrade

`apply_update()` performs the full guarded sequence under `.release-switch.lock`:

1. Fetch upstream into `sync.git` (errors strip URL credentials).
2. Reject non-fast-forward history changes (`git merge-base --is-ancestor`).
3. Export clean tree with a bounded timeout (`archive_timeout=120s`, excluding `.env`/`.secrets`).
4. Run `scripts/behavior_gate.py --report behavior-gate.json` inside staging; fail closed if missing or failing.
5. Compile bytecode and write `release.json`.
6. Snapshot all app-owned SQLite databases via SQLite backup API + `PRAGMA quick_check` (mode `0600`).
7. Atomically swap `previous` and `current` symlinks with parent-directory `fsync`.
8. Restart only the services that were already active/activating (never waking stopped voice via `jarvis-session.service`).
9. Run sustained health verification (`verify_health`): checks active PIDs, `/proc/<pid>/cwd`, socket `SO_PEERCRED`, and structured per-service state (`healthy`, `degraded` for offline voice, or `unavailable`).
10. On success, prune snapshots to the newest `keep=3` `.bak.*` files per database and prune old releases (`keep=3`).
11. On failure, restore both `current` and `previous`, write a `.failed` quarantine marker inside the failed release, and restart/re-verify the previous release.

```bash
# Run staged upgrade on an isolated runtime root
python3 scripts/release.py --root /path/to/isolated-runtime update

# Or prepare and promote a persona/extension release
python3 scripts/prepare_persona_release.py --prepare /path/to/patch
python3 scripts/prepare_persona_release.py --activate /path/to/staged-release
```

## 3. Rollback

```bash
# Roll back to the previous healthy release
python3 scripts/release.py rollback

# Check resulting pointers and release status
python3 scripts/release.py list
```

Rollback guarantees:
- Releases with a `.failed` marker or `"failed": true` in `release.json` are skipped, both when referenced by `previous` and during `list_releases()` fallback.
- Dangling symlinks (`is_symlink()` pointing to a deleted path) are logged and ignored during fallback instead of failing.
- If the rollback target fails health verification, both `current` and `previous` are restored to their pre-rollback targets.

## 4. Database Snapshot Restore

Snapshots live next to each SQLite database as `<db_name>.bak.<time_ns>[.<counter>]` (mode `0600`). After every verified switch, the last `keep=3` snapshots per database are retained.

```bash
DB="/path/to/database.sqlite3"   # e.g. $XDG_STATE_HOME/jarvis/workflows.sqlite

# 1. List available snapshots (newest first)
ls -1t "${DB}.bak."*

# 2. Stop services writing to the database before restoring
systemctl --user stop jarvis-voice.service jarvis-followups.service jarvis-awareness.service

# 3. Verify snapshot integrity (do NOT restore an unverified file)
BAK="${DB}.bak.<chosen-timestamp>"
sqlite3 "file:${BAK}?mode=ro" "PRAGMA integrity_check;"

# 4. Save the current DB aside and atomically replace it
cp -p "$DB" "${DB}.pre-restore.$(date -u +%Y%m%dT%H%M%SZ)"
rm -f "${DB}-wal" "${DB}-shm"
cp -p "$BAK" "${DB}.restore.tmp" && chmod 0600 "${DB}.restore.tmp" && mv -f "${DB}.restore.tmp" "$DB"
sync "$(dirname "$DB")"

# 5. Restart only the services that were running before step 2
systemctl --user start jarvis-voice.service
```

## 5. Verification & Event Log

```bash
# Structured event log (append-only UTC JSONL, secrets redacted)
tail -n 20 "${XDG_DATA_HOME:-$HOME/.local/share}/jarvis-runtime/logs/release-events.jsonl"

# Deterministic stability & release test suite (isolated fixtures, no live deploy)
.venv/bin/pytest \
  tests/test_release_stability.py \
  tests/test_release_switching.py \
  tests/test_release_manager.py \
  tests/test_system_integration_contracts.py

# Deterministic behavior gate
PYTHONPATH=. .venv/bin/python scripts/behavior_gate.py --report /tmp/behavior-gate.json
```

When reporting an incident, attach the relevant lines from `release-events.jsonl`, `systemctl --user status` output, and `python3 scripts/release.py list`. Verify no tokens, URL passwords, or private prompts appear before sharing.
