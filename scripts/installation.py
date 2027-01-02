"""Publish user commands and units, and remove only unchanged installer-owned files."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def fingerprint(path):
    if path.is_symlink():
        return 'link:' + os.readlink(path)
    if path.is_file():
        with path.open('rb') as stream:
            return hashlib.file_digest(stream, 'sha256').hexdigest()
    return None


def install(root, binaries, units, release, fresh, new_venv):
    manifest = root / 'installed.json'
    owned = json.loads(manifest.read_text()) if manifest.exists() else {}
    if fresh:
        for path in release.rglob('*'):
            if (digest := fingerprint(path)) is not None:
                owned[str(path.relative_to(root))] = digest
        owned['current'] = fingerprint(root / 'current')
    if new_venv:
        owned['venv'] = fingerprint(root / 'venv')
    for source in (root / 'current/bin').glob('jarvis*'):
        if not source.is_file():
            continue
        target = binaries / source.name
        if target.exists() or target.is_symlink():
            continue
        target.symlink_to(source)
        owned['bin/' + source.name] = fingerprint(target)
    for source in (root / 'current/systemd').glob('jarvis-*'):
        if source.suffix not in ('.service', '.timer'):
            continue
        target = units / source.name
        if target.exists() or target.is_symlink():
            continue
        content = source.read_text()
        if root != binaries.parent / 'share/jarvis-runtime':
            location = str(root).replace('%', '%%').replace('\\', '\\\\').replace(' ', r'\x20')
            content = content.replace('%h/.local/share/jarvis-runtime', location)
        # Drop redundant self-referencing Alias= entries created when resolving unit symlinks.
        lines = []
        for line in content.splitlines(keepends=True):
            stripped = line.strip()
            if stripped.startswith('Alias='):
                aliases = [alias for alias in stripped[len('Alias='):].split() if alias != source.name]
                if not aliases:
                    continue
                newline = '\n' if line.endswith('\n') else ''
                line = f"Alias={' '.join(aliases)}{newline}"
            lines.append(line)
        content = ''.join(lines)
        with target.open('x') as stream:
            os.fchmod(stream.fileno(), 0o644)
            stream.write(content)
        owned['unit/' + source.name] = fingerprint(target)
    temporary = manifest.with_suffix('.new')
    temporary.write_text(json.dumps(owned, sort_keys=True))
    temporary.replace(manifest)


def panel_fingerprints(folder):
    return {str(path.relative_to(folder)): fingerprint(path) for path in folder.rglob('*')}


def remove_panel(root, config):
    record = root / 'panel.json'
    if not record.is_file():
        return
    owned = json.loads(record.read_text())
    for plugin_id, filename, key in (
        ('jarvis.widgets', 'jarvis-panel.json', 'entry'),
        ('omarchy-dynamic-island', 'jarvis-island.json', 'island_entry'),
    ):
        plugin = config / 'plugins' / plugin_id
        receipt = config / 'backups' / filename
        if not (receipt.is_file() and plugin.is_dir() and not plugin.is_symlink() and
                panel_fingerprints(plugin) == json.loads(receipt.read_text())['files']):
            continue
        settings = config / 'shell.json'
        if owned.get(key) and settings.is_file() and not settings.is_symlink():
            original = settings.read_bytes()
            state = json.loads(original)
            entry = next((item for item in state.get('plugins', [])
                          if isinstance(item, dict) and item.get('id') == plugin_id), None)
            if entry is not None:
                # The island fills its own settings after launch. Keep a recoverable copy.
                if len(entry) > 1:
                    with tempfile.NamedTemporaryFile(dir=receipt.parent, prefix=plugin_id + '-', delete=False) as saved:
                        saved.write(original)
                if (key == 'island_entry' and 'installed_layout' in owned
                        and state.get('bar', {}).get('layout') == owned['installed_layout']):
                    state['bar']['layout'] = owned['previous_layout']
                state['plugins'].remove(entry)
                with tempfile.NamedTemporaryFile('w', dir=config, delete=False) as out:
                    os.fchmod(out.fileno(), settings.stat().st_mode & 0o777)
                    json.dump(state, out, indent=2, ensure_ascii=False)
                    out.write('\n')
                if settings.read_bytes() != original:
                    Path(out.name).unlink()
                    raise RuntimeError('Concurrent Omarchy settings change; retry uninstall')
                os.replace(out.name, settings)
        shutil.rmtree(plugin)
        receipt.unlink()
    theme = config / 'themes/jarvis'
    if owned.get('theme') and theme.is_symlink() and theme.readlink() == root / 'current/config/omarchy/themes/jarvis':
        theme.unlink()
    record.unlink()


def uninstall(root, binaries, units):
    manifest = root / 'installed.json'
    if not manifest.is_file():
        raise SystemExit('No installation receipt. No files removed.')
    owned = json.loads(manifest.read_text())
    remove_panel(root, units.parent.parent / 'omarchy')
    # Stop services while their release and launchers still exist.
    for name in sorted(owned, key=lambda n: not n.startswith('unit/')):
        expected = owned[name]
        parts = Path(name).parts
        if not parts or Path(name).is_absolute() or '..' in parts:
            raise ValueError('Invalid installation receipt')
        if parts[0] in ('unit', 'bin') and len(parts) == 2 and parts[1].startswith('jarvis'):
            path = (units if parts[0] == 'unit' else binaries) / parts[1]
        elif name in ('current', 'venv') or (len(parts) >= 3 and parts[0] == 'releases' and parts[1].startswith('install.')):
            path = root / name
            if path.parent.resolve() != root.resolve() / path.parent.relative_to(root):
                continue
        else:
            raise ValueError('Unknown installation entry')
        if fingerprint(path) != expected:
            continue
        if parts[0] == 'unit' and not os.environ.get('JARVIS_INSTALL_HOME'):
            subprocess.run(['systemctl', '--user', 'disable', '--now', path.name], check=True)
        path.unlink()
        if parts[0] == 'releases' and path.suffix == '.py':
            cache = path.parent / '__pycache__'
            if cache.is_dir() and not cache.is_symlink():
                for compiled in cache.glob(path.stem + '.cpython-*.pyc'):
                    compiled.unlink()
    manifest.unlink()
    # Prune remaining empty release directories; never touch user-owned files.
    for current, _dirnames, filenames in os.walk(root, topdown=False, followlinks=False):
        if filenames:
            continue
        folder = Path(current)
        if not folder.is_symlink():
            try:
                folder.rmdir()
            except OSError:
                pass


if __name__ == '__main__':
    action, root, binaries, units, *args = sys.argv[1:]
    paths = Path(root), Path(binaries), Path(units)
    if action == 'install':
        install(*paths, Path(args[0]), args[1] == '1', args[2] == '1')
    elif action == 'uninstall':
        uninstall(*paths)
    else:
        raise SystemExit('Expected install or uninstall')
