"""Small, fixed-endpoint client for the isolated NOCA computer controller."""

from __future__ import annotations

import base64
import binascii
import hashlib
import http.client
import json
import os
import re
import ssl
import stat
import urllib.error
import urllib.request
from pathlib import Path

from . import guardian

_URL = "https://127.0.0.1:8000"
_TIMEOUT = 10
_MAX_BODY = 32 * 1024 * 1024
_MAX_PNG = 24 * 1024 * 1024
_MAX_TOKEN = 4096
_STATE_ID = re.compile(r"state_[A-Za-z0-9_-]{4,122}\Z")
_ARTIFACT_ID = re.compile(r"artifact_[A-Za-z0-9_-]{4,119}\Z")
_TOKEN = re.compile(r"[\x21-\x7e]{1,4096}\Z")
_PNG = b"\x89PNG\r\n\x1a\n"


class NocaError(RuntimeError):
    """Safe, non-sensitive controller or protocol error."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Client:
    def __init__(self):
        config_home = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        config = config_home / "jarvis" / "noca"
        try:
            uid = os.getuid()
            for directory in (config_home, config_home / "jarvis", config):
                info = directory.lstat()
                if (not stat.S_ISDIR(info.st_mode) or info.st_uid != uid
                        or info.st_mode & 0o022):
                    raise NocaError("NOCA configuration directory is not trusted")
            token_path, ca_path = config / "token", config / "ca.pem"
            token_info = token_path.lstat()
            ca_info = ca_path.lstat()
            if (not stat.S_ISREG(token_info.st_mode) or token_info.st_uid != uid
                    or token_info.st_mode & 0o077 or token_info.st_size > _MAX_TOKEN):
                raise NocaError("NOCA token file must be a private regular file")
            if (not stat.S_ISREG(ca_info.st_mode) or ca_info.st_uid != uid
                    or ca_info.st_mode & 0o022):
                raise NocaError("NOCA CA file is not trusted")
            token = token_path.read_text(encoding="ascii").strip()
            if not _TOKEN.fullmatch(token):
                raise NocaError("NOCA token file is invalid")
            context = ssl.create_default_context(cafile=str(ca_path))
        except NocaError:
            raise
        except (OSError, UnicodeError, ValueError) as exc:
            raise NocaError("NOCA credentials are unavailable or invalid") from exc
        self._token = token
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _NoRedirect(),
            urllib.request.HTTPSHandler(context=context)
        )

    def _request(self, path: str, *, method="GET", body=None, accept="application/json"):
        headers = {"Authorization": "Bearer " + self._token, "Accept": accept}
        if body is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(_URL + path, data=body, headers=headers, method=method)
        try:
            with self._opener.open(request, timeout=_TIMEOUT) as response:
                if response.status != 200:
                    raise NocaError("NOCA returned an unexpected status")
                data = response.read(_MAX_BODY + 1)
                if len(data) > _MAX_BODY:
                    raise NocaError("NOCA response exceeds size limit")
                return response.headers.get("Content-Type", "").split(";", 1)[0].lower(), data
        except urllib.error.HTTPError as exc:
            raise NocaError("NOCA request was rejected") from exc
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as exc:
            raise NocaError("NOCA request failed") from exc


    @staticmethod
    def _json(data):
        try:
            value = json.loads(data)
        except (ValueError, UnicodeError, RecursionError) as exc:
            raise NocaError("NOCA returned malformed JSON") from exc
        if not isinstance(value, dict) or value.get("ok") is not True or not isinstance(value.get("data"), dict):
            raise NocaError("NOCA returned an invalid response")
        return value["data"]

    @staticmethod
    def _png(data):
        if len(data) > _MAX_PNG or not data.startswith(_PNG):
            raise NocaError("NOCA returned an invalid PNG")
        return data

    def observe(self) -> tuple[str, bytes]:
        epoch = guardian.check_action("gui_input", {})
        _, response = self._request("/screenshot/?media_type=image/png")
        data = self._json(response)
        try:
            state = data["state"]
            if not isinstance(state, dict):
                raise TypeError
            state_id = state["header"]["state_id"]
            image = state["image"]
            if not isinstance(image, dict) or not isinstance(state_id, str) or not _STATE_ID.fullmatch(state_id):
                raise ValueError
            if image["disposition"] == "inline":
                png = base64.b64decode(image["base64"], validate=True)
                if image["media_type"] != "image/png":
                    raise ValueError
            elif image["disposition"] == "artifact":
                artifact_id = image["artifact_id"]
                if not isinstance(artifact_id, str) or not _ARTIFACT_ID.fullmatch(artifact_id):
                    raise ValueError
                epoch = guardian.check_action("gui_input", {}, epoch=epoch)
                media, png = self._request("/artifacts/" + artifact_id, accept="image/png")
                if media != "image/png":
                    raise ValueError
            else:
                raise ValueError
            png = self._png(png)
            if image.get("decoded_bytes") != len(png) or image.get("sha256") != hashlib.sha256(png).hexdigest():
                raise ValueError
            return state_id, png
        except (KeyError, TypeError, ValueError, binascii.Error) as exc:
            raise NocaError("NOCA returned invalid screenshot data") from exc

    def click(self, state_id: str, x: int, y: int, *, epoch=None) -> None:
        if not isinstance(state_id, str) or not _STATE_ID.fullmatch(state_id):
            raise NocaError("State ID is invalid")
        if type(x) is not int or type(y) is not int or x < 0 or y < 0:
            raise NocaError("Click coordinates must be non-negative integers")
        body = json.dumps({
            "state_id": state_id,
            "actions": [{"action": "click", "button": "left", "count": 1,
                         "target": {"point": {"space": "capture_px", "x": x, "y": y}}}],
        }, separators=(",", ":")).encode()
        guardian.check_action("gui_input", {}, epoch=epoch)
        _, response = self._request("/actions", method="POST", body=body)
        try:
            data = self._json(response)
            results = data["results"]
            if (data.get("base_state_id") != state_id or data.get("replayed_result") is not False
                    or data.get("stop_reason") is not None or not isinstance(results, list)
                    or len(results) != 1):
                raise ValueError
            receipt = results[0]
            if not isinstance(receipt, dict):
                raise TypeError
            execution = receipt["execution"]
            if (receipt["action"] != "click" or receipt["admitted"] is not True
                    or receipt["grounded"] is not True or receipt["dispatched"] is not True
                    or receipt.get("error") is not None or not isinstance(execution, dict)
                    or execution.get("status") != "dispatched"):
                raise ValueError
        except (KeyError, TypeError, ValueError) as exc:
            raise NocaError("NOCA did not confirm click dispatch") from exc

