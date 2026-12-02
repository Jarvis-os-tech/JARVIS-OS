"""
Package management tools - pacman, paru/yay.
"""

from jarvis_framework.base import tool
from jarvis_framework.apis import packages


@tool(
    name="packages.installed",
    description="List all installed packages",
    capabilities=frozenset({"packages"}),
)
async def list_installed(explicit: bool = False) -> list[dict]:
    pkgs = await packages.package_manager.list_installed(explicit)
    return [
        {
            "name": p.name,
            "version": p.version,
            "repository": p.repository,
        }
        for p in pkgs
    ]


@tool(
    name="packages.explicit",
    description="List explicitly installed packages",
    capabilities=frozenset({"packages"}),
)
async def list_explicit() -> list[dict]:
    pkgs = await packages.package_manager.list_explicit()
    return [
        {
            "name": p.name,
            "version": p.version,
            "repository": p.repository,
        }
        for p in pkgs
    ]


@tool(
    name="packages.search",
    description="Search official repositories",
    capabilities=frozenset({"packages"}),
)
async def search(query: str) -> list[dict]:
    pkgs = await packages.package_manager.search(query, aur=False)
    return [
        {
            "name": p.name,
            "version": p.version,
            "description": p.description,
            "repository": p.repository,
        }
        for p in pkgs
    ]


@tool(
    name="packages.search_aur",
    description="Search AUR",
    capabilities=frozenset({"packages"}),
)
async def search_aur(query: str) -> list[dict]:
    pkgs = await packages.package_manager.search(query, aur=True)
    return [
        {
            "name": p.name,
            "version": p.version,
            "description": p.description,
            "repository": p.repository,
        }
        for p in pkgs
    ]


@tool(
    name="packages.info",
    description="Get package details",
    capabilities=frozenset({"packages"}),
)
async def info(name: str, aur: bool = False) -> dict | None:
    pkg = await packages.package_manager.info(name, aur)
    if not pkg:
        return None
    return {
        "name": pkg.name,
        "version": pkg.version,
        "description": pkg.description,
        "installed": pkg.installed,
        "repository": pkg.repository,
        "size": pkg.size,
        "groups": pkg.groups,
        "depends": pkg.depends,
        "optdepends": pkg.optdepends,
    }


@tool(
    name="packages.files",
    description="List files owned by package",
    capabilities=frozenset({"packages"}),
)
async def list_files(name: str) -> list[str]:
    return await packages.package_manager.files(name)


@tool(
    name="packages.install",
    description="Install packages from official repos",
    capabilities=frozenset({"packages"}),
)
async def install(*names: str, no_confirm: bool = True) -> str:
    return await packages.package_manager.install(*names, aur=False, no_confirm=no_confirm)


@tool(
    name="packages.install_aur",
    description="Install packages from AUR",
    capabilities=frozenset({"packages"}),
)
async def install_aur(*names: str, no_confirm: bool = True) -> str:
    return await packages.package_manager.install(*names, aur=True, no_confirm=no_confirm)


@tool(
    name="packages.remove",
    description="Remove packages",
    capabilities=frozenset({"packages"}),
)
async def remove(*names: str, recursive: bool = True, no_confirm: bool = True) -> str:
    return await packages.package_manager.remove(*names, recursive=recursive, no_confirm=no_confirm)


@tool(
    name="packages.orphans",
    description="Remove orphaned packages",
    capabilities=frozenset({"packages"}),
)
async def remove_orphans(no_confirm: bool = True) -> str:
    return await packages.package_manager.remove_orphans(no_confirm)


@tool(
    name="packages.updates",
    description="Check for updates in official repos",
    capabilities=frozenset({"packages"}),
)
async def check_updates() -> list[dict]:
    updates = await packages.package_manager.check_updates(aur=False)
    return [
        {
            "name": u.name,
            "old_version": u.old_version,
            "new_version": u.new_version,
        }
        for u in updates
    ]


@tool(
    name="packages.updates_aur",
    description="Check for AUR updates",
    capabilities=frozenset({"packages"}),
)
async def check_updates_aur() -> list[dict]:
    updates = await packages.package_manager.check_updates(aur=True)
    return [
        {
            "name": u.name,
            "old_version": u.old_version,
            "new_version": u.new_version,
        }
        for u in updates
    ]


@tool(
    name="packages.upgrade",
    description="Full system upgrade (official repos)",
    capabilities=frozenset({"packages"}),
)
async def upgrade(no_confirm: bool = True) -> str:
    return await packages.package_manager.upgrade(aur=False, no_confirm=no_confirm)


@tool(
    name="packages.upgrade_aur",
    description="Full system upgrade (including AUR)",
    capabilities=frozenset({"packages"}),
)
async def upgrade_aur(no_confirm: bool = True) -> str:
    return await packages.package_manager.upgrade(aur=True, no_confirm=no_confirm)


@tool(
    name="packages.clean_cache",
    description="Clean pacman cache (keep N versions)",
    capabilities=frozenset({"packages"}),
)
async def clean_cache(keep: int = 3) -> str:
    return await packages.package_manager.clean_cache(keep)


@tool(
    name="packages.kernels",
    description="List installed kernels",
    capabilities=frozenset({"packages"}),
)
async def list_kernels() -> list[str]:
    return await packages.package_manager.list_kernels()