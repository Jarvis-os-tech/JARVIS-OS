"""Standalone Release Manager for JARVIS OS.

Manages clean GitHub upstream synchronization, bytecode compilation,
atomic symlink switching, health verification, and rollback.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import math
import os
import re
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
from urllib.parse import urlsplit, urlunsplit

log = logging.getLogger("jarvis.release_manager")

DEFAULT_REPO_URL = "https://github.com/Jarvis-os-tech/JARVIS-OS.git"
DEFAULT_BRANCH = "starting-phase"
DEFAULT_RUNTIME_ROOT = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "jarvis-runtime"
FAILED_MARKER_NAME = ".failed"
DEFAULT_SNAPSHOT_KEEP = 3
DEFAULT_ARCHIVE_TIMEOUT = 120.0
EVENT_LOG_NAME = "release-events.jsonl"

_URL_USERINFO_RE = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://)[^/\s@]+@")
_SCP_USERINFO_RE = re.compile(r"^[^/\s@]+@([^:\s]+:.+)$")
_SCP_INLINE_RE = re.compile(r"(?<!://)(?<![A-Za-z0-9._-])[^\s/@'\"]+@([A-Za-z0-9.-]+:[A-Za-z0-9._~/-]+)")
_BEARER_RE = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+")
_SECRET_KV_RE = re.compile(r"(?i)\b(api[_-]?key|token|password|passwd|secret|authorization)\b(\s*[=:]\s*)([^\s&#'\"]+)")
_SECRET_KEY_NAME_RE = re.compile(r"(?i)(api[_-]?key|token|password|passwd|secret|authorization)")
_BACKUP_SUFFIX_RE = re.compile(r"^(\d+)(?:\.(\d+))?$")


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
        self._services: tuple[str, ...] = ("jarvis-voice.service",)
        self.last_health_report: dict[str, Any] = {}
        self._last_voice_probe: dict[str, Any] | None = None

    @staticmethod
    def _utc_now_iso() -> str:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    @classmethod
    def _sanitize_url(cls, url: str) -> str:
        """Strip userinfo (user:pass@) and secret query tokens from repository URLs."""
        raw = str(url or "")
        if "://" in raw:
            parts = urlsplit(raw)
            if parts.username is not None or parts.password is not None:
                host = parts.hostname or ""
                if ":" in host and not host.startswith("["):
                    host = f"[{host}]"
                netloc = f"{host}:{parts.port}" if parts.port is not None else host
                raw = urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))
            return cls._redact_text(raw)
        match = _SCP_USERINFO_RE.match(raw)
        if match:
            raw = match.group(1)
        return cls._redact_text(raw)

    @classmethod
    def _redact_text(cls, text: str) -> str:
        """Remove URL/SCP credentials and common secret patterns from log/error text."""
        sanitized = str(text or "")
        sanitized = _URL_USERINFO_RE.sub(r"\1", sanitized)
        sanitized = _SCP_INLINE_RE.sub(r"\1", sanitized)
        sanitized = _BEARER_RE.sub(r"\1[REDACTED]", sanitized)
        sanitized = _SECRET_KV_RE.sub(r"\1\2[REDACTED]", sanitized)
        return sanitized

    def _sanitize_error_text(self, text: str) -> str:
        """Replace configured repo_url with its sanitized form before redacting."""
        cleaned = str(text or "")
        if self.repo_url:
            cleaned = cleaned.replace(self.repo_url, self._sanitize_url(self.repo_url))
        return self._redact_text(cleaned)

    @classmethod
    def _sanitize_event_value(cls, value: Any) -> Any:
        if isinstance(value, dict):
            cleaned: dict[str, Any] = {}
            for k, v in value.items():
                key = str(k)
                if _SECRET_KEY_NAME_RE.search(key):
                    cleaned[key] = "[REDACTED]"
                else:
                    cleaned[key] = cls._sanitize_event_value(v)
            return cleaned
        if isinstance(value, (list, tuple)):
            return [cls._sanitize_event_value(item) for item in value]
        if isinstance(value, Path):
            return cls._redact_text(str(value))
        if isinstance(value, str):
            return cls._redact_text(value)
        if isinstance(value, (int, float, bool)) or value is None:
            return value
        return cls._redact_text(str(value))

    @staticmethod
    def _fsync_dir(directory: Path) -> None:
        """Flush directory metadata changes to durable storage."""
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
        fd = os.open(directory, flags)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _record_event(self, event: str, **fields: Any) -> None:
        """Append a privacy-safe UTC JSONL event entry under logs_dir."""
        record = {
            "timestamp_utc": self._utc_now_iso(),
            "event": event,
            "branch": self.branch,
            "repo_url": self._sanitize_url(self.repo_url),
        }
        for key, value in fields.items():
            if _SECRET_KEY_NAME_RE.search(str(key)):
                record[key] = "[REDACTED]"
            else:
                record[key] = self._sanitize_event_value(value)
        line = (json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
        try:
            self.logs_dir.mkdir(parents=True, exist_ok=True)
            log_path = self.logs_dir / EVENT_LOG_NAME
            flags = os.O_APPEND | os.O_CREAT | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0)
            fd = os.open(log_path, flags, 0o600)
            try:
                os.write(fd, line)
                os.fsync(fd)
            finally:
                os.close(fd)
        except OSError as error:
            log.warning("Failed to append release event log %s: %s", self.logs_dir / EVENT_LOG_NAME,
                        self._redact_text(str(error)))

    def _validate_pointer_path(self, link: Path) -> None:
        """Reject a real directory at a release pointer path without deleting it."""
        if link.exists() and not link.is_symlink() and link.is_dir():
            raise RuntimeError(
                f"Release pointer {link} is a real directory, not a symlink; move or migrate it before switching releases"
            )

    def _existing_pointer_target(self, link: Path) -> Path | None:
        """Resolve an existing pointer target, logging and ignoring dangling symlinks."""
        if link.is_symlink():
            if not link.exists():
                try:
                    raw_target = os.readlink(link)
                except OSError:
                    raw_target = "<unreadable>"
                log.warning("Ignoring dangling release symlink %s -> %s", link, raw_target)
                return None
            return link.resolve()
        if link.exists():
            return link.resolve()
        return None

    def _is_failed_release(self, path: Path) -> bool:
        """Return True when a release directory is quarantined/marked failed."""
        if (path / FAILED_MARKER_NAME).exists():
            return True
        manifest = path / "release.json"
        if manifest.is_file():
            try:
                data = json.loads(manifest.read_text(encoding="utf-8"))
                if isinstance(data, dict) and (data.get("failed") is True or data.get("status") == "failed"):
                    return True
            except (OSError, json.JSONDecodeError, TypeError):
                log.debug("Cannot read release metadata %s", manifest, exc_info=True)
        return False

    def _mark_release_failed(self, release_dir: Path, reason: str) -> None:
        """Quarantine a failed release with a .failed marker so rollback never selects it."""
        clean_reason = self._redact_text(reason)[:500]
        payload = {
            "failed": True,
            "failed_at_iso": self._utc_now_iso(),
            "reason": clean_reason,
            "schema_version": 1,
        }
        marker = release_dir / FAILED_MARKER_NAME
        temporary = release_dir / f"{FAILED_MARKER_NAME}.tmp"
        try:
            temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            os.replace(temporary, marker)
            self._fsync_dir(release_dir)
        except OSError as error:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
            log.warning("Failed to write quarantine marker %s: %s", marker, self._redact_text(str(error)))
        self._record_event("release_quarantined", release=release_dir.name, reason=clean_reason)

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
        safe_url = self._sanitize_url(self.repo_url)
        cmd = ["git", "ls-remote", self.repo_url, f"refs/heads/{self.branch}"]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=15)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(
                f"Timed out querying remote ref refs/heads/{self.branch} at {safe_url}"
            ) from exc
        except subprocess.CalledProcessError as exc:
            stderr = self._sanitize_error_text((exc.stderr or "").strip())
            detail = f": {stderr}" if stderr else ""
            raise RuntimeError(
                f"Failed to query remote ref refs/heads/{self.branch} at {safe_url} (exit {exc.returncode}){detail}"
            ) from exc
        output = res.stdout.strip()
        if not output:
            raise RuntimeError(f"No remote ref found for refs/heads/{self.branch} at {safe_url}")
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
                log.debug("Cannot read local commit summary: %s", self._redact_text(str(error)))
        return ""

    def check_remote_update(self) -> dict[str, Any]:
        """Check if a newer commit is available on GitHub."""
        current_meta = self.get_current_release_metadata()
        current_sha = current_meta.get("commit", "")

        try:
            remote_sha = self._query_remote_sha()
        except (OSError, subprocess.SubprocessError, RuntimeError) as e:
            clean_error = self._sanitize_error_text(str(e))
            return {
                "has_update": False,
                "current_sha": current_sha,
                "remote_sha": "",
                "error": clean_error,
                "message": f"Failed to check GitHub: {clean_error}",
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
        safe_url = self._sanitize_url(self.repo_url)
        try:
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
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"Timed out fetching upstream branch {self.branch} from {safe_url}") from exc
        except subprocess.CalledProcessError as exc:
            stderr = self._sanitize_error_text((exc.stderr or "").strip())
            detail = f": {stderr}" if stderr else ""
            raise RuntimeError(
                f"Failed to fetch upstream branch {self.branch} from {safe_url} (exit {exc.returncode}){detail}"
            ) from exc

        res = subprocess.run(
            ["git", "--git-dir", str(self.sync_git_dir), "rev-parse", f"refs/heads/{self.branch}"],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
        return res.stdout.strip()

    def build_release(self, commit_sha: str, archive_timeout: float = DEFAULT_ARCHIVE_TIMEOUT) -> Path:
        """Export clean tree, compile to bytecode, and write release directory."""
        if (
            isinstance(archive_timeout, bool)
            or not isinstance(archive_timeout, (int, float))
            or not math.isfinite(archive_timeout)
            or archive_timeout <= 0
        ):
            raise ValueError("archive_timeout must be a positive finite number")
        self.init_directories()
        timestamp = time.strftime("%Y%m%d-%H%M%S")
        release_name = f"{timestamp}-{commit_sha[:7]}"
        staging_dir = self.root_dir / f"staging-{release_name}"
        final_dir = self.releases_dir / release_name

        if staging_dir.exists():
            shutil.rmtree(staging_dir)
        staging_dir.mkdir(parents=True)

        try:
            # 1. Export clean git tree with bounded timeout and deadlock-free stderr files
            deadline = time.monotonic() + float(archive_timeout)
            with tempfile.TemporaryFile() as arch_err_file, tempfile.TemporaryFile() as tar_err_file:
                archive_proc = subprocess.Popen(
                    ["git", "--git-dir", str(self.sync_git_dir), "archive", commit_sha],
                    stdout=subprocess.PIPE,
                    stderr=arch_err_file,
                )
                tar_proc = subprocess.Popen(
                    ["tar", "-x", "--exclude=.secrets", "--exclude=.env", "--exclude=.env.*", "-C", str(staging_dir)],
                    stdin=archive_proc.stdout,
                    stderr=tar_err_file,
                )
                if archive_proc.stdout:
                    archive_proc.stdout.close()
                try:
                    tar_rc = tar_proc.wait(timeout=max(0.0, deadline - time.monotonic()))
                    archive_rc = archive_proc.wait(timeout=max(0.0, deadline - time.monotonic()))
                except subprocess.TimeoutExpired as exc:
                    for proc in (tar_proc, archive_proc):
                        if proc.poll() is None:
                            proc.kill()
                    for proc in (tar_proc, archive_proc):
                        try:
                            proc.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            log.warning("Timed out waiting for killed archive process pid=%s", proc.pid)
                    raise RuntimeError(
                        f"Timed out after {archive_timeout}s exporting git archive for {commit_sha[:7]}"
                    ) from exc
                if archive_rc != 0 or tar_rc != 0:
                    arch_err_file.seek(0)
                    tar_err_file.seek(0)
                    arch_err = arch_err_file.read().decode("utf-8", errors="replace").strip()
                    tar_err = tar_err_file.read().decode("utf-8", errors="replace").strip()
                    err_text = "\n".join(filter(None, (arch_err, tar_err)))
                    redacted = self._sanitize_error_text(err_text)
                    suffix = f": {redacted}" if redacted else ""
                    raise RuntimeError(f"Failed to export clean git archive to staging{suffix}")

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
            self._record_event("build_succeeded", release=release_name, commit=commit_sha)
            return final_dir

        except Exception as error:
            self._record_event("build_failed", release=release_name, commit=commit_sha, error=str(error))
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
        current_target = self._existing_pointer_target(self.current_link)
        previous_target = self._existing_pointer_target(self.previous_link)

        pruned: list[str] = []
        to_delete = releases[keep:]

        for _, path in to_delete:
            if path.resolve() in (current_target, previous_target):
                continue
            try:
                shutil.rmtree(path)
                pruned.append(path.name)
            except OSError as error:
                log.warning("Failed to remove release %s: %s", path, self._redact_text(str(error)))
        if pruned:
            self._record_event("prune_releases", keep=keep, pruned=pruned)
        return pruned

    def list_releases(self) -> list[dict[str, Any]]:
        """List all available releases with metadata and status tags."""
        if not self.releases_dir.is_dir():
            return []

        current_target = self._existing_pointer_target(self.current_link)
        previous_target = self._existing_pointer_target(self.previous_link)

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
            is_failed = self._is_failed_release(path)
            meta["is_current"] = is_curr
            meta["is_previous"] = is_prev
            meta["failed"] = is_failed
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

    def _voice_probe(self, timeout: float, pid: int) -> dict[str, Any]:
        """Probe the voice daemon socket and return structured health state."""
        from voice.config import SOCKET_PATH

        started = time.monotonic()
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                client.settimeout(timeout)
                client.connect(str(SOCKET_PATH))
                peer_pid, _, _ = struct.unpack("3i", client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                if peer_pid != pid:
                    reason = f"voice socket peer pid mismatch (expected {pid}, got {peer_pid})"
                    log.warning("Voice health probe unavailable: %s", reason)
                    return {
                        "service": "jarvis-voice.service",
                        "state": "unavailable",
                        "reason": reason,
                        "pid": pid,
                        "duration_ms": round((time.monotonic() - started) * 1000, 3),
                    }
                client.sendall(b'{"command":"status"}\n')
                with client.makefile("rb") as response:
                    status = json.loads(response.readline(65536))
            duration_ms = round((time.monotonic() - started) * 1000, 3)
            if not isinstance(status, dict):
                return {
                    "service": "jarvis-voice.service",
                    "state": "unavailable",
                    "reason": "invalid voice status payload",
                    "pid": pid,
                    "duration_ms": duration_ms,
                }
            if status.get("connected") is True:
                return {
                    "service": "jarvis-voice.service",
                    "state": "healthy",
                    "reason": "connected",
                    "pid": pid,
                    "duration_ms": duration_ms,
                }
            if status.get("standby") is True:
                return {
                    "service": "jarvis-voice.service",
                    "state": "healthy",
                    "reason": "standby",
                    "pid": pid,
                    "duration_ms": duration_ms,
                }
            if status.get("state") == "offline" and status.get("connected") is False:
                log.warning("Voice daemon is responding in degraded offline state (pid=%s)", pid)
                return {
                    "service": "jarvis-voice.service",
                    "state": "degraded",
                    "reason": "voice offline (not connected)",
                    "pid": pid,
                    "duration_ms": duration_ms,
                }
            return {
                "service": "jarvis-voice.service",
                "state": "unavailable",
                "reason": "voice status neither connected, standby, nor offline",
                "pid": pid,
                "duration_ms": duration_ms,
            }
        except (OSError, ValueError, struct.error) as error:
            clean_error = self._redact_text(str(error))
            log.warning("Voice health probe failed: %s", clean_error)
            return {
                "service": "jarvis-voice.service",
                "state": "unavailable",
                "reason": f"probe error: {clean_error}",
                "pid": pid,
                "duration_ms": round((time.monotonic() - started) * 1000, 3),
            }

    def _voice_ready(self, timeout: float, pid: int) -> bool:
        probe = self._voice_probe(timeout, pid)
        self._last_voice_probe = probe
        return probe["state"] in ("healthy", "degraded")

    def _build_health_report(
        self,
        pids: tuple[int, ...] | None,
        *,
        duration_ms: float,
        last_error: str | None = None,
        voice_probe: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        services: dict[str, dict[str, Any]] = {}
        for idx, name in enumerate(self._services):
            pid = pids[idx] if pids is not None and idx < len(pids) else None
            if name == "jarvis-voice.service" and voice_probe is not None:
                services[name] = {
                    "state": voice_probe["state"],
                    "reason": voice_probe["reason"],
                    "duration_ms": voice_probe["duration_ms"],
                    "pid": pid,
                }
            elif pids is not None:
                services[name] = {
                    "state": "healthy",
                    "reason": "active from current release",
                    "duration_ms": duration_ms,
                    "pid": pid,
                }
            else:
                services[name] = {
                    "state": "unavailable",
                    "reason": last_error or "service not active or failed release verification",
                    "duration_ms": duration_ms,
                    "pid": None,
                }
        states = {entry["state"] for entry in services.values()}
        if not services or "unavailable" in states:
            overall = "unavailable"
        elif "degraded" in states:
            overall = "degraded"
        else:
            overall = "healthy"
        return {
            "state": overall,
            "duration_ms": duration_ms,
            "timestamp_utc": self._utc_now_iso(),
            "services": services,
        }

    def probe_health(self, timeout: float = 2.0) -> dict[str, Any]:
        """Run a single structured health probe across configured services."""
        started = time.monotonic()
        last_error: str | None = None
        voice_probe: dict[str, Any] | None = None
        pids: tuple[int, ...] | None = None
        try:
            pids = self._release_pids(timeout)
            if pids is not None and "jarvis-voice.service" in self._services:
                voice_pid = pids[self._services.index("jarvis-voice.service")]
                remaining = max(0.0, timeout - (time.monotonic() - started))
                if remaining <= 0:
                    last_error = "health probe deadline exceeded before voice check"
                    pids = None
                else:
                    self._last_voice_probe = None
                    ready = self._voice_ready(min(1.0, remaining), voice_pid)
                    voice_probe = self._last_voice_probe
                    if not ready:
                        if voice_probe is None:
                            voice_probe = {
                                "service": "jarvis-voice.service",
                                "state": "unavailable",
                                "reason": "voice socket not ready",
                                "duration_ms": round((time.monotonic() - started) * 1000, 3),
                                "pid": voice_pid,
                            }
                        pids = None
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            last_error = self._redact_text(str(error))
            log.warning("Health probe exception: %s", last_error)
            pids = None
        duration_ms = round((time.monotonic() - started) * 1000, 3)
        report = self._build_health_report(pids, duration_ms=duration_ms, last_error=last_error, voice_probe=voice_probe)
        self.last_health_report = report
        return report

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
            service_id = unit.get("Id")
            if service_id is None:
                return None
            pids[service_id] = pid
        if set(pids) != set(services):
            return None
        return tuple(pids[name] for name in services)

    def verify_health(self, timeout: float = 5.0) -> bool:
        """Require stable processes from this release and a reply from their voice socket."""
        started_at = time.monotonic()
        deadline = started_at + timeout
        healthy_since: float | None = None
        previous_pids = None
        last_now = started_at
        last_error: str | None = None
        last_voice_probe: dict[str, Any] | None = None
        while time.monotonic() < deadline:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            iteration_voice_probe: dict[str, Any] | None = None
            try:
                pids = self._release_pids(min(2.0, remaining))
                if pids is not None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        last_error = "health verification deadline exceeded before voice check"
                        pids = None
                    elif "jarvis-voice.service" in self._services:
                        voice_pid = pids[self._services.index("jarvis-voice.service")]
                        self._last_voice_probe = None
                        ready = self._voice_ready(min(1.0, remaining), voice_pid)
                        iteration_voice_probe = self._last_voice_probe
                        if not ready:
                            last_error = (
                                iteration_voice_probe["reason"]
                                if iteration_voice_probe is not None
                                else "voice socket not ready"
                            )
                            pids = None
                        else:
                            last_error = None
                else:
                    last_error = "service not active or failed release verification"
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                last_error = self._redact_text(str(error))
                log.warning("Health verification probe error: %s", last_error)
                pids = None
            if iteration_voice_probe is not None:
                last_voice_probe = iteration_voice_probe
            now = time.monotonic()
            last_now = now
            if pids is not None:
                if pids != previous_pids or healthy_since is None:
                    healthy_since = now
                if now - healthy_since >= 1.0:
                    duration_ms = round((now - started_at) * 1000, 3)
                    report = self._build_health_report(
                        pids, duration_ms=duration_ms, last_error=None, voice_probe=last_voice_probe
                    )
                    self.last_health_report = report
                    log.info(
                        "Health check passed: state=%s duration_ms=%.3f services=%s",
                        report["state"], duration_ms,
                        {k: v["state"] for k, v in report["services"].items()},
                    )
                    self._record_event("health_verified", **report)
                    return True
            else:
                healthy_since = None
            previous_pids = pids
            time.sleep(min(0.25, max(0.0, deadline - now)))
        duration_ms = round((last_now - started_at) * 1000, 3)
        report = self._build_health_report(
            None, duration_ms=duration_ms, last_error=last_error, voice_probe=last_voice_probe
        )
        self.last_health_report = report
        log.warning(
            "Health check failed: state=%s duration_ms=%.3f reason=%s",
            report["state"], duration_ms, last_error or "timeout",
        )
        self._record_event("health_verified", **report)
        return False

    def _state_databases(self) -> set[Path]:
        """Only app-owned stores; a configured parent can contain unrelated user files."""
        from harness.integration_paths import locations
        from kernel.config import _find_config_file, load_config
        from memory.paths import get_config_dir
        from memory.proactive.runtime import default_root
        from voice.config import control_config, load

        voice_cfg_path = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "jarvis-voice" / "config.toml"
        try:
            voice = load()
            ctrl = control_config(voice)
        except Exception as error:
            raise RuntimeError(
                f"Failed to load voice config at {voice_cfg_path}: {self._redact_text(str(error))}. "
                f"Fix or restore {voice_cfg_path} before activating a release."
            ) from error

        kernel_cfg_env = os.environ.get("JARVIS_CONFIG")
        try:
            found_kernel_cfg = Path(kernel_cfg_env) if kernel_cfg_env else _find_config_file()
            kernel_cfg_path = found_kernel_cfg or (
                Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "jarvis" / "config.toml"
            )
            kernel_cfg = load_config()
        except Exception as error:
            kernel_cfg_path = Path(kernel_cfg_env) if kernel_cfg_env else (
                Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "jarvis" / "config.toml"
            )
            raise RuntimeError(
                f"Failed to load kernel config at {kernel_cfg_path}: {self._redact_text(str(error))}. "
                f"Fix or restore {kernel_cfg_path} before activating a release."
            ) from error

        state = Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local/state')
        tasks = Path(ctrl.tasks_root or state / 'omarchy-voice/tasks').expanduser()
        paths = {tasks / 'tasks.sqlite3', locations()['workers_root'] / 'delegations.sqlite3'}
        paths.update(state / 'jarvis' / name for name in (
            'admin-execution.sqlite3', 'budget.sqlite', 'device-calls.sqlite3', 'workflows.sqlite',
            'task-ui/events.sqlite', 'background/notices.sqlite3'))
        if not os.environ.get('XDG_STATE_HOME'):
            paths.add(Path.home() / '.local/share/jarvis/workflows.sqlite')
        for config in (voice, kernel_cfg):
            root = Path(config.memory.path or get_config_dir()).expanduser()
            paths.update(root / name for name in (
                'knowledge.db', 'sessions.db', 'continuous_memory.db', 'semantic_vectors.db',
                'jarvis_documents.db', 'pc/sessions.db', 'mobile/sessions.db',
                'pc/knowledge.db', 'mobile/knowledge.db'))
        proactive = default_root()
        paths.update(proactive / name for name in (
            'proactive.db', 'followups.db', 'control.db', 'events.db', 'activity.db'))
        if self.data_dir.is_dir():
            paths.update(p for p in self.data_dir.iterdir() if p.suffix in ('.db', '.sqlite', '.sqlite3'))
        return paths

    @staticmethod
    def _snapshot_sort_key(path: Path, db_name: str) -> tuple[int, int, int, str]:
        prefix = f"{db_name}.bak."
        suffix = path.name[len(prefix):] if path.name.startswith(prefix) else ""
        match = _BACKUP_SUFFIX_RE.match(suffix)
        if match:
            return (1, int(match.group(1)), int(match.group(2) or 0), path.name)
        try:
            mtime_ns = path.stat().st_mtime_ns
        except OSError:
            mtime_ns = 0
        return (0, mtime_ns, 0, path.name)

    def prune_snapshots(self, keep: int = DEFAULT_SNAPSHOT_KEEP) -> list[Path]:
        """Retain only the last 'keep' .bak.* snapshots per database."""
        if keep < 0:
            raise ValueError("keep must be >= 0")
        pruned: list[Path] = []
        for db in sorted(self._state_databases()):
            if not db.parent.is_dir():
                continue
            candidates = [
                p for p in db.parent.glob(f"{db.name}.bak.*")
                if not p.is_symlink() and p.is_file()
            ]
            candidates.sort(key=lambda p: self._snapshot_sort_key(p, db.name), reverse=True)
            for old_bak in candidates[keep:]:
                try:
                    old_bak.unlink()
                    pruned.append(old_bak)
                except OSError as error:
                    log.warning("Failed to prune snapshot %s: %s", old_bak, self._redact_text(str(error)))
        if pruned:
            self._record_event("snapshot_pruned", keep=keep, removed=[str(p) for p in pruned])
        return pruned

    def snapshot_state(self) -> list[Path]:
        """Create timestamped snapshots of persistent SQLite databases before activation."""
        backed_up: list[Path] = []
        for db in sorted(self._state_databases()):
            if not db.exists() and not db.is_symlink():
                continue
            temporary: Path | None = None
            bak_path: Path | None = None
            try:
                if db.is_symlink() or db.parent.is_symlink() or not db.is_file():
                    raise ValueError('Expected a regular database at the configured path')
                with tempfile.NamedTemporaryFile(prefix=f".{db.name}.backup.", suffix=".tmp",
                                                 dir=db.parent, delete=False) as temp:
                    temporary = Path(temp.name)
                source_uri = db.resolve().as_uri() + "?mode=ro"
                with closing(sqlite3.connect(source_uri, uri=True)) as source, closing(sqlite3.connect(temporary)) as backup:
                    source.backup(backup)
                    if backup.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
                        raise ValueError('Snapshot failed SQLite integrity check')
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
                log.warning("Failed to backup %s: %s", db, self._redact_text(str(e)))
                if bak_path is not None:
                    bak_path.unlink(missing_ok=True)
                self._record_event("snapshot_failed", database=str(db), error=str(e))
                raise RuntimeError(f"Failed to back up {db}; release activation stopped") from e
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
        if backed_up:
            self._record_event("snapshot_succeeded", count=len(backed_up))
        return backed_up

    def _set_link(self, link: Path, target: Path | None) -> None:
        """Replace a release pointer atomically and fsync its parent directory."""
        self._validate_pointer_path(link)
        if target is None:
            link.unlink(missing_ok=True)
            self._fsync_dir(link.parent)
            return
        temporary = link.with_name(link.name + ".tmp")
        temporary.unlink(missing_ok=True)
        try:
            temporary.symlink_to(target)
            temporary.replace(link)
        except OSError:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        self._fsync_dir(link.parent)

    def _switch_release(self, target: Path, timeout: float, *, expected_current: Path | None = None) -> dict[str, Any]:
        with self.release_lock():
            self.snapshot_state()
            return self._switch_release_locked(target, timeout, expected_current=expected_current)

    def _switch_release_locked(
        self,
        target: Path,
        timeout: float,
        *,
        expected_current: Path | None = None,
        mark_failed_on_error: bool = True,
    ) -> dict[str, Any]:
        if not target.is_dir() or not (target / "release.json").is_file():
            raise ValueError(f"Invalid release directory: {target}")
        self._validate_pointer_path(self.current_link)
        self._validate_pointer_path(self.previous_link)
        # Validate metadata before touching the active pointers.
        metadata = json.loads((target / "release.json").read_text(encoding="utf-8"))
        old_current = self._existing_pointer_target(self.current_link)
        old_previous = self._existing_pointer_target(self.previous_link)
        if expected_current is not None and old_current != Path(expected_current).resolve():
            raise RuntimeError('Active release changed; prepare again')
        self._services = ()
        self._record_event(
            "switch_started",
            target=target.name,
            previous=old_current.name if old_current else None,
            commit=metadata.get("commit", ""),
        )
        try:
            if old_current and old_current != target:
                self._set_link(self.previous_link, old_current)
            self._set_link(self.current_link, target)
            self._restart_services()
            if not self.verify_health(timeout=timeout):
                raise RuntimeError("Health probe failed for selected JARVIS services")
        except Exception as activation_error:
            # Restore BOTH pointers, including the earlier rollback target.
            restore_errors: list[str] = []
            for ptr, ptr_target in ((self.current_link, old_current), (self.previous_link, old_previous)):
                try:
                    self._set_link(ptr, ptr_target)
                except OSError as restore_err:
                    restore_errors.append(f"{ptr.name}: {self._redact_text(str(restore_err))}")
            if mark_failed_on_error and target != old_current:
                self._mark_release_failed(target, str(activation_error))
            if restore_errors:
                self._record_event(
                    "switch_failed", target=target.name, error=str(activation_error),
                    restore_errors=restore_errors, rolled_back=False,
                )
                raise RuntimeError(
                    f"Activation failed: {activation_error}; failed to restore pointers ({'; '.join(restore_errors)})"
                ) from activation_error
            if old_current is None:
                self._record_event("switch_failed", target=target.name, error=str(activation_error), rolled_back=False)
                raise RuntimeError(
                    f"Activation failed: {activation_error}; no previous active release to restore"
                ) from activation_error
            try:
                self._restart_services()
                if not self.verify_health(timeout=timeout):
                    raise RuntimeError("restored services failed health verification")
            except Exception as recovery_error:  # noqa: BLE001 - recovery must attempt rollback after any activation error.
                self._record_event(
                    "switch_failed", target=target.name, restored=old_current.name,
                    error=str(activation_error), recovery_error=str(recovery_error),
                )
                raise RuntimeError(
                    f"Activation failed: {activation_error}; release pointers restored, "
                    f"but recovery failed: {recovery_error}"
                ) from activation_error
            self._record_event(
                "switch_failed", target=target.name, rolled_back=True,
                restored=old_current.name, error=str(activation_error),
            )
            raise RuntimeError(
                f"Activation failed: {activation_error}; automatically rolled back to {old_current.name}"
            ) from activation_error
        try:
            self.prune_snapshots(keep=DEFAULT_SNAPSHOT_KEEP)
        except Exception as prune_error:  # noqa: BLE001 - never fail a verified switch on snapshot pruning.
            log.warning("Snapshot retention pruning failed after verified switch: %s",
                        self._redact_text(str(prune_error)))
        self._record_event(
            "switch_succeeded",
            target=target.name,
            previous=old_current.name if old_current else None,
            commit=metadata.get("commit", ""),
            health_state=self.last_health_report.get("state", "healthy"),
        )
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
            shutil.copytree(staged, candidate, symlinks=True,
                            ignore=shutil.ignore_patterns('.secrets', '.env', '.env.*'))
            for relative, digest in (expected_hashes or {}).items():
                path = candidate / relative
                if not path.resolve().is_relative_to(candidate) or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                    raise ValueError('Copied source changed: ' + relative)
            with self.release_lock():
                self._validate_pointer_path(self.current_link)
                current = self._existing_pointer_target(self.current_link)
                if current is None or current != Path(expected_current).resolve():
                    raise RuntimeError('Active release changed; prepare again')
                target = self.releases_dir / name
                if target.exists():
                    raise ValueError('Release already exists: ' + name)
                self.snapshot_state()
                candidate.rename(target)
                self._switch_release_locked(target, timeout, expected_current=expected_current, mark_failed_on_error=True)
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
        self._validate_pointer_path(self.current_link)
        self._validate_pointer_path(self.previous_link)
        current = self._existing_pointer_target(self.current_link)
        previous = self._existing_pointer_target(self.previous_link)
        if previous is not None and self._is_failed_release(previous):
            log.warning("Skipping failed release %s as rollback target", previous.name)
            previous = None
        if previous is None or previous == current:
            previous = next(
                (Path(r["path"]) for r in self.list_releases()
                 if not r.get("is_current")
                 and not r.get("failed")
                 and Path(r["path"]).is_dir()
                 and not self._is_failed_release(Path(r["path"]))),
                None,
            )
        if previous is None:
            self._record_event("rollback_failed", error="No previous healthy release found for rollback")
            raise RuntimeError("No previous release found for rollback")
        self.snapshot_state()
        try:
            meta = self._switch_release_locked(previous, timeout, mark_failed_on_error=False)
        except Exception as error:
            self._record_event("rollback_failed", target=previous.name, error=str(error))
            raise
        self._record_event(
            "rollback_succeeded",
            target=previous.name,
            commit=meta.get("commit", ""),
            health_state=self.last_health_report.get("state", "healthy"),
        )
        return meta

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
