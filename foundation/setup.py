"""Local key entry only. Never start a service or contact a provider."""
import getpass
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import warnings

PROVIDERS = {'GEMINI_API_KEY': 'Gemini Live', 'GROQ_API_KEY': 'Groq (optional)'}


def read_keys(path):
    if not path.is_absolute() or path.resolve().is_relative_to(Path(__file__).resolve().parents[1]):
        raise PermissionError
    if path.parent.is_symlink():
        raise PermissionError
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return {}
    keys = {}
    with os.fdopen(fd, encoding='ascii') as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
            raise PermissionError
        for line in stream:
            name, _, value = line.rstrip('\n').partition('=')
            if name == 'JARVIS_LIVE' and value == '1' and name not in keys:
                keys[name] = value
                continue
            base, _, slot = name.rpartition('_')
            provider = base if slot.isdecimal() else name
            if provider not in PROVIDERS or name in keys or not valid_key(value):
                raise ValueError
            keys[name] = value
    return keys


def valid_key(value):
    return re.fullmatch(r'[a-zA-Z0-9_.-]{1,512}', value) is not None


def configure(path):
    print('Jarvis · Private setup\n'
          'Desktop meters and Focus work offline without a key.\n'
          'Local wake listens on this device. Live sends microphone audio to Gemini.\n'
          'Live tools can return eligible notes and approved desktop results to Gemini.\n'
          'Groq can receive questions for reasoning and English replies for optional speech.\n'
          'Setup never starts listening. You can skip every prompt.\n')
    keys = read_keys(path)
    updated = keys.copy()
    with warnings.catch_warnings():
        # getpass normally falls back to echoed input if terminal control fails.
        warnings.simplefilter('error', getpass.GetPassWarning)
        for name, label in PROVIDERS.items():
            hint = 'keep saved key' if name in keys else 'skip'
            value = getpass.getpass(f'{label} key (hidden, Enter to {hint}): ')
            if value:
                if not valid_key(value):
                    print('Invalid key format. Nothing saved.', file=sys.stderr)
                    return 1
                updated[name] = value
    if 'GEMINI_API_KEY' in updated:
        answer = input('Allow streaming to Gemini on configured autostart, activation or local wake? [y/N] ')
        if answer.strip().casefold() == 'y':
            updated['JARVIS_LIVE'] = '1'
        else:
            updated.pop('JARVIS_LIVE', None)
    if updated == keys:
        print('No changes.')
        return 0
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.parent.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
        raise PermissionError
    with tempfile.NamedTemporaryFile('w', dir=path.parent, delete_on_close=False) as stream:
        for name, value in updated.items():
            stream.write(f'{name}={value}\n')
        stream.close()
        os.replace(stream.name, path)
    print('Saved privately. Changes apply on next voice service start. Run jarvis check for an offline check.')
    return 0


def main():
    if len(sys.argv) != 1 or not sys.stdin.isatty():
        print('Run jarvis setup in a terminal without arguments. Never pass a key on the command line.', file=sys.stderr)
        return 2
    config = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
    try:
        try:
            result = configure(config / 'jarvis-voice' / 'keys')
        except (OSError, ValueError, getpass.GetPassWarning):
            print('Setup failed. Check the private terminal and Jarvis key file (owner only, mode 600).', file=sys.stderr)
            result = 1
        input('Press Enter to close. ')
        return result
    except (EOFError, KeyboardInterrupt):
        return 130


if __name__ == '__main__':
    sys.exit(main())
