#!/usr/bin/env python3
"""OpenUI Lang streaming -> cohesive native widget demo (standalone prototype).

Feeds incremental OpenUI Lang chunks into the stateful parser, compiles `root`
into one cohesive validated view widget, publishes atomically to widgets.json
(persisting session.json only on complete=True), and demonstrates barge-in
reset().

Run:
    python3 python/run.py
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Isolated temp XDG dirs + namespace so the demo never touches live Jarvis state.
_tmp = Path(tempfile.mkdtemp(prefix="openui-gui-demo-"))
_ns = "openui-demo"
os.environ["OPENUI_NAMESPACE"] = _ns
os.environ["XDG_STATE_HOME"] = str(_tmp / "state")
os.environ["XDG_RUNTIME_DIR"] = str(_tmp / "run")
for _p in (
    _tmp / "run",
    _tmp / "run" / _ns,
    _tmp / "run" / _ns / "assets",
    _tmp / "state",
    _tmp / "state" / _ns,
    _tmp / "state" / _ns / "widget-session",
):
    _p.mkdir(parents=True, exist_ok=True, mode=0o700)
    _p.chmod(0o700)

from bridge import OpenUIWidgetBridge


def demo() -> None:
    try:
        bridge = OpenUIWidgetBridge()

        chunks = [
            # Chunk 1: root stack with forward references
            'root = Stack([header, cpu, body])\n',
            # Chunk 2: header + typed metric
            'header = CardHeader("System Status")\ncpu = Metric("CPU", 42, "%")\n',
            # Chunk 3: trailing incomplete quote mid-stream
            'body = Column([table, picker])\ntable = Table("Tasks", ["Task", "Status"], [["Parser", "done"]])\npicker = Choices("Pick", ["A", "B"])\nnote = TextContent("Still strea',
            # Chunk 4: quote completes + metric updates + stream complete
            'ming")\ncpu = Metric("CPU", 55, "%")\n',
        ]

        print("=== OpenUI Lang streaming -> cohesive native widget ===\n")
        for idx, chunk in enumerate(chunks, 1):
            complete = (idx == len(chunks))
            out = bridge.feed(chunk, complete=complete)
            print(f"--- Chunk {idx} (complete={complete}) ---")
            print(f"  incomplete={out['incomplete']} errors={out['errors']}")
            for a in out["actions"]:
                print(f"  action: {a['op']:8s} id={a['id']:8s} kind={a['kind']:8s} rev={a.get('revision', 0)}")
            st = out["status"]
            session_exists = (_tmp / "state" / _ns / "widget-session" / "session.json").exists()
            print(f"  store: mounted={st['mounted']} visible={st['visible']} active={st['active_widget_id']} session_persisted={session_exists}\n")

        print("=== Barge-in reset() test ===")
        bridge.reset()
        after = bridge.feed('root = Stack([h])\nh = CardHeader("Next Turn")\n', complete=True)
        print(f"  after reset: errors={after['errors']} rev={after['actions'][0]['revision']} mounted={after['status']['mounted']}\n")

        print("=== Final store state ===")
        print(json.dumps(bridge.store.status(), indent=2))
    finally:
        shutil.rmtree(_tmp, ignore_errors=True)


if __name__ == "__main__":
    demo()
