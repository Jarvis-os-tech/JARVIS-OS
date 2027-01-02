"""Small offline voice module (offline fallback voice disabled)."""
import json
import re


class OfflineSpeech:
    """Offline synthetic voice disabled per user policy."""
    def __init__(self):
        self.sample_rate = 24000

    def synthesize(self, text):
        """Offline fallback speech disabled completely; returns empty audio."""
        return b''


def result_text(name, arguments, outcome, *, result=None):
    if outcome.status == 'needs_confirmation':
        return 'That action requires confirmation. Say confirm or cancel.'
    if not outcome.completed:
        return 'I could not verify that the local command completed.'
    if name == 'system_query' and arguments.get('topic') in ('time', 'battery') and isinstance(result, str):
        return result[:240]
    if name == 'control_vision_mode' and arguments.get('action') == 'stop':
        return 'Vision sharing is off.'
    if name == 'system_control' and arguments.get('action', '').endswith('_get') and isinstance(result, str):
        return result[:240]
    if name in ('capability_run', 'hypr_query') and result:
        try:
            data = json.loads(result) if isinstance(result, str) else result
            kind = arguments.get('kind') or arguments.get('capability')
            if kind == 'workspaces':
                ids = [str(row['id']) for row in data if isinstance(row.get('id'), int) and row['id'] > 0]
                return 'Open workspaces: ' + ', '.join(ids) + '.' if ids else 'No numbered workspaces are open.'
            if kind in ('activewindow', 'clients', 'app.running'):
                names = (data['applications'] if kind == 'app.running' else
                         [row.get('class', '') for row in ([data] if kind == 'activewindow' else data)])
                labels = [n for n in names if re.fullmatch(r'[A-Za-z0-9._ -]{1,64}', n)]
                if kind == 'activewindow':
                    return f'{labels[0]} is focused.' if labels else 'No focused application was identified.'
                return f'{len(names)} windows: ' + ', '.join(labels[:10]) + '.' if labels else 'No application names available.'
            if kind == 'monitors':
                return f'{len(data)} active displays.'
            if kind == 'network.dns':
                servers = [row['server'] for row in data['servers']]
                return 'DNS servers: ' + ', '.join(servers[:6]) + '.' if servers else 'No DNS servers were reported.'
            if kind == 'network.diagnose':
                return f"Network status: {data['general']}. {len(data['routes'])} default routes and {len(data['dns']['servers'])} DNS servers."
            if kind == 'network.signal':
                values = data['active_signal_percent']
                return f'Wi-Fi signal is {values[0]} percent.' if values else 'No active Wi-Fi link.'
            if kind == 'package.state':
                version = re.search(r'^Version\s*:\s*(\S+)', data['details'], re.MULTILINE)
                return f"{data['package']} version {version[1]} is installed." if version else 'Package version not available.'
            if kind == 'system.health':
                return f"Available memory: {data['memory']['MemAvailable']}. Free disk space: {data['root_disk']['free_bytes'] // 2**30} gigabytes."
            if kind == 'usb.list':
                return f'{len(data)} USB devices detected.'
            if kind == 'storage.list':
                return f"{len(data['blockdevices'])} storage devices detected."
            if isinstance(data, dict) and 'properties' in data:
                return f"{data['unit']} is {data['properties']['ActiveState']}."
        except (ValueError, KeyError, TypeError, AttributeError):
            pass
    if name == 'file_operation' and arguments.get('action') == 'navigate':
        return f"Opened {arguments.get('path')}."
    if name == 'launch_app':
        return 'The requested application is open.'
    if name == 'take_screenshot':
        return 'Screenshot captured.'
    if name == 'lock_screen':
        return 'Screen locked.'
    if name == 'move_window_to_workspace':
        return f"Moved window to workspace {arguments.get('workspace')}."
    if name == 'audio_set_device':
        return f"Switched audio {arguments.get('kind', 'output')} to {arguments.get('device')}."
    if name == 'system_control':
        action = arguments.get('action', '')
        if action in ('volume_set', 'brightness_set'):
            return f"{action.split('_')[0].capitalize()} set to {arguments['value']} percent."
        if action in ('volume_adjust', 'brightness_adjust'):
            direction = 'increased' if arguments['value'] > 0 else 'decreased'
            return f"{action.split('_')[0].capitalize()} {direction}."
        if action == 'workspace_switch':
            return f"Switched to workspace {arguments['workspace']}."
        if action == 'workspace_back':
            return 'Switched to previous workspace.'
        if action == 'window_close':
            return 'Window closed.'
        if action == 'window_fullscreen':
            return 'Toggled fullscreen.'
        if action == 'window_minimize':
            return 'Window minimized.'
        if action == 'window_focus':
            return f"Focused {arguments.get('target', 'window')}."
        if action == 'media_play':
            return 'Playback resumed.'
        if action == 'media_pause':
            return 'Playback paused.'
        if action == 'media_play_pause':
            return 'Playback toggled.'
        if action == 'media_next':
            return 'Skipped to next track.'
        if action == 'media_previous':
            return 'Returned to previous track.'
        if action == 'mute_set':
            return 'Speakers muted.' if arguments['enabled'] else 'Speakers unmuted.'
    return 'The local command completed.'
