import json

from control import cap_media


def test_media_listing_filters_non_mpris_names(monkeypatch):
    monkeypatch.setattr(cap_media, "run", lambda *a, **k: "org.mpris.MediaPlayer2.player_a 1 :1.2\norg.example.Other 2 :1.3\n")
    result = cap_media.execute(None, "media.list", "local", {})
    assert result.ok
    assert json.loads(result.output) == ["org.mpris.MediaPlayer2.player_a"]


def test_media_set_targets_named_player_and_action(monkeypatch):
    calls = []
    monkeypatch.setattr(cap_media, "run", lambda argv, **kw: calls.append(argv) or ('s "Paused"' if argv[2] == 'get-property' else ''))
    result = cap_media.execute(None, "media.set", "org.mpris.MediaPlayer2.player_a", {"state": "Paused"})
    assert result.ok and json.loads(result.output)['verified']
    assert calls[0][-1] == "Pause"
    assert calls[0][3] == "org.mpris.MediaPlayer2.player_a"


def test_media_rejects_invalid_target_and_invalid_state(monkeypatch):
    monkeypatch.setattr(cap_media, "run", lambda *a, **k: "")
    assert not cap_media.execute(None, "media.state", "arbitrary.service", {}).ok
    assert not cap_media.execute(None, "media.set", "org.mpris.MediaPlayer2.good", {"state": "PlayingNow"}).ok


def test_media_seek_uses_track_identity_and_absolute_microseconds(monkeypatch):
    calls = []
    def run(argv, **kw):
        calls.append(argv)
        if argv[-1] == 'Position':
            return 'x 12000000'
        return 'a{sv} 1 "mpris:trackid" o "/org/mpris/MediaPlayer2/track/3"' if argv[2] == "get-property" else ""
    monkeypatch.setattr(cap_media, "run", run)
    result = cap_media.execute(None, "media.seek", "org.mpris.MediaPlayer2.player_a", {"seconds": 12})
    assert result.ok and json.loads(result.output)['verified']
    assert calls[1][-3:] == ["ox", "/org/mpris/MediaPlayer2/track/3", "12000000"]


def test_default_audio_selection_uses_target_device_name(monkeypatch):
    calls = []
    outputs = iter(['', 'alsa_input.test', '', 'unrelated.sink'])
    monkeypatch.setattr(cap_media, "run", lambda argv, **kw: calls.append(argv) or next(outputs))
    assert json.loads(cap_media.execute(None, "audio.input", "alsa_input.test", {}).output)['verified']
    assert not json.loads(cap_media.execute(None, "audio.output", "alsa_output.test", {}).output)['verified']
    assert calls[::2] == [["pactl", "set-default-source", "alsa_input.test"], ["pactl", "set-default-sink", "alsa_output.test"]]
