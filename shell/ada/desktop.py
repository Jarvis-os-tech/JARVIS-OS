#!/usr/bin/env python3
"""Host Ada's project workspace and Maker Suite on a Wayland desktop layer or HTTP server."""
from __future__ import annotations

import asyncio
import json
import logging
import mimetypes
import os
import secrets
import sqlite3
import sys
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit
from uuid import uuid4

_LOG = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "frontend"
os.umask(0o077)
_DATA_HOME = Path(os.getenv("XDG_DATA_HOME", Path.home() / ".local/share")) / "jarvis"
os.environ.setdefault("JARVIS_PROJECTS_DIR", str(_DATA_HOME / "ada-projects"))
os.environ.setdefault("JARVIS_INVENTORY_DIR", str(_DATA_HOME / "ada-inventory"))
os.environ.setdefault("JARVIS_PRINT_DATA", str(_DATA_HOME / "ada-printing"))

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import (
    cad,
    inventory_parts,
)
from backend import inventory_camera as camera
from backend.config import (
    VOICES,
    AudioPreferencesUpdate,
    InstructionsUpdate,
    Settings,
    VoiceSelection,
    api_key,
    preferences_configured,
    read_default_instructions,
    read_settings,
    reset_instructions,
    save_audio_preferences,
    save_instructions,
    save_settings,
    save_voice,
)
from backend.image_generation import generation_status, start_initial_demo
from backend.inventory import get_inventory
from backend.inventory_actions import change as inventory_change
from backend.inventory_backup import restore_archive
from backend.inventory_vision import refine_scan, start_scan
from backend.printing import plate
from backend.printing.models import (
    ControlRequest,
    PrinterSettings,
    PrintRequest,
    ReviewRequest,
    StartRequest,
)
from backend.printing.service import get_service as get_printing_service
from backend.project_tools import run_action
from backend.projects import IMAGE_EXTENSIONS, MAX_FILE, WorkspaceError, now, store
from pydantic import ValidationError

TOKEN = secrets.token_urlsafe(32)
PENDING_VOICE_ACTIONS: list[dict] = []

_PRINT_LOOP: asyncio.AbstractEventLoop | None = None
_PRINT_THREAD: threading.Thread | None = None
_PRINT_LOCK = threading.Lock()
_GESTURE_MODELS_DIR = ROOT / "data/gestures/models"


def _ensure_print_loop() -> asyncio.AbstractEventLoop:
    global _PRINT_LOOP, _PRINT_THREAD
    with _PRINT_LOCK:
        if _PRINT_LOOP is not None and _PRINT_LOOP.is_running():
            return _PRINT_LOOP
        loop = asyncio.new_event_loop()
        ready = threading.Event()

        def _runner() -> None:
            asyncio.set_event_loop(loop)
            loop.call_soon(ready.set)
            loop.run_forever()

        thread = threading.Thread(target=_runner, daemon=True, name="ada-printing-loop")
        thread.start()
        ready.wait(timeout=5)
        _PRINT_LOOP = loop
        _PRINT_THREAD = thread
        return loop


def _run_print_coro(coro, *, timeout: float = 30.0):
    loop = _ensure_print_loop()
    return asyncio.run_coroutine_threadsafe(coro, loop).result(timeout=timeout)


def _recover_services() -> None:
    try:
        get_inventory().recover_scans()
    except (OSError, RuntimeError, TypeError, ValueError):
        _LOG.warning('Could not recover inventory scans', exc_info=True)
    try:
        cad.recover()
    except (OSError, RuntimeError, TypeError, ValueError):
        _LOG.warning('Could not recover CAD jobs', exc_info=True)
    try:
        _run_print_coro(get_printing_service().recover(), timeout=10.0)
    except (OSError, RuntimeError, TypeError, ValueError):
        _LOG.warning('Could not recover print jobs', exc_info=True)


def _inventory_backup_bytes() -> bytes:
    import io
    import sqlite3 as _sqlite3
    import tempfile
    import zipfile
    from contextlib import closing

    inventory = get_inventory()
    output = io.BytesIO()
    with inventory.lock, tempfile.TemporaryDirectory(prefix="ada-inventory-backup-") as directory:
        target = Path(directory) / "inventory.sqlite3"
        source = inventory.connect()
        try:
            with closing(_sqlite3.connect(target)) as destination:
                source.backup(destination)
        finally:
            source.close()
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.write(target, "inventory.sqlite3")
            for path in inventory.photos.glob("*.jpg"):
                if not path.is_symlink():
                    archive.write(path, "photos/" + path.name)
            settings = inventory.root / "camera.json"
            if settings.is_file() and not settings.is_symlink():
                archive.write(settings, "camera.json")
    return output.getvalue()


class DesktopRequestHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, body, mime="application/json", code=200, *, cookie=False, headers: dict[str, str] | None = None):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Cookie, X-Jarvis-Token, Idempotency-Key")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self' 'unsafe-inline' blob: data:; "
            "script-src 'self' 'unsafe-inline' blob:; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' blob: data:; "
            "worker-src 'self' blob:; "
            "connect-src 'self' ws: wss:; "
            "frame-ancestors 'none'; "
            "object-src 'none'",
        )
        if headers:
            for k, v in headers.items():
                self.send_header(k, v)
        if cookie:
            self.send_header("Set-Cookie", f"session={TOKEN}; HttpOnly; SameSite=Strict; Path=/")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Cookie, X-Jarvis-Token, Idempotency-Key")
        self.end_headers()

    def _allowed_hosts(self):
        port = self.server.server_port
        return {
            self.server.host,
            f"localhost:{port}",
            f"[::1]:{port}",
            "127.0.0.1",
            "localhost",
            "::1",
            "[::1]",
        }

    def _allowed_origins(self):
        port = self.server.server_port
        return {
            None,
            f"http://{self.server.host}",
            f"http://localhost:{port}",
            f"http://[::1]:{port}",
        }

    def _is_loopback_host(self):
        client_ip = self.client_address[0]
        return client_ip in {"127.0.0.1", "::1", "localhost"} and self.headers.get("Host") in self._allowed_hosts()

    def _has_valid_token(self):
        header_token = self.headers.get("X-Jarvis-Token")
        if header_token and secrets.compare_digest(header_token, TOKEN):
            return True
        cookie_header = self.headers.get("Cookie", "")
        if cookie_header:
            cookie = SimpleCookie()
            try:
                cookie.load(cookie_header)
            except Exception:  # noqa: BLE001 - Malformed cookies must fail closed.
                cookie = None
            if cookie and "session" in cookie:
                return secrets.compare_digest(cookie["session"].value, TOKEN)
        return False

    def authorised(self):
        return (
            self._is_loopback_host()
            and self._has_valid_token()
            and self.headers.get("Origin") in self._allowed_origins()
        )

    def _read_json_body(self, *, max_bytes: int = 2 * 1024 * 1024) -> dict:
        size = int(self.headers.get("Content-Length", "0"))
        if size < 0 or size > max_bytes:
            raise ValueError("Request body exceeds size limit")
        raw = self.rfile.read(size) if size > 0 else b""
        return json.loads(raw) if raw else {}

    def _read_voice_state(self) -> dict:
        runtime_dir = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
        state = {}
        try:
            state_file = runtime_dir / "jarvis/state.json"
            if state_file.is_file():
                state = json.loads(state_file.read_text(encoding="utf-8"))
                if time.time() - float(state.get("status_written_at", 0)) > 8:
                    state = {}
        except (OSError, ValueError, TypeError):
            state = {}
        return {
            "connected": state.get("connected") is True
            or state.get("state") in {"idle", "listening", "thinking", "speaking"},
            "state": state.get("state", "idle"),
            "energy": float(state.get("microphone_rms", 0.0) or 0.0),
            "voice": state.get("voice", "Zephyr"),
            "volume": float(state.get("volume", 0.75)),
            "muted": bool(state.get("muted", False)),
        }

    def _settings_payload(self) -> dict:
        s = read_settings()
        return {
            "settings": s.model_dump(),
            "configured": bool(api_key()),
            "preferences_configured": preferences_configured(),
            "voices": VOICES,
            "default_instructions": read_default_instructions(),
        }

    def do_GET(self):
        url = urlsplit(self.path)
        if not self._is_loopback_host():
            return self.reply({"detail": "Invalid host"}, code=403)

        if url.path in {"/", f"/{TOKEN}"}:
            index_path = ASSETS / "index.html"
            if index_path.is_file():
                html = index_path.read_text(encoding="utf-8").replace(
                    'defer src="/static/boot.js?v=12"',
                    'type="module" src="/desktop.js"',
                )
                return self.reply(html.encode("utf-8"), "text/html; charset=utf-8", cookie=True)
            return self.reply(b"<h1>JARVIS Desktop HUD Assets Not Found</h1>", "text/html", code=404)

        if url.path == "/desktop.js":
            try:
                desktop_js = (ROOT / "desktop.js").read_bytes()
            except OSError as exc:
                return self.reply({"detail": str(exc)}, code=404)
            return self.reply(desktop_js, "text/javascript; charset=utf-8")

        if url.path.startswith("/static/"):
            rel = unquote(url.path[8:]).lstrip("/")
            path = (ASSETS / rel).resolve()
            if path.is_relative_to(ASSETS) and path.is_file():
                mime = mimetypes.guess_type(path)[0]
                if path.suffix == ".js":
                    mime = "text/javascript"
                elif path.suffix == ".css":
                    mime = "text/css"
                elif path.suffix == ".svg":
                    mime = "image/svg+xml"
                return self.reply(path.read_bytes(), mime or "application/octet-stream")
            return self.reply({"detail": "Resource not found."}, code=404)

        if not self.authorised():
            return self.reply({"detail": "Unauthorized"}, code=403)

        query = parse_qs(url.query)
        try:
            if url.path == "/api/health":
                return self.reply({"ok": True, "configured": bool(api_key()), "busy": False, "pid": os.getpid()})

            if url.path == "/api/workspace":
                snapshot = store.snapshot()
                snapshot["image_generation"] = generation_status(snapshot["active_id"], snapshot["project"])
                snapshot["cad"] = cad.status(snapshot["active_id"])
                return self.reply(snapshot)

            if url.path == "/api/voice":
                return self.reply(self._read_voice_state())

            if url.path == "/api/settings":
                return self.reply(self._settings_payload())

            if url.path == "/api/gestures/status":
                models = all(
                    (_GESTURE_MODELS_DIR / name).is_file()
                    for name in ("palm_detection_lite.hef", "hand_landmark_lite.hef")
                )
                return self.reply({
                    "source": "csi",
                    "camera": "Raspberry Pi ribbon camera",
                    "accelerator": "Hailo-8",
                    "models_installed": models,
                    "busy": False,
                })

            if url.path.startswith("/api/projects/"):
                parts = url.path.split("/")
                if len(parts) == 5 and parts[4] == "cad":
                    project_id = unquote(parts[3])
                    revision_id = query.get("revision_id", [""])[0]
                    return self.reply(cad.revision(project_id, revision_id))
                if len(parts) == 5 and parts[4] == "file":
                    project_id = unquote(parts[3])
                    rel_path = query["path"][0]
                    download = query.get("download", ["false"])[0].lower() in {"1", "true", "yes"}
                    target = store.path(project_id, rel_path)
                    if not target.is_file():
                        return self.reply({"detail": "File not found."}, code=404)
                    is_image = target.suffix.lower() in IMAGE_EXTENSIONS and not download
                    mime = mimetypes.guess_type(target)[0] if is_image else "application/octet-stream"
                    disp = "inline" if is_image else f'attachment; filename="{target.name}"'
                    return self.reply(
                        target.read_bytes(),
                        mime or "application/octet-stream",
                        headers={"Content-Disposition": disp},
                    )

            if url.path == "/api/inventory":
                q = query.get("query", [""])[0]
                if len(q) > 500:
                    return self.reply({"detail": "Search text is too long."}, code=422)
                return self.reply(get_inventory().snapshot(q))

            if url.path.startswith("/api/inventory/scans/") and url.path.count("/") == 4:
                scan_id = unquote(url.path.split("/")[4])
                return self.reply(get_inventory().scan(scan_id))

            if url.path.startswith("/api/inventory/photos/") and url.path.count("/") == 4:
                name = unquote(url.path.split("/")[4])
                path = get_inventory().photo_path(name)
                return self.reply(
                    path.read_bytes(),
                    "image/jpeg",
                    headers={"Cache-Control": "private, max-age=3600"},
                )

            if url.path == "/api/inventory/camera":
                return self.reply(camera.status())

            if url.path == "/api/inventory/backup":
                return self.reply(
                    _inventory_backup_bytes(),
                    "application/zip",
                    headers={"Content-Disposition": 'attachment; filename="ada-inventory-backup.zip"'},
                )

            if url.path.startswith("/api/inventory/projects/"):
                parts = url.path.split("/")
                if len(parts) == 5:
                    project_id = unquote(parts[4])
                    return self.reply(inventory_parts.report(project_id))
                if len(parts) == 6 and parts[5] == "export":
                    project_id = unquote(parts[4])
                    current = inventory_parts.report(project_id)
                    content = f"<!-- Live stock export: {now()} -->\n\n" + current["display_content"]
                    return self.reply(
                        content.encode("utf-8"),
                        "text/markdown; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="Parts list - current stock.md"'},
                    )

            if url.path == "/api/printing/status":
                svc = get_printing_service()
                jobs = _run_print_coro(svc.db("list"))
                return self.reply({"printer": svc.cached, "settings": svc.settings().model_dump(), "jobs": jobs})

            if url.path.startswith("/api/printing/projects/") and url.path.count("/") == 4:
                project_id = unquote(url.path.split("/")[4])
                revision_id = query.get("revision_id", [""])[0]
                return self.reply(plate.catalogue(project_id, revision_id))

            if url.path.startswith("/api/printing/jobs/"):
                parts = url.path.split("/")
                svc = get_printing_service()
                if len(parts) == 5:
                    job_id = unquote(parts[4])
                    return self.reply(_run_print_coro(svc.db("get", job_id)))
                if len(parts) == 6 and parts[5] == "preview":
                    job_id = unquote(parts[4])
                    job = _run_print_coro(svc.db("get", job_id))
                    if not job.get("summary"):
                        return self.reply({"detail": "Preview is not ready."}, code=404)
                    path = svc.root / job["id"] / "output/preview.json"
                    if path.is_symlink() or not path.is_file():
                        return self.reply({"detail": "Preview is not available."}, code=404)
                    return self.reply(path.read_bytes(), "application/json")
                if len(parts) == 6 and parts[5] == "gcode":
                    job_id = unquote(parts[4])
                    job = _run_print_coro(svc.db("get", job_id))
                    if not job.get("summary"):
                        return self.reply({"detail": "Slice this plate first."}, code=404)
                    gcode_path = svc.root / job["id"] / "output/print.gcode"
                    if not gcode_path.is_file():
                        return self.reply({"detail": "G-code is not available."}, code=404)
                    return self.reply(
                        gcode_path.read_bytes(),
                        "application/octet-stream",
                        headers={"Content-Disposition": f'attachment; filename="ada-{job["id"]}.gcode"'},
                    )

            return self.reply({"detail": "Resource not found."}, code=404)
        except KeyError as exc:
            return self.reply({"detail": str(exc) or "Not found."}, code=404)
        except (WorkspaceError, ValidationError, ValueError, IndexError) as exc:
            return self.reply({"detail": str(exc)}, code=422)
        except (OSError, sqlite3.Error) as exc:
            return self.reply({"detail": str(exc)}, code=404)

    def do_POST(self):
        if not self.authorised():
            return self.reply({"detail": "Unauthorized"}, code=403)

        url = urlsplit(self.path)
        query = parse_qs(url.query)

        # Raw binary upload route
        if url.path.startswith("/api/projects/") and url.path.endswith("/upload"):
            parts = url.path.split("/")
            if len(parts) == 5:
                project_id = unquote(parts[3])
                rel_path = query.get("path", [""])[0]
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    return self.reply({"detail": "Invalid Content-Length"}, code=400)
                if size > MAX_FILE:
                    return self.reply({"detail": "Files must be no larger than 20 MB."}, code=413)
                try:
                    data = self.rfile.read(size) if size > 0 else b""
                    result = store.upload(project_id, rel_path, data)
                    status = start_initial_demo(store, project_id)
                    return self.reply({**result, **({"image_generation": status} if status else {})})
                except WorkspaceError as exc:
                    return self.reply({"detail": str(exc)}, code=422)
                except OSError as exc:
                    return self.reply({"detail": str(exc)}, code=500)

        try:
            body = self._read_json_body()
        except Exception as exc:  # noqa: BLE001
            return self.reply({"detail": f"Invalid JSON payload: {exc}"}, code=400)

        try:
            if url.path == "/api/workspace/action":
                name = body.get("name", "")
                if name == "inspect_image":
                    return self.reply({"detail": "Open the image preview in the workspace."}, code=422)
                args = body.get("arguments", {})
                return self.reply({"result": run_action(name, args)})

            if url.path == "/api/voice/action":
                action = body.get("action")
                value = body.get("value")
                amount = body.get("amount")
                PENDING_VOICE_ACTIONS.append(
                    {
                        "id": secrets.token_hex(8),
                        "action": action,
                        "value": value,
                        "amount": amount,
                        "timestamp": time.time(),
                    }
                )
                if action == "set_volume" and amount is not None:
                    save_audio_preferences(AudioPreferencesUpdate(volume=float(amount) / 100.0))
                elif action == "set_motion" and value in {"reduced", "full"}:
                    save_audio_preferences(AudioPreferencesUpdate(reduced_motion=(value == "reduced")))
                elif action == "set_voice" and value in VOICES:
                    save_voice(VoiceSelection(voice=value))
                return self.reply({"ok": True, "action": action, "value": value, "amount": amount})

            if url.path == "/api/settings":
                save_settings(Settings.model_validate(body))
                return self.reply(self._settings_payload())

            if url.path == "/api/settings/voice":
                voice = body.get("voice")
                if voice not in VOICES:
                    return self.reply({"detail": "Unsupported voice"}, code=422)
                save_voice(VoiceSelection(voice=voice))
                return self.reply({"settings": read_settings().model_dump(), "voices": VOICES})

            if url.path == "/api/settings/instructions/reset":
                reset_instructions()
                return self.reply({"settings": read_settings().model_dump(), "default": read_default_instructions()})

            if url.path == "/api/settings/instructions/default":
                inst = body.get("instructions", "")
                save_instructions(InstructionsUpdate(instructions=inst), make_default=True)
                return self.reply({"settings": read_settings().model_dump()})

            if url.path == "/api/exit":
                return self.reply({"ok": True, "kiosk": False})

            if url.path == "/api/inventory/action":
                return self.reply(
                    inventory_change(body.get("operation"), body.get("data"), body.get("request_id") or uuid4().hex)
                )

            if url.path == "/api/inventory/scans":
                mode = body.get("mode", "add")
                location = body.get("location", "")
                request_id = body.get("request_id") or uuid4().hex
                return self.reply(start_scan(mode=mode, location=location, request_id=request_id))

            if url.path.startswith("/api/inventory/scans/") and url.path.endswith("/refine"):
                parts = url.path.split("/")
                if len(parts) == 6:
                    scan_id = unquote(parts[4])
                    return self.reply(
                        refine_scan(
                            scan_id,
                            row_id=body["row_id"],
                            expected_revision=body["expected_revision"],
                            capture_new=bool(body.get("capture_new", False)),
                            request_id=body.get("request_id") or uuid4().hex,
                        )
                    )

            if url.path == "/api/inventory/camera":
                settings = camera.CameraSettings.model_validate(body)
                return self.reply(camera.save_settings(settings.model_dump()))

            if url.path == "/api/inventory/camera/preview":
                data, source = camera.capture()
                return self.reply(
                    data,
                    "image/jpeg",
                    headers={
                        "X-Ada-Camera": source["source"],
                        "X-Ada-Camera-Fallback": str(source["fallback"]).lower(),
                    },
                )

            if url.path == "/api/inventory/restore":
                import base64

                archive = base64.b64decode(body["archive_base64"])
                return self.reply(restore_archive(archive, body["destination"]))

            if url.path == "/api/printing/inspect":
                req = PrintRequest.model_validate(body)
                return self.reply(plate.inspect(req.model_dump()))

            if url.path == "/api/printing/arrange":
                req = PrintRequest.model_validate(body)
                return self.reply(plate.inspect(req.model_dump(), auto_arrange=True))

            if url.path == "/api/printing/test":
                return self.reply(_run_print_coro(get_printing_service().status()))

            if url.path == "/api/printing/settings":
                settings = PrinterSettings.model_validate(body)
                return self.reply(_run_print_coro(get_printing_service().save_settings(settings)))

            if url.path == "/api/printing/jobs":
                req = PrintRequest.model_validate(body)
                key = self.headers.get("Idempotency-Key") or uuid4().hex
                if not 1 <= len(key) <= 160:
                    return self.reply({"detail": "Invalid request identifier."}, code=400)
                job = _run_print_coro(get_printing_service().create(req.model_dump(), "http:" + key))
                return self.reply(job, code=202)

            if url.path == "/api/printing/control":
                ctrl = ControlRequest.model_validate(body)
                return self.reply(_run_print_coro(get_printing_service().control(ctrl.action, ctrl.filename)))

            if url.path.startswith("/api/printing/jobs/"):
                parts = url.path.split("/")
                svc = get_printing_service()
                if len(parts) == 6:
                    job_id, op = unquote(parts[4]), parts[5]
                    if op == "upload":
                        review = ReviewRequest.model_validate(body)
                        return self.reply(_run_print_coro(svc.upload(job_id, review.fingerprint)))
                    if op == "start":
                        start = StartRequest.model_validate(body)
                        return self.reply(_run_print_coro(svc.start(job_id, start)))
                    if op == "resolve":
                        return self.reply(_run_print_coro(svc.resolve(job_id)))
                    if op == "verify":
                        return self.reply(_run_print_coro(svc.verify(job_id)))

            return self.reply({"detail": "Endpoint not found"}, code=404)
        except KeyError as exc:
            return self.reply({"detail": str(exc) or "Not found."}, code=404)
        except ValueError as exc:
            return self.reply({"detail": str(exc)}, code=409 if url.path.startswith("/api/printing/") else 422)
        except Exception as exc:  # noqa: BLE001 - HTTP boundary surfaces contained validation/runtime errors.
            return self.reply({"detail": str(exc)}, code=422)

    def do_PATCH(self):
        if not self.authorised():
            return self.reply({"detail": "Unauthorized"}, code=403)

        url = urlsplit(self.path)
        try:
            body = self._read_json_body()
        except Exception as exc:  # noqa: BLE001
            return self.reply({"detail": f"Invalid JSON payload: {exc}"}, code=400)

        try:
            if url.path == "/api/settings/audio":
                vol = float(body["volume"]) if "volume" in body and body["volume"] is not None else None
                red = bool(body["reduced_motion"]) if "reduced_motion" in body and body["reduced_motion"] is not None else None
                pause = bool(body.get("pause_microphone_while_speaking", False))
                save_audio_preferences(
                    AudioPreferencesUpdate(volume=vol, reduced_motion=red, pause_microphone_while_speaking=pause)
                )
                return self.reply(self._settings_payload())

            if url.path == "/api/settings/voice":
                voice = body.get("voice")
                if voice not in VOICES:
                    return self.reply({"detail": "Unsupported voice"}, code=422)
                save_voice(VoiceSelection(voice=voice))
                return self.reply({"settings": read_settings().model_dump(), "voices": VOICES})

            if url.path == "/api/settings/instructions":
                inst = body.get("instructions", "")
                save_instructions(InstructionsUpdate(instructions=inst))
                return self.reply({"settings": read_settings().model_dump()})

            if url.path == "/api/settings/instructions/default":
                inst = body.get("instructions", "")
                save_instructions(InstructionsUpdate(instructions=inst), make_default=True)
                return self.reply({"settings": read_settings().model_dump()})

            return self.reply({"detail": "Endpoint not found"}, code=404)
        except Exception as exc:  # noqa: BLE001
            return self.reply({"detail": str(exc)}, code=422)


def sample():
    if store.projects():
        return
    project = store.execute(
        "create_project",
        {
            "name": "JARVIS Workspace · Core",
            "brief": "Integrated Voice, Spatial 3D CAD, Inventory & Dynamic Constellation HUD for Omarchy OS.",
            "auto_demo_image": False,
        },
    )
    pid = project["id"]
    store.execute(
        "write_file",
        {
            "project_id": pid,
            "path": "Plan.md",
            "content": (
                "# JARVIS Core Spatial Architecture\n\n"
                "## 1. Web Audio API Pipeline\n"
                "Integrate microphone speech capture and high-fidelity speech playback with zero-latency streaming worklets.\n\n"
                "## 2. WebGL createVoiceCore\n"
                "Render geodesic Arc Reactor core with bloom pass and dynamic particle halo; Canvas fallback on context loss.\n\n"
                "## 3. VoiceUIAction Engine\n"
                "Process vocal commands for volume, reduced motion, voice selection, and constellation UI panel toggles."
            ),
        },
    )
    for kind, title in [
        ("idea", "PipeWire PCM Echo Cancellation"),
        ("idea", "WebGL Core with Canvas Fallback"),
        ("decision", "Omarchy OS Hyprland Spatial Placement"),
        ("task", "Mount Constellation Widget Engine"),
        ("task", "Verify VoiceUIAction Command Routing"),
    ]:
        store.execute("save_card", {"project_id": pid, "kind": kind, "title": title})


def start_http_server(
    host: str = "127.0.0.1", port: int | None = None
) -> tuple[ThreadingHTTPServer, threading.Thread]:
    if port is None:
        port = int(os.getenv("JARVIS_ADA_PORT", "8899"))
    _recover_services()
    server = ThreadingHTTPServer((host, port), DesktopRequestHandler)
    server.host = f"{host}:{server.server_port}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def main():
    if os.getenv("JARVIS_ADA_SAMPLE", "1") == "1":
        try:
            sample()
        except Exception as e:  # noqa: BLE001
            print(f"[Warning] Failed to seed sample project: {e}", file=sys.stderr)

    port = int(os.getenv("JARVIS_ADA_PORT", "8899"))
    for i, arg in enumerate(sys.argv[1:]):
        if arg == "--port" and i + 2 <= len(sys.argv[1:]):
            port = int(sys.argv[i + 2])
    server, _thread = start_http_server("127.0.0.1", port)
    print("============================================================")
    print("  JARVIS ADA Desktop & Maker Suite Active")
    print(f"  URL: http://{server.host}/{TOKEN}")
    print(f"  Directory: {ROOT}")
    print("============================================================")

    has_display = bool(os.getenv("WAYLAND_DISPLAY") or os.getenv("DISPLAY"))
    serve_only = "--serve-only" in sys.argv or "--headless" in sys.argv

    if not has_display or serve_only:
        print("[JARVIS] Running in serve-only headless mode.")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            print("\nShutting down server.")
            server.shutdown()
        return

    try:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("GtkLayerShell", "0.1")
        gi.require_version("WebKit2", "4.1")
        from gi.repository import Gtk, GtkLayerShell, WebKit2

        window = Gtk.Window()
        GtkLayerShell.init_for_window(window)
        GtkLayerShell.set_namespace(window, "jarvis-ada")
        GtkLayerShell.set_layer(window, GtkLayerShell.Layer.BOTTOM)
        GtkLayerShell.set_keyboard_mode(window, GtkLayerShell.KeyboardMode.ON_DEMAND)
        for edge in (
            GtkLayerShell.Edge.LEFT,
            GtkLayerShell.Edge.RIGHT,
            GtkLayerShell.Edge.TOP,
            GtkLayerShell.Edge.BOTTOM,
        ):
            GtkLayerShell.set_anchor(window, edge, True)
        web = WebKit2.WebView.new_with_context(WebKit2.WebContext.new_ephemeral())
        window.add(web)
        web.load_uri(f"http://{server.host}/{TOKEN}")
        window.connect("destroy", Gtk.main_quit)
        window.show_all()
        Gtk.main()
    except Exception as e:  # noqa: BLE001
        print(f"[JARVIS Gtk Warning] Desktop GUI layer skipped: {e}. Keeping HTTP server active.", file=sys.stderr)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            server.shutdown()


if __name__ == "__main__":
    main()
