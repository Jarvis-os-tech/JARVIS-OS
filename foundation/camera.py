"""Select a V4L2 node on explicit camera use, never at daemon startup."""
import os
import re
import stat
from pathlib import Path

_NODE = re.compile(r'/dev/video[0-9]+')
_BY_ID = re.compile(r'/dev/v4l/by-id/[^/.\x00][^/\x00]*')


def validate_preference(device: str) -> None:
    if not isinstance(device, str) or not (device == 'auto' or _NODE.fullmatch(device) or _BY_ID.fullmatch(device)):
        raise ValueError('vision.device must be auto, /dev/videoN or /dev/v4l/by-id/NAME')


def _camera_nodes():
    for path in Path('/dev').glob('video[0-9]*'):
        if not _NODE.fullmatch(str(path)):
            continue
        # A USB webcam commonly also exposes a metadata node at index 1.
        index = Path('/sys/class/video4linux') / path.name / 'index'
        try:
            if index.read_text().strip() != '0':
                continue
        except FileNotFoundError:
            pass
        if stat.S_ISCHR(path.lstat().st_mode):
            yield str(path)


def resolve_camera(device: str = 'auto') -> str:
    validate_preference(device)
    try:
        if device == 'auto':
            nodes = sorted(_camera_nodes())
            if not nodes:
                raise RuntimeError('Camera vision is unavailable. Connect a webcam first.')
            if len(nodes) > 1:
                raise RuntimeError('Multiple cameras available. Choose [control.vision] device: ' + ', '.join(nodes))
            device = nodes[0]
        elif _BY_ID.fullmatch(device):
            device = os.path.realpath(device, strict=True)
        if not _NODE.fullmatch(device) or not stat.S_ISCHR(os.stat(device, follow_symlinks=False).st_mode):
            raise RuntimeError('Camera must be a V4L2 character device')
        return device
    except OSError as error:
        raise RuntimeError('Camera vision is unavailable. Connect a webcam first.') from error
