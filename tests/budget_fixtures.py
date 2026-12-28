"""Opt fake transports into specific routes without touching a user's budget."""
import json
import os
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch


@contextmanager
def budget_scope(*pairs, cap=12):
    with TemporaryDirectory() as root, patch.dict(os.environ, {
        'XDG_CONFIG_HOME': root + '/config', 'XDG_STATE_HOME': root + '/state',
        'JARVIS_GROUNDING_MODEL': '', 'JARVIS_FAST_MODEL': '', 'JARVIS_REASONING_MODEL': '',
    }):
        path = Path(root) / 'config/jarvis/budget.json'
        if pairs:
            path.parent.mkdir(mode=0o700, parents=True)
            path.touch(mode=0o600)
            path.write_text(json.dumps({'routes': [
                {'provider': provider, 'model': model, 'verified_free': True,
                 'paid_overage': False, 'daily_calls': cap} for provider, model in pairs
            ]}))
        yield path
