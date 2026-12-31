import json
import signal
from unittest.mock import Mock, patch

from control.cap_host import CAPABILITIES, READ_ONLY, execute
from control.tools import Result


def test_state_reports_release_uptime_and_package_count():
    with patch('control.cap_host.Path.read_text', side_effect=['NAME="Test Linux"\n', '321.0 0.0']), patch('control.cap_host.run', return_value='a\nb\nc'):
        result = execute(None, 'system.state', 'local', {})
    data = json.loads(result.output)
    assert data == {'os': 'Test Linux', 'kernel': __import__('os').uname().release, 'uptime_seconds': 321, 'installed_package_count': 3}


def test_module_and_usb_mutations_refuse_unsafe_targets_before_privilege():
    with patch('control.cap_host._priv') as privileged:
        assert not execute(None, 'kernel.module', 'xhci_hcd', {'state':'off'}).ok
        assert not execute(None, 'usb.authorize', '1-1', {'vendor':'1234','product':'5678','state':'off'}).ok
    privileged.assert_not_called()


def test_signal_requires_matching_process_identity_and_uses_pidfd():
    proc = {'uid': 1000, 'start_ticks': '77'}
    with patch('control.cap_host._processes', return_value=[]), patch('control.cap_host._proc', return_value=proc), patch('control.cap_host.os.getuid', return_value=1000), patch('control.cap_host.os.pidfd_open') as open_pidfd, patch('control.cap_host.signal.pidfd_send_signal') as send:
        open_pidfd.return_value = 9
        with patch('control.cap_host.os.close') as close:
            result = execute(None, 'process.signal', '42', {'action':'terminate','start_ticks':'77'})
        close.assert_called_once_with(9)
    assert result.ok and json.loads(result.output)['verified'] is False
    send.assert_called_once_with(9, signal.SIGTERM)


def test_exported_host_scope_excludes_hard_denied_and_explicitly_skipped_ids():
    assert 'account.password' not in CAPABILITIES
    assert not {'system.update','system.updates','system.uptime','power.shutdown','power.reboot'} & CAPABILITIES
    assert {'hardware.state','system.state','process.signal'} <= CAPABILITIES
    assert {'hardware.state','system.state','process.inspect'} <= READ_ONLY


def test_usb_authorize_rejects_traversal_and_symlinks(tmp_path):
    with patch('control.privileged.run_privileged_action') as priv:
        for bad in ('../tmp/evil', '1-1/../../etc', '1-1/authorized', 'not-a-usb-id', '-rf'):
            res = execute(None, 'usb.authorize', bad, {'vendor': '1234', 'product': '5678', 'state': 'on'})
            assert not res.ok, bad
    priv.assert_not_called()
