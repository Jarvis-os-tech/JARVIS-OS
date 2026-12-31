"""Stable integration locations, independent of compiled release directories."""
import json
import os
from pathlib import Path


def locations(project_root=None):
    config_home = Path(os.environ.get('XDG_CONFIG_HOME') or (Path.home() / '.config'))
    config = config_home/'jarvis-voice/hermes-integration.json'
    if config.exists():
        info=config.stat()
        if config.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_size>8192:
            raise ValueError('Hermes integration locations must be private operator configuration')
        values=json.loads(config.read_text())
        if not isinstance(values,dict) or set(values)!={'project_root','goals_root','workers_root'}:
            raise ValueError('Invalid Hermes integration locations')
        if any(not isinstance(v,str) or not Path(v).is_absolute() for v in values.values()):
            raise ValueError('Integration locations must be absolute')
        return {k:Path(v).resolve() for k,v in values.items()}
    # Development fallback only. Installed releases receive explicit locations.
    project = Path(project_root).resolve() if project_root is not None else Path(__file__).resolve().parents[1]
    state_home = Path(os.environ.get('XDG_STATE_HOME') or (Path.home() / '.local/state'))
    return {
        'project_root': project,
        'goals_root': state_home / 'jarvis/hermes-learning/task-agents',
        'workers_root': state_home / 'jarvis/hermes-orchestration',
    }
