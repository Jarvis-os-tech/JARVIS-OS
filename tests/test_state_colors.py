"""Verify the shell's single per-state colour table and its consumers."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "shell" / "StateColors.js"
CONSUMERS = [
    ROOT / "shell" / "VoiceOrb.qml",
    ROOT / "shell" / "orbit" / "AuraFieldOrbit.qml",
    ROOT / "shell" / "orbit" / "OrbitOverlay.qml",
    ROOT / "shell" / "island" / "AgentBridge.qml",
    ROOT / "shell" / "island" / "views" / "Companion.qml",
]


@pytest.fixture(scope="module")
def state_colors():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is required to evaluate StateColors.js")
    source = MODULE.read_text(encoding="utf-8").replace(".pragma library", "", 1)
    script = (
        source
        + "\nconsole.log(JSON.stringify({COLORS, ALIASES,"
        + " samples: ['idle','listening','thinking','speaking','complete',"
        + "'standby','muted','connecting','error','offline',"
        + "'processing','disabled','alert','microphone_muted','ducked',''].map(s => [s, color(s)]),"
        + " secondary: secondary('speaking')}));\n"
    )
    result = subprocess.run(
        [node, "-e", script], capture_output=True, text=True, check=True, timeout=10
    )
    return json.loads(result.stdout.strip())


def test_every_state_has_one_distinct_colour(state_colors):
    colors = state_colors["COLORS"]
    assert len(set(colors.values())) == len(colors)
    assert all(isinstance(v, str) and len(v) == 7 and v.startswith("#") for v in colors.values())
    assert all(k in colors for k in state_colors["ALIASES"].values())


def test_state_colours_are_stable_and_aliases_share_them(state_colors):
    samples = dict(state_colors["samples"])
    assert samples["listening"] == "#3b82f6"
    assert samples["speaking"] == "#f97316"
    assert samples["thinking"] == "#facc15"
    assert samples["idle"] == "#00f0a8"
    assert samples["error"] == "#ef4444"
    assert samples["processing"] == samples["thinking"]
    assert samples["disabled"] == samples["muted"]
    assert samples["microphone_muted"] == samples["muted"]
    assert samples["ducked"] == samples["listening"]
    assert samples["alert"] == samples["error"]
    assert samples[""] == samples["idle"]
    assert state_colors["secondary"].startswith("#")


def test_all_state_indicators_use_the_shared_table():
    for consumer in CONSUMERS:
        assert "StateColors.js" in consumer.read_text(encoding="utf-8"), consumer


def test_docked_orb_position_clamps_to_display_bounds():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is required to evaluate Assistant.js")
    source = (ROOT / "shell" / "Assistant.js").read_text(encoding="utf-8").replace(".pragma library", "", 1)
    args = [[600, 450, 80, 55, 800, 600, 100], [0, 0, -20, -30, 800, 600, 100],
            [300, 250, 0, 0, 800, 600, 100], [0, 0, -5, -5, 40, 40, 100]]
    script = source + "\nconsole.log(JSON.stringify(" + json.dumps(args) + ".map(a => dockedOrbPosition(...a))));\n"
    result = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True, timeout=10)
    assert json.loads(result.stdout) == [
        {"x": 680, "y": 500},
        {"x": 0, "y": 0},
        {"x": 300, "y": 250},
        {"x": 0, "y": 0},
    ]
