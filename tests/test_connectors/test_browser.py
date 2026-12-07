"""OAuth launch failures must reach the next desktop launcher."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from connectors.browser import open_url


class BrowserLaunchTests(unittest.TestCase):
    def test_failed_launcher_tries_desktop_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            failed = root / 'failed'
            fallback = root / 'fallback'
            marker = root / 'opened'
            failed.write_text('#!/bin/sh\nexit 1\n')
            fallback.write_text(f'#!/bin/sh\ntouch "{marker}"\n')
            failed.chmod(0o700)
            fallback.chmod(0o700)
            with patch('connectors.browser.shutil.which', side_effect=[str(failed), str(fallback)]):
                self.assertTrue(open_url('https://accounts.google.com/'))
            self.assertTrue(marker.exists())

    def test_all_launchers_fail_returns_false(self):
        with patch('connectors.browser.shutil.which', return_value='/usr/bin/false'), \
             patch('connectors.browser.webbrowser.open', return_value=False):
            self.assertFalse(open_url('https://accounts.google.com/'))
