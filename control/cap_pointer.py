"""Window-relative input requires the same foreground surface at delivery."""
import hashlib
import json
import subprocess

from . import wayland_pointer
from .cap_native import run
from .execution_policy import STOP_CONTROLLER
from .security import child_env
from .tools import Result


def _check_stop():
    if STOP_CONTROLLER.stopped:
        raise ValueError(f'emergency_stop: pointer action aborted ({STOP_CONTROLLER.reason or "stopped"})')


def _point_in_rect(point, rect_at, rect_size):
    if not rect_at or not rect_size or len(rect_at) < 2 or len(rect_size) < 2:
        return False
    px, py = point
    ax, ay = rect_at[0], rect_at[1]
    aw, ah = rect_size[0], rect_size[1]
    return aw > 0 and ah > 0 and ax <= px < ax + aw and ay <= py < ay + ah


def _assert_not_occluded(window, point):
    try:
        clients = wayland_pointer.query('clients')
    except (OSError, ValueError, subprocess.SubprocessError):
        return
    if not isinstance(clients, list):
        return
    target_addr = window.get('address')
    target_ws = (window.get('workspace') or {}).get('id') if isinstance(window.get('workspace'), dict) else None
    target_rec = next((c for c in clients if isinstance(c, dict) and c.get('address') == target_addr), None)
    target_focus = target_rec.get('focusHistoryID', 0) if isinstance(target_rec, dict) else 0
    for client in clients:
        if not isinstance(client, dict) or client.get('address') == target_addr:
            continue
        if client.get('mapped') is False or client.get('hidden') is True:
            continue
        client_ws = (client.get('workspace') or {}).get('id') if isinstance(client.get('workspace'), dict) else None
        if target_ws is not None and client_ws is not None and client_ws != target_ws:
            continue
        if not _point_in_rect(point, client.get('at'), client.get('size')):
            continue
        above = (
            client.get('focusHistoryID', 999999) < target_focus
            or (bool(client.get('floating')) and not bool(window.get('floating')))
            or bool(client.get('fullscreen'))
        )
        if above:
            raise ValueError('Target point is occluded by another window; observe again')


def _focused(executor, window):
    _check_stop()
    if error := executor._screen_unavailable():
        raise ValueError(error)
    active = wayland_pointer.query('activewindow')
    if active.get('locked') is True:
        raise ValueError('Seat is locked; pointer action aborted')
    if not window.get('pid') or any(active.get(k) != window.get(k) for k in ('address', 'pid', 'at', 'size')):
        raise ValueError('Window identity, focus or geometry changed; observe it again')


def _frame(executor, window):
    _focused(executor, window)
    x, y = window['at']
    w, h = window['size']
    if min(w, h) <= 0 or w * h > 16_777_216:
        raise ValueError('Unsupported capture dimensions')
    shot = subprocess.run(['grim', '-s', '1', '-g', f'{x},{y} {w}x{h}', '-'],
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5,
                          env=child_env(), check=True).stdout
    if not shot.startswith(b'\x89PNG\r\n\x1a\n'):
        raise ValueError('Capture failed')
    _focused(executor, window)
    digest = hashlib.sha256(str((window['address'], window['pid'], x, y, w, h)).encode())
    digest.update(shot)
    return digest.hexdigest(), shot


def _words(image):
    output = subprocess.run(['tesseract', 'stdin', 'stdout', '--psm', '11', 'tsv'], input=image,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=12,
                            env=child_env(), check=True).stdout.decode(errors='replace')
    words = []
    for line in output.splitlines()[1:]:
        row = line.split('\t', 11)
        if len(row) == 12 and row[11].strip() and float(row[10]) >= 50:
            words.append({'text':row[11], 'x':int(row[6]), 'y':int(row[7]), 'w':int(row[8]), 'h':int(row[9])})
    return words


def _point(window, x, y):
    if not (0 <= x < window['size'][0] and 0 <= y < window['size'][1]):
        raise ValueError('Point outside addressed window')
    return x + window['at'][0], y + window['at'][1]


def _move(executor, window, point):
    _focused(executor, window)
    x, y = point
    result = executor._tool_hypr_dispatch(f'hl.dsp.cursor.move({{ x = {x}, y = {y} }})')
    if not result.ok:
        raise ValueError(result.output)
    _focused(executor, window)
    current = wayland_pointer.query('cursorpos')
    if (current.get('x'), current.get('y')) != point:
        raise ValueError('Pointer position could not be verified')


def execute(executor, capability, window, params):
    _check_stop()
    if capability == 'window.pointer':
        point = _point(window, params['x'], params['y'])
        _assert_not_occluded(window, point)
        _move(executor, window, point)
        return Result(True, 'Pointer position verified')
    frame, image = _frame(executor, window)
    if capability == 'window.vision':
        words = _words(image)
        return Result(True, json.dumps({'frame':frame, 'size':window['size'], 'words':words[:200], 'truncated':len(words)>200}))
    if capability == 'window.click_text':
        words = _words(image)
        label = params['label'].casefold().split()
        tokens = [w['text'].casefold() for w in words]
        matches = [i for i in range(len(words)) if tokens[i:i+len(label)] == label]
        if not label or len(matches) != 1:
            raise ValueError('The visible label must have exactly one match')
        start = matches[0]
        x, y = executor._find_phrase(words[start:start+len(label)], params['label']) or (-1, -1)
        if _frame(executor, window)[0] != frame:
            raise ValueError('The view changed during recognition')
    else:
        if params['frame'] != frame:
            raise ValueError('Stale frame: observe this window again')
        x, y = params['x'], params['y']
    point = _point(window, x, y)
    _check_stop()
    _assert_not_occluded(window, point)
    if capability in ('window.click', 'window.click_text'):
        button = params.get('button', 'left')
        wayland_pointer.click(window['address'], window['pid'], *point,
                              'right' if button == 'right' else 'left', 2 if button == 'double' else 1)
    elif capability == 'window.drag':
        end = _point(window, params['to_x'], params['to_y'])
        _move(executor, window, point)
        try:
            run(['ydotool', 'click', '0x40'])
            _move(executor, window, end)
        finally:
            run(['ydotool', 'click', '0x80'])
    elif capability == 'window.scroll':
        if not params['steps']:
            raise ValueError('Scroll steps must be nonzero')
        _move(executor, window, point)
        vertical = params['axis'] == 'vertical'
        run(['ydotool', 'mousemove', '--wheel', '-x', str(0 if vertical else params['steps']),
             '-y', str(-params['steps'] if vertical else 0)])
    else:
        raise ValueError('Unknown pointer operation')
    return executor._input_delivery(window, capability)
