"""Vision regression checks using fake frames; no desktop/camera capture."""
import asyncio
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import pytest

from skills.errors import SkillError
from skills.skills import DesktopSkills
from voice import daemon


@pytest.mark.asyncio
async def test_cold_screen_capture_returns_frame_without_a_preview_cache(tmp_path, monkeypatch):
    monkeypatch.setenv('XDG_RUNTIME_DIR', str(tmp_path))
    monkeypatch.setattr(daemon.shutil, 'which', lambda _: '/usr/bin/grim')
    frame = b'\xff\xd8synthetic-test-frame\xff\xd9'
    process = NS(returncode=0, communicate=AsyncMock(return_value=(frame, b'')))
    spawn = AsyncMock(return_value=process)
    monkeypatch.setattr(daemon.asyncio, 'create_subprocess_exec', spawn)
    voice = daemon.LiveVoice.__new__(daemon.LiveVoice)
    assert await voice._capture_screen_frame() == frame
    assert (tmp_path / 'jarvis_screen/live_stream.jpg').read_bytes() == frame
    assert spawn.call_args.args[0] == '/usr/bin/grim'


@pytest.mark.asyncio
async def test_vision_stream_delivers_frames_to_the_attached_session():
    voice = daemon.LiveVoice.__new__(daemon.LiveVoice)
    voice.vision_mode = 'screen'
    voice.vision_mode_event = asyncio.Event()
    voice.send_lock = asyncio.Lock()
    voice.connected = True
    frame = b'\xff\xd8synthetic-test-frame\xff\xd9'
    voice._capture_screen_frame = AsyncMock(return_value=frame)
    delivered = asyncio.Event()

    async def receive_frame(**kwargs):
        assert kwargs['video'].data == frame
        assert kwargs['video'].mime_type == 'image/jpeg'
        voice.vision_mode = 'off'
        delivered.set()

    session = NS(send_realtime_input=AsyncMock(side_effect=receive_frame))
    voice._session = session
    worker = asyncio.create_task(voice.stream_vision(session))
    try:
        await asyncio.wait_for(delivered.wait(), 1)
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
    session.send_realtime_input.assert_awaited_once()


@pytest.mark.asyncio
async def test_missing_camera_is_reported_without_claiming_active_vision(monkeypatch):
    skills = DesktopSkills.__new__(DesktopSkills)
    skills.vision_mode = 'off'
    skills._camera_preference = 'auto'
    monkeypatch.setattr('foundation.camera._camera_nodes', list)
    with pytest.raises(SkillError, match='Connect a webcam'):
        await skills._adapter_control_vision_mode('camera')
    assert skills.vision_mode == 'off'


def test_missing_camera_via_local_control_does_not_change_voice_state(monkeypatch):
    voice = daemon.LiveVoice.__new__(daemon.LiveVoice)
    voice.vision_mode = 'off'
    voice.voice_mode = 'normal'
    voice._camera_preference = 'auto'
    monkeypatch.setattr('foundation.camera._camera_nodes', list)
    with pytest.raises(RuntimeError, match='Connect a webcam'):
        voice.set_vision_mode('camera')
    assert voice.vision_mode == 'off'


@pytest.mark.asyncio
async def test_local_vision_failure_returns_an_error_instead_of_an_empty_reply():
    import json

    from voice.ipc import ControlServer

    def unavailable(mode):
        raise RuntimeError('Connect a webcam first.')

    server = ControlServer(
        status_provider=lambda: {'vision_mode': 'off'},
        toggle_mute_cb=lambda: False,
        get_vision_mode_cb=lambda: 'off',
        set_vision_mode_cb=unavailable,
    )
    result = json.loads(await server._handle_json_command(
        {'command': 'set_vision_mode', 'mode': 'camera'}))
    assert result == {'status': 'error', 'message': 'Connect a webcam first.',
                      'vision_mode': 'off'}


def test_camera_auto_refuses_ambiguous_devices_and_resolves_safe_aliases(monkeypatch):
    import stat

    from foundation import camera

    monkeypatch.setattr(camera, '_camera_nodes', lambda: ['/dev/video2', '/dev/video4'])
    with pytest.raises(RuntimeError, match='Multiple cameras'):
        camera.resolve_camera()
    with pytest.raises(ValueError):
        camera.resolve_camera('/dev/v4l/by-id/../../tty')
    device = '/dev/v4l/by-id/usb-test'
    with monkeypatch.context() as m:
        m.setattr(camera.os.path, 'realpath', lambda *a, **kw: '/dev/tty')
        with pytest.raises(RuntimeError, match='V4L2'):
            camera.resolve_camera(device)
        m.setattr(camera.os.path, 'realpath', lambda *a, **kw: '/dev/video4')
        m.setattr(camera.os, 'stat', lambda *a, **kw: NS(st_mode=stat.S_IFREG))
        with pytest.raises(RuntimeError, match='character device'):
            camera.resolve_camera(device)
        m.setattr(camera.os, 'stat', lambda *a, **kw: NS(st_mode=stat.S_IFCHR))
        assert camera.resolve_camera(device) == '/dev/video4'
        m.setattr(camera, '_camera_nodes', lambda: ['/dev/video2'])
        assert camera.resolve_camera() == '/dev/video2'


def test_shared_camera_setting_reaches_desktop_and_companion():
    from control.vision import settings
    from voice.config import Config, control_config

    config = Config(control={'vision': {'device': '/dev/video8'}})
    assert settings(control_config(config))['device'] == '/dev/video8'
    assert DesktopSkills(config=config)._camera_preference == '/dev/video8'
    with pytest.raises(ValueError, match='vision.device'):
        Config(control={'vision': {'device': '/dev/tty'}}).validate()


@pytest.mark.asyncio
async def test_spoken_stop_releases_camera_without_waiting_for_a_model_tool():
    from control.skills import UnifiedSkills
    from voice.playback import Playback

    desktop = DesktopSkills()
    desktop._broadcast_vision_pip = Mock()
    voice = daemon.LiveVoice(Playback('test'), skills=UnifiedSkills(desktop_skills=desktop))
    desktop.on_vision_mode_change = voice.set_vision_mode
    voice.vision_mode = desktop.vision_mode = 'camera'
    proc = desktop._camera_stream_proc = Mock()
    proc.poll.return_value = None
    voice._reply_authorized = True
    await voice.handle(NS(server_content=NS(input_transcription=NS(text='Stop looking.', finished=True))))
    assert voice.vision_mode == 'off'
    await voice._vision_update
    proc.terminate.assert_called_once()
    assert desktop.vision_mode == 'off' and desktop._camera_stream_proc is None


@pytest.mark.asyncio
async def test_frame_from_previous_vision_source_is_never_uploaded():
    from voice.playback import Playback
    voice = daemon.LiveVoice(Playback('test'))
    voice.connected = True
    voice.vision_mode = 'screen'
    voice._session = NS(send_realtime_input=AsyncMock())
    captured = asyncio.Event()

    async def switch_source():
        voice.vision_mode = 'camera'
        captured.set()
        return b'previous screen'

    voice._capture_screen_frame = switch_source
    worker = asyncio.create_task(voice.stream_vision(voice._session))
    try:
        await asyncio.wait_for(captured.wait(), 1)
        voice._session.send_realtime_input.assert_not_awaited()
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
