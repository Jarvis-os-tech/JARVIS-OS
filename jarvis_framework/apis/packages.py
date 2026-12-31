"""
Packages API bindings - pacman, paru, yay.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass


@dataclass
class Package:
    name: str
    version: str
    description: str
    installed: bool
    repository: str
    size: int | None = None
    groups: list[str] | None = None
    depends: list[str] | None = None
    optdepends: list[str] | None = None


@dataclass
class PackageUpdate:
    name: str
    old_version: str
    new_version: str
    repository: str
    size: int


class PackageManager:
    """Package management via pacman and AUR helpers."""

    def __init__(self, aur_helper: str | None = "paru"):
        if aur_helper == "none":
            aur_helper = None
        if aur_helper not in (None, "paru", "yay"):
            raise ValueError("aur_helper must be 'paru', 'yay', or None")
        self.aur_helper = aur_helper

    async def _run(self, *args: str) -> str:
        proc = await asyncio.create_subprocess_exec(
            *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=600)
        except TimeoutError:
            proc.kill()
            await proc.communicate()
            raise
        if proc.returncode != 0:
            raise RuntimeError(f"{' '.join(args)} failed: {stderr.decode().strip()}")
        return stdout.decode().strip()

    @staticmethod
    def _validate_name(name: str) -> None:
        if not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9@._+][a-zA-Z0-9@._+-]*", name):
            raise ValueError(f"Invalid package name: {name!r}")

    # --- Query ---
    async def list_installed(self, explicit: bool = False) -> list[Package]:
        args = ["pacman", "-Q"]
        if explicit:
            args.append("-e")
        else:
            args.append("-q")
        output = await self._run(*args)
        packages = []
        for line in output.splitlines():
            parts = line.split()
            if len(parts) >= 2:
                packages.append(Package(name=parts[0], version=parts[1], description="", installed=True, repository="local"))
            elif len(parts) == 1:
                packages.append(Package(name=parts[0], version="", description="", installed=True, repository="local"))
        return packages

    async def list_explicit(self) -> list[Package]:
        return await self.list_installed(explicit=True)

    async def search(self, query: str, aur: bool = False) -> list[Package]:
        if not isinstance(query, str) or not query.strip() or query.startswith("-"):
            raise ValueError("Invalid package search query")
        if aur and self.aur_helper:
            return await self._search_aur(query)
        return await self._search_repo(query)

    async def _search_repo(self, query: str) -> list[Package]:
        output = await self._run("pacman", "-Ss", "--", query)
        packages = []
        current: Package | None = None
        for line in output.splitlines():
            if line.startswith(" "):
                if current is not None:
                    current.description = line.strip()
            else:
                if current is not None:
                    packages.append(current)
                match = re.match(r"(\S+)/(\S+)\s+(\S+)", line)
                if match:
                    repo, name, version = match.groups()
                    current = Package(
                        name=name,
                        version=version,
                        description="",
                        installed=False,
                        repository=repo,
                    )
                else:
                    current = None
        if current is not None:
            packages.append(current)
        return packages

    async def _search_aur(self, query: str) -> list[Package]:
        if self.aur_helper is None:
            return []
        output = await self._run(self.aur_helper, "-Ss", "--", query)
        packages = []
        for line in output.splitlines():
            match = re.match(r"(\S+)/(\S+)\s+(\S+)\s+(.+)", line)
            if match:
                repo, name, version, desc = match.groups()
                packages.append(Package(name=name, version=version, description=desc, installed=False, repository=repo))
        return packages

    async def info(self, name: str, aur: bool = False) -> Package | None:
        self._validate_name(name)
        if aur and self.aur_helper:
            output = await self._run(self.aur_helper, "-Si", "--", name)
        else:
            output = await self._run("pacman", "-Si", "--", name)

        data = {}
        for line in output.splitlines():
            if ":" in line:
                key, val = line.split(":", 1)
                data[key.strip().lower()] = val.strip()

        if not data:
            return None

        return Package(
            name=data.get("name", name),
            version=data.get("version", ""),
            description=data.get("description", ""),
            installed=data.get("installed", "no") == "yes",
            repository=data.get("repository", ""),
            size=int(data.get("download size", "0").replace(" MiB", "").replace(" KiB", "")) * 1024 * 1024 if "MiB" in data.get("download size", "") else None,
            groups=data.get("groups", "").split() if data.get("groups") else [],
            depends=data.get("depends on", "").split() if data.get("depends on") else [],
            optdepends=data.get("optional deps", "").split() if data.get("optional deps") else [],
        )

    async def files(self, name: str) -> list[str]:
        self._validate_name(name)
        output = await self._run("pacman", "-Ql", "--", name)
        return [line.split()[1] for line in output.splitlines() if len(line.split()) > 1]
    # --- Install/Remove ---
    async def install(self, *packages: str, aur: bool = False, no_confirm: bool = False) -> str:
        if not packages:
            raise ValueError("At least one package is required")
        for package in packages:
            self._validate_name(package)
        if aur and self.aur_helper:
            args = [self.aur_helper, "-S"]
        else:
            args = ["sudo", "pacman", "-S"]
        if no_confirm:
            args.append("--noconfirm")
        args.extend(("--", *packages))
        return await self._run(*args)

    async def remove(self, *packages: str, recursive: bool = False, no_confirm: bool = False) -> str:
        if not packages:
            raise ValueError("At least one package is required")
        for package in packages:
            self._validate_name(package)
        args = ["sudo", "pacman", "-Rs" if recursive else "-R"]
        if no_confirm:
            args.append("--noconfirm")
        args.extend(("--", *packages))
        return await self._run(*args)

    async def remove_orphans(self, no_confirm: bool = False) -> str:
        output = await self._run("pacman", "-Qtdq")
        orphans = output.strip().split()
        if not orphans:
            return "No orphans to remove"
        return await self.remove(*orphans, no_confirm=no_confirm)

    # --- Updates ---
    async def check_updates(self, aur: bool = False) -> list[PackageUpdate]:
        if aur and self.aur_helper:
            output = await self._run(self.aur_helper, "-Qu")
        else:
            output = await self._run("pacman", "-Qu")

        updates = []
        for line in output.splitlines():
            match = re.match(r"(\S+)\s+(\S+)\s*->\s*(\S+)", line)
            if match:
                name, old_ver, new_ver = match.groups()
                updates.append(PackageUpdate(name=name, old_version=old_ver, new_version=new_ver, repository="", size=0))
        return updates

    async def upgrade(self, aur: bool = False, no_confirm: bool = False) -> str:
        if aur and self.aur_helper:
            args = [self.aur_helper, "-Syu"]
        else:
            args = ["sudo", "pacman", "-Syu"]
        if no_confirm:
            args.append("--noconfirm")
        return await self._run(*args)

    async def refresh_databases(self) -> str:
        return await self._run("sudo", "pacman", "-Sy")

    # --- Cache ---
    async def clean_cache(self, keep: int = 3) -> str:
        if type(keep) is not int or keep < 0:
            raise ValueError("keep must be a non-negative integer")
        return await self._run("sudo", "paccache", "-r", "-k", str(keep))

    async def clean_cache_all(self) -> str:
        return await self._run("sudo", "paccache", "-rk0")

    # --- System ---
    async def get_kernel_version(self) -> str:
        output = await self._run("uname", "-r")
        return output.strip()

    async def list_kernels(self) -> list[str]:
        output = await self._run("pacman", "-Q", "|", "grep", "linux")
        return [line.split()[0] for line in output.splitlines()]

    async def get_boot_entries(self) -> list[dict]:
        output = await self._run("efibootmgr")
        entries = []
        for line in output.splitlines():
            match = re.match(r"Boot(\d+)\*?\s+(.+)", line)
            if match:
                entries.append({"id": match.group(1), "label": match.group(2)})
        return entries


package_manager = PackageManager()