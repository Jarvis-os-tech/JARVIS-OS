"""Offline unit tests for JARVIS Vision & Video Streaming skills."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from skills import DesktopSkills, SkillError


class VisionSkillsTests(unittest.IsolatedAsyncioTestCase):
    def make_desktop_skills(self):
        skills = DesktopSkills()
        for cmd in ('vision_ctrl', 'grim', 'hyprctl'):
            if not skills._commands.get(cmd):
                skills._commands[cmd] = f'/usr/bin/{cmd}'
        return skills

    async def test_control_vision_mode(self):
        import shutil
        skills = self.make_desktop_skills()
        callback_called = []

        def on_change(mode):
            callback_called.append(mode)

        skills.on_vision_mode_change = on_change

        orig_which = shutil.which
        orig_exists = Path.exists
        def fake_exists(path, *args, **kwargs):
            return True if str(path) == '/dev/video0' else orig_exists(path, *args, **kwargs)
        with (
            tempfile.TemporaryDirectory() as runtime,
            patch.dict(os.environ, {'XDG_RUNTIME_DIR': runtime}),
            patch.object(skills, '_validated_camera_device', side_effect=lambda device: device),
            patch.object(skills, '_screen_stream_loop', new=AsyncMock()),
            patch.object(skills, '_start_camera_stream'),
            patch.object(skills, '_stop_camera_stream'),
            patch('shutil.which', side_effect=lambda cmd: '/usr/bin/' + cmd if cmd == 'ffmpeg' else orig_which(cmd)),
            patch.object(Path, 'exists', fake_exists),
        ):
            # 1. Turn on screen sharing
            res = await skills.execute('control_vision_mode', {'mode': 'screen'})
            self.assertEqual(res['status'], 'ok')
            self.assertEqual(res['mode'], 'screen')
            self.assertTrue(res['active'])
            self.assertEqual(skills.vision_mode, 'screen')
            self.assertEqual(callback_called, ['screen'])

            # 2. Switch to camera sharing
            res = await skills.execute('control_vision_mode', {'mode': 'camera'})
            self.assertEqual(res['status'], 'ok')
            self.assertEqual(res['mode'], 'camera')
            self.assertTrue(res['active'])
            self.assertEqual(skills.vision_mode, 'camera')
            self.assertEqual(callback_called, ['screen', 'camera'])

            # 3. Query status
            res = await skills.execute('control_vision_mode', {'mode': 'camera', 'action': 'status'})
            self.assertEqual(res['status'], 'ok')
            self.assertEqual(res['mode'], 'camera')
            self.assertEqual(res['action'], 'status')
            self.assertTrue(res['active'])

            # 4. Stop streaming
            res = await skills.execute('control_vision_mode', {'mode': 'camera', 'action': 'stop'})
            self.assertEqual(res['status'], 'ok')
            self.assertEqual(res['mode'], 'off')
            self.assertFalse(res['active'])
            self.assertEqual(skills.vision_mode, 'off')
            self.assertEqual(callback_called, ['screen', 'camera', 'off'])

    async def test_control_vision_mode_validation(self):
        skills = self.make_desktop_skills()
        with self.assertRaises(SkillError):
            await skills.execute('control_vision_mode', {'mode': 'invalid_mode'})

    async def test_capture_camera_frame(self):
        skills = self.make_desktop_skills()
        with tempfile.TemporaryDirectory() as directory:
            sample_path = Path(directory) / 'test_webcam_frame.jpg'
            sample_path.write_bytes(b'\xff\xd8\xff\xe0test_jpg_data')
            mock_out = json.dumps({
                'status': 'ok',
                'action': 'capture_frame',
                'path': str(sample_path),
                'file_size': 20,
                'method': 'ffmpeg-mjpeg',
            })
            skills._run = AsyncMock(return_value=mock_out)
            with patch.dict(os.environ, {'XDG_RUNTIME_DIR': directory}), \
                    patch.object(skills, '_validated_camera_device', side_effect=lambda device: device):
                res = await skills.execute('capture_camera_frame', {'device': '/dev/video0'})
            self.assertEqual(res['status'], 'captured')
            self.assertEqual(res['screenshot_path'], str(sample_path))
            self.assertEqual(res['method'], 'ffmpeg-mjpeg')

    async def test_check_vision_hardware(self):
        skills = self.make_desktop_skills()
        status_json = json.dumps({
            'status': 'ok',
            'camera_ready': True,
            'camera_count': 1,
            'display_ready': True,
            'session_type': 'wayland',
        })
        camera_json = json.dumps({
            'status': 'ok',
            'camera_count': 1,
            'cameras': [{'device': '/dev/video0', 'name': 'USB Camera', 'available': True}],
        })
        skills._run = AsyncMock(side_effect=[status_json, camera_json])

        res = await skills.execute('check_vision_hardware', {})
        self.assertEqual(res['status'], 'ok')
        self.assertTrue(res['hardware_status']['camera_ready'])
        self.assertEqual(len(res['cameras']), 1)
        self.assertEqual(res['cameras'][0]['device'], '/dev/video0')

    def test_camera_device_validation_rejects_paths_and_regular_files(self):
        skills = self.make_desktop_skills()
        with tempfile.TemporaryDirectory() as directory:
            regular_file = Path(directory) / 'video0'
            regular_file.write_text('not a camera')
            for device in ('/dev/video0;touch /tmp/pwned', str(regular_file)):
                with self.assertRaises(SkillError):
                    skills._validated_camera_device(device)

    def test_private_runtime_directory_rejects_symlinks(self):
        skills = self.make_desktop_skills()
        with tempfile.TemporaryDirectory() as runtime, tempfile.TemporaryDirectory() as outside:
            (Path(runtime) / 'jarvis_webcam').symlink_to(outside)
            with patch.dict(os.environ, {'XDG_RUNTIME_DIR': runtime}):
                with self.assertRaises(SkillError):
                    skills._private_runtime_dir('jarvis_webcam')
