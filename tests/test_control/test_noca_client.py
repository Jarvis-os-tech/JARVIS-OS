import base64
import hashlib
import json
import os
import tempfile
import unittest
from unittest.mock import Mock, patch

from control import noca_client


PNG = b"\x89PNG\r\n\x1a\nfixture"
STATE = "state_abcd"


def envelope(data):
    return json.dumps({"ok": True, "data": data}).encode()


def state_image(payload):
    return {"header": {"state_id": STATE}, "image": payload}


def inline():
    return {"disposition": "inline", "media_type": "image/png",
            "base64": base64.b64encode(PNG).decode(), "decoded_bytes": len(PNG),
            "sha256": hashlib.sha256(PNG).hexdigest()}


class NocaClientTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        config = os.path.join(self.tmp.name, "jarvis", "noca")
        os.makedirs(config)
        with open(os.path.join(config, "token"), "w", encoding="utf-8") as f:
            f.write("fixture-secret")
        os.chmod(os.path.join(config, "token"), 0o600)
        with open(os.path.join(config, "ca.pem"), "w", encoding="ascii") as f:
            f.write("not parsed by mocked transport")
        self.env = patch.dict(os.environ, {"XDG_CONFIG_HOME": self.tmp.name})
        self.env.start()
        self.addCleanup(self.env.stop)

    def client(self):
        with patch.object(noca_client.ssl, "create_default_context"):
            return noca_client.Client()

    def mock_requests(self, client, *responses):
        pending = list(responses)

        def open_request(request, timeout):
            media, body = pending.pop(0)
            response = Mock(status=200, headers={"Content-Type": media})
            response.read.return_value = body
            response.__enter__ = lambda _: response
            response.__exit__ = lambda *_: None
            return response
        client._opener = Mock()
        client._opener.open = Mock(side_effect=open_request)

    def test_observe_inline_png(self):
        client = self.client()
        self.mock_requests(client, ("application/json", envelope({"state": state_image(inline())})))
        with patch.object(noca_client.guardian, "check_action") as gate:
            self.assertEqual(client.observe(), (STATE, PNG))
        gate.assert_called_once_with("gui_input", {})

    def test_observe_artifact_checks_media_and_hash(self):
        payload = {"disposition": "artifact", "artifact_id": "artifact_abcd",
                   "media_type": "image/png", "decoded_bytes": len(PNG),
                   "sha256": hashlib.sha256(PNG).hexdigest()}
        client = self.client()
        self.mock_requests(client, ("application/json", envelope({"state": state_image(payload)})),
                           ("image/png", PNG))
        with patch.object(noca_client.guardian, "check_action", return_value=11) as gate:
            self.assertEqual(client.observe(), (STATE, PNG))
        self.assertEqual(gate.call_args_list, [
            unittest.mock.call("gui_input", {}),
            unittest.mock.call("gui_input", {}, epoch=11),
        ])
        self.assertEqual(client._opener.open.call_args.args[0].full_url,
                         "https://127.0.0.1:8000/artifacts/artifact_abcd")

    def test_observe_rejects_bad_integrity_and_artifact_id(self):
        for payload in ({**inline(), "sha256": "0" * 64},
                        {"disposition": "artifact", "artifact_id": "../secret"}):
            client = self.client()
            self.mock_requests(client, ("application/json", envelope({"state": state_image(payload)})))
            with patch.object(noca_client.guardian, "check_action"), self.assertRaises(noca_client.NocaError):
                client.observe()

    def test_click_sends_single_state_bound_left_capture_click(self):
        receipt = {"index": 0, "action": "click", "admitted": True, "grounded": True,
                   "dispatched": True, "execution": {"status": "dispatched"}, "error": None}
        client = self.client()
        self.mock_requests(client, ("application/json", envelope({
            "base_state_id": STATE, "replayed_result": False, "stopped_after": 0,
            "results": [receipt]})))
        with patch.object(noca_client.guardian, "check_action") as gate:
            self.assertIsNone(client.click(STATE, 12, 34, epoch=7))
        gate.assert_called_once_with("gui_input", {}, epoch=7)
        request = client._opener.open.call_args.args[0]
        self.assertEqual(request.full_url, "https://127.0.0.1:8000/actions")
        self.assertEqual(json.loads(request.data), {"state_id": STATE, "actions": [{
            "action": "click", "button": "left", "count": 1,
            "target": {"point": {"space": "capture_px", "x": 12, "y": 34}}}]})

    def test_click_refuses_bad_or_unconfirmed_receipt(self):
        for data in ({"base_state_id": "state_other", "replayed_result": False, "results": []},
                     {"base_state_id": STATE, "replayed_result": True, "results": [{
                         "action": "click", "admitted": True, "grounded": True,
                         "dispatched": True, "error": None}]},
                     {"base_state_id": STATE, "replayed_result": False, "stop_reason": "failed",
                      "results": [{"action": "click", "admitted": True, "grounded": True,
                                   "dispatched": True, "execution": {"status": "dispatched"},
                                   "error": None}]},
                     {"base_state_id": STATE, "replayed_result": False, "results": [{
                         "action": "click", "admitted": True, "grounded": True,
                         "dispatched": True, "execution": {"status": "failed"}, "error": None}]},
                     {"base_state_id": STATE, "replayed_result": False, "results": [{
                         "action": "click", "admitted": True, "grounded": True,
                         "dispatched": True, "execution": {"status": "dispatched"},
                         "error": {"code": "failed"}}]},
                     {"base_state_id": STATE, "replayed_result": False, "results": [None]}):
            client = self.client()
            self.mock_requests(client, ("application/json", envelope(data)))
            with patch.object(noca_client.guardian, "check_action"), self.assertRaises(noca_client.NocaError):
                client.click(STATE, 1, 2)

    def test_rejects_credentials_and_does_not_contact_on_guardian_denial(self):
        config = os.path.join(self.tmp.name, "jarvis", "noca", "token")
        os.chmod(config, 0o644)
        with patch.object(noca_client.ssl, "create_default_context"), self.assertRaises(noca_client.NocaError):
            noca_client.Client()
        os.chmod(config, 0o600)
        client = self.client()
        with patch.object(noca_client.guardian, "check_action", side_effect=PermissionError("denied")):
            with self.assertRaises(PermissionError):
                client.click(STATE, 1, 2)
        client._opener = Mock()
        self.assertFalse(client._opener.open.called)

    def test_rejects_deep_json_and_non_dict_image(self):
        client = self.client()
        with self.assertRaises(noca_client.NocaError):
            client._json(b"[" * 2000 + b"0" + b"]" * 2000)
        self.mock_requests(client, ("application/json", envelope({"state": {
            "header": {"state_id": STATE}, "image": []}})))
        with patch.object(noca_client.guardian, "check_action"), self.assertRaises(noca_client.NocaError):
            client.observe()

    def test_opener_ignores_environment_proxies(self):
        with patch.dict(os.environ, {"HTTPS_PROXY": "http://invalid.example:8080"}):
            client = self.client()
        assert all(
            not (isinstance(handler, noca_client.urllib.request.ProxyHandler) and handler.proxies)
            for handler in client._opener.handlers
        )

    def test_rejects_symlinked_token(self):
        config = os.path.join(self.tmp.name, "jarvis", "noca")
        token_path = os.path.join(config, "token")
        os.unlink(token_path)
        outside = os.path.join(self.tmp.name, "outside-token")
        with open(outside, "w", encoding="ascii") as f:
            f.write("safe-token")
        os.symlink(outside, token_path)
        with patch.object(noca_client.ssl, "create_default_context"), self.assertRaises(noca_client.NocaError):
            noca_client.Client()

    def test_malformed_json_is_safe_error(self):
        client = self.client()
        self.mock_requests(client, ("application/json", b"not json"))
        with patch.object(noca_client.guardian, "check_action"), self.assertRaises(noca_client.NocaError) as error:
            client.observe()
        self.assertNotIn("fixture-secret", str(error.exception))


if __name__ == "__main__":
    unittest.main()
