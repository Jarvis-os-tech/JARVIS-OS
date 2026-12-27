"""Non-interactive AppImage inspection, extraction, and desktop entry integration.

Works cleanly from background daemons, voice sessions, or CLI without requiring
FUSE or an interactive terminal. Confines extracted targets inside `$HOME`.
"""
from __future__ import annotations

import configparser
import os
import re
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path
from typing import Any


class AppImageError(ValueError):
    """Raised when an AppImage path or extraction operation is invalid."""


def _safe_slug(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", name.strip()).strip("-._")
    return slug or "appimage-app"


def _resolve_appimage(appimage_path: str | Path) -> Path:
    if not isinstance(appimage_path, (str, Path)) or not str(appimage_path).strip():
        raise AppImageError("appimage_path is required")
    path = Path(str(appimage_path).strip()).expanduser()
    if not path.is_absolute():
        path = (Path.cwd() / path).resolve()
    else:
        path = path.resolve()
    if not path.exists() or not path.is_file():
        raise AppImageError(f"AppImage file not found: {path}")
    if path.stat().st_size < 1024:
        raise AppImageError(f"File is too small to be a valid AppImage: {path}")
    with path.open("rb") as fh:
        magic = fh.read(16)
    if not magic.startswith(b"\x7fELF"):
        raise AppImageError(f"File is not a valid ELF/AppImage binary: {path}")
    return path


def _resolve_target_dir(app_name: str, target_dir: str | Path | None) -> Path:
    home = Path.home().resolve()
    if target_dir and str(target_dir).strip():
        dest = Path(str(target_dir).strip()).expanduser()
        if not dest.is_absolute():
            dest = (home / dest).resolve()
        else:
            dest = dest.resolve()
    else:
        dest = (home / "Applications" / _safe_slug(app_name)).resolve()
    if not dest.is_relative_to(home) or dest == home:
        raise AppImageError(f"target_dir must be a subdirectory inside {home}: {dest}")
    return dest


def _extract_to_temp(appimage: Path, tmp_dir: Path) -> Path:
    """Run `--appimage-extract` in a private temp directory without a TTY."""
    runner = appimage
    st = appimage.stat()
    if not (st.st_mode & stat.S_IXUSR):
        # Copy to temp dir if user file isn't executable so we don't fail on permissions
        runner = tmp_dir / appimage.name
        shutil.copy2(appimage, runner)
        os.chmod(runner, 0o700)

    env = dict(os.environ)
    env["APPIMAGE_EXTRACT_AND_RUN"] = "0"
    env.pop("DISPLAY", None)
    try:
        proc = subprocess.run(
            [str(runner), "--appimage-extract"],
            cwd=str(tmp_dir),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=90,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise AppImageError(f"AppImage extraction timed out: {appimage.name}") from exc
    except OSError as exc:
        raise AppImageError(f"Failed to invoke AppImage extractor: {exc}") from exc

    extracted = tmp_dir / "squashfs-root"
    if proc.returncode != 0 or not extracted.is_dir():
        detail = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
        raise AppImageError(f"Could not extract {appimage.name}: {detail[:300]}")
    return extracted


def _parse_desktop_metadata(root: Path, fallback_name: str) -> dict[str, Any]:
    desktop_files = sorted(p for p in root.glob("*.desktop") if p.is_file() and not p.is_symlink())
    if not desktop_files:
        desktop_files = sorted(
            p for p in root.glob("usr/share/applications/*.desktop")
            if p.is_file() and not p.is_symlink()
        )
    meta: dict[str, Any] = {
        "name": fallback_name,
        "version": "",
        "exec": "AppRun",
        "comment": "",
        "categories": "",
        "icon_name": "",
        "desktop_source": None,
    }
    if not desktop_files:
        return meta

    chosen = desktop_files[0]
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(chosen, encoding="utf-8")
        sec = parser["Desktop Entry"]
        meta["name"] = sec.get("Name", fallback_name).strip() or fallback_name
        meta["version"] = sec.get("X-AppImage-Version", sec.get("Version", "")).strip()
        meta["exec"] = sec.get("Exec", "AppRun").strip()
        meta["comment"] = sec.get("Comment", "").strip()
        meta["categories"] = sec.get("Categories", "").strip()
        meta["icon_name"] = sec.get("Icon", "").strip()
        meta["desktop_source"] = str(chosen)
    except (configparser.Error, KeyError, OSError):
        pass
    return meta


def _find_icon(root: Path, icon_name: str) -> Path | None:
    dir_icon = root / ".DirIcon"
    if dir_icon.exists() and not dir_icon.is_symlink() and dir_icon.is_file():
        return dir_icon
    if icon_name:
        for ext in (".png", ".svg", ".xpm", ""):
            candidate = root / f"{icon_name}{ext}"
            if candidate.is_file() and not candidate.is_symlink():
                return candidate
        for candidate in root.glob(f"usr/share/icons/**/*{icon_name}*"):
            if candidate.is_file() and candidate.suffix.lower() in {".png", ".svg"} and not candidate.is_symlink():
                return candidate
    for candidate in root.glob("*.png"):
        if candidate.is_file() and not candidate.is_symlink():
            return candidate
    for candidate in root.glob("*.svg"):
        if candidate.is_file() and not candidate.is_symlink():
            return candidate
    return None


def appimage_info(appimage_path: str | Path) -> dict[str, Any]:
    """Inspect an AppImage's embedded metadata safely in a temporary directory."""
    try:
        appimage = _resolve_appimage(appimage_path)
    except AppImageError as exc:
        return {"ok": False, "status": "error", "message": str(exc)}

    fallback = re.sub(r"[-_.]\d[\d.]*.*$", "", appimage.stem) or appimage.stem
    st = appimage.stat()
    try:
        with tempfile.TemporaryDirectory(prefix="jarvis-appimage-info-") as tmp:
            extracted = _extract_to_temp(appimage, Path(tmp))
            meta = _parse_desktop_metadata(extracted, fallback)
            apprun = extracted / "AppRun"
            icon = _find_icon(extracted, meta["icon_name"])
            return {
                "ok": True,
                "status": "success",
                "path": str(appimage),
                "size_bytes": st.st_size,
                "executable": bool(st.st_mode & stat.S_IXUSR),
                "name": meta["name"],
                "version": meta["version"] or "unknown",
                "exec": meta["exec"],
                "comment": meta["comment"],
                "categories": meta["categories"],
                "has_apprun": apprun.exists(),
                "has_icon": icon is not None,
            }
    except AppImageError as exc:
        return {"ok": False, "status": "error", "path": str(appimage), "message": str(exc)}


def appimage_extract(
    appimage_path: str | Path,
    target_dir: str | Path | None = None,
    create_desktop_entry: bool = True,
) -> dict[str, Any]:
    """Extract an AppImage non-interactively and optionally create AppRun + .desktop entry."""
    try:
        appimage = _resolve_appimage(appimage_path)
        fallback = re.sub(r"[-_.]\d[\d.]*.*$", "", appimage.stem) or appimage.stem
        with tempfile.TemporaryDirectory(prefix="jarvis-appimage-extract-") as tmp:
            extracted = _extract_to_temp(appimage, Path(tmp))
            meta = _parse_desktop_metadata(extracted, fallback)
            slug = _safe_slug(meta["name"])
            dest = _resolve_target_dir(meta["name"], target_dir)

            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists():
                if dest.is_symlink():
                    raise AppImageError(f"Refusing to overwrite symlink directory: {dest}")
                # Only replace if it looks like a previously extracted AppImage dir or empty dir
                if any(dest.iterdir()) and not ((dest / "AppRun").exists() or (dest / f"{slug}.AppRun").exists()):
                    raise AppImageError(f"Target directory is non-empty and not an extracted AppImage: {dest}")
                shutil.rmtree(dest)

            shutil.move(str(extracted), str(dest))

        apprun = dest / "AppRun"
        if apprun.exists():
            os.chmod(apprun, apprun.stat().st_mode | 0o755)
        extra_flags = [
            tok for tok in meta.get("exec", "").split()[1:]
            if tok.startswith("--") and re.fullmatch(r"--[A-Za-z0-9_=-]{1,64}", tok)
        ]
        flag_str = (" " + " ".join(extra_flags)) if extra_flags else ""
        wrapper = dest / f"{slug}.AppRun"
        wrapper.write_text(
            f"#!/usr/bin/env bash\nHERE=\"$(cd \"$(dirname \"${{BASH_SOURCE[0]}}\")\" && pwd)\"\nexec \"$HERE/AppRun\"{flag_str} \"$@\"\n",
            encoding="utf-8",
        )
        os.chmod(wrapper, 0o755)

        icon_path = _find_icon(dest, meta["icon_name"])
        desktop_files_written: list[str] = []
        if create_desktop_entry:
            desktop_content = "\n".join([
                "[Desktop Entry]",
                "Type=Application",
                f"Name={meta['name']}",
                f"Comment={meta['comment'] or meta['name'] + ' (AppImage)'}",
                f"Exec={wrapper} %U",
                f"Path={dest}",
                f"Icon={icon_path}" if icon_path else "Icon=application-x-executable",
                f"Categories={meta['categories'] or 'Utility;'}",
                "Terminal=false",
                "StartupNotify=true",
                "",
            ])
            local_desktop = dest / f"{slug}.desktop"
            local_desktop.write_text(desktop_content, encoding="utf-8")
            os.chmod(local_desktop, 0o755)
            desktop_files_written.append(str(local_desktop))

            xdg_apps = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "applications"
            xdg_apps.mkdir(parents=True, exist_ok=True)
            menu_desktop = xdg_apps / f"appimage-{slug}.desktop"
            menu_desktop.write_text(desktop_content, encoding="utf-8")
            os.chmod(menu_desktop, 0o644)
            desktop_files_written.append(str(menu_desktop))

            if shutil.which("update-desktop-database"):
                subprocess.run(
                    ["update-desktop-database", str(xdg_apps)],
                    capture_output=True, timeout=10, check=False,
                )

        return {
            "ok": True,
            "status": "success",
            "name": meta["name"],
            "version": meta["version"] or "unknown",
            "source_appimage": str(appimage),
            "target_dir": str(dest),
            "apprun": str(wrapper),
            "desktop_entries": desktop_files_written,
            "icon": str(icon_path) if icon_path else None,
            "message": f"Extracted {meta['name']} to {dest} with launcher {wrapper}",
        }
    except (AppImageError, OSError, shutil.Error) as exc:
        return {"ok": False, "status": "error", "message": str(exc)}
