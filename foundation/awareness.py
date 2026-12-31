"""Read local meters without opening an audio stream or probing the Internet."""
import re
import subprocess
import sys
import time
from pathlib import Path

_PROC = Path('/proc')
_SYS = Path('/sys/class')
_previous_cpu = None
_cached = {}
_sampled_at = -float('inf')


def _now():
    # Unlike monotonic time, boottime includes suspend.
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def _ticks():
    with (_PROC / 'stat').open('rb') as source:
        fields = source.readline().split()
    if len(fields) < 9 or fields[0] != b'cpu':
        raise ValueError('missing aggregate CPU counters')
    # Guest ticks are already included in user and nice.
    ticks = [int(field) for field in fields[1:9]]
    if min(ticks) < 0:
        raise ValueError('invalid CPU counters')
    return _now(), sum(ticks), ticks[3] + ticks[4]


def _cpu():
    global _previous_cpu
    before, _previous_cpu = _previous_cpu, None
    if before is None or _now() - before[0] > 12:
        # One-shot commands and the first sample after resume need a baseline.
        before = _ticks()
        time.sleep(0.1)
    _previous_cpu = _ticks()
    at, total, idle = _previous_cpu
    elapsed = total - before[1]
    busy = elapsed - (idle - before[2])
    if at - before[0] <= 12 and elapsed > 0 and 0 <= busy <= elapsed:
        return round(100 * busy / elapsed)


def _memory():
    info = (_PROC / 'meminfo').read_bytes()
    total = re.search(rb'^MemTotal:\s+(\d+) kB$', info, re.MULTILINE)
    available = re.search(rb'^MemAvailable:\s+(\d+) kB$', info, re.MULTILINE)
    if total and available:
        size, free = int(total[1]), int(available[1])
        if size > 0 and free <= size:
            return 100 * (size - free) / size


def _battery():
    for battery in (_SYS / 'power_supply').glob('BAT*'):
        present = battery / 'present'
        if present.exists() and present.read_bytes().strip() != b'1':
            continue
        level = int((battery / 'capacity').read_bytes())
        if 0 <= level <= 100:
            return level


def _audio():
    output = subprocess.check_output(
        ['wpctl', 'get-volume', '@DEFAULT_AUDIO_SINK@'],
        stderr=subprocess.DEVNULL, timeout=0.3,
    )
    volume = re.fullmatch(rb'Volume: (\d{1,2}(?:\.\d+)?)( \[MUTED\])?', output.strip())
    if volume:
        return 'muted' if volume[2] else f'{float(volume[1]):.0%}'


def _network():
    states = set()
    for link in (_SYS / 'net').iterdir():
        if link.name == 'lo':
            continue
        try:
            state = (link / 'operstate').read_bytes().strip()
        except OSError:
            state = b'unknown'
        if state == b'up':
            return 'link up'
        states.add(state)
    if states and states <= {b'down', b'lowerlayerdown'}:
        return 'link down'


_READERS = {'cpu': _cpu, 'memory': _memory, 'battery': _battery, 'audio': _audio, 'network': _network}


def _read(name):
    try:
        return _READERS[name]()
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def readings() -> dict:
    """Percentages, output volume/mute and link state; None means unknown."""
    global _cached, _sampled_at
    now = _now()
    if now - _sampled_at >= 5:
        _cached = {name: _read(name) for name in _READERS}
        _sampled_at = now
    return _cached


def _display(value):
    if value is None:
        return 'unknown'
    return value if isinstance(value, str) else f'{value:.0f}%'


def main(args):
    if len(args) > 1 or (args and args[0] not in _READERS):
        raise SystemExit('usage: jarvis meters [cpu|memory|battery|audio|network]')
    values = {args[0]: _read(args[0])} if args else readings()
    print(' | '.join(f'{name}: {_display(value)}' for name, value in values.items()))


if __name__ == '__main__':
    main(sys.argv[1:])
