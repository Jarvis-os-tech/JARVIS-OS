"""Service, process and discovery contracts without external account mutations."""
import asyncio
import json
import os
import sys
from unittest.mock import AsyncMock

import pytest

from connectors import api_anything as api
from connectors import api_service as service
from control.execution_policy import tool_timeout
from control.outcomes import classify_result
from harness.tool_tiers import DOMAINS, domain_for_tool, intent_domains


def test_api_write_request_key_cannot_inject_option(monkeypatch):
    execute = AsyncMock()
    monkeypatch.setattr(api, '_exec_bun_cmd', execute)
    result = asyncio.run(service.dispatch_local('call', {
        'site': 'example', 'op': 'create', 'args': {}, 'allow_writes': True,
        'request_key': '--help',
    }))
    assert result['status'] == 'rejected'
    execute.assert_not_awaited()
@pytest.mark.parametrize('name,domain', [
    ('api_anything_call', 'api_anything'), ('api_anything_propose', 'api_anything'),
    ('cli_hub_launch', 'cli_anything'), ('composio_execute_tool', 'composio'),
    ('integration_service_status', 'integrations'),
])
def test_integrations_are_discoverable(name, domain):
    assert domain in DOMAINS and domain_for_tool(name) == domain


def test_intent_hints_and_deadlines_cover_real_service_limits():
    assert 'api_anything' in intent_domains('ask the API agent')
    assert 'composio' in intent_domains('check Composio connectors')
    for name, minimum in [('api_anything_propose', 125), ('api_anything_learn', 185),
                          ('cli_hub_install', 120), ('cli_hub_matrix_install', 300)]:
        assert tool_timeout(name) > minimum
        assert tool_timeout('execute_domain_tool', {'tool_name': name}) == tool_timeout(name)


@pytest.mark.asyncio
@pytest.mark.parametrize('code,expected', [
    ('print(\'{"ok":true}\'); raise SystemExit(2)', False),
    ('print("not JSON")', False),
    ('print(\'{"ok":false,"error":"denied"}\')', False),
    ('print(\'{"ok":true,"data":42}\')', True),
    ('print(\'[{"name":"example"}]\')', True),
])
async def test_process_status_and_machine_output_are_both_required(monkeypatch, tmp_path, code, expected):
    monkeypatch.setattr(api, '_resolve_bun', lambda: sys.executable)
    monkeypatch.setattr(api, '_child_env', lambda: {'PATH': os.environ['PATH']})
    result = await api._exec_bun_cmd('-c', code, cwd=tmp_path)
    assert result['ok'] is expected


@pytest.mark.asyncio
async def test_accepted_write_is_not_completed(monkeypatch, tmp_path):
    monkeypatch.setattr(api, '_resolve_bun', lambda: sys.executable)
    monkeypatch.setattr(api, '_child_env', dict)
    result = await api._exec_bun_cmd('-c', 'print(\'{"ok":true,"write":"accepted"}\')', cwd=tmp_path)
    assert result['completed'] is False
    assert not classify_result(result).completed


@pytest.mark.asyncio
async def test_typed_arguments_and_stable_write_key_are_preserved(monkeypatch):
    execute = AsyncMock(return_value={'ok': True, 'write': 'applied'})
    monkeypatch.setattr(api, '_exec_bun_cmd', execute)
    args = {'enabled': True, 'items': [1, 2], 'note': 'spaces and = signs'}
    result = await service.dispatch_local('call', {'site': 'demo', 'op': 'update', 'args': args,
                                  'allow_writes': True, 'request_key': 'stable-1'})
    command = execute.call_args.args
    assert json.loads(command[command.index('--json') + 1]) == args
    assert command[-3:] == ('--allow-writes', '--idempotency-key', 'stable-1')
    assert result['write'] == 'applied'


@pytest.mark.asyncio
@pytest.mark.parametrize('operation,args', [
    ('call', {'site': 'demo', 'op': 'update', 'allow_writes': True}),
    ('call', {'site': '--help', 'op': 'read'}),
    ('call', {'site': 'demo', 'op': 'read', 'args': []}),
    ('learn', {'blueprint': []}), ('shell', {}),
])
async def test_invalid_requests_never_start_processes(monkeypatch, operation, args):
    execute = AsyncMock()
    monkeypatch.setattr(api, '_exec_bun_cmd', execute)
    result = await service.dispatch_local(operation, args)
    assert result['ok'] is False
    execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_cancellation_reaps_owned_process_group(monkeypatch, tmp_path):
    monkeypatch.setattr(api, '_resolve_bun', lambda: sys.executable)
    monkeypatch.setattr(api, '_child_env', dict)
    pidfile = tmp_path / 'pid'
    code = f'import os,time;open({str(pidfile)!r},"w").write(str(os.getpid()));time.sleep(30)'
    task = asyncio.create_task(api._exec_bun_cmd('-c', code, cwd=tmp_path))
    for _ in range(100):
        if pidfile.exists():
            break
        await asyncio.sleep(.01)
    assert pidfile.exists()
    pid = int(pidfile.read_text())
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


@pytest.mark.asyncio
async def test_real_service_socket_routes_health_and_rejects_unknown(monkeypatch, tmp_path):
    path = tmp_path / 'control.sock'
    monkeypatch.setattr(service, 'socket_path', lambda: path)
    server = await asyncio.start_unix_server(service.ApiService().handle, str(path))
    async with server:
        assert (await service.request('health', {}))['scope'] == 'transport_only'
        assert (await service.request('shell', {}))['ok'] is False


@pytest.mark.asyncio
async def test_untrusted_api_listener_receives_no_payload_or_local_retry(monkeypatch, tmp_path):
    path = tmp_path / 'control.sock'
    monkeypatch.setattr(service, 'socket_path', lambda: path)
    execute = AsyncMock()
    monkeypatch.setattr(service, 'dispatch_local', execute)
    received = asyncio.get_running_loop().create_future()

    async def listener(reader, writer):
        received.set_result(await reader.readline())
        writer.close()

    server = await asyncio.start_unix_server(listener, str(path))
    async with server:
        other_uid = os.getuid() ^ 1
        monkeypatch.setattr(os, 'getuid', lambda: other_uid)
        result = await api.search('example')
        assert result['status'] == 'rejected'
        assert await asyncio.wait_for(received, 1) == b''
        execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_missing_service_allows_local_execution(monkeypatch):
    monkeypatch.setattr(service, 'request', AsyncMock(return_value=None))
    execute = AsyncMock(return_value={'ok': True})
    monkeypatch.setattr(service, 'dispatch_local', execute)
    await api.search('example')
    execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_uncertain_service_result_never_replays_locally(monkeypatch):
    monkeypatch.setattr(service, 'request', AsyncMock(return_value={'ok': False, 'status': 'unknown'}))
    execute = AsyncMock()
    monkeypatch.setattr(service, 'dispatch_local', execute)
    result = await api.call_operation('demo', 'update', {}, True, 'same-key')
    assert result['status'] == 'unknown'
    execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_service_saturation_is_rejected_before_dispatch(monkeypatch, tmp_path):
    broker = service.ApiService()
    broker.active = 2
    path = tmp_path / 'control.sock'
    monkeypatch.setattr(service, 'socket_path', lambda: path)
    execute = AsyncMock()
    monkeypatch.setattr(service, 'dispatch_local', execute)
    server = await asyncio.start_unix_server(broker.handle, str(path))
    async with server:
        assert (await service.request('call', {}))['status'] == 'unavailable'
    execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_integration_status_reports_composio_mcp_google_and_github(monkeypatch, tmp_path):
    from connectors import composio, credentials, google_workspace, integration_status
    from connectors.agent_reach import AgentReachClient

    secret_dir = tmp_path / 'connectors'
    secret_dir.mkdir(mode=0o700)
    monkeypatch.setattr(credentials, 'SECRET_DIR', secret_dir)
    monkeypatch.setattr(composio, "_api_key", "")
    monkeypatch.setattr(composio, "_mcp_key", "")
    monkeypatch.delenv('COMPOSIO_API_KEY', raising=False)
    monkeypatch.delenv('COMPOSIO_MCP_KEY', raising=False)
    monkeypatch.setattr(service, 'request', AsyncMock(return_value={'ok': True}))
    monkeypatch.setattr(AgentReachClient, 'is_available', AsyncMock(return_value=False))
    monkeypatch.setattr(google_workspace, 'google_connection_status', lambda: {'connected': True, 'drive_connected': True})
    monkeypatch.setattr(
        credentials,
        'get',
        lambda name, default='': {
            'COMPOSIO_MCP_KEY': 'synthetic-mcp',
            'GOOGLE_CLIENT_ID': 'synthetic-google-id',
            'GOOGLE_CLIENT_SECRET': 'synthetic-google-secret',
            'GITHUB_CLIENT_ID': 'synthetic-gh-id',
            'GITHUB_CLIENT_SECRET': 'synthetic-gh-secret',
        }.get(name, default),
    )

    status = await integration_status.get_status()
    assert status['ok'] is True
    assert status['secret_store'] == {
        'path': str(secret_dir),
        'exists': True,
        'override_env': 'JARVIS_CONNECTOR_SECRET_DIR',
    }
    assert status['services']['composio']['mcp_configured'] is True
    assert status['services']['composio']['sdk_configured'] is False
    assert status['services']['composio']['configured'] is True
    assert status['services']['google_workspace']['configured'] is True
    assert status['services']['google_workspace']['token_file_present'] is True
    assert status['services']['google_workspace']['drive_scope_present'] is True
    assert status['services']['github']['configured'] is True
