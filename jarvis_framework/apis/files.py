"""
Files API bindings - fd/ripgrep/plocate/trash, xdg-user-dirs.
"""

from __future__ import annotations
import asyncio
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class FileInfo:
    path: Path
    name: str
    size: int
    is_dir: bool
    is_symlink: bool
    modified: float
    permissions: str


@dataclass
class SearchResult:
    path: Path
    lines: list[tuple[int, str]]  # (line_number, content)
    match_count: int


class FileManager:
    """File operations with modern CLI tools."""

    def __init__(self, home: Path | None = None):
        self.home = home or Path.home()

    # --- Basic operations ---
    async def list_dir(self, path: Path | str, hidden: bool = False) -> list[FileInfo]:
        path = Path(path).expanduser().resolve()
        result = []
        for entry in path.iterdir():
            if not hidden and entry.name.startswith("."):
                continue
            stat = entry.stat()
            result.append(
                FileInfo(
                    path=entry,
                    name=entry.name,
                    size=stat.st_size,
                    is_dir=entry.is_dir(),
                    is_symlink=entry.is_symlink(),
                    modified=stat.st_mtime,
                    permissions=oct(stat.st_mode)[-3:],
                )
            )
        return result

    async def read_file(self, path: Path | str, encoding: str = "utf-8") -> str:
        path = Path(path).expanduser().resolve()
        return path.read_text(encoding=encoding)

    async def write_file(self, path: Path | str, content: str, encoding: str = "utf-8") -> str:
        path = Path(path).expanduser().resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding=encoding)
        return "ok"

    async def delete(self, path: Path | str, trash: bool = True) -> str:
        path = Path(path).expanduser().resolve()
        if trash:
            return await self.trash(path)
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
        return "deleted"

    async def copy(self, src: Path | str, dst: Path | str) -> str:
        src = Path(src).expanduser().resolve()
        dst = Path(dst).expanduser().resolve()
        if src.is_dir():
            shutil.copytree(src, dst)
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        return "copied"

    async def move(self, src: Path | str, dst: Path | str) -> str:
        src = Path(src).expanduser().resolve()
        dst = Path(dst).expanduser().resolve()
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        return "moved"

    async def mkdir(self, path: Path | str, parents: bool = True) -> str:
        Path(path).expanduser().resolve().mkdir(parents=parents, exist_ok=True)
        return "created"

    # --- Search ---
    async def find(
        self,
        pattern: str,
        path: Path | str = ".",
        type_: str | None = None,  # f, d, l
        max_depth: int | None = None,
    ) -> list[Path]:
        """Find files using fd."""
        args = ["fd", pattern]
        if type_:
            args.extend(["-t", type_])
        if max_depth:
            args.extend(["-d", str(max_depth)])
        args.append(str(Path(path).expanduser().resolve()))

        proc = await asyncio.create_subprocess_exec(
            *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        stdout, _ = await proc.communicate()
        return [Path(line) for line in stdout.decode().strip().splitlines() if line]

    async def grep(
        self,
        pattern: str,
        path: Path | str = ".",
        fixed_strings: bool = False,
        ignore_case: bool = False,
        context: int = 0,
    ) -> list[SearchResult]:
        """Search file contents using ripgrep."""
        args = ["rg", "--json", "--line-number"]
        if fixed_strings:
            args.append("-F")
        if ignore_case:
            args.append("-i")
        if context:
            args.extend(["-C", str(context)])
        args.extend([pattern, str(Path(path).expanduser().resolve())])

        proc = await asyncio.create_subprocess_exec(
            *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        stdout, _ = await proc.communicate()

        results: dict[Path, SearchResult] = {}
        import json
        for line in stdout.decode().strip().splitlines():
            if not line:
                continue
            data = json.loads(line)
            if data["type"] == "match":
                path = Path(data["data"]["path"]["text"])
                line_num = data["data"]["line_number"]
                content = data["data"]["lines"]["text"]
                if path not in results:
                    results[path] = SearchResult(path=path, lines=[], match_count=0)
                results[path].lines.append((line_num, content))
                results[path].match_count += 1

        return list(results.values())

    async def locate(self, pattern: str) -> list[Path]:
        """Quick locate using plocate."""
        proc = await asyncio.create_subprocess_exec(
            "plocate", pattern, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        stdout, _ = await proc.communicate()
        return [Path(line) for line in stdout.decode().strip().splitlines() if line]

    # --- Trash ---
    async def trash(self, path: Path | str) -> str:
        path = Path(path).expanduser().resolve()
        proc = await asyncio.create_subprocess_exec(
            "trash-put", str(path), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        await proc.communicate()
        return "trashed"

    async def list_trash(self) -> list[dict]:
        proc = await asyncio.create_subprocess_exec(
            "trash-list", "--json", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        stdout, _ = await proc.communicate()
        import json
        try:
            return json.loads(stdout.decode())
        except json.JSONDecodeError:
            return []

    async def restore_trash(self, path: Path | str) -> str:
        proc = await asyncio.create_subprocess_exec(
            "trash-restore", str(path), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        await proc.communicate()
        return "restored"

    async def empty_trash(self) -> str:
        proc = await asyncio.create_subprocess_exec(
            "trash-empty", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        await proc.communicate()
        return "emptied"

    # --- XDG dirs ---
    def get_xdg_dirs(self) -> dict[str, Path]:
        """Get XDG user directories."""
        dirs = {}
        xdg_config = self.home / ".config" / "user-dirs.dirs"
        if xdg_config.exists():
            for line in xdg_config.read_text().splitlines():
                if "=" in line and not line.startswith("#"):
                    key, val = line.split("=", 1)
                    key = key.replace("XDG_", "").replace("_DIR", "").lower()
                    val = val.strip('"').replace("$HOME", str(self.home))
                    dirs[key] = Path(val).expanduser().resolve()
        return dirs

    def get_xdg_dir(self, name: str) -> Path:
        """Get specific XDG dir: desktop, documents, downloads, music, pictures, videos, templates, public."""
        dirs = self.get_xdg_dirs()
        return dirs.get(name.lower(), self.home / name.capitalize())

    # --- Mounts ---
    async def list_mounts(self) -> list[dict]:
        proc = await asyncio.create_subprocess_exec(
            "findmnt", "--json", "--bytes", "--output", "TARGET,SOURCE,FSTYPE,SIZE,USED,AVAIL,USE%",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        stdout, _ = await proc.communicate()
        import json
        try:
            data = json.loads(stdout.decode())
            return data.get("filesystems", [])
        except json.JSONDecodeError:
            return []

    async def mount(self, device: str, mountpoint: str, fstype: str | None = None) -> str:
        args = ["mount"]
        if fstype:
            args.extend(["-t", fstype])
        args.extend([device, mountpoint])
        proc = await asyncio.create_subprocess_exec(
            "sudo", *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        _, stderr = await proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError(stderr.decode().strip())
        return "mounted"

    async def unmount(self, mountpoint: str) -> str:
        proc = await asyncio.create_subprocess_exec(
            "sudo", "umount", mountpoint, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        _, stderr = await proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError(stderr.decode().strip())
        return "unmounted"


file_manager = FileManager()