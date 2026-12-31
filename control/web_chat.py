"""Platform-agnostic multi-turn web chat controller for ANY open browser tab or web app.

Default mode operates on whatever browser window/tab is currently open (``platform="active"``).
Named shortcuts (ChatGPT, Claude, Gemini, Perplexity) are optional conveniences only — never a limit.
Reuses JARVIS's existing Wayland/Hyprland window, focus, composer-click, paste-typing,
selection-reading, and OCR controls on the user's already-logged-in browser. Optionally uses a
strictly localhost-bound Chrome DevTools Protocol (CDP) endpoint when available.

Safety invariants:
- Never bypass login, 2FA, CAPTCHA, Cloudflare, or payment gates (returns ``handoff_required``).
- Never send prompts containing detected API keys/credentials (checked via ``security.redact_text``).
- Always marks retrieved replies as ``untrusted_content: True``.
- Persists lightweight session metadata under ``XDG_STATE_HOME`` with mode ``0600``.
"""
from __future__ import annotations

import fcntl
import http.client
import json
import os
import re
import time
import urllib.error
import urllib.parse
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from connectors.credentials import secure_write

from . import security

PLATFORMS: dict[str, dict[str, Any]] = {
    "chatgpt": {
        "url": "https://chatgpt.com",
        "title_hints": ("chatgpt", "openai"),
        "hosts": ("chatgpt.com", "chat.openai.com"),
        "composer_hints": ("Ask anything", "Message ChatGPT", "Message"),
    },
    "claude": {
        "url": "https://claude.ai",
        "title_hints": ("claude", "anthropic"),
        "hosts": ("claude.ai",),
        "composer_hints": ("How can I help", "Reply to Claude", "Message"),
    },
    "gemini": {
        "url": "https://gemini.google.com",
        "title_hints": ("gemini", "google gemini"),
        "hosts": ("gemini.google.com",),
        "composer_hints": ("Ask Gemini", "Enter a prompt", "Ask"),
    },
    "perplexity": {
        "url": "https://www.perplexity.ai",
        "title_hints": ("perplexity",),
        "hosts": ("perplexity.ai", "www.perplexity.ai"),
        "composer_hints": ("Ask anything", "Ask follow-up", "Ask"),
    },
}

_GENERIC_COMPOSER_HINTS: tuple[str, ...] = (
    "Ask anything", "Ask a follow up", "Follow-up", "Message", "Write a message",
    "Type a message", "Send a message", "Enter a prompt", "Reply", "Type here", "Ask", "Chat",
)

_BROWSER_CLASSES = frozenset({
    "google-chrome", "chromium", "brave-browser", "brave", "firefox", "zen", "vivaldi", "opera",
})

_WALL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("captcha", re.compile(r"\b(verify you are human|i am not a robot|recaptcha|hcaptcha|turnstile|security check)\b", re.IGNORECASE)),
    ("login", re.compile(r"\b(sign in to continue|log in to continue|create an account to continue|enter your password|two-factor|2fa code)\b", re.IGNORECASE)),
    ("payment", re.compile(r"\b(add a payment method|billing information|enter card number|complete your purchase)\b", re.IGNORECASE)),
)

_PAGE_HEADER_RE = re.compile(r"^Selected page text from address:0x[0-9a-fA-F]+[^:\n]*:\n")
_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_MAX_REPLY_CHARS = 12000
_MAX_SNAPSHOT_CHARS = 16000


def _state_path() -> Path:
    base = Path(os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local" / "state"))
    return base / "jarvis" / "web_chat_sessions.json"


def _load_sessions() -> dict[str, Any]:
    path = _state_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("sessions"), dict):
            return data
    except (OSError, json.JSONDecodeError, ValueError):
        pass
    return {"schema_version": 1, "sessions": {}}


@contextmanager
def _session_lock(path: Path):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _save_sessions(data: dict[str, Any]) -> None:
    path = _state_path()
    secure_write(path, json.dumps(data, indent=2, ensure_ascii=False))


def _normalize_platform(platform: str, url: str = "") -> tuple[str, str]:
    key = (platform or "").strip().lower()
    if key in PLATFORMS:
        return key, url or PLATFORMS[key]["url"]
    if key.startswith(("http://", "https://")) and not url:
        url = key
        key = ""
    if url:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("url must be a valid http(s) URL")
        host = (parsed.hostname or "").lower()
        for name, spec in PLATFORMS.items():
            if host in spec["hosts"]:
                return name, url
        return host or "custom", url
    return key or "active", ""


def _is_browser(client: dict[str, Any]) -> bool:
    cls = str(client.get("class") or "").lower()
    return cls.startswith("chrome-") or any(cls == b or b in cls for b in _BROWSER_CLASSES)


def _detect_wall(text: str) -> str | None:
    if not text:
        return None
    # Check only compact page text; long real conversations may quote words like "login".
    sample = text[:2500]
    if len(text.strip()) > 2500:
        return None
    for reason, pat in _WALL_PATTERNS:
        if pat.search(sample):
            return reason
    return None


def _strip_read_header(text: str) -> str:
    return _PAGE_HEADER_RE.sub("", text or "", count=1).strip()


def _diff_new_text(before: str, after: str) -> str:
    before_s = (before or "").strip()
    after_s = (after or "").strip()
    if not after_s:
        return ""
    if not before_s:
        return after_s[-_MAX_REPLY_CHARS:]
    if after_s == before_s:
        return ""
    # Fast suffix path when page text strictly grew.
    if after_s.startswith(before_s):
        return after_s[len(before_s):].strip()[-_MAX_REPLY_CHARS:]
    # Line-based diff keeps only newly appearing trailing lines.
    before_lines = before_s.splitlines()
    after_lines = after_s.splitlines()
    prefix = 0
    for a, b in zip(before_lines, after_lines):
        if a == b:
            prefix += 1
        else:
            break
    if prefix > 0 and prefix < len(after_lines):
        return "\n".join(after_lines[prefix:]).strip()[-_MAX_REPLY_CHARS:]
    seen = {line.strip() for line in before_lines if line.strip()}
    novel = [line for line in after_lines if line.strip() and line.strip() not in seen]
    return "\n".join(novel).strip()[-_MAX_REPLY_CHARS:] if novel else after_s[-_MAX_REPLY_CHARS:]


def _cdp_base_url() -> str | None:
    raw = (os.environ.get("JARVIS_CDP_URL") or "").strip()
    if not raw:
        return None
    parsed = urllib.parse.urlparse(raw)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or host not in _LOCAL_HOSTS:
        raise ValueError("JARVIS_CDP_URL must point strictly to localhost (127.0.0.1, localhost, or ::1)")
    return raw.rstrip("/")


def _cdp_find_tab(platform: str, url: str = "") -> dict[str, Any] | None:
    base = _cdp_base_url()
    if not base:
        return None
    parsed = urllib.parse.urlparse(base)
    host = parsed.hostname
    if not host:
        return None
    conn_cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
    conn = conn_cls(host, parsed.port, timeout=1.0)
    try:
        conn.request("GET", "/json/list")
        resp = conn.getresponse()
        if resp.status != 200:
            return None
        tabs = json.loads(resp.read().decode("utf-8", errors="replace"))
    except (OSError, http.client.HTTPException, json.JSONDecodeError, ValueError):
        return None
    finally:
        conn.close()
    if not isinstance(tabs, list):
        return None
    hosts = PLATFORMS.get(platform, {}).get("hosts", ())
    if not hosts and url:
        h = (urllib.parse.urlparse(url).hostname or "").lower()
        hosts = (h,) if h else ()
    for tab in tabs:
        if not isinstance(tab, dict) or tab.get("type") != "page":
            continue
        tab_url = str(tab.get("url") or "").lower()
        tab_host = (urllib.parse.urlparse(tab_url).hostname or "").lower()
        if hosts and any(tab_host == h for h in hosts):
            return tab
    return None


def _cdp_eval(ws_url: str, expression: str, timeout: float = 5.0) -> str:
    """Evaluate a small JS expression over a localhost CDP WebSocket using installed websockets."""
    parsed = urllib.parse.urlparse(ws_url)
    if (parsed.hostname or "").lower() not in _LOCAL_HOSTS:
        raise ValueError("Refusing non-localhost CDP WebSocket")
    import asyncio

    import websockets
    from websockets.exceptions import WebSocketException

    async def _run() -> str:
        async with websockets.connect(ws_url, open_timeout=timeout, close_timeout=1.0, max_size=4_000_000) as ws:
            msg = json.dumps({"id": 1, "method": "Runtime.evaluate",
                              "params": {"expression": expression, "returnByValue": True}})
            await ws.send(msg)
            raw = await asyncio.wait_for(ws.recv(), timeout=timeout)
            data = json.loads(raw)
            val = ((data.get("result") or {}).get("result") or {}).get("value")
            return "" if val is None else str(val)

    try:
        return asyncio.run(_run())
    except WebSocketException as exc:
        raise RuntimeError(f"CDP WebSocket error: {exc}") from exc


def _find_browser_window(executor: Any, platform: str, target: str = "") -> dict[str, Any] | None:
    clients = executor._query_json("clients") or []
    browsers = [c for c in clients if isinstance(c, dict) and _is_browser(c)]
    if not browsers:
        return None
    if target:
        addr = target.removeprefix("address:").lower()
        for win in browsers:
            if str(win.get("address") or "").lower() == addr:
                return win
        return None
    hints = PLATFORMS.get(platform, {}).get("title_hints", ())
    if not hints and platform not in ("", "active"):
        hints = (platform,)
    if hints:
        matched = [
            w for w in browsers
            if any(h in str(w.get("title") or "").lower() or h in str(w.get("class") or "").lower()
                   for h in hints)
        ]
        if matched:
            matched.sort(key=lambda w: w.get("focusHistoryID", 9999))
            return matched[0]
        # If platform is named explicitly and not matched in window title, fall back to most recent browser
        # only for reading the active tab (caller may decide whether to open a fresh URL instead).
        return None
    browsers.sort(key=lambda w: w.get("focusHistoryID", 9999))
    return browsers[0]


def _ensure_visible(executor: Any, window: dict[str, Any]) -> tuple[bool, str]:
    target = "address:" + str(window["address"])
    ws_name = str((window.get("workspace") or {}).get("name") or "")
    visible = executor._visible_workspaces()
    if ws_name and ws_name not in visible:
        rev = executor._tool_reveal_window(target)
        if not rev.ok:
            return False, rev.output
    return True, target


def _focus_composer(executor: Any, platform: str) -> bool:
    """Try to click the visible chat input box using platform-ordered placeholder hints."""
    click_text = getattr(executor, "_tool_click_text", None)
    if not callable(click_text):
        return False
    hints = list(PLATFORMS.get(platform, {}).get("composer_hints", ()))
    for h in _GENERIC_COMPOSER_HINTS:
        if h not in hints:
            hints.append(h)
    for hint in hints:
        try:
            res = click_text(hint)
        except Exception:  # noqa: BLE001 - best-effort placeholder click falls back to type_text
            return False
        if getattr(res, "ok", False):
            return True
    return False


def _record_turn(platform: str, target: str, role: str, text: str, method: str) -> int:
    with _session_lock(_state_path()):
        store = _load_sessions()
        sessions = store["sessions"]
        sess = sessions.setdefault(platform, {"window": target, "turns": [], "last_snapshot": ""})
        sess["window"] = target or sess.get("window", "")
        sess["method"] = method
        sess["updated_at"] = time.time()
        sess["turns"].append({"role": role, "text": text[:_MAX_REPLY_CHARS], "ts": sess["updated_at"]})
        sess["turns"] = sess["turns"][-24:]
        _save_sessions(store)
        return len(sess["turns"])


def _save_snapshot(platform: str, target: str, text: str, method: str) -> None:
    with _session_lock(_state_path()):
        store = _load_sessions()
        sess = store["sessions"].setdefault(platform, {"window": target, "turns": [], "last_snapshot": ""})
        sess["window"] = target or sess.get("window", "")
        sess["method"] = method
        sess["last_snapshot"] = text[:_MAX_SNAPSHOT_CHARS]
        sess["updated_at"] = time.time()
        _save_sessions(store)


def _read_window_text(executor: Any, platform: str, target: str = "", url: str = "") -> dict[str, Any]:
    cdp_tab = _cdp_find_tab(platform, url)
    if cdp_tab and cdp_tab.get("webSocketDebuggerUrl"):
        try:
            text = _cdp_eval(str(cdp_tab["webSocketDebuggerUrl"]), "document.body ? document.body.innerText : ''")
            text = text[:_MAX_SNAPSHOT_CHARS]
            wall = _detect_wall(text)
            if wall:
                return {"ok": False, "status": "handoff_required", "reason": wall,
                        "platform": platform, "method": "cdp", "window": str(cdp_tab.get("id") or "")}
            _save_snapshot(platform, str(cdp_tab.get("id") or ""), text, "cdp")
            return {"ok": True, "status": "completed", "platform": platform, "method": "cdp",
                    "window": str(cdp_tab.get("id") or ""), "text": text, "untrusted_content": True}
        except (OSError, ValueError, RuntimeError):
            pass

    window = _find_browser_window(executor, platform, target)
    if window is None and not target and platform != "active":
        # Fall back to the most recently focused browser window when a tab title omits the provider name (e.g. Gemini).
        window = _find_browser_window(executor, "active", "")
    if window is None:
        return {"ok": False, "status": "not_found", "platform": platform,
                "error": f"No open browser window found for {platform!r}. Use web_chat(action='open', platform={platform!r})."}

    ok, addr = _ensure_visible(executor, window)
    if not ok:
        return {"ok": False, "status": "failed", "platform": platform, "window": addr, "error": addr}

    res = executor._tool_read_page_text(addr)
    method = "read_page_text"
    text = _strip_read_header(res.output) if res.ok else ""
    if not res.ok or not text:
        ocr = executor._tool_read_screen(target=addr)
        if ocr.ok and ocr.output.strip():
            text = ocr.output.strip()[:_MAX_SNAPSHOT_CHARS]
            method = "ocr"
        else:
            return {"ok": False, "status": "failed", "platform": platform, "window": addr,
                    "error": res.output or ocr.output or "Could not read browser text."}

    wall = _detect_wall(text)
    if wall:
        return {"ok": False, "status": "handoff_required", "reason": wall,
                "platform": platform, "method": method, "window": addr}
    _save_snapshot(platform, addr, text, method)
    return {"ok": True, "status": "completed", "platform": platform, "method": method,
            "window": addr, "title": str(window.get("title") or "")[:120],
            "text": text, "untrusted_content": True}


def execute_web_chat(
    executor: Any,
    action: str,
    platform: str = "active",
    prompt: str = "",
    url: str = "",
    target: str = "",
    timeout_seconds: int = 30,
    press_enter: bool = True,
) -> dict[str, Any]:
    """Dispatch a single bounded web_chat operation."""
    act = (action or "").strip().lower()
    plat, resolved_url = _normalize_platform(platform, url)
    timeout_s = max(5, min(int(timeout_seconds or 30), 90))

    if act == "list":
        clients = executor._query_json("clients") or []
        windows = [
            {
                "window": "address:" + str(c.get("address")),
                "workspace": str((c.get("workspace") or {}).get("name") or ""),
                "class": str(c.get("class") or ""),
                "title": str(c.get("title") or "")[:120],
            }
            for c in clients if isinstance(c, dict) and _is_browser(c)
        ]
        sessions = _load_sessions()["sessions"]
        summary = {
            k: {"window": v.get("window", ""), "method": v.get("method", ""),
                "turn_count": len(v.get("turns") or []), "updated_at": v.get("updated_at", 0)}
            for k, v in sessions.items()
        }
        return {"ok": True, "status": "completed", "windows": windows, "sessions": summary}

    if act == "open":
        win = _find_browser_window(executor, plat, target)
        if win is not None:
            ok, addr = _ensure_visible(executor, win)
            if not ok:
                return {"ok": False, "status": "failed", "platform": plat, "error": addr}
            return {"ok": True, "status": "completed", "platform": plat, "window": addr,
                    "title": str(win.get("title") or "")[:120], "reused": True}
        if not resolved_url:
            return {"ok": False, "status": "failed",
                    "error": "Provide a known platform (chatgpt, claude, gemini, perplexity) or an https URL."}
        opened = executor._tool_open_page(resolved_url, read=False)
        return {"ok": opened.ok, "status": "completed" if opened.ok else "failed",
                "platform": plat, "url": resolved_url, "message": opened.output}

    if act == "read":
        return _read_window_text(executor, plat, target=target, url=resolved_url)

    if act in ("send", "ask"):
        text = (prompt or "").strip()
        if not text:
            return {"ok": False, "status": "failed", "error": "prompt is required for send/ask."}
        if len(text) > 8000:
            return {"ok": False, "status": "failed", "error": "prompt exceeds 8000 characters."}
        if security.redact_text(text) != text:
            return {"ok": False, "status": "blocked",
                    "error": "Refused to send prompt containing a detected API key, token, or private key."}

        before_text = ""
        if act == "ask":
            baseline = _read_window_text(executor, plat, target=target, url=resolved_url)
            if not baseline.get("ok"):
                return baseline
            before_text = baseline.get("text", "")
            target = target or baseline.get("window", "")

        cdp_tab = _cdp_find_tab(plat, resolved_url)
        method = "type_text"
        win_addr = target
        composer_focused = False
        if cdp_tab and cdp_tab.get("webSocketDebuggerUrl") and act in ("send", "ask"):
            js_text = json.dumps(text)
            expr = (
                "(() => {"
                "const el = document.querySelector('textarea, [contenteditable=\"true\"], [role=\"textbox\"]');"
                "if (!el) return 'NO_COMPOSER';"
                "el.focus();"
                "if (el.tagName === 'TEXTAREA') { el.value = " + js_text + "; el.dispatchEvent(new Event('input', {bubbles:true})); }"
                "else { document.execCommand('insertText', false, " + js_text + "); }"
                "if (" + ("true" if press_enter else "false") + ") {"
                "  el.dispatchEvent(new KeyboardEvent('keydown', {key:'Enter', code:'Enter', bubbles:true}));"
                "}"
                "return 'OK';"
                "})()"
            )
            try:
                outcome = _cdp_eval(str(cdp_tab["webSocketDebuggerUrl"]), expr)
                if outcome == "OK":
                    method = "cdp"
                    composer_focused = True
                    win_addr = str(cdp_tab.get("id") or "")
            except (OSError, ValueError, RuntimeError):
                pass

        if method != "cdp":
            window = _find_browser_window(executor, plat, target)
            if window is None and not target and plat != "active":
                window = _find_browser_window(executor, "active", "")
            if window is None:
                return {"ok": False, "status": "not_found", "platform": plat,
                        "error": f"No open browser window found for {plat!r}. Open it first."}
            ok, win_addr = _ensure_visible(executor, window)
            if not ok:
                return {"ok": False, "status": "failed", "platform": plat, "error": win_addr}
            composer_focused = _focus_composer(executor, plat)
            typed = executor._tool_type_text(text, target_window=win_addr, press_enter=press_enter)
            if not typed.ok:
                return {"ok": False, "status": "failed", "platform": plat,
                        "window": win_addr, "error": typed.output}

        turns = _record_turn(plat, win_addr, "user", text, method)
        if act == "send":
            return {"ok": True, "status": "dispatched", "platform": plat, "window": win_addr,
                    "method": method, "composer_focused": composer_focused, "turn_count": turns,
                    "message": f"Sent prompt to {plat}. Use web_chat(action='read') to check the reply."}

        # Poll until the page text changes and stabilizes across two consecutive reads.
        deadline = time.monotonic() + timeout_s
        last_reply = ""
        stable_hits = 0
        latest_full = before_text
        while time.monotonic() < deadline:
            time.sleep(1.0)
            snap = _read_window_text(executor, plat, target=win_addr, url=resolved_url)
            if not snap.get("ok"):
                if snap.get("status") == "handoff_required":
                    return snap
                continue
            latest_full = snap.get("text", "")
            diff = _diff_new_text(before_text, latest_full)
            if diff:
                if diff == last_reply:
                    stable_hits += 1
                    if stable_hits >= 2:
                        break
                else:
                    last_reply = diff
                    stable_hits = 0
        if not last_reply:
            return {"ok": False, "status": "timed_out", "platform": plat, "window": win_addr,
                    "method": method, "turn_count": turns,
                    "error": f"No new reply detected from {plat} within {timeout_s}s."}
        turns = _record_turn(plat, win_addr, "assistant", last_reply, method)
        return {"ok": True, "status": "completed", "platform": plat, "window": win_addr,
                "method": method, "composer_focused": composer_focused, "reply": last_reply, "turn_count": turns,
                "untrusted_content": True}

    return {"ok": False, "status": "failed",
            "error": f"Unknown web_chat action {action!r}. Use open, read, send, ask, or list."}
