"""Targeted MPRIS media-player capabilities."""

from __future__ import annotations

import json
import re

from .cap_native import run
from .tools import Result

CAPABILITIES = frozenset({"audio.input", "audio.output", "media.list", "media.metadata", "media.next", "media.previous", "media.seek", "media.set", "media.state"})
READ_ONLY = frozenset({"media.list", "media.metadata", "media.state"})
_PLAYER = re.compile(r"org\.mpris\.MediaPlayer2\.[A-Za-z_-][A-Za-z0-9_-]*(?:\.[A-Za-z_-][A-Za-z0-9_-]*)*")


def _run(argv: list[str]) -> str:
    return run(argv, timeout=6, limit=256000)


def _prop(target: str, name: str) -> str:
    return _run(["busctl", "--user", "get-property", target, "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player", name])


def _effect(operation, matched):
    return Result(True, json.dumps({'operation': operation, 'verified': matched,
                                   'status': 'completed' if matched else 'unverified'}))


def execute(executor, capability: str, target: str, params: dict) -> Result:
    del executor
    try:
        if capability in ('audio.input', 'audio.output'):
            kind = 'source' if capability == 'audio.input' else 'sink'
            _run(['pactl', f'set-default-{kind}', target])
            return _effect(capability, _run(['pactl', f'get-default-{kind}']) == target)
        if capability == "media.list":
            names = _run(["busctl", "--user", "--no-pager", "list", "--no-legend"])
            players = [line.split()[0] for line in names.splitlines() if line.split() and _PLAYER.fullmatch(line.split()[0])]
            return Result(True, json.dumps(players))
        if not _PLAYER.fullmatch(target):
            return Result(False, "invalid MPRIS player target")
        if capability == "media.state":
            return Result(True, _prop(target, "PlaybackStatus"))
        if capability == "media.metadata":
            return Result(True, _prop(target, "Metadata"))
        if capability in {"media.next", "media.previous"}:
            method = "Next" if capability == "media.next" else "Previous"
            before = _prop(target, 'Metadata')
            _run(["busctl", "--user", "call", target, "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player", method])
            return _effect(capability, _prop(target, 'Metadata') != before)
        if capability == "media.set":
            method_name = {"Playing": "Play", "Paused": "Pause", "Stopped": "Stop"}.get(params["state"])
            if method_name is None:
                return Result(False, "state must be Playing, Paused, or Stopped")
            _run(["busctl", "--user", "call", target, "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player", method_name])
            return _effect(capability, _prop(target, 'PlaybackStatus') == f's "{params["state"]}"')
        if capability == "media.seek":
            position = int(params["seconds"]) * 1_000_000
            metadata = _prop(target, "Metadata")
            track = re.search(r'"mpris:trackid"\s+o\s+"([^"]+)"', metadata)
            if track is None:
                return Result(False, "player did not expose a seekable track identity")
            _run(["busctl", "--user", "call", target, "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player", "SetPosition", "ox", track.group(1), str(position)])
            observed = _prop(target, 'Position').removeprefix('x ')
            return _effect(capability, observed.isdecimal() and abs(int(observed) - position) < 1_000_000)
        return Result(False, f"unsupported capability: {capability}")
    except (OSError, ValueError, TimeoutError) as exc:
        return Result(False, str(exc))
