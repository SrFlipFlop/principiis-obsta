import subprocess
import unittest
from unittest.mock import patch

from principiis.development_runtime import remove


def failing(stderr):
    return lambda argv, **_kwargs: subprocess.CompletedProcess(argv, 1, '', stderr)


class RemoveTests(unittest.TestCase):
    def test_an_absent_resource_counts_as_removed_with_the_cli_exit_status_line(self):
        # Docker CLI 29.9 appends `exit status 1` after the daemon's error.
        for argv, stderr in ((['network', 'rm', 'po-net'], 'Error response from daemon: network po-net not found\nexit status 1\n'),
                             (['rm', '-f', 'po-box'], 'Error response from daemon: No such container: po-box\nexit status 1\n'),
                             (['network', 'rm', 'po-net'], 'Error response from daemon: network po-net not found\n')):
            with patch('subprocess.run', failing(stderr)):
                remove('docker', argv)

    def test_another_failure_is_still_an_error(self):
        with patch('subprocess.run', failing('Error response from daemon: network po-net has active endpoints\nexit status 1\n')):
            with self.assertRaisesRegex(ValueError, 'active endpoints'):
                remove('docker', ['network', 'rm', 'po-net'])


if __name__ == '__main__':
    unittest.main()
