"""Tests for the openui-gui prototype (OpenUI Lang -> native widgets)."""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "python"))

import backend
import protocol
import store
from bridge import (
    COMPONENT_TO_KIND,
    OpenUIWidgetBridge,
    compile_root,
    library_prompt,
    map_tree,
)
from openui_lang import Parser

# Minimal valid 1x1 PNG bytes for image widget fixture tests.
_TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\rIDATx\x9cc`\x00\x00\x00"
    b"\x02\x00\x01\xe2!\xbc3\x00\x00\x00\x00IEND\xaeB`\x82"
)


def isolated_env(ns: str = "openui-test") -> tuple[Path, Path, Path]:
    tmp = Path(tempfile.mkdtemp(prefix="openui-gui-test-"))
    os.environ["OPENUI_NAMESPACE"] = ns
    os.environ["XDG_STATE_HOME"] = str(tmp / "state")
    os.environ["XDG_RUNTIME_DIR"] = str(tmp / "run")
    os.environ.pop("OPENUI_ASSET_DIRS", None)
    run_ns = tmp / "run" / ns
    state_ns = tmp / "state" / ns / "widget-session"
    for p in (tmp / "run", run_ns, run_ns / "assets", run_ns / "sculta",
              tmp / "state", tmp / "state" / ns, state_ns):
        p.mkdir(parents=True, exist_ok=True, mode=0o700)
        p.chmod(0o700)
    return tmp, run_ns, state_ns


class ParserTest(unittest.TestCase):
    def setUp(self):
        self.p = Parser(root_name="root")

    def test_simple_stack(self):
        res = self.p.feed('root = Stack([header, content])\n')
        self.assertFalse(res.incomplete)
        self.assertIsNotNone(res.root)
        self.assertEqual(res.root.type, "Stack")
        # Array argument stays intact instead of flattening.
        self.assertEqual(len(res.root.children), 1)
        self.assertEqual(res.root.children[0].type, "array")
        self.assertEqual(len(res.root.children[0].children), 2)
        self.assertEqual(res.root.children[0].children[0].type, "ref")
        self.assertEqual(res.root.children[0].children[0].name, "header")

    def test_component_with_string_arg(self):
        res = self.p.feed('header = CardHeader("Hello")\n')
        self.assertFalse(res.incomplete)
        node = res.elements["header"]
        self.assertEqual(node.type, "CardHeader")
        self.assertEqual(node.children[0].name, "Hello")
        self.assertEqual(node.children[0].value, "Hello")

    def test_streaming_accumulates_chunks(self):
        r1 = self.p.feed('root = Stack([header])\n')
        self.assertFalse(r1.incomplete)
        r2 = self.p.feed('header = CardHeader("Hi")\n')
        self.assertFalse(r2.incomplete)
        self.assertIn("root", r2.elements)
        self.assertIn("header", r2.elements)
        self.assertEqual(r2.elements["header"].children[0].value, "Hi")

    def test_unclosed_string_sets_incomplete(self):
        r1 = self.p.feed('header = CardHeader("Hel')
        self.assertTrue(r1.incomplete)
        self.assertEqual(len(r1.elements), 0)
        r2 = self.p.feed('lo")\n')
        self.assertFalse(r2.incomplete)
        self.assertEqual(r2.elements["header"].children[0].value, "Hello")

    def test_streaming_incomplete_mid_statement(self):
        res = self.p.feed('root = Stack([heade')
        self.assertTrue(res.incomplete)
        self.assertEqual(len(res.elements), 0)

    def test_reset_clears_buffer(self):
        self.p.feed('a = CardHeader("Old")\n')
        self.p.reset()
        r = self.p.feed('b = CardHeader("New")\n')
        self.assertNotIn("a", r.elements)
        self.assertIn("b", r.elements)

    def test_typed_number_and_bool_args(self):
        res = self.p.feed('m = Metric("CPU", 42, true, 3.5)\n')
        self.assertFalse(res.incomplete)
        vals = [c.value for c in res.elements["m"].children]
        self.assertEqual(vals, ["CPU", 42, True, 3.5])
        self.assertIs(type(vals[1]), int)
        self.assertIs(type(vals[2]), bool)
        self.assertIs(type(vals[3]), float)

    def test_keyword_arg_and_arrays_preserved(self):
        res = self.p.feed('t = Table("Tasks", ["Name", "State"], [["a", "done"]])\n')
        self.assertFalse(res.incomplete)
        args = res.elements["t"].children
        self.assertEqual(len(args), 3)
        self.assertEqual(args[1].type, "array")
        self.assertEqual(args[2].type, "array")

    def test_token_positions_and_syntax_errors(self):
        res = self.p.feed('bad syntax here\ngood = CardHeader("OK")\n')
        self.assertTrue(res.errors)
        self.assertIn("good", res.elements)
        self.assertEqual(res.elements["good"].line, 2)
        self.assertEqual(res.elements["good"].col, 1)


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp, self.run_ns, self.state_ns = isolated_env()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_namespace_split_and_snapshot_active_id(self):
        s = store.WidgetStore()
        self.assertEqual(s.path.parent, self.state_ns)
        self.assertEqual(s.snapshot.parent, self.run_ns)
        self.assertEqual(protocol.socket_path().parent, self.run_ns)
        s.show("metric", "CPU", {"value": 42}, widget_id="cpu")
        snap = json.loads(s.snapshot.read_text(encoding="utf-8"))
        self.assertEqual(snap["active_widget_id"], "cpu")

    def test_persist_false_skips_session_write_but_updates_snapshot(self):
        s = store.WidgetStore()
        self.assertFalse(s.path.exists())
        s.show("metric", "CPU", {"value": 10}, widget_id="cpu", revision=1, persist=False)
        self.assertFalse(s.path.exists())
        self.assertTrue(s.snapshot.exists())
        snap = json.loads(s.snapshot.read_text(encoding="utf-8"))
        self.assertEqual(snap["visible"][0]["id"], "cpu")
        s.show("metric", "CPU", {"value": 20}, widget_id="cpu", revision=2, persist=True)
        self.assertTrue(s.path.exists())

    def test_image_allowlist_and_reload(self):
        asset = self.run_ns / "assets" / "ok.png"
        asset.write_bytes(_TINY_PNG)
        outside = self.tmp / "secret.png"
        outside.write_bytes(_TINY_PNG)

        s = store.WidgetStore()
        with self.assertRaises(ValueError):
            s.show("image", "Bad", {"path": str(outside)}, widget_id="bad_img")

        r = s.show("image", "Good", {"path": str(asset), "caption": "ok"}, widget_id="good_img")
        self.assertEqual(r["status"], "presented")

        # Reloading saved session.json must succeed (source vs path bug #10).
        s2 = store.WidgetStore()
        self.assertEqual(s2.session_error, "")
        self.assertEqual(s2.status()["mounted"], 1)

        # Even if the ephemeral file disappears later, reload must not brick session.
        asset.unlink()
        s3 = store.WidgetStore()
        self.assertEqual(s3.session_error, "")
        self.assertEqual(s3.status()["mounted"], 1)

    def test_image_extra_asset_dirs_override(self):
        extra_dir = self.tmp / "fixtures"
        extra_dir.mkdir(mode=0o700)
        pic = extra_dir / "fixture.png"
        pic.write_bytes(_TINY_PNG)
        s = store.WidgetStore(allowed_asset_dirs=[extra_dir])
        r = s.show("image", "Fixture", {"path": str(pic)}, widget_id="fix_img")
        self.assertEqual(r["status"], "presented")

    def test_show_and_visible(self):
        s = store.WidgetStore()
        r = s.show("metric", "CPU", {"value": 42}, widget_id="cpu")
        self.assertEqual(r["status"], "presented")
        self.assertEqual(s.status()["mounted"], 1)

    def test_dismiss_and_undismiss(self):
        s = store.WidgetStore()
        s.show("text", "T", {"text": "hi"}, widget_id="t", revision=1)
        s.manage("t", "dismiss")
        self.assertEqual(s.status()["mounted"], 0)
        res = backend.apply_event({"action": "restore_widget", "id": "t"}, s)
        self.assertEqual(res["status"], "restored")

    def test_set_voice_state_event(self):
        s = store.WidgetStore()
        res = backend.apply_event({"action": "set_voice_state", "payload": {"state": "listening"}}, s)
        self.assertTrue(res["ok"])
        self.assertTrue(res["paused"])
        res2 = backend.apply_event({"action": "set_voice_state", "payload": {"state": "idle"}}, s)
        self.assertFalse(res2["paused"])

    def test_revision_conflict(self):
        s = store.WidgetStore()
        s.show("text", "T", {"text": "a"}, widget_id="t", revision=1)
        with self.assertRaises(ValueError):
            s.show("text", "T", {"text": "b"}, widget_id="t", revision=1)

    def test_bumped_revision_ok(self):
        s = store.WidgetStore()
        s.show("text", "T", {"text": "a"}, widget_id="t", revision=1)
        r = s.show("text", "T", {"text": "b"}, widget_id="t", revision=2)
        self.assertEqual(r["status"], "presented")

    def test_visible_slot_limit(self):
        s = store.WidgetStore()
        for i in range(8):
            s.show("metric", f"m{i}", {"value": i}, widget_id=f"m{i}")
        self.assertEqual(len(s.visible_widgets()), 5)
        s.manage("m0", "pin")
        vis = s.visible_widgets()
        self.assertTrue(any(w["id"] == "m0" and w["pinned"] for w in vis))


class MapperTest(unittest.TestCase):
    def test_component_kind_map(self):
        self.assertEqual(COMPONENT_TO_KIND["Metric"], "metric")
        self.assertEqual(COMPONENT_TO_KIND["Table"], "table")
        self.assertEqual(COMPONENT_TO_KIND["TextContent"], "text")

    def test_map_tree_compiles_cohesive_root_view(self):
        p = Parser(root_name="root")
        res = p.feed('root = Stack([header, cpu, tbl])\nheader = CardHeader("Hi")\ncpu = Metric("CPU", 42, "%")\ntbl = Table("Tasks", ["Task", "Status"], [["Build", "ok"]])\n')
        actions = map_tree(res, root_name="root")
        self.assertEqual(len(actions), 1)
        root_action = actions[0]
        self.assertEqual(root_action["id"], "root")
        self.assertEqual(root_action["kind"], "view")
        children = root_action["data"]["layout"]["children"]
        self.assertEqual(children[0], {"type": "heading", "text": "Hi"})
        self.assertEqual(children[1], {"type": "metric", "label": "CPU", "value": "42%"})
        # Table title + header row + data row compiled inline
        self.assertEqual(children[2], {"type": "heading", "text": "Tasks"})
        self.assertEqual(children[3]["type"], "row")
        self.assertEqual(children[4]["children"][0]["text"], "Build")

    def test_unknown_component_reports_error(self):
        p = Parser(root_name="root")
        res = p.feed('root = Stack([bad])\nbad = MagicThing("x")\n')
        _, errors = compile_root(res, root_name="root")
        self.assertTrue(any("MagicThing" in e for e in errors))

    def test_cycle_guard(self):
        p = Parser(root_name="root")
        res = p.feed('root = Stack([a])\na = Stack([root])\n')
        _, errors = compile_root(res, root_name="root")
        self.assertTrue(any("Cycle" in e for e in errors))

    def test_library_prompt_lists_schema(self):
        prompt = library_prompt()
        self.assertIn("Stack", prompt)
        self.assertIn("choice", prompt)


class BridgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp, self.run_ns, self.state_ns = isolated_env()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_stream_builds_one_cohesive_widget_incrementally(self):
        bridge = OpenUIWidgetBridge()
        out1 = bridge.feed('root = Stack([m])\n', complete=False)
        self.assertEqual(out1["status"]["mounted"], 1)
        self.assertFalse((self.state_ns / "session.json").exists())

        out2 = bridge.feed('m = Metric("CPU", 42, "%")\n', complete=True)
        self.assertFalse(out2["incomplete"])
        self.assertEqual(out2["errors"], [])
        self.assertEqual(out2["status"]["mounted"], 1)
        self.assertGreater(out2["actions"][0]["revision"], out1["actions"][0]["revision"])
        self.assertTrue((self.state_ns / "session.json").exists())
        metric = out2["actions"][0]["data"]["layout"]["children"][0]
        self.assertEqual(metric["value"], "42%")

    def test_barge_in_reset_keeps_revision_monotonic(self):
        bridge = OpenUIWidgetBridge()
        o1 = bridge.feed('root = Stack([h])\nh = CardHeader("Turn 1")\n', complete=True)
        r1 = o1["actions"][0]["revision"]
        bridge.feed('root = Stack([broken', complete=False)
        bridge.reset()
        o2 = bridge.feed('root = Stack([h])\nh = CardHeader("Turn 2")\n', complete=True)
        self.assertEqual(o2["errors"], [])
        self.assertGreater(o2["actions"][0]["revision"], r1)
        self.assertEqual(o2["actions"][0]["data"]["layout"]["children"][0]["text"], "Turn 2")

    def test_choices_initialize_selection_state(self):
        bridge = OpenUIWidgetBridge()
        out = bridge.feed('root = Stack([p])\np = Choices("Pick one", ["Alpha", "Beta"])\n', complete=True)
        self.assertEqual(out["errors"], [])
        spec = out["actions"][0]["data"]
        self.assertEqual(spec["state"]["choice_count"], 2)
        res = bridge.store.manage("root", "select", index=2)
        self.assertEqual(res["state"]["selected_label"], "Beta")


if __name__ == "__main__":
    unittest.main()
