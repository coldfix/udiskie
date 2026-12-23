"""Tests for udiskie-mount and udiskie-umount using a fake UDisks service."""

import contextlib
import io
import json
import logging
import os
import sys
import tempfile
import unittest
import warnings
from unittest.mock import patch

from udiskie.cli import Mount, Umount
from udiskie.udisks2 import Daemon, Device, Interface, PropertyHub


BLOCK_DEVICES = '/org/freedesktop/UDisks2/block_devices/'


def block(name, parent=None, slave=None, internal=True, usage='', uuid='',
          **interfaces):
    """Return the (object_path, properties) of a block device."""
    if parent:
        interfaces['Partition'] = {
            'Table': BLOCK_DEVICES + parent, 'UUID': ''}
    interfaces['Block'] = {
        'Device': '/dev/' + name,
        'PreferredDevice': '/dev/' + name,
        'HintSystem': internal,
        'HintIgnore': False,
        'Symlinks': [],
        'Drive': '/',
        'IdType': '',
        'IdUsage': usage,
        'IdUUID': uuid,
        'CryptoBackingDevice': BLOCK_DEVICES + slave if slave else '/',
    }
    return BLOCK_DEVICES + name, {
        Interface[key]: val for key, val in interfaces.items()}


def filesystem(*mount_paths):
    return {'MountPoints': list(mount_paths)}


class FakeDevice(Device):

    """Device that only records the operations performed on it."""

    async def _record(self, action):
        self._daemon.calls.append((action, self.device_file))

    async def mount(self, options=None):
        await self._record('mount')

    async def unmount(self):
        await self._record('unmount')

    async def unlock_keyfile(self, password):
        await self._record('unlock')
        objects = self._daemon._objects
        path, properties = block('dm-0', slave='internal3',
                                 Filesystem=filesystem())
        objects[path] = properties
        objects[self.object_path][Interface['Encrypted']] = {
            'CleartextDevice': path}


class FakeDaemon(Daemon):

    """Daemon with one internal and one external disk."""

    def __init__(self):
        self._log = logging.getLogger(__name__)
        self.keyfile_support = True
        self.version_info = (2, 10, 1)
        self.calls = []
        self._objects = dict([
            block('internal', PartitionTable={'Type': 'gpt'}),
            block('internal1', 'internal', Filesystem=filesystem()),
            block('internal2', 'internal', uuid='secret',
                  Filesystem=filesystem()),
            block('internal3', 'internal', usage='crypto',
                  Encrypted={'CleartextDevice': '/'}),
            block('internal4', 'internal', Filesystem=filesystem('/mnt/4')),
            block('external', internal=False,
                  PartitionTable={'Type': 'gpt'}),
            block('external1', 'external', internal=False,
                  Filesystem=filesystem()),
        ])

    def get(self, object_path, interfaces_and_properties=None):
        properties = self._objects.get(object_path)
        return properties and FakeDevice(
            self, object_path, PropertyHub(properties), None)

    async def _sync(self):
        pass


class TestExplicitDevices(unittest.TestCase):

    """Devices given on the command line take priority over ignore rules."""

    def run_program(self, program, *argv, rules=()):
        """Run the program and return (exit_code, operations)."""
        daemon = FakeDaemon()

        async def create_daemon():
            return daemon

        fd, config_file = tempfile.mkstemp(suffix='.json')
        self.addCleanup(os.unlink, config_file)
        with os.fdopen(fd, 'w') as f:
            json.dump({'device_config': list(rules)}, f)

        root = logging.getLogger()
        argv = ['udiskie', '--config', config_file, *argv]
        with (patch.object(root, 'handlers', []),
              patch.object(root, 'level', root.level),
              patch('udiskie.udisks2.Daemon.create', create_daemon),
              patch.object(sys, 'argv', argv),
              contextlib.redirect_stdout(io.StringIO()),
              contextlib.redirect_stderr(io.StringIO()),
              warnings.catch_warnings()):
            warnings.filterwarnings('ignore', category=DeprecationWarning,
                                    module=r'gi\.events')
            status = program.main()
        return status, daemon.calls

    def test_mount_internal(self):
        self.assertEqual(
            self.run_program(Mount, '/dev/internal1'),
            (0, [('mount', '/dev/internal1')]))

    def test_mount_ignored_in_config(self):
        self.assertEqual(
            self.run_program(
                Mount, '/dev/external1',
                rules=[{'device_file': '/dev/external1', 'ignore': True}]),
            (0, [('mount', '/dev/external1')]))

    def test_unlock_and_mount_internal(self):
        self.assertEqual(
            self.run_program(
                Mount, '-r', '-p', 'echo password', '/dev/internal3'),
            (0, [('unlock', '/dev/internal3'), ('mount', '/dev/dm-0')]))

    def test_unmount_internal(self):
        for path in ('/dev/internal4', '/mnt/4'):
            with self.subTest(path):
                self.assertEqual(
                    self.run_program(Umount, path),
                    (0, [('unmount', '/dev/internal4')]))

    def test_children_respect_their_own_rules(self):
        status, calls = self.run_program(
            Mount, '-r', '-p', 'echo password', '/dev/internal',
            rules=[{'id_uuid': 'secret', 'ignore': True}])
        self.assertEqual(status, 0)
        self.assertEqual(sorted(calls), [
            ('mount', '/dev/dm-0'),
            ('mount', '/dev/internal1'),
            ('unlock', '/dev/internal3'),
        ])

    def test_unrelated_path_matches_no_device(self):
        for path in ('.', ''):
            with self.subTest(path):
                self.assertEqual(
                    self.run_program(Umount, '--force', path), (1, []))

    def test_all_respects_ignore_rules(self):
        self.assertEqual(
            self.run_program(Mount, '--all'),
            (0, [('mount', '/dev/external1')]))
        self.assertEqual(self.run_program(Umount, '--all'), (0, []))


if __name__ == '__main__':
    unittest.main()
