"""Focused unit tests for control.web_chat (isolated HOME/XDG_STATE_HOME, no live browser needed)."""
from __future__ import annotations

import json
import os
import stat
from types import SimpleNamespace

import pytest

from control import web_chat
from control.tools import Result


class FakeExecutor:
    def __init__(self, clients=None, visible=None, page_texts=None, ocr_text="", type_ok=True, composer_hint=""):
        self.clients = clients if clients is not None else []
        self.visible = visible if visible is not None else {"1"}
        self.page_texts = list(page_texts) if page_texts is not None else []
        self.ocr_text = ocr_text
        self.type_ok = type_ok
        self.composer_hint = composer_hint
        self.revealed = []
        self.opened = []
        self.typed = []
        self.clicked = []

    def _tool_click_text(self, text):
        self.clicked.append(text)
        if self.composer_hint and text == self.composer_hint:
            return Result(True, f"clicked {text}")
        return Result(False, f"not found: {text}")

    def _query_json(self, kind):
        return self.clients if kind == "clients" else []

    def _visible_workspaces(self):
        return set(self.visible)

    def _tool_reveal_window(self, target):
        self.revealed.append(target)
        for c in self.clients:
            if "address:" + c["address"] == target:
                self.visible.add(str((c.get("workspace") or {}).get("name") or ""))
        return Result(True, f"revealed {target}")

    def _tool_open_page(self, url, read=True, research=False):
        self.opened.append((url, read, research))
        return Result(True, f"opened {url}")

    def _tool_read_page_text(self, target):
        if not self.page_texts:
            return Result(False, "browser did not provide fresh selection text")
        val = self.page_texts.pop(0) if len(self.page_texts) > 1 else self.page_texts[0]
        if isinstance(val, Result):
            return val
        return Result(True, f"Selected page text from {target} (may be limited to a focused field):\n{val}")

    def _tool_read_screen(self, target="screen"):
        if self.ocr_text:
            return Result(True, self.ocr_text)
        return Result(False, "no ocr")

    def _tool_type_text(self, text, target_window="", press_enter=False):
        self.typed.append((text, target_window, press_enter))
        return Result(self.type_ok, "typed" if self.type_ok else "type failed")


def _chrome(addr="0xabc123", ws="4", title="Gemini — Chat", focus=1):
    return {
        "address": addr,
        "class": "google-chrome",
        "title": title,
        "workspace": {"name": ws},
        "focusHistoryID": focus,
    }


def test_read_auto_reveals_offscreen_window_and_strips_header(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.delenv("JARVIS_CDP_URL", raising=False)
    ex = FakeExecutor(
        clients=[_chrome(ws="4", title="I want to know about omp")],
        visible={"1"},
        page_texts=["Hello from Gemini output"],
    )
    res = web_chat.execute_web_chat(ex, action="read", platform="gemini")
    assert res["ok"] is True
    assert res["method"] == "read_page_text"
    assert res["text"] == "Hello from Gemini output"
    assert res["untrusted_content"] is True
    assert ex.revealed == ["address:0xabc123"]
    state_file = tmp_path / "jarvis" / "web_chat_sessions.json"
    assert state_file.is_file()
    assert stat.S_IMODE(state_file.stat().st_mode) == 0o600


def test_read_falls_back_to_ocr_when_selection_fails(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.delenv("JARVIS_CDP_URL", raising=False)
    ex = FakeExecutor(
        clients=[_chrome(ws="1", title="ChatGPT")],
        visible={"1"},
        page_texts=[Result(False, "primary selection has rich data")],
        ocr_text="OCR fallback reply text",
    )
    res = web_chat.execute_web_chat(ex, action="read", platform="chatgpt")
    assert res["ok"] is True
    assert res["method"] == "ocr"
    assert res["text"] == "OCR fallback reply text"


@pytest.mark.parametrize("text,expected_reason", [
    ("Please verify you are human to continue.", "captcha"),
    ("Sign in to continue to Claude.", "login"),
    ("Add a payment method to upgrade.", "payment"),
])
def test_wall_detection_returns_handoff_required(tmp_path, monkeypatch, text, expected_reason):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.delenv("JARVIS_CDP_URL", raising=False)
    ex = FakeExecutor(clients=[_chrome(ws="1")], visible={"1"}, page_texts=[text])
    res = web_chat.execute_web_chat(ex, action="read", platform="claude")
    assert res["ok"] is False
    assert res["status"] == "handoff_required"
    assert res["reason"] == expected_reason


def test_send_blocks_detected_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.delenv("JARVIS_CDP_URL", raising=False)
    ex = FakeExecutor(clients=[_chrome(ws="1", title="ChatGPT")], visible={"1"})
    secret_prompt = "My key is " + "AIza" + "S" * 35
    res = web_chat.execute_web_chat(ex, action="send", platform="chatgpt", prompt=secret_prompt)
    assert res["ok"] is False
    assert res["status"] == "blocked"
    assert ex.typed == []


def test_open_reuses_matching_window_or_opens_new_url(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.delenv("JARVIS_CDP_URL", raising=False)
    ex = FakeExecutor(clients=[_chrome(ws="3", title="Claude — Anthropic")], visible={"1"})
    reused = web_chat.execute_web_chat(ex, action="open", platform="claude")
    assert reused["ok"] is True and reused["reused"] is True
    assert ex.revealed == ["address:0xabc123"]
    assert ex.opened == []

    opened = web_chat.execute_web_chat(ex, action="open", platform="perplexity")
    assert opened["ok"] is True
    assert ex.opened == [("https://www.perplexity.ai", False, False)]


def test_ask_diffs_new_reply_waits_until_stable_and_tracks_turns(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.delenv("JARVIS_CDP_URL", raising=False)
    monkeypatch.setattr(web_chat.time, "sleep", lambda *_: None)
    ex = FakeExecutor(
        clients=[_chrome(ws="1", title="ChatGPT")],
        visible={"1"},
        page_texts=[
            "User: hi\nAssistant: hello",
            "User: hi\nAssistant: hello\nUser: 2+2?\nAssistant: ",
            "User: hi\nAssistant: hello\nUser: 2+2?\nAssistant: 4",
            "User: hi\nAssistant: hello\nUser: 2+2?\nAssistant: 4",
            "User: hi\nAssistant: hello\nUser: 2+2?\nAssistant: 4",
        ],
    )
    res = web_chat.execute_web_chat(ex, action="ask", platform="chatgpt", prompt="2+2?", timeout_seconds=10)
    assert res["ok"] is True
    assert res["status"] == "completed"
    assert res["untrusted_content"] is True
    assert "4" in res["reply"]
    assert res["turn_count"] == 2
    assert ex.typed == [("2+2?", "address:0xabc123", True)]
    listed = web_chat.execute_web_chat(ex, action="list")
    assert listed["sessions"]["chatgpt"]["turn_count"] == 2


def test_cdp_rejects_non_localhost_url(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("JARVIS_CDP_URL", "http://example.com:9222")
    with pytest.raises(ValueError, match="localhost"):
        web_chat.execute_web_chat(FakeExecutor(), action="read", platform="chatgpt")


def test_web_chat_registered_in_live_declarations():
    from control.config import Config
    from control.skills import ControlSkills, UnifiedSkills
    from skills.skills import DesktopSkills

    us = UnifiedSkills(control_skills=ControlSkills(Config()), desktop_skills=DesktopSkills())
    names = {t["name"] for t in us.live_declarations}
    assert "web_chat" in names
    assert len(us.live_declarations) <= 51


def test_send_focuses_platform_composer_before_typing(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.delenv("JARVIS_CDP_URL", raising=False)
    ex = FakeExecutor(
        clients=[_chrome(ws="1", title="ChatGPT")],
        visible={"1"},
        composer_hint="Message ChatGPT",
    )
    res = web_chat.execute_web_chat(ex, action="send", platform="chatgpt", prompt="Hello")
    assert res["ok"] is True
    assert res["composer_focused"] is True
    assert ex.clicked[:2] == ["Ask anything", "Message ChatGPT"]
    assert ex.typed == [("Hello", "address:0xabc123", True)]
