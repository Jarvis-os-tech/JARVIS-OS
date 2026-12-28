"""Standalone Release Manager for JARVIS OS.

Manages clean GitHub upstream synchronization, bytecode compilation,
atomic symlink switching, health verification, and rollback.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import os
import shutil
import socket
import sqlite3
import struct
import subprocess
import tempfile
import time
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

log = logging.getLogger("jarvis.release_manager")

DEFAULT_REPO_URL = "https://github.com/Jarvis-os-tech/JARVIS-OS.git"
DEFAULT_BRANCH = "JARVIS-OS"
DEFAULT_RUNTIME_ROOT = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "jarvis-runtime"


class ReleaseManager:
    """Orchestrates compiled standalone releases for JARVIS OS."""

    def __init__(
        self,
        root_dir: Path | str | None = None,
        repo_url: str = DEFAULT_REPO_URL,
        branch: str = DEFAULT_BRANCH,
    ) -> None:
        self.root_dir = Path(root_dir) if root_dir else DEFAULT_RUNTIME_ROOT
        self.repo_url = repo_url
        self.branch = branch

        self.releases_dir = self.root_dir / "releases"
        self.current_link = self.root_dir / "current"
        self.previous_link = self.root_dir / "previous"
        self.sync_git_dir = self.root_dir / "sync.git"
        self.venv_dir = self.root_dir / "venv"
        self.data_dir = self.root_dir / "data"
        self.logs_dir = self.root_dir / "logs"
        self._services = ("jarvis-voice.service",)

    def init_directories(self) -> None:
        """Ensure all required runtime directories exist."""
        for path in (self.releases_dir, self.data_dir, self.logs_dir):
            path.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def release_lock(self):
        """Serialize pointer changes, recovery and pruning across processes."""
        self.root_dir.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(self.root_dir / '.release-switch.lock',
                             os.O_CREAT | os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, 'w') as lock:
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError('Another release operation is in progress; retry after it finishes') from None
            try:
                yield
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

    def get_current_release_metadata(self) -> dict[str, Any]:
        """Read release.json from the currently active release."""
        manifest = self.current_link / "release.json"
        if manifest.is_file():
            try:
                return json.loads(manifest.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError, TypeError) as e:
                log.warning("Failed to parse %s: %s", manifest, e)
        return {}

    def _query_remote_sha(self) -> str:
        """Query remote HEAD SHA for configured branch via git ls-remote."""
        cmd = ["git", "ls-remote", self.repo_url, f"refs/heads/{self.branch}"]
        res = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=15)
        output = res.stdout.strip()
        if not output:
            raise RuntimeError(f"No remote ref found for refs/heads/{self.branch} at {self.repo_url}")
        return output.split()[0]

    def _query_remote_commit_message(self, sha: str) -> str:
        """Get commit summary message from sync.git if available."""
        if self.sync_git_dir.is_dir():
            try:
                res = subprocess.run(
                    ["git", "--git-dir", str(self.sync_git_dir), "log", "-1", "--format=%s (%an)", sha],
                    capture_output=True, text=True, timeout=10, check=False,
                )
                if res.returncode == 0 and res.stdout.strip():
                    return res.stdout.strip()
            except (OSError, subprocess.SubprocessError) as error:
                log.debug("Cannot read local commit summary: %s", error)
        return ""

    def check_remote_update(self) -> dict[str, Any]:
        """Check if a newer commit is available on GitHub."""
        current_meta = self.get_current_release_metadata()
        current_sha = current_meta.get("commit", "")

        try:
            remote_sha = self._query_remote_sha()
        except (OSError, subprocess.SubprocessError, RuntimeError) as e:
            return {
                "has_update": False,
                "current_sha": current_sha,
                "remote_sha": "",
                "error": str(e),
                "message": f"Failed to check GitHub: {e}",
            }

        has_update = bool(remote_sha and remote_sha != current_sha)
        msg = ""
        if has_update:
            summary = self._query_remote_commit_message(remote_sha)
            msg = f"New version available: {remote_sha[:7]} - {summary}" if summary else f"New version available: {remote_sha[:7]}"
        else:
            msg = f"System is up-to-date on {current_sha[:7]}." if current_sha else "No active release found."

        return {
            "has_update": has_update,
            "current_sha": current_sha,
            "remote_sha": remote_sha,
            "message": msg,
        }

    def fetch_upstream(self) -> str:
        """Fetch upstream git tree into bare mirror sync.git and return commit SHA."""
        self.init_directories()
        if not self.sync_git_dir.is_dir():
            subprocess.run(
                ["git", "clone", "--bare", "--filter=blob:none", self.repo_url, str(self.sync_git_dir)],
                check=True,
                capture_output=True,
                text=True,
                timeout=120,
            )
        else:
            subprocess.run(
                ["git", "--git-dir", str(self.sync_git_dir), "fetch", self.repo_url, f"refs/heads/{self.branch}:refs/heads/{self.branch}"],
                check=True,
                capture_output=True,
                text=True,
                timeout=60,
            )

        res = subprocess.run(
            ["git", "--git-dir", str(self.sync_git_dir), "rev-parse", f"refs/heads/{self.branch}"],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
        return res.stdout.strip()

    def build_release(self, commit_sha: str) -> Path:
        """Export clean tree, compile to bytecode, and write release directory."""
        self.init_directories()
        timestamp = time.strftime("%Y%m%d-%H%M%S")
        release_name = f"{timestamp}-{commit_sha[:7]}"
        staging_dir = self.root_dir / f"staging-{release_name}"
        final_dir = self.releases_dir / release_name

        if staging_dir.exists():
            shutil.rmtree(staging_dir)
        staging_dir.mkdir(parents=True)

        try:
            # 1. Export clean git tree
            archive_proc = subprocess.Popen(
                ["git", "--git-dir", str(self.sync_git_dir), "archive", commit_sha],
                stdout=subprocess.PIPE,
            )
            tar_proc = subprocess.Popen(
                ["tar", "-x", "-C", str(staging_dir)],
                stdin=archive_proc.stdout,
            )
            if archive_proc.stdout:
                archive_proc.stdout.close()
            tar_proc.communicate()
            if archive_proc.wait() != 0 or tar_proc.returncode != 0:
                raise RuntimeError("Failed to export clean git archive to staging")

            # 2. Compile to bytecode using runtime venv Python
            venv_python = self.venv_dir / "bin" / "python"
            python_bin = str(venv_python) if venv_python.is_file() else "python3"

            # Certify the exported candidate before stripping its tests. A missing
            # runner or missing test dependencies must block an untested update.
            self.verify_behavior(staging_dir, python_bin)

            compile_cmd = [
                python_bin,
                "-m",
                "compileall",
                "-o",
                "1",
                "-q",
                "-d",
                str(self.current_link),
                str(staging_dir),
            ]
            subprocess.run(compile_cmd, check=True, capture_output=True, text=True, timeout=60)

            # 3. Retain read-only permissions on source files for stack trace debugging
            for py_file in staging_dir.rglob("*.py"):
                try:
                    py_file.chmod(0o444)
                except OSError:
                    log.debug("Cannot chmod staged release file %s", py_file, exc_info=True)

            # 4. Strip development/test artifacts not needed in operational runtime
            for clean_target in ("tests", ".pytest_cache", ".github"):
                target_path = staging_dir / clean_target
                if target_path.exists():
                    if target_path.is_dir():
                        shutil.rmtree(target_path)
                    else:
                        target_path.unlink()

            # 5. Write release metadata
            commit_msg = self._query_remote_commit_message(commit_sha)
            manifest = {
                "commit": commit_sha,
                "branch": self.branch,
                "created_at": time.time(),
                "created_at_iso": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "message": commit_msg,
                "schema_version": 1,
            }
            (staging_dir / "release.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

            # 6. Ensure bin wrappers are executable
            bin_dir = staging_dir / "bin"
            if bin_dir.is_dir():
                for script in bin_dir.iterdir():
                    if script.is_file():
                        script.chmod(script.stat().st_mode | 0o111)

            # 7. Move staging to releases
            staging_dir.rename(final_dir)
            return final_dir

        except Exception:
            if staging_dir.exists():
                shutil.rmtree(staging_dir)
            raise

    def prune_releases(self, keep: int = 3) -> list[str]:
        """Prune older releases, keeping the most recent 'keep' count."""
        with self.release_lock():
            return self._prune_releases_locked(keep)

    def _prune_releases_locked(self, keep: int) -> list[str]:
        if not self.releases_dir.is_dir():
            return []

        # Collect releases with creation timestamps
        releases: list[tuple[float, Path]] = []
        for path in self.releases_dir.iterdir():
            if not path.is_dir():
                continue
            manifest = path / "release.json"
            created_at = path.stat().st_mtime
            if manifest.is_file():
                try:
                    data = json.loads(manifest.read_text(encoding="utf-8"))
                    created_at = float(data.get("created_at", created_at))
                except (OSError, ValueError, TypeError, AttributeError):
                    log.debug("Cannot read release metadata %s", manifest, exc_info=True)
            releases.append((created_at, path))

        # Sort descending (newest first)
        releases.sort(key=lambda x: x[0], reverse=True)

        # Do not prune current or previous targets
        current_target = self.current_link.resolve() if self.current_link.exists() else None
        previous_target = self.previous_link.resolve() if self.previous_link.exists() else None

        pruned: list[str] = []
        to_delete = releases[keep:]

        for _, path in to_delete:
            if path.resolve() in (current_target, previous_target):
                continue
            try:
                shutil.rmtree(path)
                pruned.append(path.name)
            except OSError as error:
                log.warning("Failed to remove release %s: %s", path, error)
        return pruned

    def list_releases(self) -> list[dict[str, Any]]:
        """List all available releases with metadata and status tags."""
        if not self.releases_dir.is_dir():
            return []

        current_target = self.current_link.resolve() if self.current_link.exists() else None
        previous_target = self.previous_link.resolve() if self.previous_link.exists() else None

        items: list[dict[str, Any]] = []
        for path in sorted(self.releases_dir.iterdir()):
            if not path.is_dir():
                continue
            manifest = path / "release.json"
            meta: dict[str, Any] = {"name": path.name, "path": str(path)}
            if manifest.is_file():
                try:
                    meta.update(json.loads(manifest.read_text(encoding="utf-8")))
                except (OSError, json.JSONDecodeError, TypeError):
                    log.debug("Cannot read release metadata %s", manifest, exc_info=True)

            is_curr = bool(current_target and path.resolve() == current_target)
            is_prev = bool(previous_target and path.resolve() == previous_target)
            meta["is_current"] = is_curr
            meta["is_previous"] = is_prev
            items.append(meta)

        items.sort(key=lambda x: float(x.get("created_at", 0)), reverse=True)
        return items

    def _restart_services(self) -> None:
        """Keep the same service selection on activation and recovery."""
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True, timeout=10)
        if not self._services:
            candidates = sorted(p.name for p in (self.current_link / "systemd").glob("jarvis-*.service"))
            if not candidates:
                raise RuntimeError("Release has no user service definitions")
            listing = subprocess.run(
                ["systemctl", "--user", "show", "-p", "Id,ActiveState", *candidates],
                capture_output=True, text=True, check=True, timeout=10)
            selected = []
            for block in listing.stdout.strip().split("\n\n"):
                unit = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
                # Enabled at login does not authorize starting a stopped microphone.
                if unit.get("Id") in candidates and unit.get("ActiveState") in {"active", "activating", "reloading"}:
                    selected.append(unit["Id"])
            if "jarvis-voice.service" not in selected and "jarvis-session.service" in selected:
                selected.remove("jarvis-session.service")  # Wants= would start voice.
            if not selected:
                raise RuntimeError("No active or enabled JARVIS services to verify")
            self._services = tuple(selected)
        # A single restart transaction can run the session check while voice is
        # still stopping. Wait for the workers before running that oneshot.
        session = "jarvis-session.service"
        workers = [unit for unit in self._services if unit != session]
        if workers:
            subprocess.run(["systemctl", "--user", "restart", *workers], check=True, timeout=30)
        if session in self._services:
            subprocess.run(["systemctl", "--user", "restart", session], check=True, timeout=25)

    def _voice_ready(self, timeout: float, pid: int) -> bool:
        from voice.config import SOCKET_PATH

        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                client.settimeout(timeout)
                client.connect(str(SOCKET_PATH))
                peer_pid, _, _ = struct.unpack("3i", client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                if peer_pid != pid:
                    return False
                client.sendall(b'{"command":"status"}\n')
                with client.makefile('rb') as response:
                    status = json.loads(response.readline(65536))
            return isinstance(status, dict) and (
                status.get('connected') is True or status.get('standby') is True
                or status.get('state') == 'offline' and status.get('connected') is False
            )
        except (OSError, ValueError):
            return False

    def _release_pids(self, timeout: float) -> tuple[int, ...] | None:
        services = self._services
        result = subprocess.run(
            ["systemctl", "--user", "show", "-p", "Id,ActiveState,MainPID,SubState,Result,ExecMainStatus", *services],
            capture_output=True, text=True, timeout=timeout, check=True,
        )
        root = self.current_link.resolve(strict=True)
        pids = {}
        for block in result.stdout.strip().split("\n\n"):
            unit = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
            if unit.get("Id") == "jarvis-session.service":
                # The session check is a oneshot with RemainAfterExit, not a daemon.
                if (unit.get("ActiveState") != "active" or unit.get("SubState") != "exited"
                        or unit.get("Result") != "success" or unit.get("ExecMainStatus") != "0"):
                    return None
                pids[unit["Id"]] = 0
                continue
            if unit.get("Id") == "jarvis-shell.service":
                if unit.get("ActiveState") != "active":
                    return None
                from widgets.environment import omarchy_environment
                reply = subprocess.run(["omarchy-shell", "jarvis-canvas", "status"],
                                       env=omarchy_environment(), check=True, timeout=timeout,
                                       capture_output=True, text=True)
                panel = json.loads(reply.stdout)
                if (not isinstance(panel, dict) or panel.get("ok") is not True
                        or panel.get("release") != str(root / "widgets")):
                    return None
                pids[unit["Id"]] = 0
                continue
            pid = int(unit.get("MainPID", "0"))
            if unit.get("ActiveState") != "active" or pid <= 0:
                return None
            if Path(f"/proc/{pid}/cwd").resolve(strict=True) != root:
                return None
            pids[unit.get("Id")] = pid
        if set(pids) != set(services):
            return None
        return tuple(pids[name] for name in services)

    def verify_health(self, timeout: float = 5.0) -> bool:
        """Require stable processes from this release and a reply from their voice socket."""
        deadline = time.monotonic() + timeout
        healthy_since: float | None = None
        previous_pids = None
        while time.monotonic() < deadline:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                pids = self._release_pids(min(2.0, remaining))
                if pids is not None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or ("jarvis-voice.service" in self._services and
                            not self._voice_ready(min(1.0, remaining), pids[self._services.index("jarvis-voice.service")])):
                        pids = None
            except (OSError, ValueError, subprocess.SubprocessError):
                pids = None
            now = time.monotonic()
            if pids is not None:
                if pids != previous_pids or healthy_since is None:
                    healthy_since = now
                if now - healthy_since >= 1.0:
                    return True
            else:
                healthy_since = None
            previous_pids = pids
            time.sleep(min(0.25, max(0.0, deadline - now)))
        return False

    def snapshot_state(self) -> list[Path]:
        """Create timestamped snapshots of persistent SQLite databases before activation."""
        backed_up: list[Path] = []
        if not self.data_dir.is_dir():
            return backed_up

        for db in self.data_dir.glob("*.db"):
            if ".bak" in db.name:
                continue
            temporary: Path | None = None
            bak_path: Path | None = None
            try:
                with tempfile.NamedTemporaryFile(prefix=f".{db.name}.backup.", suffix=".tmp",
                                                 dir=self.data_dir, delete=False) as temp:
                    temporary = Path(temp.name)
                source_uri = db.resolve().as_uri() + "?mode=ro"
                with closing(sqlite3.connect(source_uri, uri=True)) as source, closing(sqlite3.connect(temporary)) as backup:
                    source.backup(backup)
                timestamp = time.time_ns()
                counter = 0
                while True:
                    suffix = f"{timestamp}" if counter == 0 else f"{timestamp}.{counter}"
                    candidate = db.with_name(f"{db.name}.bak.{suffix}")
                    try:
                        descriptor = os.open(candidate, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                        os.close(descriptor)
                        bak_path = candidate
                        break
                    except FileExistsError:
                        counter += 1
                os.replace(temporary, bak_path)
                temporary = None
                backed_up.append(bak_path)
            except Exception as e:
                log.warning("Failed to backup %s: %s", db, e)
                if bak_path is not None:
                    bak_path.unlink(missing_ok=True)
                raise RuntimeError(f"Failed to back up {db}; release activation stopped") from e
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
        return backed_up

    def _set_link(self, link: Path, target: Path | None) -> None:
        """Replace a release pointer atomically, or restore an absent pointer."""
        if target is None:
            link.unlink(missing_ok=True)
            return
        temporary = link.with_name(link.name + ".tmp")
        temporary.unlink(missing_ok=True)
        temporary.symlink_to(target)
        temporary.replace(link)

    def _switch_release(self, target: Path, timeout: float, *, expected_current: Path | None = None) -> dict[str, Any]:
        with self.release_lock():
            return self._switch_release_locked(target, timeout, expected_current=expected_current)

    def _switch_release_locked(self, target: Path, timeout: float, *, expected_current: Path | None = None) -> dict[str, Any]:
        if not target.is_dir() or not (target / "release.json").is_file():
            raise ValueError(f"Invalid release directory: {target}")
        # Validate metadata before touching the active pointers.
        metadata = json.loads((target / "release.json").read_text(encoding="utf-8"))
        old_current = self.current_link.resolve() if self.current_link.exists() else None
        old_previous = self.previous_link.resolve() if self.previous_link.exists() else None
        if expected_current is not None and old_current != Path(expected_current).resolve():
            raise RuntimeError('Active release changed; prepare again')
        self._services = ()
        try:
            if old_current and old_current != target:
                self._set_link(self.previous_link, old_current)
            self._set_link(self.current_link, target)
            self._restart_services()
            if not self.verify_health(timeout=timeout):
                raise RuntimeError("Health probe failed for selected JARVIS services")
        except Exception as activation_error:
            # Restore BOTH pointers, including the earlier rollback target.
            self._set_link(self.current_link, old_current)
            self._set_link(self.previous_link, old_previous)
            if old_current is None:
                raise RuntimeError(
                    f"Activation failed: {activation_error}; no previous active release to restore"
                ) from activation_error
            try:
                self._restart_services()
                if not self.verify_health(timeout=timeout):
                    raise RuntimeError("restored services failed health verification")
            except Exception as recovery_error:  # noqa: BLE001 - recovery must attempt rollback after any activation error.
                raise RuntimeError(
                    f"Activation failed: {activation_error}; release pointers restored, "
                    f"but recovery failed: {recovery_error}"
                ) from activation_error
            raise RuntimeError(
                f"Activation failed: {activation_error}; automatically rolled back to {old_current.name}"
            ) from activation_error
        return metadata

    def verify_behavior(self, candidate: Path, python_bin: str) -> None:
        """Run deterministic contracts against an exported source candidate."""
        runner = candidate / 'scripts/behavior_gate.py'
        if not runner.is_file():
            raise RuntimeError('Candidate lacks the required behavior gate')
        (candidate / 'behavior-gate.json').unlink(missing_ok=True)
        result = subprocess.run(
            [python_bin, str(runner), '--report', str(candidate / 'behavior-gate.json')],
            cwd=candidate, capture_output=True, text=True, timeout=140, check=False,
        )
        if result.returncode != 0:
            raise RuntimeError('Behavior gate failed; release was not activated.\n' +
                               (result.stdout + result.stderr)[-6000:])
        try:
            report = json.loads((candidate / 'behavior-gate.json').read_text())
        except (OSError, ValueError) as error:
            raise RuntimeError('Behavior gate produced no valid evidence') from error
        if report.get('passed') is not True:
            raise RuntimeError('Behavior gate did not certify the candidate')

    def install_prepared_release(self, staged: Path, name: str, *, expected_current: Path,
                                 timeout: float = 20, expected_hashes: dict[str, str] | None = None) -> Path:
        """Copy privately, then check the parent and promote under the switch lock."""
        if not name or Path(name).name != name or name in {'.', '..'}:
            raise ValueError('Invalid release name')
        self.init_directories()
        # This directory is outside releases/, so concurrent pruning cannot
        # remove an incomplete copy or a candidate awaiting the lock.
        with tempfile.TemporaryDirectory(prefix='.prepared-', dir=self.root_dir) as staging:
            candidate = Path(staging) / 'release'
            shutil.copytree(staged, candidate, symlinks=True)
            for relative, digest in (expected_hashes or {}).items():
                path = candidate / relative
                if not path.resolve().is_relative_to(candidate) or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                    raise ValueError('Copied source changed: ' + relative)
            with self.release_lock():
                if self.current_link.resolve() != Path(expected_current).resolve():
                    raise RuntimeError('Active release changed; prepare again')
                target = self.releases_dir / name
                if target.exists():
                    raise ValueError('Release already exists: ' + name)
                candidate.rename(target)
                self._switch_release_locked(target, timeout, expected_current=expected_current)
                return target

    def activate_release(self, release_dir: Path | str, timeout: float = 8.0) -> dict[str, Any]:
        """Activate a release, restoring the old state on restart or health failure."""
        self.init_directories()
        with self.release_lock():
            return self._activate_release_locked(Path(release_dir).resolve(), timeout)

    def _activate_release_locked(self, target: Path, timeout: float) -> dict[str, Any]:
        self.snapshot_state()
        metadata = self._switch_release_locked(target, timeout)
        self._prune_releases_locked(keep=3)
        return metadata

    def rollback(self, timeout: float = 8.0) -> dict[str, Any]:
        """Switch to the previous release with the same recovery guarantees."""
        with self.release_lock():
            return self._rollback_locked(timeout)

    def _rollback_locked(self, timeout: float) -> dict[str, Any]:
        current = self.current_link.resolve() if self.current_link.exists() else None
        previous = self.previous_link.resolve() if self.previous_link.exists() else None
        if previous is None or previous == current:
            previous = next(
                (Path(r["path"]) for r in self.list_releases()
                 if not r.get("is_current") and Path(r["path"]).is_dir()), None,
            )
        if previous is None:
            raise RuntimeError("No previous release found for rollback")
        return self._switch_release_locked(previous, timeout)

    def apply_update(self, timeout: float = 8.0) -> dict[str, Any]:
        """Fetch upstream, compile release, activate it, and prune old releases."""
        # Serialize use of the shared mirror as well as the release pointers.
        with self.release_lock():
            commit_sha = self.fetch_upstream()
            current = self.get_current_release_metadata().get("commit")
            if current and current != "local-install":
                result = subprocess.run(
                    ["git", "--git-dir", str(self.sync_git_dir), "merge-base",
                     "--is-ancestor", "--", current, commit_sha],
                    check=False, capture_output=True, timeout=15,
                )
                if result.returncode != 0:
                    raise RuntimeError("Update would discard active history or ancestry could not be verified. "
                                       "Use rollback for an intentional downgrade.")
            release_path = self.build_release(commit_sha)
            return self._activate_release_locked(release_path.resolve(), timeout)
