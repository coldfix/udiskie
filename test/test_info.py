"""Tests for udiskie-info using a mocked UDisks service."""

import contextlib
import io
import logging
import sys
import unittest
import warnings
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from udiskie.cli import Info


class TestInfo(unittest.TestCase):

    def run_info(self, *paths):
        devices = {
            '/dev/first': SimpleNamespace(id_type='ext4'),
            '/dev/second': SimpleNamespace(id_type='vfat'),
        }

        def find(path):
            if path not in devices:
                raise FileNotFoundError(path)
            return devices[path]

        udisks = Mock()
        udisks.find.side_effect = find
        stdout = io.StringIO()
        stderr = io.StringIO()
        argv = ['udiskie-info', '--no-config', '-o', 'id_type', *paths]
        root = logging.getLogger()
        with (patch.object(root, 'handlers', []),
              patch.object(root, 'level', root.level),
              patch('udiskie.udisks2.Daemon.create', return_value=udisks),
              patch.object(sys, 'argv', argv),
              contextlib.redirect_stdout(stdout),
              contextlib.redirect_stderr(stderr),
              warnings.catch_warnings()):
            warnings.filterwarnings('ignore', category=DeprecationWarning,
                                    module=r'gi\.events')
            status = Info.main()
        self.assertEqual(udisks.find.call_args_list, [call(path) for path in paths])
        return status, stdout.getvalue(), stderr.getvalue()

    def test_mixed_paths_preserve_output_order(self):
        self.assertEqual(
            self.run_info('/dev/stale-first', '/dev/second',
                          '/dev/stale-middle', '/dev/first'),
            (1, 'vfat\next4\n',
             'invalid device: /dev/stale-first\n'
             'invalid device: /dev/stale-middle\n'))

    def test_all_invalid(self):
        self.assertEqual(
            self.run_info('/dev/stale'),
            (1, '', 'invalid device: /dev/stale\n'))

    def test_all_valid(self):
        self.assertEqual(
            self.run_info('/dev/second', '/dev/first'),
            (0, 'vfat\next4\n', ''))


if __name__ == '__main__':
    unittest.main()
