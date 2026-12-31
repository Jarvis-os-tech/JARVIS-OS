"""Render validated card samples or compiled OpenUI Lang without starting Quickshell."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "python"))

from bridge import OpenUIWidgetBridge
from store import make_widget


def _render_cards(output: str | Path, prompt: str, cards: list[dict]) -> Path:
    if not cards:
        raise ValueError("Provide at least one sample card")
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        image = Path(tmp) / "preview.png"
        env = dict(
            os.environ,
            QT_QPA_PLATFORM="offscreen",
            QT_QUICK_BACKEND="software",
            QT_QUICK_CONTROLS_STYLE="Basic",
            XDG_RUNTIME_DIR=tmp,
            QT_SCALE_FACTOR="1",
        )
        for key in ("WAYLAND_DISPLAY", "DISPLAY", "WAYLAND_SOCKET"):
            env.pop(key, None)
        subprocess.run(
            ["qml6", str(HERE / "Preview.qml"), "--", prompt, json.dumps(cards), str(image)],
            env=env,
            check=True,
            timeout=15,
        )
        out_path = Path(output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        image.replace(out_path)
    print(out_path.resolve())
    return out_path


def main(*args: str) -> None:
    if args and args[0] == "--openui":
        output, prompt = args[1], args[2]
        source = sys.stdin.read()
        with tempfile.TemporaryDirectory(prefix="openui-render-") as tmp:
            t = Path(tmp)
            ns = "openui-render"
            os.environ["OPENUI_NAMESPACE"] = ns
            os.environ["XDG_STATE_HOME"] = str(t / "state")
            os.environ["XDG_RUNTIME_DIR"] = str(t / "run")
            for p in (t / "run", t / "run" / ns, t / "run" / ns / "assets",
                      t / "state", t / "state" / ns, t / "state" / ns / "widget-session"):
                p.mkdir(parents=True, exist_ok=True, mode=0o700)
                p.chmod(0o700)
            bridge = OpenUIWidgetBridge()
            out = bridge.feed(source, complete=True)
            if out["errors"]:
                raise ValueError(f"OpenUI compile errors: {out['errors']}")
            cards = bridge.store.visible_widgets()
            _render_cards(output, prompt, cards)
        return

    output, prompt = args[0], args[1]
    cards = [make_widget(kind, title, data) for kind, title, data in json.load(sys.stdin)]
    _render_cards(output, prompt, cards)


if __name__ == "__main__":
    main(*sys.argv[1:])
