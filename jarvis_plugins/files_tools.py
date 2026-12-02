"""
File management tools - fd, ripgrep, plocate, trash, xdg-dirs.
"""

from pathlib import Path
from jarvis_framework.base import tool
from jarvis_framework.apis import files


@tool(
    name="files.list",
    description="List directory contents",
    capabilities=frozenset({"files"}),
)
async def list_dir(path: str = ".", hidden: bool = False) -> list[dict]:
    items = await files.file_manager.list_dir(path, hidden)
    return [
        {
            "name": f.name,
            "path": str(f.path),
            "size": f.size,
            "is_dir": f.is_dir,
            "is_symlink": f.is_symlink,
            "modified": f.modified,
            "permissions": f.permissions,
        }
        for f in items
    ]


@tool(
    name="files.read",
    description="Read file contents",
    capabilities=frozenset({"files"}),
)
async def read_file(path: str, encoding: str = "utf-8") -> str:
    return await files.file_manager.read_file(path, encoding)


@tool(
    name="files.write",
    description="Write file contents",
    capabilities=frozenset({"files"}),
)
async def write_file(path: str, content: str, encoding: str = "utf-8") -> str:
    return await files.file_manager.write_file(path, content, encoding)


@tool(
    name="files.delete",
    description="Delete file or directory (trash by default)",
    capabilities=frozenset({"files"}),
)
async def delete(path: str, trash: bool = True) -> str:
    return await files.file_manager.delete(path, trash)


@tool(
    name="files.copy",
    description="Copy file or directory",
    capabilities=frozenset({"files"}),
)
async def copy(src: str, dst: str) -> str:
    return await files.file_manager.copy(src, dst)


@tool(
    name="files.move",
    description="Move/rename file or directory",
    capabilities=frozenset({"files"}),
)
async def move(src: str, dst: str) -> str:
    return await files.file_manager.move(src, dst)


@tool(
    name="files.find",
    description="Find files by pattern (fd)",
    capabilities=frozenset({"files"}),
)
async def find(pattern: str, path: str = ".", type: str | None = None, max_depth: int | None = None) -> list[str]:
    results = await files.file_manager.find(pattern, path, type, max_depth)
    return [str(p) for p in results]


@tool(
    name="files.grep",
    description="Search file contents (ripgrep)",
    capabilities=frozenset({"files"}),
)
async def grep(pattern: str, path: str = ".", fixed: bool = False, ignore_case: bool = False, context: int = 0) -> list[dict]:
    results = await files.file_manager.grep(pattern, path, fixed, ignore_case, context)
    return [
        {
            "path": str(r.path),
            "lines": r.lines,
            "match_count": r.match_count,
        }
        for r in results
    ]


@tool(
    name="files.locate",
    description="Quick locate files (plocate)",
    capabilities=frozenset({"files"}),
)
async def locate(pattern: str) -> list[str]:
    results = await files.file_manager.locate(pattern)
    return [str(p) for p in results]


@tool(
    name="files.trash_list",
    description="List trashed files",
    capabilities=frozenset({"files"}),
)
async def trash_list() -> list[dict]:
    return await files.file_manager.list_trash()


@tool(
    name="files.trash_restore",
    description="Restore file from trash",
    capabilities=frozenset({"files"}),
)
async def trash_restore(path: str) -> str:
    return await files.file_manager.restore_trash(path)


@tool(
    name="files.trash_empty",
    description="Empty trash",
    capabilities=frozenset({"files"}),
)
async def trash_empty() -> str:
    return await files.file_manager.empty_trash()


@tool(
    name="files.xdg_dirs",
    description="Get XDG user directories",
    capabilities=frozenset({"files"}),
)
async def xdg_dirs() -> dict[str, str]:
    dirs = files.file_manager.get_xdg_dirs()
    return {k: str(v) for k, v in dirs.items()}


@tool(
    name="files.mounts",
    description="List mounted filesystems",
    capabilities=frozenset({"files"}),
)
async def list_mounts() -> list[dict]:
    return await files.file_manager.list_mounts()


@tool(
    name="files.mount",
    description="Mount device (requires sudo)",
    capabilities=frozenset({"files"}),
)
async def mount(device: str, mountpoint: str, fstype: str | None = None) -> str:
    return await files.file_manager.mount(device, mountpoint, fstype)


@tool(
    name="files.unmount",
    description="Unmount filesystem (requires sudo)",
    capabilities=frozenset({"files"}),
)
async def unmount(mountpoint: str) -> str:
    return await files.file_manager.unmount(mountpoint)