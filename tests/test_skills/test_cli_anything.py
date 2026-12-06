import asyncio
import json
import unittest
from pathlib import Path
import tempfile
from unittest.mock import AsyncMock, patch

from skills.skills import DesktopSkills, SkillError


class CLIAnythingSkillTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.entries = {'cli-hub': '/usr/bin/cli-hub', 'cli-anything-gimp': 'cli-anything-gimp'}
        self.enterContext(patch.object(DesktopSkills, '_resolve_cli_entrypoint',
                                      side_effect=lambda name: self.entries.get(name)))
        with patch.object(DesktopSkills, '_discover_commands', return_value={'cli-hub': '/usr/bin/cli-hub'}):
            self.skills = DesktopSkills()
            self.skills._commands['cli-hub'] = '/usr/bin/cli-hub'
        self.hub = self.skills._command('cli-hub')
        self.max_out = self.skills._CLI_HUB_MAX_OUTPUT

    def test_manifest_loads_valid_schema(self):
        """Ensure all 9 cli-anything skills are loaded."""
        expected_skills = [
            'cli_hub_list',
            'cli_hub_search',
            'cli_hub_info',
            'cli_hub_install',
            'cli_hub_uninstall',
            'cli_hub_launch',
            'cli_hub_matrix_list',
            'cli_hub_matrix_preflight',
            'cli_hub_matrix_install',
        ]
        for skill in expected_skills:
            self.assertIn(skill, self.skills._skills)
            spec = self.skills._skills[skill]
            self.assertTrue(spec['adapter'].startswith('cli_hub.'))

    def test_all_adapters_approved(self):
        """Verify that all adapters for cli-anything skills are declared in ADAPTERS."""
        for skill_name, spec in self.skills._skills.items():
            if spec['adapter'].startswith('cli_hub.'):
                self.assertIn(spec['adapter'], DesktopSkills.ADAPTERS)
                adapter_method = DesktopSkills.ADAPTERS[spec['adapter']]
                self.assertTrue(hasattr(self.skills, adapter_method))

    async def test_cli_hub_list_routes_through_department(self):
        from department_agents.cli_agent import CLIAgentDepartment

        original = CLIAgentDepartment.execute

        async def execute(department, tool, arguments):
            return await original(department, tool, arguments)

        with patch.object(CLIAgentDepartment, 'execute', autospec=True, side_effect=execute) as route:
            with patch.object(self.skills, '_run', new_callable=AsyncMock, return_value='[]'):
                self.assertEqual(await self.skills.execute('cli_hub_list', {}), [])
            route.assert_awaited_once()

    async def test_cli_hub_list_returns_parsed_json(self):
        with patch.object(self.skills, '_run', new_callable=AsyncMock) as mock_run:
            mock_run.return_value = json.dumps({'categories': ['image', 'video']})
            result = await self.skills.execute('cli_hub_list', {})
            self.assertEqual(result, {'categories': ['image', 'video']})
            mock_run.assert_called_once_with(self.hub, 'list', '--json', max_output=self.max_out)

        with patch.object(self.skills, '_run', new_callable=AsyncMock) as mock_run:
            mock_run.return_value = json.dumps({'categories': ['image']})
            result = await self.skills.execute('cli_hub_list', {'category': 'image'})
            self.assertEqual(result, {'categories': ['image']})
            mock_run.assert_called_once_with(self.hub, 'list', '-c', 'image', '--json', max_output=self.max_out)

    async def test_cli_hub_search_validates_query(self):
        with patch.object(self.skills, '_run', new_callable=AsyncMock) as mock_run:
            mock_run.return_value = json.dumps([{'name': 'gimp'}])
            result = await self.skills.execute('cli_hub_search', {'query': 'photo'})
            self.assertEqual(result, [{'name': 'gimp'}])
            mock_run.assert_called_once_with(self.hub, 'search', 'photo', '--json', max_output=self.max_out)

        with self.assertRaises(SkillError):
            await self.skills.execute('cli_hub_search', {'query': '   '})

    async def test_cli_hub_info_validates_name(self):
        with patch.object(self.skills, '_run', new_callable=AsyncMock) as mock_run:
            mock_run.return_value = json.dumps([{'name': 'gimp', 'version': '1.0'}])
            result = await self.skills.execute('cli_hub_info', {'name': 'gimp'})
            self.assertEqual(result, {'name': 'gimp', 'version': '1.0'})
            mock_run.assert_called_once_with(self.hub, 'search', 'gimp', '--json', max_output=self.max_out)

        with self.assertRaises(SkillError):
            await self.skills.execute('cli_hub_info', {'name': ''})

    async def test_cli_hub_install_validates_name_and_dry_run(self):
        with patch.object(self.skills, '_run', new_callable=AsyncMock) as mock_run:
            mock_run.return_value = json.dumps([{'name': 'gimp', 'install_cmd': 'pip install gimp', 'entry_point': 'cli-anything-gimp', 'requires': None, 'version': '1.0'}])
            result = await self.skills.execute('cli_hub_install', {'name': 'gimp', 'dry_run': True})
            self.assertEqual(result['status'], 'dry_run')
            self.assertEqual(result['name'], 'gimp')
            self.assertEqual(result['install_cmd'], 'pip install gimp')

        with patch.object(self.skills, '_run', new_callable=AsyncMock) as mock_run:
            mock_run.side_effect = [
                json.dumps([{'name': 'gimp', 'install_cmd': 'pip install gimp'}]),
                'installed output'
            ]
            result = await self.skills.execute('cli_hub_install', {'name': 'gimp', 'dry_run': False})
            self.assertEqual(result['status'], 'installed')
            self.assertEqual(result['name'], 'gimp')

    async def test_cli_hub_uninstall_validates_name(self):
        with patch.object(self.skills, '_run', new_callable=AsyncMock) as mock_run:
            mock_run.return_value = 'uninstalled output'
            result = await self.skills.execute('cli_hub_uninstall', {'name': 'gimp'})
            self.assertEqual(result['status'], 'uninstalled')
            self.assertEqual(result['name'], 'gimp')
            mock_run.assert_called_once_with(self.hub, 'uninstall', 'gimp', timeout=60, max_output=10000)

    async def test_cli_hub_launch_validates_name(self):
        with patch.object(self.skills, '_run', new_callable=AsyncMock) as mock_run:
            mock_run.side_effect = [
                json.dumps([{'name': 'gimp', 'entry_point': 'cli-anything-gimp'}]),
                json.dumps({'res': 'ok'})
            ]
            result = await self.skills.execute('cli_hub_launch', {'name': 'gimp', 'args': ['--json'], 'json_output': True})
            self.assertEqual(result, {'res': 'ok'})

        with patch.object(self.skills, '_run', new_callable=AsyncMock) as mock_run, \
             patch.object(self.skills, '_launch', new_callable=AsyncMock) as mock_launch:
            mock_run.return_value = json.dumps([{'name': 'gimp', 'entry_point': 'cli-anything-gimp'}])
            mock_run.side_effect = [mock_run.return_value, 'process output']
            result = await self.skills.execute('cli_hub_launch', {'name': 'gimp', 'args': ['file.png']})
            self.assertEqual(result['status'], 'unverified')
            self.assertFalse(result['completed'])
            mock_launch.assert_not_called()
            self.assertEqual(mock_run.call_args.args, ('cli-anything-gimp', 'file.png'))

    async def test_cli_hub_matrix_list_returns_parsed_json(self):
        with patch.object(self.skills, '_run', new_callable=AsyncMock) as mock_run:
            mock_run.return_value = json.dumps({'matrices': ['video-creation']})
            result = await self.skills.execute('cli_hub_matrix_list', {})
            self.assertEqual(result, {'matrices': ['video-creation']})
            mock_run.assert_called_once_with(self.hub, 'matrix', 'list', '--json', max_output=self.max_out)

    async def test_cli_hub_matrix_preflight_handles_exit_3(self):
        with patch.object(self.skills, '_run', new_callable=AsyncMock) as mock_run:
            mock_run.return_value = json.dumps({'summary': {'gaps': ['ffmpeg']}})
            result = await self.skills.execute('cli_hub_matrix_preflight', {'matrix': 'video-creation'})
            self.assertEqual(result['status'], 'partial')

    async def test_cli_hub_matrix_install_validates_params(self):
        with patch.object(self.skills, '_run', new_callable=AsyncMock) as mock_run:
            mock_run.return_value = json.dumps({'summary': {}})
            result = await self.skills.execute('cli_hub_matrix_install', {
                'matrix': 'video-creation',
                'capability': 'video.edit',
                'dry_run': True
            })
            self.assertEqual(result['status'], 'dry_run')
            mock_run.assert_called_once_with(
                self.hub, 'matrix', 'install', 'video-creation',
                '--capability', 'video.edit', '--dry-run', '--json',
                timeout=300, max_output=self.max_out, ok_codes=(0, 3)
            )

    def test_skills_excluded_when_cli_hub_missing(self):
        """Verify graceful degradation when cli-hub is not installed."""
        with patch.object(DesktopSkills, '_discover_commands', return_value={'cli-hub': None}), \
                patch.object(DesktopSkills, '_resolve_cli_entrypoint', return_value=None):
            for exclude in (False, True):
                skills = DesktopSkills(exclude_unavailable=exclude)
                for skill_name, spec in skills._skills.items():
                    self.assertFalse(spec['adapter'].startswith('cli_hub.'))

    async def test_missing_cli_is_not_discoverable_or_accepted_in_tasks(self):
        del self.entries['cli-hub']
        self.assertNotIn('cli_hub_launch', {item['name'] for item in self.skills.declarations})
        self.assertFalse(self.skills._valid_task_step('cli_hub_launch', {'name': 'gimp'}))
        catalog = await self.skills._adapter_list_capabilities(query='cli_hub_launch')
        launch = next(item for item in catalog['capabilities'] if item['name'] == 'cli_hub_launch')
        self.assertFalse(launch['available'])
        self.assertEqual(launch['missing_commands'], ['cli-hub'])
        self.entries['cli-hub'] = '/usr/bin/cli-hub'
        self.assertIn('cli_hub_launch', {item['name'] for item in self.skills.declarations})

    async def test_launch_rejects_unstructured_arguments_without_executing(self):
        with patch.object(self.skills, '_run', new_callable=AsyncMock) as run:
            for args in ('--json; touch /tmp/no', {'command': 'help'}, [7]):
                with self.assertRaises(SkillError):
                    self.skills.resolve_domain_call('cli_anything', 'cli_hub_launch',
                                                    json.dumps({'name': 'gimp', 'args': args}))
                with self.assertRaises(SkillError):
                    await self.skills._adapter_cli_hub_launch('gimp', args=args)
            run.assert_not_awaited()

    async def test_launch_uses_declared_entrypoint_and_preserves_argument_boundaries(self):
        self.entries['alternate-cli'] = '/isolated/venv/bin/alternate-cli'
        with patch.object(self.skills, '_run', new_callable=AsyncMock,
                          side_effect=[json.dumps([{'name': 'gimp', 'entry_point': 'alternate-cli'}]),
                                       '{"ok":true}']) as run:
            name, arguments = self.skills.resolve_domain_call('cli_anything', 'cli_hub_launch',
                json.dumps({'name': 'gimp', 'args': ['open', 'a file; $(false).png'], 'json_output': True}))
            result = await self.skills.execute(name, arguments)
        self.assertEqual(result, {'ok': True})
        self.assertEqual(run.call_args.args,
                         ('/isolated/venv/bin/alternate-cli', 'open', 'a file; $(false).png', '--json'))

    async def test_missing_harness_never_reports_launch_success(self):
        del self.entries['cli-anything-gimp']
        with patch.object(self.skills, '_run', new_callable=AsyncMock,
                          return_value=json.dumps([{'name': 'gimp', 'entry_point': 'cli-anything-gimp'}])) as run:
            with self.assertRaisesRegex(SkillError, 'cli-anything-gimp is not installed'):
                await self.skills._adapter_cli_hub_launch('gimp', args=['open'])
            self.assertEqual(run.await_count, 1)


class CLIEntrypointDiscoveryTests(unittest.TestCase):
    def test_existing_install_layouts_are_found_without_path(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            root = home / 'release'
            owner = DesktopSkills.__new__(DesktopSkills)
            owner._command_overrides = {}
            for relative in ('release/.venv/bin/cli-hub', 'release/venv/bin/cli-hub',
                             '.local/share/jarvis-integrations/venv/bin/cli-hub'):
                with self.subTest(layout=relative):
                    executable = home / relative
                    executable.parent.mkdir(parents=True, exist_ok=True)
                    executable.write_text('')
                    executable.chmod(0o755)
                    with patch('skills.skills.__file__', str(root / 'skills/skills.py')), \
                            patch.object(Path, 'home', return_value=home), \
                            patch('skills.skills.shutil.which', return_value=None):
                        self.assertEqual(owner._resolve_command('cli-hub'), str(executable))
                        executable.chmod(0o644)
                        self.assertIsNone(owner._resolve_command('cli-hub'))
                    executable.unlink()

    def test_valid_explicit_command_override_has_priority(self):
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / 'custom-hub'
            executable.write_text('')
            executable.chmod(0o755)
            owner = DesktopSkills.__new__(DesktopSkills)
            owner._command_overrides = {'cli-hub': str(executable)}
            with patch.object(owner, '_resolve_cli_entrypoint') as discover:
                self.assertEqual(owner._resolve_command('cli-hub'), str(executable))
                discover.assert_not_called()

    def test_runtime_release_finds_shared_symlinked_venv(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'release'
            root.mkdir()
            venv = Path(directory) / 'shared-venv'
            (venv / 'bin').mkdir(parents=True)
            executable = venv / 'bin/cli-hub'
            executable.touch()
            executable.chmod(0o755)
            (root / '.venv').symlink_to(venv, target_is_directory=True)
            owner = DesktopSkills.__new__(DesktopSkills)
            owner._command_overrides = {}
            with patch('skills.skills.__file__', str(root / 'skills/skills.py')), \
                    patch.object(Path, 'home', return_value=Path(directory)), \
                    patch('skills.skills.shutil.which', return_value=None):
                self.assertEqual(owner._resolve_command('cli-hub'), str(root / '.venv/bin/cli-hub'))


if __name__ == '__main__':
    unittest.main()
