"""Exercise the real installer and its exposed commands outside the source cwd."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


def test_installed_commands_and_distributed_config(tmp_path):
    root = Path(__file__).resolve().parents[1]
    destination = tmp_path / 'installation'
    fake_bin = tmp_path / 'fake-bin'
    fake_bin.mkdir()
    systemctl = fake_bin / 'systemctl'
    systemctl.write_text('#!/bin/sh\nexit 0\n')
    systemctl.chmod(0o755)
    # Stub desktop audio utilities in fake-bin if missing in headless CI environments
    for tool in ('pw-record', 'pw-play', 'pw-cli', 'pactl'):
        if shutil.which(tool) is None:
            t = fake_bin / tool
            t.write_text('#!/bin/sh\nexit 0\n')
            t.chmod(0o755)
    env = dict(os.environ)
    env.pop('PYTHONPATH', None)
    env.update(JARVIS_INSTALL_HOME='installation',
               JARVIS_MEMORY_PATH=str(tmp_path / 'synthetic-state'),
               XDG_CONFIG_HOME=str(destination / '.config'),
               PATH=str(fake_bin) + os.pathsep + env['PATH'])
    def run(*args, timeout=30):
        result = subprocess.run(args, check=False, cwd=tmp_path, env=env, capture_output=True, text=True, timeout=timeout)
        assert result.returncode == 0, result.stderr + result.stdout
        return result.stdout
    run('bash', str(root / 'scripts/install.sh'))
    assert (destination / '.config/jarvis-voice/config.toml').stat().st_mode & 0o777 == 0o600
    runtime = destination / '.local/share/jarvis-runtime'
    installed = runtime / 'current'
    assert installed.is_symlink()
    assert Path(os.readlink(installed)).is_absolute()
    assert (installed / 'memory/__init__.py').is_file()
    assert not (installed / 'memory/data').exists()
    assert not (installed / 'connectors/.secrets').exists()
    assert (destination / '.config/systemd/user/jarvis-memory-highlights.timer').is_file()
    assert (installed / 'control/omarchy_guides/SKILL.md').is_file() or (installed / 'jarvis_control/omarchy_guides/SKILL.md').is_file()
    assert (installed / 'control/web_text.py').is_file() or (installed / 'jarvis_control/web_text.py').is_file()
    assert (installed / 'department_agents/memory/schema.sql').is_file()
    assert not (installed / 'department_agents/memory/state').exists()
    assert not (installed / 'scripts/jarvis-shell-hook.sh.jarvis.bak').exists() and not (installed / 'scripts/shell-hook.sh.jarvis.bak').exists()
    interpreter = installed / '.venv/bin/python'
    run(str(interpreter), '-c',
        'import sys; sys.path.insert(0, ' + repr(str(installed)) + '); '
        'from skills.skills import DesktopSkills; from voice.background import monitor; '
        'from harness.task_events import CONTRACT; from control import shell_terminal; import learning, memory')
    run(str(interpreter), '-I', '-c',
        'import sys; sys.path.insert(0, ' + repr(str(installed)) + '); '
        'from foundation.status import snapshot; from widgets.publisher import run')

    service = (destination / '.config/systemd/user/jarvis-voice.service').read_text()
    assert '%h/.local/share/jarvis-runtime/current/bin/jarvis-voice run' in service
    assert '%h/.local/share/jarvis-runtime/current' in service

    exposed = destination / '.local/bin'
    assert 'usage:' in run(str(exposed / 'jarvis-proactive'), '--help')
    assert 'usage:' in run(str(exposed / 'jarvis-voice'), '--help')
    assert 'PASS:' in run(str(exposed / 'jarvis-voice'), '--check')
    help_text = run(str(exposed / 'jarvis'), '--help')
    assert 'System Control' in help_text
    assert 'jarvis pair' not in help_text
    assert 'usage:' in run(str(exposed / 'jarvis-control'), '--help')
    assert 'usage:' in run(str(exposed / 'jarvis-widgets'), '--help')
    assert 'PASS:' in run(str(exposed / 'jarvis'), 'check')
    for command in ('task', 'vision', 'say', 'doctor'):
        assert 'usage:' in run(str(exposed / 'jarvis'), command, '--help')
    memory = str(exposed / 'jarvis-memory')
    assert 'remembered' in run(memory, '--json', 'store', 'Synthetic fixture prefers bronze notebooks')
    recalled = json.loads(run(memory, '--json', 'search', 'bronze'))
    assert any('bronze' in fact['text'] for fact in recalled['facts'])


def test_installer_preserves_existing_runtime_pointer_and_release(tmp_path):
    root = Path(__file__).resolve().parents[1]
    destination = tmp_path / 'installation'
    runtime = destination / '.local/share/jarvis-runtime'
    current = runtime / 'current'
    release = runtime / 'releases/existing'
    release.mkdir(parents=True)
    for package in ('voice', 'harness', 'contracts', 'learning', 'config', 'kernel', 'foundation'):
        target_pkg = 'voice_layer' if package == 'voice' else ('orchestration' if package == 'harness' else ('configs' if package == 'config' else ('core' if package == 'kernel' else package)))
        src = root / package if (root / package).exists() else root / target_pkg
        shutil.copytree(src, release / target_pkg, symlinks=True, ignore_dangling_symlinks=True)
    shutil.copytree(root / 'memory', release / 'memory',
                    ignore=shutil.ignore_patterns('data', '__pycache__', '*.pyc'))
    shutil.copy2(root / 'requirements.txt', release / 'requirements.txt')
    (release / 'bin').mkdir()
    for command in ('jarvis-voice', 'jarvis', 'jarvis-memory', 'jarvis-control'):
        entry = release / 'bin' / command
        entry.write_text('#!/bin/sh\nexit 0\n')
        entry.chmod(0o755)
    target_venv = (root / '.venv').resolve() if (root / '.venv').is_dir() else Path(sys.prefix).resolve()
    (release / '.venv').symlink_to(target_venv, target_is_directory=True)
    (release / 'release.json').write_text('{"commit":"existing","schema_version":1}')
    (release / 'user-state').write_text('keep')
    current.symlink_to(release)
    fake_bin = tmp_path / 'fake-bin'
    fake_bin.mkdir()
    systemctl = fake_bin / 'systemctl'
    systemctl.write_text('#!/bin/sh\nexit 0\n')
    systemctl.chmod(0o755)
    env = dict(os.environ)
    env.pop('PYTHONPATH', None)
    env.update(JARVIS_INSTALL_HOME=str(destination), PATH=str(fake_bin) + os.pathsep + env['PATH'])
    result = subprocess.run(['bash', str(root / 'scripts/install.sh')], cwd=tmp_path,
                            env=env, capture_output=True, text=True, timeout=30, check=False)
    assert result.returncode == 0, result.stderr + result.stdout
    assert current.resolve() == release
    assert (release / 'user-state').read_text() == 'keep'
    assert (release / 'kernel').is_symlink()
    result = subprocess.run(
        [str(release / '.venv/bin/python'), '-c',
         'import sys; sys.path.insert(0, ' + repr(str(release)) + '); import memory.skills'],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=30, check=False)
    assert result.returncode == 0, result.stderr + result.stdout


def test_reinstall_preserves_checkout_launchers_and_service(tmp_path):
    root = Path(__file__).resolve().parents[1]
    home = tmp_path / 'home'
    fake_bin = tmp_path / 'bin'
    fake_bin.mkdir()
    (fake_bin / 'systemctl').symlink_to(shutil.which('true'))
    env = dict(os.environ, JARVIS_INSTALL_HOME=str(home), PATH=f"{fake_bin}:{os.environ['PATH']}")
    cmd = ['bash', str(root / 'scripts/install.sh')]
    subprocess.run(cmd, cwd=tmp_path, env=env, check=True, capture_output=True)
    service = home / '.config/systemd/user/jarvis-shell.service'
    service.write_text('[Service]\nExecStart=/checkout/bin/jarvis-de\n')
    commands = ('jarvis-de', 'jarvis-shell', 'jarvis-voice', 'jarvis-control', 'jarvis-memory')
    for command in commands:
        launcher = home / '.local/bin' / command
        launcher.unlink()
        launcher.symlink_to(root / 'bin' / command)
    subprocess.run(cmd, cwd=tmp_path, env=env, check=True, capture_output=True)
    for command in commands:
        assert (home / '.local/bin' / command).samefile(root / 'bin' / command)
    assert 'ExecStart=/checkout/bin/jarvis-de' in service.read_text()
    custom = home / '.local/bin/jarvis-personal'
    custom.write_text('keep')
    saved = home / '.local/share/jarvis-runtime/data/my-notes'
    saved.parent.mkdir()
    saved.write_text('keep')
    config = home / '.config/omarchy/shell.json'
    config.parent.mkdir(parents=True)
    config.write_text('{"version":1,"plugins":[{"id":"host.clock"}]}')
    current = home / '.local/share/jarvis-runtime/current'
    subprocess.run([sys.executable, '-I', '-c',
                    ('import sys; sys.path.insert(0, sys.argv[1]); '
                     'from scripts.install_widget_plugin import install; install()'), str(current)],
                   env=dict(env, HOME=str(home), XDG_CONFIG_HOME=str(home / '.config'),
                            XDG_DATA_HOME=str(home / '.local/share')), check=True)
    assert (config.parent / 'plugins/jarvis.widgets/widgets/Widgets.qml').is_file()
    island = config.parent / 'plugins/omarchy-dynamic-island'
    assert (island / 'Island.qml').read_bytes() == (current / 'shell/island/Island.qml').read_bytes()
    style = config.parent / 'plugins/jarvis.widgets/shell/style'
    assert (style / 'Style.qml').is_file() and (style / 'qmldir').is_file()
    assert (style / 'ThemeFile.qml').is_file()
    state = json.loads(config.read_text())
    next(item for item in state['plugins'] if item['id'] == 'omarchy-dynamic-island')['style'] = 'notch'
    state['idle'] = {'lock': 300}
    config.write_text(json.dumps(state))
    subprocess.run(['bash', str(root / 'scripts/uninstall.sh')], cwd=tmp_path, env=env, check=True)
    assert custom.read_text() == saved.read_text() == 'keep'
    assert 'ExecStart=/checkout/bin/jarvis-de' in service.read_text()
    assert (home / '.local/bin/jarvis-voice').samefile(root / 'bin/jarvis-voice')
    assert not (home / '.local/bin/jarvis-widgets').is_symlink()
    assert not (home / '.config/systemd/user/jarvis-statusd.service').exists()
    assert not (config.parent / 'plugins/jarvis.widgets').exists()
    assert not island.exists()
    assert not (config.parent / 'themes/jarvis').is_symlink()
    assert json.loads(config.read_text()) == {'version': 1, 'plugins': [{'id': 'host.clock'}], 'idle': {'lock': 300}}


def test_setup_on_first_login_without_shell_settings(tmp_path):
    from scripts.install_widget_plugin import install

    install(tmp_path)
    base = tmp_path / 'omarchy'
    settings = json.loads((base / 'shell.json').read_text())
    assert {p['id'] for p in settings['plugins']} >= {'jarvis.widgets', 'omarchy-dynamic-island'}
    assert (base / 'plugins/omarchy-dynamic-island/views/QuickControlsView.qml').is_file()


def test_stock_clock_moves_clear_of_notch_but_custom_layout_survives(tmp_path, monkeypatch):
    from scripts.install_widget_plugin import install

    stock = tmp_path / 'stock'
    (stock / 'shell').mkdir(parents=True)
    (stock / 'shell/shell.qml').touch()
    defaults = stock / 'config/omarchy/shell.json'
    defaults.parent.mkdir(parents=True)
    clock = {'id': 'omarchy.clock'}
    layout = {'left': [], 'centerBegin': [], 'center': [clock], 'centerEnd': [], 'right': []}
    config = {'version': 1, 'bar': {'position': 'top', 'layout': layout}, 'plugins': []}
    defaults.write_text(json.dumps(config))
    monkeypatch.setenv('OMARCHY_PATH', str(stock))
    install(tmp_path)
    settings = tmp_path / 'omarchy/shell.json'
    placed = json.loads(settings.read_text())['bar']['layout']
    assert placed['center'] == [] and placed['left'] == [clock]
    layout['center'] = [{'id': 'custom.clock'}]
    settings.write_text(json.dumps(config))
    install(tmp_path)
    assert json.loads(settings.read_text())['bar']['layout'] == layout


def test_setup_preserves_independently_installed_island(tmp_path):
    from scripts.install_widget_plugin import install

    base = tmp_path / 'omarchy'
    island = base / 'plugins/omarchy-dynamic-island'
    island.mkdir(parents=True)
    (island / 'Island.qml').write_text('custom')
    settings = base / 'shell.json'
    entry = {'id': 'omarchy-dynamic-island', 'style': 'island'}
    settings.write_text(json.dumps({'version': 1, 'plugins': [entry]}))
    install(tmp_path)
    assert (island / 'Island.qml').read_text() == 'custom'
    assert json.loads(settings.read_text())['plugins'] == [entry, {'id': 'jarvis.widgets'}]
    assert not (base / 'backups/jarvis-island.json').exists()


def test_panel_only_upgrade_adds_island_without_resetting_other_settings(tmp_path):
    from scripts.install_widget_plugin import install

    base = tmp_path / 'omarchy'
    base.mkdir()
    settings = base / 'shell.json'
    initial = {'version': 1, 'plugins': [{'id': 'jarvis.widgets'}], 'idle': {'lock': 321}}
    settings.write_text(json.dumps(initial))
    install(tmp_path, refresh=True)
    install(tmp_path, refresh=True)
    assert json.loads(settings.read_text()) == {
        **initial, 'plugins': [*initial['plugins'], {'id': 'omarchy-dynamic-island'}]}
    assert (base / 'plugins/omarchy-dynamic-island/Island.qml').is_file()


def test_installer_rejects_incomplete_existing_runtime_without_repointing(tmp_path):
    root = Path(__file__).resolve().parents[1]
    destination = tmp_path / 'installation'
    runtime = destination / '.local/share/jarvis-runtime'
    release = runtime / 'releases/incomplete'
    (release / '.venv/bin').mkdir(parents=True)
    (release / '.venv/bin/python').symlink_to(shutil.which('python3'))
    (release / 'release.json').write_text('{"commit":"incomplete","schema_version":1}')
    current = runtime / 'current'
    current.symlink_to(release)
    env = dict(os.environ, JARVIS_INSTALL_HOME=str(destination))
    result = subprocess.run(['bash', str(root / 'scripts/install.sh')], cwd=tmp_path,
                            env=env, capture_output=True, text=True, timeout=30, check=False)
    assert result.returncode != 0
    assert current.resolve() == release
    assert not (destination / '.local/bin/jarvis-voice').exists()


def test_missing_runtime_dependency_cannot_publish_current(tmp_path):
    root = Path(__file__).resolve().parents[1]
    shadow = tmp_path / 'shadow'
    shadow.mkdir()
    (shadow / 'google.py').write_text('# Simulate a Python environment without google.genai.\n')
    destination = tmp_path / 'installation'
    env = dict(os.environ, JARVIS_INSTALL_HOME=str(destination), PYTHONPATH=str(shadow))
    result = subprocess.run(['bash', str(root / 'scripts/install.sh')], cwd=tmp_path,
                            env=env, capture_output=True, text=True, timeout=30, check=False)
    assert result.returncode != 0
    assert 'Missing runtime dependencies: google.genai' in result.stderr
    assert not (destination / '.local/share/jarvis-runtime/current').is_symlink()
    assert not list((destination / '.local/share/jarvis-runtime/releases').glob('install.*'))
    assert not (destination / '.local/bin/jarvis-voice').exists()


def test_installer_tracks_memory_highlights_timer_without_starting_it(tmp_path):
    root = Path(__file__).resolve().parents[1]
    runtime = tmp_path / 'runtime'
    release = runtime / 'releases/current-release'
    systemd = release / 'systemd'
    systemd.mkdir(parents=True)
    (systemd / 'jarvis-memory-highlights.timer').write_text(
        '[Timer]\nOnCalendar=daily\n'
    )
    (systemd / 'jarvis-memory-highlights.service').write_text(
        '[Service]\nExecStart=/bin/true\n'
    )
    (runtime / 'current').symlink_to(release)
    units = tmp_path / 'units'
    binaries = tmp_path / 'bin'
    units.mkdir()
    binaries.mkdir()
    calls = tmp_path / 'systemctl-calls'
    fake_systemctl = tmp_path / 'systemctl'
    fake_systemctl.write_text(f'#!/bin/sh\necho "$@" >> "{calls}"\n')
    fake_systemctl.chmod(0o755)
    env = dict(os.environ, JARVIS_INSTALL_HOME=str(tmp_path), PATH=f'{tmp_path}:{os.environ["PATH"]}')
    installer = root / 'scripts/installation.py'
    subprocess.run([sys.executable, '-I', str(installer), 'install', str(runtime),
                    str(binaries), str(units), str(release), '0', '0'],
                   env=env, check=True)
    manifest = json.loads((runtime / 'installed.json').read_text())
    assert 'unit/jarvis-memory-highlights.timer' in manifest
    assert (units / 'jarvis-memory-highlights.timer').is_file()
    assert not calls.exists()

    subprocess.run([sys.executable, '-I', str(installer), 'uninstall', str(runtime),
                    str(binaries), str(units)], env=env, check=True)
    assert not (units / 'jarvis-memory-highlights.timer').exists()
    assert not calls.exists()
