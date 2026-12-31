"""Composio platform connector for JARVIS OS.

Uses Composio Platform SDK sessions to manage user connections and execute tools.
Follows Composio Platform session architecture with stable user identities.
Enables autonomous platform discovery, automatic browser authentication, and action execution.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import webbrowser
from typing import Any
from urllib.parse import urlsplit

import httpx

from connectors import credentials
from kernel.env import is_placeholder

open_url = webbrowser.open

log = logging.getLogger(__name__)


MCP_ENDPOINT = "https://connect.composio.dev/mcp"


def _take_key(name: str, cached: str = '') -> str:
    env_key = os.environ.pop(name, None)
    for key in (env_key, credentials.get(name), cached):
        if isinstance(key, str) and key.strip() and not is_placeholder(key):
            return key.strip()
    return ''


def _sdk_key() -> str:
    global _api_key
    _api_key = _take_key('COMPOSIO_API_KEY', _api_key)
    return _api_key


def _mcp_credential() -> str:
    global _mcp_key, _mcp_session_id
    updated = _take_key('COMPOSIO_MCP_KEY', _mcp_key)
    if updated != _mcp_key:
        _mcp_session_id = None
    _mcp_key = updated
    return _mcp_key


_mcp_key = _take_key('COMPOSIO_MCP_KEY')
_api_key = _take_key('COMPOSIO_API_KEY')
_client = None
_client_key: str | None = None
_sessions: dict[str, Any] = {}
_mcp_session_id: str | None = None

DEFAULT_USER_ID = 'local-user'
log = logging.getLogger(__name__)

def _valid_authorization_url(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parsed = urlsplit(value)
        return parsed.scheme == 'https' and bool(parsed.hostname) and parsed.username is None and parsed.password is None
    except ValueError:
        return False



def is_native_platform(platform: str) -> str | None:
    """Identify if a platform should be routed to native connectors instead of Composio."""
    if not platform or not isinstance(platform, str):
        return None
    p = platform.strip().lower()
    if p in ('github', 'gh', 'git'):
        return 'github'
    if p in (
        'google', 'google workspace', 'workspace', 'google calendar', 'gcal', 'calendar',
        'google drive', 'gdrive', 'drive', 'google sheets', 'gsheets', 'sheets',
        'google docs', 'gdocs', 'docs', 'gmail', 'mail'
    ):
        return 'google'
    return None


def _check_native_github_status() -> dict[str, Any]:
    """Check status of pre-configured native GitHub integration."""
    try:
        import asyncio
        import concurrent.futures

        from connectors import github

        def run_sync() -> dict[str, Any]:
            return asyncio.run(github.dispatch('github_connection_status', {}))

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        if loop and loop.is_running():
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                res = pool.submit(run_sync).result(timeout=15)
        else:
            res = run_sync()

        login = res.get('login') if isinstance(res, dict) else None
        if res.get('success') and login:
            return {
                'success': True,
                'connected': True,
                'connecting': False,
                'toolkit': 'github',
                'status': 'ACTIVE',
                'login': login,
                'message': f"GitHub is connected natively as {login}.",
            }
        return {
            'success': True,
            'connected': False,
            'connecting': False,
            'toolkit': 'github',
            'status': 'NOT_CONNECTED',
            'setup_required': True,
            'message': "GitHub is not connected yet. Say 'authorize GitHub' to connect.",
        }
    except (httpx.HTTPError, OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError) as exc:
        return {
            'success': False,
            'connected': False,
            'connecting': False,
            'toolkit': 'github',
            'status': 'ERROR',
            'error': str(exc),
            'message': f"Could not check native GitHub connection status: {exc}",
        }


def _check_native_google_status() -> dict[str, Any]:
    """Check status of pre-configured native Google Workspace integration."""
    try:
        from connectors import google_workspace
        res = google_workspace.google_connection_status()
        connected = bool(res.get('connected'))
        drive_ready = bool(res.get('drive_connected'))
        if connected:
            return {
                'success': True,
                'connected': True,
                'connecting': False,
                'toolkit': 'google',
                'drive_connected': drive_ready,
                'status': 'ACTIVE',
                'message': res.get('message', "Google Workspace is connected natively."),
            }
        return {
            'success': True,
            'connected': False,
            'connecting': False,
            'toolkit': 'google',
            'status': 'NOT_CONNECTED',
            'setup_required': True,
            'message': res.get('message', "Google Workspace is not connected yet. Say 'authorize Google' to connect."),
        }
    except (httpx.HTTPError, OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError) as exc:
        return {
            'success': False,
            'connected': False,
            'connecting': False,
            'toolkit': 'google',
            'status': 'ERROR',
            'error': str(exc),
            'message': f"Could not check native Google Workspace connection status: {exc}",
        }


PLATFORM_ALIASES: dict[str, str] = {
    'google': 'google',
    'google workspace': 'google',
    'workspace': 'google',
    'google calendar': 'googlecalendar',
    'gcal': 'googlecalendar',
    'calendar': 'googlecalendar',
    'google drive': 'googledrive',
    'gdrive': 'googledrive',
    'drive': 'googledrive',
    'google sheets': 'googlesheets',
    'gsheets': 'googlesheets',
    'sheets': 'googlesheets',
    'google docs': 'googledocs',
    'gdocs': 'googledocs',
    'docs': 'googledocs',
    'gmail': 'gmail',
    'mail': 'gmail',
    'github': 'github',
    'git': 'github',
    'gh': 'github',
    'slack': 'slack',
    'notion': 'notion',
    'spotify': 'spotify',
    'linear': 'linear',
    'jira': 'jira',
    'trello': 'trello',
    'discord': 'discord',
    'twitter': 'twitter',
    'x': 'twitter',
    'asana': 'asana',
    'zoom': 'zoom',
    'airtable': 'airtable',
    'hubspot': 'hubspot',
    'salesforce': 'salesforce',
    'linkedin': 'linkedin',
    'linked in': 'linkedin',
    'figma': 'figma',
    'gitlab': 'gitlab',
    'bitbucket': 'bitbucket',
    'reddit': 'reddit',
    'youtube': 'youtube',
    'dropbox': 'dropbox',
    'clickup': 'clickup',
    'whatsapp': 'whatsapp',
    'telegram': 'telegram',
    'stripe': 'stripe',
    'zendesk': 'zendesk',
    'shopify': 'shopify',
    'supabase': 'supabase',
    'twilio': 'twilio',
    'microsoft teams': 'msteams',
    'teams': 'msteams',
    'msteams': 'msteams',
    'outlook': 'outlook',
    'google meet': 'googlemeet',
    'meet': 'googlemeet',
    'todoist': 'todoist',
}

TOOLS = {
    'composio_connection_status',
    'composio_authorize',
    'composio_search_tools',
    'composio_execute_tool',
    'connect_platform',
    'open_platform_authorization',
    'check_platform_connection',
    'execute_platform_action',
    'list_connected_platforms',
    'disconnect_platform',
}


def get_client():
    """Lazily instantiate the Composio client with the current private key."""
    global _client, _client_key
    key = _sdk_key()
    if not key:
        raise ValueError('COMPOSIO_API_KEY is missing from environment and credentials storage.')
    if _client is None or key != _client_key:
        from composio import Composio
        _client = Composio(api_key=key)
        _client_key = key
        _sessions.clear()
    return _client


def sdk_key_configured() -> bool:
    return bool(_sdk_key())


def mcp_key_configured() -> bool:
    return bool(_mcp_credential())



def get_session(user_id: str = DEFAULT_USER_ID):
    """Retrieve or create a cached Composio session for the user."""
    if user_id not in _sessions:
        client = get_client()
        session = client.create(user_id=user_id)
        _sessions[user_id] = session
    return _sessions[user_id]


def resolve_platform(platform: str, user_id: str = DEFAULT_USER_ID) -> str:
    """Normalize a platform name to its canonical Composio toolkit slug."""
    clean = platform.strip().lower()
    if clean in PLATFORM_ALIASES:
        return PLATFORM_ALIASES[clean]

    # Try removing non-alphanumeric characters
    compact = re.sub(r'[^a-z0-9]', '', clean)
    if compact in PLATFORM_ALIASES:
        return PLATFORM_ALIASES[compact]

    # Query Composio search if not in static alias map
    try:
        session = get_session(user_id=user_id)
        res = session.execute('COMPOSIO_SEARCH_TOOLS', arguments={'query': clean})
        data = getattr(res, 'data', {}) or {}
        for status_info in data.get('toolkit_connection_statuses', []):
            tk = status_info.get('toolkit')
            if tk:
                return tk.lower()
        results = data.get('results', [])
        if results and results[0].get('toolkits'):
            return results[0]['toolkits'][0].lower()
    except (httpx.HTTPError, OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError) as exc:
        log.debug("Composio platform lookup failed: %s", type(exc).__name__)

    return compact or clean


def get_connection_status(toolkit: str, user_id: str = DEFAULT_USER_ID) -> dict[str, Any]:
    """Check if an active connection exists for the specified toolkit and user."""
    native = is_native_platform(toolkit)
    if native == 'github':
        return _check_native_github_status()
    if native == 'google':
        return _check_native_google_status()

    # Try SDK client first (requires production API key)
    sdk_key = _sdk_key()
    if sdk_key:
        try:
            client = get_client()
            slug = resolve_platform(toolkit, user_id=user_id)
            response = client.connected_accounts.list(user_ids=[user_id])
            active_account = None
            pending_account = None
            items = list(getattr(response, 'items', []) or [])
            for item in items:
                item_slug = getattr(getattr(item, 'toolkit', None), 'slug', '')
                item_status = (getattr(item, 'status', None) or '').upper()
                if item_slug.lower() == slug:
                    if item_status == 'ACTIVE':
                        active_account = item
                        break
                    elif item_status in ('INITIALIZING', 'INITIATED', 'PENDING') and not pending_account:
                        pending_account = item

            if active_account:
                return {
                    'success': True,
                    'connected': True,
                    'connecting': False,
                    'toolkit': slug,
                    'account_id': getattr(active_account, 'id', None),
                    'status': 'ACTIVE',
                    'message': f"{slug.title()} is connected and active.",
                }

            if pending_account:
                return {
                    'success': True,
                    'connected': False,
                    'connecting': True,
                    'toolkit': slug,
                    'account_id': getattr(pending_account, 'id', None),
                    'status': 'CONNECTING',
                    'message': f"{slug.title()} is currently connecting — authorization is in progress. Please approve the prompt in your browser to complete connection.",
                }

            return {
                'success': True,
                'connected': False,
                'connecting': False,
                'toolkit': slug,
                'status': 'NO_ACTIVE_CONNECTION',
                'setup_required': True,
                'message': f"{slug.title()} is not connected yet.",
            }
        except (httpx.HTTPError, OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError) as exc:
            # Fall through to MCP if SDK fails
            log.debug("Composio status lookup failed: %s", type(exc).__name__)

    # Try MCP if SDK not available or failed
    mcp_key = _mcp_credential()
    if mcp_key:
        return _run_coro_sync(_mcp_check_connection_status(toolkit, user_id))

    return {
        'success': False,
        'connected': False,
        'connecting': False,
        'toolkit': toolkit,
        'status': 'ERROR',
        'setup_required': True,
        'error': 'No Composio API key configured (need COMPOSIO_API_KEY for SDK or COMPOSIO_MCP_KEY for MCP)',
    }


async def _mcp_check_connection_status(toolkit: str, user_id: str = DEFAULT_USER_ID) -> dict[str, Any]:
    """Check connection status via MCP."""
    # Search for the platform to get toolkit info
    search_res = await _mcp_call_tool('COMPOSIO_SEARCH_TOOLS', {'query': toolkit})
    if not search_res.get('success'):
        return {
            'success': True,
            'connected': False,
            'connecting': False,
            'toolkit': toolkit,
            'status': 'NO_ACTIVE_CONNECTION',
            'setup_required': True,
            'message': f"{toolkit.title()} is not connected yet.",
        }
    
    search_data = search_res.get('data', {})
    results = search_data.get('results', [])
    
    if not results:
        return {
            'success': True,
            'connected': False,
            'connecting': False,
            'toolkit': toolkit,
            'status': 'NO_ACTIVE_CONNECTION',
            'setup_required': True,
            'message': f"{toolkit.title()} is not connected yet.",
        }
    
    # Check connection statuses
    toolkit_statuses = results[0].get('toolkit_connection_statuses', [])
    for status_info in toolkit_statuses:
        if status_info.get('toolkit', '').lower() == toolkit.lower():
            status = (status_info.get('status') or '').upper()
            if status == 'ACTIVE':
                return {
                    'success': True,
                    'connected': True,
                    'connecting': False,
                    'toolkit': toolkit,
                    'status': 'ACTIVE',
                    'message': f"{toolkit.title()} is connected and active.",
                }
            elif status in ('INITIALIZING', 'INITIATED', 'PENDING'):
                return {
                    'success': True,
                    'connected': False,
                    'connecting': True,
                    'toolkit': toolkit,
                    'status': 'CONNECTING',
                    'message': f"{toolkit.title()} is currently connecting.",
                }
    return {
        'success': True,
        'connected': False,
        'connecting': False,
        'toolkit': toolkit,
        'status': 'NO_ACTIVE_CONNECTION',
        'setup_required': True,
        'message': f"{toolkit.title()} is not connected yet.",
    }


def authorize(toolkit: str, user_id: str = DEFAULT_USER_ID, open_in_browser: bool = False) -> dict[str, Any]:
    """Initiate a connection request for the requested toolkit.
    
    Returns a redirect URL for the user to complete authentication.
    """
    native = is_native_platform(toolkit)
    if native == 'github':
        from connectors import github
        res = github.github_authorize()
        return {
            'success': res.get('success', False),
            'toolkit': 'github',
            'status': 'awaiting_authorization' if res.get('success') else 'error',
            'completed': False,
            'redirect_url': res.get('auth_url'),
            'browser_opened': res.get('success', False),
            'instruction': res.get('message', 'Opened GitHub authorization in your browser.'),
            'error': res.get('error'),
        }
    if native == 'google':
        from connectors import google_workspace
        res = google_workspace.google_authorize()
        return {
            'success': res.get('success', False),
            'toolkit': 'google',
            'status': 'awaiting_authorization' if res.get('success') else 'error',
            'completed': False,
            'redirect_url': res.get('auth_url'),
            'browser_opened': res.get('success', False),
            'instruction': res.get('message', 'Opened Google authorization in your browser.'),
            'error': res.get('error'),
        }

    # Try SDK first (requires production API key)
    sdk_key = _sdk_key()
    if sdk_key:
        try:
            session = get_session(user_id=user_id)
            slug = resolve_platform(toolkit, user_id=user_id)
            req = session.authorize(slug)
            redirect_url = getattr(req, 'redirect_url', getattr(req, 'url', None))
            if not redirect_url:
                # Fallback to COMPOSIO_MANAGE_CONNECTIONS
                res = session.execute('COMPOSIO_MANAGE_CONNECTIONS', arguments={'toolkits': [slug]})
                res_data = getattr(res, 'data', {}) or {}
                results = res_data.get('results', {}).get(slug, {})
                redirect_url = results.get('redirect_url')

            if not redirect_url:
                return {'success': False, 'toolkit': slug,
                        'error': 'The provider returned no authorization link; connection was not established.'}
            if not _valid_authorization_url(redirect_url):
                return {'success': False, 'toolkit': slug,
                        'error': 'The provider returned an invalid authorization link; connection was not established.'}
            opened = open_url(redirect_url) if open_in_browser else False

            return {
                'success': True,
                'toolkit': slug,
                'status': 'awaiting_authorization',
                'completed': False,
                'connection_id': getattr(req, 'id', None),
                'redirect_url': redirect_url,
                'browser_opened': opened,
                'instruction': f'Open the link to authorize {slug}: {redirect_url}',
            }
        except (httpx.HTTPError, OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError) as exc:
            # Fall through to MCP if SDK fails
            log.debug("Composio authorization failed: %s", type(exc).__name__)

    # Try MCP authorization if SDK not available or failed
    mcp_key = _mcp_credential()
    if mcp_key:
        return _run_coro_sync(_mcp_authorize(toolkit, user_id, open_in_browser))

    return {
        'success': False,
        'toolkit': toolkit,
        'error': 'No Composio API key configured (need COMPOSIO_API_KEY for SDK or COMPOSIO_MCP_KEY for MCP)',
    }


async def _mcp_authorize(toolkit: str, user_id: str = DEFAULT_USER_ID, open_in_browser: bool = False) -> dict[str, Any]:
    """Authorize via MCP by searching for the platform and getting connection URL."""
    # For MCP, we can use COMPOSIO_MANAGE_CONNECTIONS to get the auth URL
    manage_res = await _mcp_call_tool('COMPOSIO_MANAGE_CONNECTIONS', {'toolkits': [toolkit]})
    if not manage_res.get('success'):
        return manage_res
    
    # Parse the nested response structure
    manage_data = manage_res.get('data', {})
    content = manage_data.get('content', [])
    
    # Find the text content and parse inner JSON
    inner_data = None
    for item in content:
        if item.get('type') == 'text':
            import json
            try:
                inner_data = json.loads(item['text'])
                break
            except json.JSONDecodeError:
                continue
    
    if not inner_data or not inner_data.get('successful'):
        return {
            'success': False,
            'toolkit': toolkit,
            'error': 'Could not get authorization URL from MCP',
        }
    
    results = inner_data.get('data', {}).get('results', {})
    toolkit_result = results.get(toolkit, {})
    redirect_url = toolkit_result.get('redirect_url')
    
    if not _valid_authorization_url(redirect_url):
        return {'success': False, 'toolkit': toolkit,
                'error': 'The provider returned an invalid authorization link; connection was not established.'}
    opened = open_url(redirect_url) if open_in_browser else False
    
    return {
        'success': True,
        'toolkit': toolkit,
        'status': 'awaiting_authorization',
        'completed': False,
        'redirect_url': redirect_url,
        'browser_opened': opened,
        'instruction': f'Open the link to authorize {toolkit}: {redirect_url}',
    }


def open_platform_authorization(platform: str, user_id: str = DEFAULT_USER_ID) -> dict[str, Any]:
    """Directly open the authorization / login page in the user's browser for a platform."""
    toolkit = resolve_platform(platform, user_id=user_id)
    auth = authorize(toolkit, user_id=user_id, open_in_browser=True)
    if not auth.get('success'):
        return {
            'success': False,
            'toolkit': toolkit,
            'status': 'ERROR',
            'error': auth.get('error', 'Failed to generate authorization URL'),
            'message': f"Could not open authorization page for {toolkit.title()}: {auth.get('error')}",
        }

    redirect_url = auth.get('redirect_url')
    browser_opened = auth.get('browser_opened', False)
    return {
        'success': True,
        'status': 'awaiting_authorization',
        'completed': False,
        'toolkit': toolkit,
        'redirect_url': redirect_url,
        'browser_opened': browser_opened,
        'message': (
            f"I have opened the {toolkit.title()} authorization page in your browser. "
            "Please log in and approve the connection, then let me know once you are done."
            if browser_opened else
            f"Please visit this link to authorize {toolkit.title()}: {redirect_url}"
        ),
    }


def check_platform_connection(platform: str, user_id: str = DEFAULT_USER_ID) -> dict[str, Any]:
    """Check whether a platform is currently connected, connecting, or not connected."""
    native = is_native_platform(platform)
    if native == 'github':
        return _check_native_github_status()
    if native == 'google':
        return _check_native_google_status()

    toolkit = resolve_platform(platform, user_id=user_id)
    status = get_connection_status(toolkit, user_id=user_id)
    if status.get('success') is False or status.get('status') == 'ERROR':
        return {
            'success': False,
            'connected': False,
            'connecting': False,
            'toolkit': toolkit,
            'status': 'ERROR',
            'setup_required': status.get('setup_required', False),
            'error': status.get('error', 'Failed to check connection status'),
            'message': status.get('message', f"Could not check {toolkit.title()} connection status: {status.get('error', 'unknown error')}"),
        }
    if status.get('connected'):
        return {
            'success': True,
            'connected': True,
            'connecting': False,
            'toolkit': toolkit,
            'status': 'ACTIVE',
            'message': f"{toolkit.title()} is connected and active.",
        }
    if status.get('connecting'):
        return {
            'success': True,
            'connected': False,
            'connecting': True,
            'toolkit': toolkit,
            'status': 'CONNECTING',
            'message': f"{toolkit.title()} is currently connecting — authorization is in progress. Please approve the prompt in your browser to complete connection.",
        }
    return {
        'success': True,
        'connected': False,
        'connecting': False,
        'toolkit': toolkit,
        'status': 'NOT_CONNECTED',
        'message': f"{toolkit.title()} is not connected yet. Would you like me to open the authorization page?",
    }


def connect_platform(platform: str, user_id: str = DEFAULT_USER_ID, reconnect: bool = False, open_in_browser: bool = True) -> dict[str, Any]:
    """Connect to a platform: check existing status, open direct auth in browser if needed."""
    toolkit = resolve_platform(platform, user_id=user_id)
    if not reconnect:
        status = get_connection_status(toolkit, user_id=user_id)
        if status.get('connected'):
            return {
                'success': True,
                'already_connected': True,
                'connected': True,
                'connecting': False,
                'toolkit': toolkit,
                'status': 'ACTIVE',
                'browser_opened': False,
                'message': status.get('message', f'{toolkit.title()} is already connected and active.'),
            }

    auth = authorize(toolkit, user_id=user_id, open_in_browser=open_in_browser)
    if not auth.get('success'):
        return {
            'success': False,
            'connected': False,
            'connecting': False,
            'toolkit': toolkit,
            'error': auth.get('error', 'Failed to generate authorization link'),
            'message': f"Could not initiate connection to {toolkit.title()}: {auth.get('error')}",
        }

    redirect_url = auth.get('redirect_url')
    browser_opened = auth.get('browser_opened', False)
    return {
        'success': True,
        'already_connected': False,
        'connected': False,
        'connecting': True,
        'status': 'awaiting_authorization',
        'completed': False,
        'toolkit': toolkit,
        'redirect_url': redirect_url,
        'browser_opened': browser_opened,
        'message': (
            f"I have opened the authentication page for {toolkit.title()} in your browser. "
            "Please approve the connection and let me know once you are done."
            if browser_opened else
            f"Please open the following authorization link to connect {toolkit.title()}: {redirect_url}"
        ),
    }


def list_connected_platforms(user_id: str = DEFAULT_USER_ID) -> dict[str, Any]:
    """List all currently active connected platforms for the user."""
    active = []
    # Include native GitHub if connected
    try:
        gh = _check_native_github_status()
        if gh.get('connected'):
            active.append('github')
    except (httpx.HTTPError, OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError):
        log.debug("Native GitHub status lookup failed")
    # Include native Google Workspace if connected
    try:
        gw = _check_native_google_status()
        if gw.get('connected'):
            active.append('google')
    except (httpx.HTTPError, OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError):
        log.debug("Native Google status lookup failed")

    composio_error = None
    try:
        client = get_client()
        response = client.connected_accounts.list(user_ids=[user_id])
        for item in getattr(response, 'items', []):
            if getattr(item, 'status', '').upper() == 'ACTIVE':
                slug = getattr(getattr(item, 'toolkit', None), 'slug', '')
                if slug and slug.lower() not in ('github', 'google'):
                    active.append(slug.lower())
    except (httpx.HTTPError, OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError):
        composio_error = 'Composio service request failed.'
        if not active:
            return {
                'success': False,
                'error': composio_error,
                'platforms': [],
                'count': 0,
                'secret_dir_exists': credentials.SECRET_DIR.is_dir(),
                'composio_mcp_configured': bool(
                    _mcp_credential()
                ),
            }
    unique_platforms = sorted(set(active))
    result = {
        'success': True,
        'platforms': unique_platforms,
        'count': len(unique_platforms),
        'message': f"Connected platforms ({len(unique_platforms)}): {', '.join(unique_platforms) if unique_platforms else 'None'}",
    }
    if composio_error:
        result['composio_sdk_error'] = composio_error
        result['composio_mcp_configured'] = bool(
            _mcp_credential()
        )
        result['secret_dir_exists'] = credentials.SECRET_DIR.is_dir()
    return result


def disconnect_platform(platform: str, user_id: str = DEFAULT_USER_ID) -> dict[str, Any]:
    """Disconnect or remove access to a specific platform."""
    client = get_client()
    toolkit = resolve_platform(platform, user_id=user_id)
    try:
        response = client.connected_accounts.list(user_ids=[user_id])
        deleted = []
        for item in getattr(response, 'items', []):
            item_slug = getattr(getattr(item, 'toolkit', None), 'slug', '')
            if item_slug.lower() == toolkit:
                item_id = getattr(item, 'id', None)
                if item_id:
                    client.connected_accounts.delete(item_id)
                    deleted.append(item_id)
        return {
            'success': True,
            'toolkit': toolkit,
            'deleted_count': len(deleted),
            'message': f"Disconnected {toolkit.title()}.",
        }
    except (httpx.HTTPError, OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError) as exc:
        return {
            'success': False,
            'toolkit': toolkit,
            'error': str(exc),
        }


def _execution_receipt(result) -> dict[str, Any]:
    """Preserve SDK failure flags even when transport returned no error text."""
    def field(name, default=None):
        return result.get(name, default) if isinstance(result, dict) else getattr(result, name, default)
    error = field('error')
    successful = field('successful')
    success = field('success')
    failed = bool(error) or successful is False or success is False
    return {'success': not failed, 'data': field('data'), 'log_id': field('log_id'),
            'error': error or ('Remote tool reported unsuccessful execution' if failed else None)}


def search_tools(query: str, user_id: str = DEFAULT_USER_ID) -> dict[str, Any]:
    """Search for relevant tools and toolkits using Composio runtime discovery."""
    session = get_session(user_id=user_id)
    res = session.execute('COMPOSIO_SEARCH_TOOLS', arguments={'query': query})
    return _execution_receipt(res)


def execute_tool(tool_slug: str, arguments: dict[str, Any] | None = None, user_id: str = DEFAULT_USER_ID) -> dict[str, Any]:
    """Execute a Composio tool using the user session and capture log ID and data."""
    session = get_session(user_id=user_id)
    res = session.execute(tool_slug, arguments=arguments or {})
    return _execution_receipt(res)


def execute_platform_action(platform: str, action: str, arguments: dict[str, Any] | None = None, user_id: str = DEFAULT_USER_ID) -> dict[str, Any]:
    """High-level action execution: checks connection, discovers tool, and runs it."""
    toolkit = resolve_platform(platform, user_id=user_id)
    status = get_connection_status(toolkit, user_id=user_id)

    if not status.get('connected'):
        auth = authorize(toolkit, user_id=user_id, open_in_browser=True)
        return {
            'success': False,
            'setup_required': True,
            'toolkit': toolkit,
            'redirect_url': auth.get('redirect_url'),
            'browser_opened': auth.get('browser_opened', False),
            'message': (
                f"{toolkit.title()} is not connected yet. "
                + ('I have opened the authentication page in your browser. ' if auth.get('browser_opened')
                   else 'The authentication page has not been opened. ')
                +
                "Please approve the connection and retry."
            ),
        }

    # Try SDK first (requires production API key)
    sdk_key = _sdk_key()
    if sdk_key:
        try:
            session = get_session(user_id=user_id)
            search_query = f"{toolkit} {action}"
            search_res = session.execute('COMPOSIO_SEARCH_TOOLS', arguments={'query': search_query})
            search_data = getattr(search_res, 'data', {}) or {}
            results = search_data.get('results', [])

            selected_tool = None
            if results:
                primary = results[0].get('primary_tool_slugs', [])
                related = results[0].get('related_tool_slugs', [])
                matching = lambda names: list(dict.fromkeys(cand for cand in names if
                    isinstance(cand, str) and cand.upper().startswith(toolkit.upper() + '_')))
                candidates = matching(primary) or matching(related)
                exact = next((cand for cand in candidates if cand.casefold() == action.strip().casefold()), None)
                if exact or len(candidates) == 1:
                    selected_tool = exact or candidates[0]
                elif len(candidates) > 1:
                    return {'success': False, 'status': 'blocked', 'toolkit': toolkit,
                            'candidates': candidates,
                            'error': 'Multiple actions match; inspect their schemas and select the exact tool. No action was executed.'}

            if not selected_tool:
                return {
                    'success': False,
                    'toolkit': toolkit,
                    'error': f'No matching tool found for action: {action}',
                    'message': f"I could not find a tool in {toolkit.title()} to perform '{action}'.",
                }

            exec_res = session.execute(selected_tool, arguments=arguments or {})
            return {
                **_execution_receipt(exec_res),
                'toolkit': toolkit,
                'tool_slug': selected_tool,
            }
        except (httpx.HTTPError, OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError) as exc:
            # Fall through to MCP if SDK fails
            log.debug("Composio action failed: %s", type(exc).__name__)

    # Try MCP if SDK not available or failed
    mcp_key = _mcp_credential()
    if mcp_key:
        return execute_platform_action_mcp(platform, action, arguments, user_id)

    return {
        'success': False,
        'toolkit': toolkit,
        'error': 'No Composio API key configured (need COMPOSIO_API_KEY for SDK or COMPOSIO_MCP_KEY for MCP)',
        'setup_required': True,
        'message': f"{toolkit.title()} is not connected yet.",
    }


async def dispatch(tool: str, arguments: dict) -> dict[str, Any]:
    """Async dispatcher matching the connector convention in JARVIS OS."""
    if tool not in TOOLS:
        return {'success': False, 'error': f'unsupported_tool: {tool}'}
    if not isinstance(arguments, dict):
        return {'success': False, 'error': 'arguments must be an object'}

    loop = asyncio.get_running_loop()
    user_id = arguments.get('user_id', DEFAULT_USER_ID)

    if tool == 'open_platform_authorization':
        platform = arguments.get('platform', '')
        return await loop.run_in_executor(None, open_platform_authorization, platform, user_id)

    if tool == 'check_platform_connection':
        platform = arguments.get('platform', '')
        return await loop.run_in_executor(None, check_platform_connection, platform, user_id)

    if tool == 'connect_platform':
        platform = arguments.get('platform', '')
        reconnect = arguments.get('reconnect', False)
        open_in_browser = arguments.get('open_in_browser', True)
        return await loop.run_in_executor(None, connect_platform, platform, user_id, reconnect, open_in_browser)

    if tool == 'execute_platform_action':
        platform = arguments.get('platform', '')
        action = arguments.get('action', '')
        args = arguments.get('arguments', {})
        native = is_native_platform(platform)
        if native:
            return {
                'success': False,
                'toolkit': native,
                'error': f"{native.title()} is integrated natively on JARVIS OS.",
                'message': (
                    f"{native.title()} is integrated natively. Please use native {native.title()} tools "
                    "(e.g. for GitHub: github_list_repositories, github_list_issues; "
                    "for Google: gmail_search, calendar_list_events, drive_search_files) rather than Composio."
                ),
            }
        return await loop.run_in_executor(None, execute_platform_action, platform, action, args, user_id)

    if tool == 'list_connected_platforms':
        return await loop.run_in_executor(None, list_connected_platforms, user_id)

    if tool == 'disconnect_platform':
        platform = arguments.get('platform', '')
        return await loop.run_in_executor(None, disconnect_platform, platform, user_id)

    if tool == 'composio_connection_status':
        toolkit = arguments.get('toolkit') or arguments.get('platform', '')
        return await loop.run_in_executor(None, get_connection_status, toolkit, user_id)

    if tool == 'composio_authorize':
        toolkit = arguments.get('toolkit') or arguments.get('platform', '')
        open_browser = arguments.get('open_in_browser', False)
        return await loop.run_in_executor(None, authorize, toolkit, user_id, open_browser)

    if tool == 'composio_search_tools':
        query = arguments.get('query', '')
        return await loop.run_in_executor(None, search_tools, query, user_id)

    if tool == 'composio_execute_tool':
        slug = arguments.get('tool_slug', '')
        args = arguments.get('arguments', {})
        return await loop.run_in_executor(None, execute_tool, slug, args, user_id)

    return {'success': False, 'error': f'unhandled_tool: {tool}'}
async def _mcp_initialize():
    """Initialize MCP session."""
    global _mcp_session_id
    key = _mcp_credential()
    if not key:
        return {'success': False, 'error': 'COMPOSIO_MCP_KEY not configured'}
    
    headers = {
        'x-consumer-api-key': key,
        'Content-Type': 'application/json',
        'Accept': 'application/json, text/event-stream'
    }
    payload = {
        'jsonrpc': '2.0',
        'id': 1,
        'method': 'initialize',
        'params': {
            'protocolVersion': '2024-11-05',
            'capabilities': {},
            'clientInfo': {'name': 'jarvis', 'version': '1.0'}
        }
    }
    
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(MCP_ENDPOINT, headers=headers, json=payload)
        if response.status_code != 200:
            return {'success': False, 'error': f'MCP initialize failed: {response.status_code}'}
        # Extract session ID from response headers if present
        _mcp_session_id = response.headers.get('mcp-session-id')
        return {'success': True}


async def _mcp_call_tool(tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Call an MCP tool."""
    key = _mcp_credential()
    if not key:
        return {'success': False, 'error': 'COMPOSIO_MCP_KEY not configured'}
    
    headers = {
        'x-consumer-api-key': key,
        'Content-Type': 'application/json',
        'Accept': 'application/json, text/event-stream'
    }
    if _mcp_session_id:
        headers['mcp-session-id'] = _mcp_session_id
    
    payload = {
        'jsonrpc': '2.0',
        'id': 2,
        'method': 'tools/call',
        'params': {
            'name': tool_name,
            'arguments': arguments
        }
    }
    
    async with httpx.AsyncClient(timeout=60.0) as client:
        response = await client.post(MCP_ENDPOINT, headers=headers, json=payload)
        if response.status_code != 200:
            return {'success': False, 'error': f'MCP call failed: HTTP {response.status_code}'}
        
        # Parse SSE response
        content = response.text
        for line in content.split('\n'):
            if line.startswith('data: '):
                try:
                    data = json.loads(line[6:])
                    if 'result' in data:
                        return {'success': True, 'data': data['result']}
                    elif 'error' in data:
                        return {'success': False, 'error': 'Composio MCP tool execution failed.'}
                except json.JSONDecodeError:
                    continue
        return {'success': False, 'error': 'No valid MCP response'}


def execute_platform_action_mcp(platform: str, action: str, arguments: dict[str, Any] | None = None, user_id: str = DEFAULT_USER_ID) -> dict[str, Any]:
    """Execute platform action via MCP."""
    # Search for the right tool slug via MCP
    search_res = _mcp_call_tool_sync('COMPOSIO_SEARCH_TOOLS', {'query': f'{platform} {action}'})
    if not search_res.get('success'):
        return search_res
    
    search_data = search_res.get('data', {})
    results = search_data.get('results', [])
    
    selected_tool = None
    if results:
        primary = results[0].get('primary_tool_slugs', [])
        related = results[0].get('related_tool_slugs', [])
        matching = lambda names: list(dict.fromkeys(cand for cand in names if
            isinstance(cand, str) and cand.upper().startswith(platform.upper() + '_')))
        candidates = matching(primary) or matching(related)
        exact = next((cand for cand in candidates if cand.casefold() == action.strip().casefold()), None)
        if exact or len(candidates) == 1:
            selected_tool = exact or candidates[0]
        elif len(candidates) > 1:
            return {'success': False, 'status': 'blocked', 'toolkit': platform,
                    'candidates': candidates,
                    'error': 'Multiple actions match; inspect their schemas and select the exact tool. No action was executed.'}
    
    if not selected_tool:
        return {
            'success': False,
            'toolkit': platform,
            'error': f'No matching tool found for action: {action}',
            'message': f"I could not find a tool in {platform.title()} to perform '{action}'.",
        }
    
    exec_res = _mcp_call_tool_sync(selected_tool, arguments or {})
    return {
        **exec_res,
        'toolkit': platform,
        'tool_slug': selected_tool,
    }


def _run_coro_sync(coro, timeout: float = 60):
    """Run a coroutine from sync code even when an event loop is already running."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop and loop.is_running():
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(asyncio.run, coro)
            return future.result(timeout=timeout)
    return asyncio.run(coro)


def _mcp_call_tool_sync(tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Synchronous wrapper for MCP tool call."""
    return _run_coro_sync(_mcp_call_tool(tool_name, arguments))
