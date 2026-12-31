"""Bounded, non-shell transport for fixed desktop capability commands."""
from __future__ import annotations

import os
import selectors
import subprocess
import time

from .security import child_env, redact_text


def run(argv, *, timeout=6, limit=16000, empty_codes=()) -> str:
    """Never treat truncated output, stderr or a successful spawn as a readback."""
    if not isinstance(argv, (tuple, list)) or not argv:
        raise ValueError('Expected a command argument vector')
    env = child_env()
    env.update(LC_ALL='C.UTF-8', SYSTEMD_PAGER='cat', SYSTEMD_COLORS='0')
    try:
        process = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as error:
        raise ValueError(f'{argv[0]}: {error.strerror}') from error
    deadline = time.monotonic() + timeout
    output, errors = bytearray(), bytearray()
    with process, selectors.DefaultSelector() as streams:
        assert process.stdout is not None and process.stderr is not None
        streams.register(process.stdout, selectors.EVENT_READ, output)
        streams.register(process.stderr, selectors.EVENT_READ, errors)
        try:
            while streams.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not (events := streams.select(remaining)):
                    raise subprocess.TimeoutExpired(argv, timeout)
                for key, _ in events:
                    data = os.read(key.fd, 8192)
                    if not data:
                        streams.unregister(key.fileobj)
                    elif len(key.data) + len(data) > limit:
                        raise ValueError(f'{argv[0]} exceeded output limit; verify state before retrying')
                    else:
                        key.data.extend(data)
            process.wait(timeout=max(0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            raise ValueError(f'{argv[0]} timed out; outcome unknown, do not repeat automatically') from None
        finally:
            if process.poll() is None:
                process.kill()
    if process.returncode in empty_codes and not output and not errors:
        return ''
    if process.returncode:
        detail = redact_text(errors.decode(errors='replace').strip())[:320]
        raise ValueError(f'{argv[0]} exited {process.returncode}: {detail}')
    return output.decode(errors='replace').strip()
