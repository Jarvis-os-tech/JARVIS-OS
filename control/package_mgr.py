"""Package management for JARVIS voice and CLI control.

Provides package search, inspection, installation, and removal with standing
grant checks, protected-package enforcement, and SUDO_ASKPASS integration.

Per project invariants:
- No runtime-elevated grants — standing grants are read from user config only
- Protected core OS packages are always blocked from removal
- Fail closed — missing grants or invalid package names block with explanation
"""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path
from typing import Any

from control.security import validate_package_removal

# Standing grant names (configured once in grants.json or JARVIS_GRANTS, checked at runtime)
GRANT_INSTALL = "manage_packages_install"
GRANT_REMOVE = "manage_packages_remove"

# Allowlist (optional — empty dict means all non-protected packages allowed)
ALLOWLIST_INSTALL: dict[str, bool] = {}
ALLOWLIST_REMOVE: dict[str, bool] = {}

_PKG_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9+._-]{0,127}$", re.IGNORECASE)


def _grant_files() -> list[Path]:
    config_home = os.environ.get("XDG_CONFIG_HOME")
    base = Path(config_home) if config_home and os.path.isabs(config_home) else Path.home() / ".config"
    return [
        base / "jarvis-voice" / "grants.json",
        base / "omarchy-voice" / "grants.json",
    ]


def get_grants() -> set[str]:
    """Return configured standing grants from private user config and JARVIS_GRANTS."""
    grants: set[str] = set()
    env_grants = os.environ.get("JARVIS_GRANTS", "").strip()
    if env_grants:
        grants.update(g.strip() for g in re.split(r"[\s,]+", env_grants) if g.strip())

    uid = os.getuid()
    for path in _grant_files():
        try:
            if not path.exists() or path.is_symlink():
                continue
            st = path.stat()
            if not stat.S_ISREG(st.st_mode) or st.st_uid != uid or (st.st_mode & 0o077) != 0:
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, ValueError):
            continue
        if isinstance(data, list):
            grants.update(str(item).strip() for item in data if isinstance(item, str) and item.strip())
        elif isinstance(data, dict):
            raw = data.get("grants")
            if isinstance(raw, list):
                grants.update(str(item).strip() for item in raw if isinstance(item, str) and item.strip())
            elif isinstance(raw, dict):
                grants.update(str(k).strip() for k, v in raw.items() if v is True and str(k).strip())
            else:
                grants.update(str(k).strip() for k, v in data.items() if v is True and str(k).strip())
    return grants


def has_install_grant() -> bool:
    """Check if standing grant for package installation exists."""
    return GRANT_INSTALL in get_grants()


def has_remove_grant() -> bool:
    """Check if standing grant for package removal exists."""
    return GRANT_REMOVE in get_grants()


def check_allowlist(pkg: str, allowlist: dict[str, bool]) -> bool:
    """Check if package is in the allowlist (empty allowlist allows all)."""
    if not allowlist:
        return True
    return allowlist.get(pkg, False) is True


def _validate_pkg_name(pkg: str) -> str | None:
    if not isinstance(pkg, str) or not pkg.strip():
        return "Package name is required"
    clean = pkg.strip()
    if clean.startswith("-") or not _PKG_NAME_RE.fullmatch(clean):
        return f"Invalid package name: {clean!r}"
    return None


def prompt_install_permission(pkg: str) -> bool:
    """Check whether installation permission is granted via standing grant."""
    return has_install_grant()


def prompt_remove_permission(pkg: str) -> bool:
    """Check whether removal permission is granted via standing grant."""
    return has_remove_grant()


def grant_status() -> dict[str, Any]:
    """Report current standing grants without modifying policy."""
    grants = sorted(get_grants())
    return {
        "grants": grants,
        "install_granted": GRANT_INSTALL in grants,
        "remove_granted": GRANT_REMOVE in grants,
        "grant_files": [str(p) for p in _grant_files()],
    }


def search_packages(query: str, limit: int = 20) -> dict[str, Any]:
    """Search Arch/AUR packages via pacman -Ss (read-only)."""
    err = _validate_pkg_name(query) if query and query.startswith("-") else None
    if err or not isinstance(query, str) or not query.strip():
        return {"ok": False, "success": False, "message": err or "Search query is required", "results": []}
    q = query.strip()
    if not re.fullmatch(r"[A-Za-z0-9+._-]{1,128}", q):
        return {"ok": False, "success": False, "message": f"Invalid search query: {q!r}", "results": []}
    pacman = shutil.which("pacman")
    if not pacman:
        return {"ok": False, "success": False, "message": "pacman is not installed", "results": []}
    proc = subprocess.run([pacman, "-Ss", q], capture_output=True, text=True, timeout=15, check=False)
    if proc.returncode != 0 and not proc.stdout.strip():
        return {"ok": True, "success": True, "message": f"No packages found matching '{q}'.", "results": []}
    lines = proc.stdout.splitlines()
    results = []
    for i in range(0, len(lines), 2):
        header = lines[i].strip()
        desc = lines[i + 1].strip() if i + 1 < len(lines) else ""
        if header:
            results.append({"entry": header, "description": desc})
        if len(results) >= max(1, min(int(limit), 50)):
            break
    return {
        "ok": True,
        "success": True,
        "query": q,
        "count": len(results),
        "results": results,
        "output": proc.stdout.strip()[:4000],
    }


def package_info(pkg: str) -> dict[str, Any]:
    """Inspect a package via pacman -Qi (installed) or pacman -Si (repo)."""
    if err := _validate_pkg_name(pkg):
        return {"ok": False, "success": False, "message": err}
    clean = pkg.strip()
    pacman = shutil.which("pacman")
    if not pacman:
        return {"ok": False, "success": False, "message": "pacman is not installed"}
    installed = subprocess.run([pacman, "-Qi", clean], capture_output=True, text=True, timeout=10, check=False)
    if installed.returncode == 0:
        return {"ok": True, "success": True, "installed": True, "package": clean, "output": installed.stdout.strip()}
    repo = subprocess.run([pacman, "-Si", clean], capture_output=True, text=True, timeout=10, check=False)
    if repo.returncode == 0:
        return {"ok": True, "success": True, "installed": False, "package": clean, "output": repo.stdout.strip()}
    return {"ok": False, "success": False, "installed": False, "package": clean, "message": f"Package '{clean}' not found"}


def list_installed_packages(query: str = "", limit: int = 50) -> dict[str, Any]:
    """List installed pacman packages with optional substring filter."""
    pacman = shutil.which("pacman")
    if not pacman:
        return {"ok": False, "success": False, "message": "pacman is not installed", "packages": []}
    proc = subprocess.run([pacman, "-Q"], capture_output=True, text=True, timeout=10, check=False)
    if proc.returncode != 0:
        return {"ok": False, "success": False, "message": proc.stderr.strip() or "pacman -Q failed", "packages": []}
    q = (query or "").strip().casefold()
    pkgs = []
    for line in proc.stdout.splitlines():
        parts = line.split(None, 1)
        if len(parts) == 2 and (not q or q in parts[0].casefold()):
            pkgs.append({"name": parts[0], "version": parts[1]})
    capped = max(1, min(int(limit), 200))
    return {
        "ok": True,
        "success": True,
        "total_matching": len(pkgs),
        "packages": pkgs[:capped],
    }


def install_package(pkg: str, *, reason: str = "") -> dict[str, Any]:
    """Install a package with standing grant and allowlist checks via privileged askpass flow."""
    if err := _validate_pkg_name(pkg):
        return {"ok": False, "success": False, "message": err}
    clean = pkg.strip()
    if not has_install_grant():
        return {
            "ok": False,
            "success": False,
            "message": (
                f"Package installation not granted (missing standing grant: {GRANT_INSTALL}). "
                "Add it to ~/.config/jarvis-voice/grants.json or use manage_packages with confirmation."
            ),
        }
    if not check_allowlist(clean, ALLOWLIST_INSTALL):
        return {"ok": False, "success": False, "message": f"Package {clean} not in allowlist for installation"}

    from control.privileged import execute_manage_packages
    res = execute_manage_packages(
        "install",
        [clean],
        reason=reason or f"I need administrator access to install {clean}.",
    )
    return {"ok": bool(res.get("ok")), "success": bool(res.get("ok")), "message": res.get("output", ""), "code": res.get("code", 1)}


def remove_package(pkg: str, *, reason: str = "") -> dict[str, Any]:
    """Remove a package with standing grant, protected-package check, and Btrfs pre-snapshot."""
    if err := _validate_pkg_name(pkg):
        return {"ok": False, "success": False, "message": err}
    clean = pkg.strip()
    if prot_err := validate_package_removal([clean]):
        return {"ok": False, "success": False, "message": prot_err}
    if not has_remove_grant():
        return {
            "ok": False,
            "success": False,
            "message": (
                f"Package removal not granted (missing standing grant: {GRANT_REMOVE}). "
                "Add it to ~/.config/jarvis-voice/grants.json or use manage_packages with confirmation."
            ),
        }
    if not check_allowlist(clean, ALLOWLIST_REMOVE):
        return {"ok": False, "success": False, "message": f"Package {clean} not in allowlist for removal"}

    from control.privileged import execute_manage_packages
    res = execute_manage_packages(
        "remove",
        [clean],
        reason=reason or f"I need administrator access to remove {clean}.",
    )
    return {"ok": bool(res.get("ok")), "success": bool(res.get("ok")), "message": res.get("output", ""), "code": res.get("code", 1)}


def handle_install_voice(package_name: str) -> dict[str, Any]:
    """Voice command handler for installing a package."""
    return install_package(package_name)


def handle_remove_voice(package_name: str) -> dict[str, Any]:
    """Voice command handler for removing a package."""
    return remove_package(package_name)
