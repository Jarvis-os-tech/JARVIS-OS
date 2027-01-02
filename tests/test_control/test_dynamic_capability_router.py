"""Unit tests for dynamic capability suggestion and safe OS command discovery."""
from __future__ import annotations

import os
import stat
from pathlib import Path
from unittest.mock import patch

from control import capabilities
from control.capabilities import discover_os_commands
from control.capability_registry import (
    ALL_CAPABILITIES,
    _capability_backend,
    _capability_readonly,
    _light_stem,
    _suggestion_index,
    _token_field_score,
    _tokenize_text,
    needs_review,
    suggest_capabilities,
)

REQUIRED_KEYS = {"id", "description", "tier", "backend", "readonly", "params", "score"}


class TestSuggestCapabilities:
    def test_theme_and_list_themes_ranking(self):
        switch = suggest_capabilities("switch theme")
        assert switch
        assert switch[0]["id"] == "omarchy.theme"
        assert set(switch[0].keys()) == REQUIRED_KEYS
        assert switch[0]["tier"] == "reviewed"
        assert switch[0]["backend"] == "cap_desktop"
        assert switch[0]["readonly"] is False

        listing = suggest_capabilities("list themes")
        assert listing
        assert listing[0]["id"] == "omarchy.themes"
        assert listing[0]["tier"] == "autonomous"
        assert listing[0]["readonly"] is True

    def test_dns_and_set_dns_ranking(self):
        dns = suggest_capabilities("dns")
        assert dns
        assert dns[0]["id"] == "network.dns"
        assert dns[0]["readonly"] is True
        assert any(r["id"] == "network.set_dns" for r in dns)

        set_dns = suggest_capabilities("set dns")
        assert set_dns
        assert set_dns[0]["id"] == "network.set_dns"
        assert set_dns[0]["readonly"] is False

    def test_bluetooth_and_synonyms(self):
        bt = suggest_capabilities("bluetooth", limit=10)
        assert bt
        assert all(r["id"].startswith("bluetooth.") for r in bt[:5])

        sound = suggest_capabilities("sound volume")
        assert sound
        assert sound[0]["id"] == "audio.volume"
        assert "percent" in sound[0]["params"]

        screen = suggest_capabilities("screen brightness")
        assert screen
        assert screen[0]["id"] == "display.brightness"

        lock = suggest_capabilities("lock screen")
        assert lock
        assert lock[0]["id"] == "session.lock"

    def test_empty_irrelevant_and_weak_queries_return_empty(self):
        for q in ("", "   ", "hello how are you", "tell me a joke about cats", "check status", "xyzzyqwert"):
            assert suggest_capabilities(q) == [], f"expected empty for {q!r}"

    def test_non_string_and_oversized_queries_handled_safely(self):
        for bad in (None, 123, ["theme"], {"query": "theme"}):
            assert suggest_capabilities(bad) == []  # type: ignore[arg-type]

        # Theme beyond the 4000-char cap must be ignored; within cap must still match.
        beyond = ("zzzz " * 900) + "theme"
        assert suggest_capabilities(beyond) == []
        within = "theme " + ("zzzz " * 900)
        res = suggest_capabilities(within)
        assert res and res[0]["id"] == "omarchy.theme"

    def test_limit_clamping_sorting_and_param_copy_safety(self):
        assert len(suggest_capabilities("bluetooth", limit=0)) == 1
        assert len(suggest_capabilities("bluetooth", limit=-5)) == 1
        assert len(suggest_capabilities("network", limit=99)) <= 20
        assert len(suggest_capabilities("network", limit=True)) == 5  # type: ignore[arg-type]
        assert len(suggest_capabilities("network", limit="bad")) == 5  # type: ignore[arg-type]

        results = suggest_capabilities("network", limit=15)
        assert results == sorted(results, key=lambda r: (-r["score"], r["id"]))

        audio = suggest_capabilities("audio volume", limit=1)
        assert audio and "percent" in audio[0]["params"]
        audio[0]["params"]["percent"]["injected"] = True
        assert "injected" not in ALL_CAPABILITIES["audio.volume"].params["percent"]


class TestRegistryHelpers:
    def test_light_stem_strips_plurals(self):
        assert _light_stem("themes") == "theme"
        assert _light_stem("workspaces") == "workspace"
        assert _light_stem("directories") == "directory"
        assert _light_stem("addresses") == "address"

    def test_light_stem_preserves_short_and_s_endings(self):
        assert _light_stem("dns") == "dns"
        assert _light_stem("status") == "status"
        assert _light_stem("brightness") == "brightness"
        assert _light_stem("bus") == "bus"

    def test_tokenize_text_splits_delimiters(self):
        assert _tokenize_text("network.set_dns --v2") == ["network", "set", "dns", "v2"]

    def test_tokenize_text_empty_and_casefold(self):
        assert _tokenize_text("") == []
        assert _tokenize_text("Omarchy.THEME_List") == ["omarchy", "theme", "list"]

    def test_capability_backend_handler_and_mapped(self):
        assert _capability_backend(ALL_CAPABILITIES["omarchy.theme"]) == "cap_desktop"
        assert _capability_backend(ALL_CAPABILITIES["audio.volume"]) == "system_control"

    def test_capability_backend_unmapped_hard_deny(self):
        assert _capability_backend(ALL_CAPABILITIES["account.password"]) == "unmapped"

    def test_capability_readonly_handler_entries(self):
        assert _capability_readonly(ALL_CAPABILITIES["omarchy.themes"]) is True
        assert _capability_readonly(ALL_CAPABILITIES["omarchy.theme"]) is False

    def test_capability_readonly_fallback_entries(self):
        assert _capability_readonly(ALL_CAPABILITIES["audio.state"]) is True
        assert _capability_readonly(ALL_CAPABILITIES["audio.volume"]) is False

    def test_needs_review_fallback_entries(self):
        assert needs_review("audio.state") is False
        assert needs_review("audio.volume") is True

    def test_needs_review_privacy_and_invalid(self):
        assert needs_review("window.vision") is True
        assert needs_review(None) is True

    def test_token_field_score_exact_stem_synonym(self):
        weights = (6.0, 5.0, 3.5)
        assert _token_field_score("theme", "theme", frozenset(), frozenset({"theme"}), frozenset({"theme"}), weights) == 6.0
        assert _token_field_score("themes", "theme", frozenset(), frozenset({"theme"}), frozenset({"theme"}), weights) == 5.0
        assert _token_field_score("palette", "palette", frozenset({"theme"}), frozenset({"theme"}), frozenset({"theme"}), weights) == 3.5

    def test_token_field_score_prefix_flag(self):
        weights = (6.0, 5.0, 3.5)
        assert _token_field_score("notif", "notif", frozenset(), frozenset({"notification"}), frozenset({"notification"}), weights, allow_prefix=False) == 0.0
        assert _token_field_score("notif", "notif", frozenset(), frozenset({"notification"}), frozenset({"notification"}), weights, allow_prefix=True) == 2.5

    def test_suggestion_index_covers_all_capabilities(self):
        idx = _suggestion_index()
        assert len(idx) == len(ALL_CAPABILITIES)
        assert {e["spec"].name for e in idx} == set(ALL_CAPABILITIES.keys())

    def test_suggestion_index_is_cached(self):
        assert _suggestion_index() is _suggestion_index()


def _make_exec(path: Path) -> None:
    path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


class TestDiscoverOsCommands:
    def test_discovers_safe_executables_and_filters_unsafe_entries(self, tmp_path: Path, monkeypatch):
        bin_a = tmp_path / "bin_a"
        bin_b = tmp_path / "bin_b"
        bin_a.mkdir()
        bin_b.mkdir()

        _make_exec(bin_a / "omarchy-theme")
        _make_exec(bin_b / "omarchy-theme")  # duplicate across dirs
        _make_exec(bin_b / "omarchy-wifi")
        _make_exec(bin_a / "other-tool")  # wrong prefix

        # Non-executable file
        non_exec = bin_a / "omarchy-noexec"
        non_exec.write_text("#!/bin/sh\n", encoding="utf-8")
        non_exec.chmod(0o644)

        # Directory matching prefix
        (bin_a / "omarchy-subdir").mkdir()

        # Unsafe command name
        _make_exec(bin_a / "omarchy-bad;rm")

        # Safe symlink
        safe_link = bin_a / "omarchy-link-ok"
        safe_link.symlink_to(bin_b / "omarchy-wifi")

        # Dangling symlink
        (bin_a / "omarchy-link-dangling").symlink_to(tmp_path / "does-not-exist")

        # Symlink pointing to unsafe target basename
        bad_target = tmp_path / "bad;target"
        _make_exec(bad_target)
        (bin_a / "omarchy-link-badtarget").symlink_to(bad_target)

        monkeypatch.setenv("PATH", f"{bin_a}{os.pathsep}{bin_b}")
        res = discover_os_commands(force_refresh=True)
        assert res == ["omarchy-link-ok", "omarchy-theme", "omarchy-wifi"]

        # Mutating returned list must not corrupt cache
        res.append("omarchy-mutated")
        assert discover_os_commands() == ["omarchy-link-ok", "omarchy-theme", "omarchy-wifi"]

    def test_missing_empty_and_unreadable_path_dirs(self, tmp_path: Path, monkeypatch):
        monkeypatch.setenv("PATH", "")
        assert discover_os_commands(force_refresh=True) == []

        missing = tmp_path / "no_such_dir"
        monkeypatch.setenv("PATH", f"{os.pathsep}{missing}{os.pathsep}")
        assert discover_os_commands(force_refresh=True) == []

        existing = tmp_path / "unreadable"
        existing.mkdir()
        monkeypatch.setenv("PATH", str(existing))
        with patch("control.capabilities.os.scandir", side_effect=PermissionError("denied")):
            assert discover_os_commands(force_refresh=True) == []

    def test_cache_ttl_and_force_refresh(self, tmp_path: Path, monkeypatch):
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        _make_exec(bin_dir / "omarchy-one")
        monkeypatch.setenv("PATH", str(bin_dir))

        fake_now = [100.0]
        monkeypatch.setattr(capabilities.time, "monotonic", lambda: fake_now[0])

        assert discover_os_commands(force_refresh=True) == ["omarchy-one"]

        _make_exec(bin_dir / "omarchy-two")
        # Within TTL: still cached
        fake_now[0] = 120.0
        assert discover_os_commands() == ["omarchy-one"]

        # Explicit refresh sees new executable immediately
        assert discover_os_commands(force_refresh=True) == ["omarchy-one", "omarchy-two"]

        # Add a third and advance past TTL
        _make_exec(bin_dir / "omarchy-three")
        fake_now[0] = 200.0
        assert discover_os_commands() == ["omarchy-one", "omarchy-three", "omarchy-two"]

    def test_path_change_invalidates_cache(self, tmp_path: Path, monkeypatch):
        bin_1 = tmp_path / "b1"
        bin_2 = tmp_path / "b2"
        bin_1.mkdir()
        bin_2.mkdir()
        _make_exec(bin_1 / "omarchy-alpha")
        _make_exec(bin_2 / "omarchy-beta")

        monkeypatch.setenv("PATH", str(bin_1))
        assert discover_os_commands(force_refresh=True) == ["omarchy-alpha"]

        monkeypatch.setenv("PATH", str(bin_2))
        assert discover_os_commands() == ["omarchy-beta"]
