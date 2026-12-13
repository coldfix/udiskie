"""Tests for udiskie-info using a fake UDisks service."""

import contextlib
import io
import logging
import sys
import unittest
import warnings
from types import SimpleNamespace
from unittest.mock import patch

from udiskie.cli import Info


DEVICES = {
    '/dev/first': SimpleNamespace(id_type='ext4'),
    '/dev/second': SimpleNamespace(id_type='vfat'),
}


class FakeDaemon:

    """Minimal UDisks daemon fake backed by a path-to-device mapping."""

    def __init__(self, devices):
        self._devices = devices

    def find(self, path):
        return self._devices.get(path)


def run_info(argv, devices):
    """Run udiskie-info and return (exit_code, stdout, stderr)."""
    daemon = FakeDaemon(devices)

    async def create_daemon():
        return daemon

    stdout = io.StringIO()
    stderr = io.StringIO()
    root = logging.getLogger()
    with (patch.object(root, 'handlers', []),
          patch.object(root, 'level', root.level),
          patch('udiskie.udisks2.Daemon.create', create_daemon),
          patch.object(sys, 'argv', argv),
          contextlib.redirect_stdout(stdout),
          contextlib.redirect_stderr(stderr),
          warnings.catch_warnings()):
        warnings.filterwarnings('ignore', category=DeprecationWarning,
                                module=r'gi\.events')
        status = Info.main()
    return status, stdout.getvalue(), stderr.getvalue()


class TestInfo(unittest.TestCase):

    def test_mixed_paths_preserve_output_order(self):
        status, stdout, stderr = run_info(
            ['udiskie-info', '--no-config', '-o', 'id_type',
             '/dev/stale-first', '/dev/second',
             '/dev/stale-middle', '/dev/first'],
            DEVICES,
        )
        self.assertEqual(status, 1)
        self.assertEqual(stdout, 'vfat\next4\n')
        self.assertEqual(
            stderr,
            'invalid device: /dev/stale-first\n'
            'invalid device: /dev/stale-middle\n',
        )

    def test_all_invalid(self):
        status, stdout, stderr = run_info(
            ['udiskie-info', '--no-config', '-o', 'id_type', '/dev/stale'],
            DEVICES,
        )
        self.assertEqual(status, 1)
        self.assertEqual(stdout, '')
        self.assertEqual(stderr, 'invalid device: /dev/stale\n')

    def test_all_valid(self):
        status, stdout, stderr = run_info(
            ['udiskie-info', '--no-config', '-o', 'id_type',
             '/dev/second', '/dev/first'],
            DEVICES,
        )
        self.assertEqual(status, 0)
        self.assertEqual(stdout, 'vfat\next4\n')
        self.assertEqual(stderr, '')


if __name__ == '__main__':
    unittest.main()
