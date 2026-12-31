"""Live bounded checks; installed/configured never imply account authorization."""
from __future__ import annotations

import asyncio
import os
import shutil
from datetime import UTC, datetime
from importlib.util import find_spec
from pathlib import Path


async def get_status():
    from connectors import api_anything, composio, credentials, google_workspace
    from connectors.agent_reach import AgentReachClient
    from connectors.api_service import request
    broker, retrieval = await asyncio.gather(request('health', {}), AgentReachClient().is_available())
    cli = Path.home() / '.local/share/jarvis-integrations/venv/bin/cli-hub'
    cli_path = str(cli) if cli.is_file() and os.access(cli, os.X_OK) else shutil.which('cli-hub')
    api_installed = api_anything.CLI_SCRIPT.is_file() and shutil.which(api_anything._resolve_bun()) is not None
    sdk_key_present = composio.sdk_key_configured()
    mcp_key_present = composio.mcp_key_configured()
    secret_dir = credentials.SECRET_DIR
    google_client_present = bool(credentials.get('GOOGLE_CLIENT_ID') and credentials.get('GOOGLE_CLIENT_SECRET'))
    github_client_present = bool(credentials.get('GITHUB_CLIENT_ID') and credentials.get('GITHUB_CLIENT_SECRET'))
    google_status = google_workspace.google_connection_status()
    return {'ok': True, 'status': 'complete', 'checked_at': datetime.now(UTC).isoformat(),
            'scope': 'local_service_readiness_not_account_authorization',
            'secret_store': {
                'path': str(secret_dir),
                'exists': secret_dir.is_dir(),
                'override_env': 'JARVIS_CONNECTOR_SECRET_DIR',
            },
            'services': {
                'api_anything': {'installed': api_installed, 'service_ready': bool(broker and broker.get('ok')),
                    'execution_mode': 'supervised_service' if broker and broker.get('ok') else 'bounded_local_process',
                    'domain': 'api_anything'},
                'cli_anything': {'installed': bool(cli_path), 'executable': cli_path,
                    'domain': 'cli_anything', 'individual_harnesses_verified': False},
                'composio': {'sdk_installed': find_spec('composio') is not None,
                    'sdk_configured': sdk_key_present,
                    'mcp_configured': mcp_key_present,
                    'configured': sdk_key_present or mcp_key_present,
                    'domain': 'composio',
                    'authorization': 'check_platform_connection_for_each_platform'},
                'google_workspace': {
                    'configured': google_client_present,
                    'token_file_present': bool(google_status.get('connected')),
                    'drive_scope_present': bool(google_status.get('drive_connected')),
                    'domain': 'workspace',
                    'authorization': 'local_token_file_check_not_live_verified',
                },
                'github': {
                    'configured': github_client_present,
                    'domain': 'github',
                    'authorization': 'check_github_connection_status',
                },
                'agent_reach': {'service_ready': retrieval, 'scope': 'retrieval_only'},
            },
            'execution_policy': {'automatic_write_replay': False,
                'api_writes': 'explicit allow_writes plus stable request_key; verified readback required',
                'routing': 'Composio account actions; discovered API operations; installed CLI application harnesses; observed GUI when required'}}
