import asyncio
import base64
import json
import os
import struct
from pathlib import Path
import shutil

import pytest
from skills.errors import SkillError
from skills.skills import DesktopSkills

from harness.tool_tiers import domain_for_tool, intent_domains
from skills.domains.sculta import ScultaDomain
from widgets import openui_bridge, store


PNG = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/lD8AAAAASUVORK5CYII='
)


def fake_sculta(directory):
    directory.mkdir(mode=0o700)
    command = directory / 'sculta'
    command.write_text("""#!/usr/bin/env python3
import json, pathlib, struct, sys
args = sys.argv[1:]
model = pathlib.Path(args[args.index('--out') + 1])
preview = pathlib.Path(args[args.index('--render') + 1])
source = sys.stdin.read()
(model.parent / 'received.json').write_text(json.dumps({'args': args, 'source': source}))
chunk = b'{\"asset\":{\"version\":\"2.0\"}}'
chunk += b' ' * ((-len(chunk)) % 4)
glb = b'glTF' + struct.pack('<II', 2, 20 + len(chunk)) + struct.pack('<II', len(chunk), 0x4e4f534a) + chunk
model.write_bytes(glb)
preview.write_bytes(""" + repr(PNG) + """)
""")
    command.chmod(0o700)
    return directory


@pytest.mark.asyncio
async def test_sculta_cli_creates_bounded_assets_openui_can_render(tmp_path, monkeypatch):
    bin_dir = fake_sculta(tmp_path / 'bin')
    state = tmp_path / 'state'
    runtime = tmp_path / 'runtime'
    state.mkdir(mode=0o700)
    runtime.mkdir(mode=0o700)
    monkeypatch.setenv('PATH', f"{bin_dir}:{os.environ['PATH']}")
    monkeypatch.setenv('XDG_STATE_HOME', str(state))
    monkeypatch.setenv('XDG_RUNTIME_DIR', str(runtime))

    result = await ScultaDomain()._adapter_sculta_create_preview(
        'part = box(10, 10, 2) | bevel(0.5)', title='Test part')

    assert result['status'] == 'completed'
    assert result['title'] == 'Test part'
    assert Path(result['model_path']).is_file()
    assert Path(result['preview_path']).is_file()
    assert result['preview_width'] == result['preview_height'] == 1
    received = json.loads((Path(result['model_path']).parent / 'received.json').read_text())
    assert received['source'] == 'part = box(10, 10, 2) | bevel(0.5)'
    assert received['args'][:2] == ['eval', '--strict']
    assert '--no-fs' in received['args']

    action, errors, incomplete = openui_bridge.compile_openui(
        f'root = Image("{result["preview_path"]}", "{result["title"]}")\n',
        widget_id='sculta_preview')
    assert not errors and not incomplete
    session = store.WidgetStore(
        path=state / 'widget-session' / 'session.json',
        snapshot=runtime / 'widgets.json',
        request=runtime / 'widget-request.json',
    )
    card = store.make_native_widget(action['kind'], action['title'], action['data'],
                                    widget_id=action['id'], expires_seconds=0)
    assert session.present(card)['status'] == 'presented'
    assert session.visible_widgets()[0]['data']['source'].startswith('file://')


@pytest.mark.asyncio
async def test_missing_sculta_cli_reports_setup_required(tmp_path, monkeypatch):
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    monkeypatch.setenv('PATH', str(bin_dir))
    monkeypatch.setenv('XDG_STATE_HOME', str(tmp_path / 'state'))

    result = await ScultaDomain()._adapter_sculta_create_preview('part = box(2, 2, 2)')

    assert result['status'] == 'setup_required'
    assert 'not installed' in result['error']
    assert not list((tmp_path / 'state' / 'jarvis' / 'widget-session' / 'sculta').glob('*'))

@pytest.mark.asyncio
async def test_sculta_source_limit_is_checked_before_launch(tmp_path, monkeypatch):
    monkeypatch.setenv('XDG_STATE_HOME', str(tmp_path / 'state'))
    with pytest.raises(SkillError, match='16,000 bytes'):
        await ScultaDomain()._adapter_sculta_create_preview('x' * 16_001)


def test_sculta_is_discovered_only_for_3d_intents():
    assert domain_for_tool('sculta_create_preview') == 'sculta'
    assert 'sculta' in intent_domains('Create a 3D model and show its preview')
    assert 'sculta' not in intent_domains('Explain how 3D graphics work')


def test_sculta_manifest_is_registered_as_an_optional_external_domain():
    manifest = json.loads((Path(__file__).resolve().parents[1]
                           / 'skill_manifests/sculta.json').read_text())
    spec, = manifest['skills']
    assert spec['name'] == 'sculta_create_preview'
    assert DesktopSkills.ADAPTERS[spec['adapter']] == '_adapter_sculta_create_preview'
    assert DesktopSkills.ADAPTER_COMMANDS[spec['adapter']] == ('sculta',)


def test_sculta_tool_stays_hidden_without_external_cli(monkeypatch):
    original = shutil.which
    monkeypatch.setattr(
        'skills.skills.shutil.which',
        lambda command, path=None: None if command == 'sculta' else original(command, path=path),
    )
    skills = DesktopSkills()
    try:
        assert 'sculta_create_preview' not in {item['name'] for item in skills.declarations}
    finally:
        asyncio.run(skills.close_agent_jobs())
