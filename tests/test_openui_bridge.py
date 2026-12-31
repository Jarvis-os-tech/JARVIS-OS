"""Integration tests wiring OpenUI Lang into JARVIS-OS's native widget store."""
from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from skills.domains.widgets import WidgetsDomain
from skills.errors import SkillError
from widgets import openui_bridge, store
from widgets.openui_lang import Parser


def _isolated_dirs():
    tmp = Path(tempfile.mkdtemp(prefix="jarvis-openui-test-"))
    state_dir = tmp / "state"
    run_dir = tmp / "run"
    for p in (state_dir, run_dir, run_dir / "assets"):
        p.mkdir(parents=True, mode=0o700)
        p.chmod(0o700)
    return tmp, state_dir, run_dir


class OpenUIIntegrationTest(unittest.TestCase):
    def setUp(self):
        self.tmp, self.state_dir, self.run_dir = _isolated_dirs()
        self.ws = store.WidgetStore(
            path=self.state_dir / "session.json",
            snapshot=self.run_dir / "widgets.json",
            request=self.run_dir / "widget-request.json",
        )

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_streaming_bridge_presents_cohesive_view_in_jarvis_store(self):
        bridge = openui_bridge.OpenUIWidgetBridge(widget_store=self.ws, title="System")
        out1 = bridge.feed('root = Stack([h, m])\n', complete=False)
        self.assertEqual(out1["status"]["mounted"], 1)
        out2 = bridge.feed('h = CardHeader("Status")\nm = Metric("CPU", 42, "%")\n', complete=True)
        self.assertEqual(out2["errors"], [])
        self.assertFalse(out2["incomplete"])
        self.assertGreater(out2["actions"][0]["revision"], out1["actions"][0]["revision"])
        card = self.ws.visible_widgets()[0]
        self.assertEqual(card["kind"], "view")
        self.assertEqual(card["data"]["layout"]["children"][1], {"type": "metric", "label": "CPU", "value": "42%"})
        self.assertEqual(card["expires_at"], 0)

    def test_barge_in_reset_keeps_next_turn_clean(self):
        p = Parser()
        p.feed('stale = CardHeader("Old')
        p.reset()
        res = p.feed('root = CardHeader("Fresh")\n')
        self.assertFalse(res.incomplete)
        self.assertNotIn("stale", res.elements)
        self.assertIn("root", res.elements)

    def test_image_path_outside_runtime_rejected(self):
        outside = self.tmp / "outside.png"
        outside.write_bytes(b"\x89PNG\r\n\x1a\n")
        with patch.dict(os.environ, {
                "XDG_RUNTIME_DIR": str(self.run_dir), "XDG_STATE_HOME": str(self.state_dir.parent)}):
            with self.assertRaisesRegex(ValueError, "runtime assets"):
                store.validate("image", {"source": outside.as_uri()}, compiled=True)
            action, errors, _ = openui_bridge.compile_openui(f'root = Image("{outside}", "bad")\n')
        self.assertIsNone(action)
        self.assertTrue(any("runtime assets" in e for e in errors))

    def test_reference_expansion_has_a_work_budget(self):
        elements = {"leaf": openui_bridge.Node(type="literal", value="x")}
        for index in range(13):
            elements[f"n{index}"] = openui_bridge.Node(
                type="array",
                children=[openui_bridge.Node(type="ref", name="leaf" if index == 0 else f"n{index - 1}")] * 2,
            )
        with self.assertRaisesRegex(ValueError, "expansion exceeds"):
            openui_bridge._eval_value(openui_bridge.Node(type="ref", name="n12"), elements)
    def test_skill_adapter_presents_compiled_openui_in_native_store(self):
        domain = WidgetsDomain()
        schema = asyncio.run(domain._adapter_widget_schema())
        self.assertIn("openui_lang", schema)

        @contextmanager
        def locked_store():
            yield self.ws

        with patch("widgets.openui_bridge.store.locked_store", locked_store):
            res = asyncio.run(domain._adapter_show_openui(
                'root = Stack([h, p])\nh = CardHeader("Pick")\np = Choices("One?", ["A", "B"])\n',
                title="Choice Card",
                widget_id="voice_pick",
            ))
        self.assertEqual(res["status"], "presented")
        self.assertTrue(res["visible"])
        self.assertEqual(res["id"], "voice_pick")
        self.assertEqual(res["revision"], 1)
        card, = self.ws.visible_widgets()
        self.assertEqual(card["title"], "Choice Card")
        self.assertEqual(card["expires_at"], 0)
        self.assertTrue(any(node["type"] == "choice" for node in card["data"]["layout"]["children"]))


    def test_only_explicit_reopen_advances_a_dismissed_card(self):
        bridge = openui_bridge.OpenUIWidgetBridge(widget_store=self.ws)
        source = 'root = Stack([TextContent("Ready")])\n'
        bridge.feed(source, widget_id='status', complete=True, revision=7)
        self.ws.manage('status', 'dismiss')
        for revision, reopen in ((8, False), (7, True), (9, True)):
            bridge.reset()
            result = bridge.feed(source, widget_id='status', complete=True, revision=revision, reopen=reopen)
            self.assertEqual(bool(result['errors']), revision != 9)
        self.assertEqual([card['revision'] for card in self.ws.visible_widgets()], [9])

    def test_validated_inline_image_and_no_partial_mount_on_error(self):
        with patch.dict(os.environ, {
                'XDG_RUNTIME_DIR': str(self.run_dir), 'XDG_STATE_HOME': str(self.state_dir.parent)}):
            assets = store.runtime_dir() / 'assets'
            assets.mkdir()
            image = assets / 'safe #1.png'
            image.touch()
            bridge = openui_bridge.OpenUIWidgetBridge(widget_store=self.ws)
            source = 'root = Stack([TextContent("Source"), Image("%s", "Preview")])\n'
            outside = self.tmp / 'outside.png'
            outside.touch()
            (assets / 'linked.png').symlink_to(outside)
            rejected = bridge.feed(source % (assets / 'linked.png'), complete=True)
            self.assertTrue(rejected['errors'])
            self.assertFalse(self.ws.visible_widgets())
            bridge.reset()
            self.assertFalse(bridge.feed(source % image, complete=True)['errors'])
            node = self.ws.visible_widgets()[0]['data']['layout']['children'][1]
            self.assertEqual(node['source'], image.as_uri())
            self.assertEqual(node['caption'], 'Preview')

    def test_active_content_and_oversized_stream_never_mount(self):
        for text in ('<script>alert(1)</script>', 'import QtQuick', 'javascript:alert(1)'):
            with self.assertRaises(ValueError):
                Parser().parse(f'root = TextContent("{text}")')
        parser = Parser()
        parser.feed(' ' * 15999)
        with self.assertRaises(ValueError):
            parser.feed('అ')

    def test_openui_source_has_a_hard_size_limit(self):
        domain = WidgetsDomain()
        with self.assertRaisesRegex(SkillError, "16 KiB"):
            asyncio.run(domain._adapter_show_openui(" " * 16_001))

if __name__ == "__main__":
    unittest.main()
