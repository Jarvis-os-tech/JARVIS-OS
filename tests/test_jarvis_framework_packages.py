import asyncio
from unittest.mock import AsyncMock

import pytest

from jarvis_framework.apis.packages import PackageManager


def test_package_commands_validate_operands_and_keep_confirmation_prompt(monkeypatch):
    manager = PackageManager()
    run = AsyncMock(return_value="ok")
    monkeypatch.setattr(manager, "_run", run)

    with pytest.raises(ValueError):
        asyncio.run(manager.install("--noconfirm"))
    run.assert_not_awaited()

    assert asyncio.run(manager.install("vim")) == "ok"
    run.assert_awaited_once_with("sudo", "pacman", "-S", "--", "vim")


def test_remove_defaults_to_nonrecursive_and_prompted(monkeypatch):
    manager = PackageManager()
    run = AsyncMock(return_value="ok")
    monkeypatch.setattr(manager, "_run", run)

    asyncio.run(manager.remove("vim"))
    run.assert_awaited_once_with("sudo", "pacman", "-R", "--", "vim")

    run.reset_mock()
    asyncio.run(manager.remove("vim", recursive=True))
    run.assert_awaited_once_with("sudo", "pacman", "-Rs", "--", "vim")


def test_cache_limit_and_aur_helper_are_validated(monkeypatch):
    with pytest.raises(ValueError):
        PackageManager("custom-helper")
    assert PackageManager("none").aur_helper is None

    manager = PackageManager()
    run = AsyncMock()
    monkeypatch.setattr(manager, "_run", run)
    for keep in (-1, True):
        with pytest.raises(ValueError):
            asyncio.run(manager.clean_cache(keep))
    run.assert_not_awaited()


def test_run_kills_process_after_timeout(monkeypatch):
    proc = type("Proc", (), {"communicate": AsyncMock(), "kill": lambda self: setattr(self, "killed", True)})()
    proc.killed = False

    async def timeout(coro, timeout):
        coro.close()
        raise asyncio.TimeoutError

    monkeypatch.setattr(asyncio, "wait_for", timeout)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", AsyncMock(return_value=proc))

    with pytest.raises(asyncio.TimeoutError):
        asyncio.run(PackageManager()._run("pacman", "-Q"))

    assert proc.killed
    assert proc.communicate.await_count == 1


def test_dispatcher_rediscovers_plugins_and_skips_symlinked_sources(tmp_path):
    from jarvis_framework.dispatcher import Dispatcher

    plugin_root = tmp_path / "plugins"
    plugin_root.mkdir()
    source = plugin_root / "sample.py"
    source.write_text(
        'from jarvis_framework.base import tool\n'
        '@tool(name="first", capabilities=frozenset())\n'
        'async def handler(): return "first"\n'
    )
    outside = tmp_path / "outside.py"
    outside.write_text(
        'from jarvis_framework.base import tool\n'
        '@tool(name="outside", capabilities=frozenset())\n'
        'async def handler(): return "outside"\n'
    )
    untrusted = plugin_root / "shared.py"
    untrusted.write_text(
        'from jarvis_framework.base import tool\n'
        '@tool(name="shared", capabilities=frozenset())\n'
        'async def handler(): return "shared"\n'
    )
    untrusted.chmod(0o666)
    (plugin_root / "linked.py").symlink_to(outside)

    dispatcher = Dispatcher([plugin_root])
    assert set(dispatcher.discover()) == {"first"}
    source.write_text(
        'from jarvis_framework.base import tool\n'
        '@tool(name="second", capabilities=frozenset())\n'
        'async def handler(): return "second"\n'
    )
    assert set(dispatcher.discover()) == {"second"}


def test_dispatcher_passes_read_only_context_snapshot():
    from jarvis_framework.base import clear_registry, tool
    from jarvis_framework.dispatcher import Dispatcher

    clear_registry()

    @tool(name="test.context")
    async def mutate(context):
        context["key"] = "changed"

    @tool(name="test.context_nested")
    async def mutate_nested(context):
        context["nested"]["key"] = "changed"

    dispatcher = Dispatcher(allowed_capabilities=set())
    dispatcher.set_context("key", "original")
    dispatcher.set_context("nested", {"key": "original"})
    with pytest.raises(TypeError):
        asyncio.run(dispatcher.execute("test.context"))
    asyncio.run(dispatcher.execute("test.context_nested"))
    assert dispatcher.get_context("key") == "original"
    assert dispatcher.get_context("nested") == {"key": "original"}


def test_package_tools_use_separate_read_and_mutation_capabilities():
    import jarvis_plugins.packages_tools  # noqa: F401
    from jarvis_framework.base import get_registry
    from jarvis_framework.dispatcher import Dispatcher

    expected = {
        "packages.installed": {"packages.read"},
        "packages.explicit": {"packages.read"},
        "packages.search": {"packages.read"},
        "packages.search_aur": {"packages.read", "packages.aur"},
        "packages.info": {"packages.read"},
        "packages.files": {"packages.read"},
        "packages.install": {"packages.install"},
        "packages.install_aur": {"packages.install", "packages.aur"},
        "packages.remove": {"packages.remove"},
        "packages.orphans": {"packages.remove"},
        "packages.updates": {"packages.read"},
        "packages.updates_aur": {"packages.read", "packages.aur"},
        "packages.upgrade": {"packages.upgrade"},
        "packages.upgrade_aur": {"packages.upgrade", "packages.aur"},
        "packages.clean_cache": {"packages.maintenance"},
        "packages.kernels": {"packages.read"},
    }
    registry = get_registry()
    for name, capabilities in expected.items():
        spec = registry[name]
        assert spec.capabilities == frozenset(capabilities)
        assert "no_confirm" not in spec.params["properties"]

    read_only = Dispatcher(allowed_capabilities={"packages.read"})
    assert read_only.can_execute("packages.installed")[0]
    assert not read_only.can_execute("packages.install")[0]
    assert not read_only.can_execute("packages.remove")[0]
