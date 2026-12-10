import io
import os
import tarfile
import unittest
from pathlib import Path

from support import temporary_directory
from principiis.development_runtime import extract_workspace


def archive(*members):
    """A tar of (name, data) members; data None is a directory."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode='w', format=tarfile.PAX_FORMAT) as tar:
        for name, data in members:
            info = tarfile.TarInfo(name)
            if data is None:
                info.type, info.mode = tarfile.DIRTYPE, 0o755
                tar.addfile(info)
            else:
                info.size, info.mode = len(data), 0o644
                tar.addfile(info, io.BytesIO(data))
    buffer.seek(0)
    return buffer


def case_insensitive(directory):
    probe = directory / 'CaseProbe'
    probe.write_text('')
    try:
        return (directory / 'caseprobe').exists()
    finally:
        probe.unlink()


class ExtractWorkspaceTests(unittest.TestCase):
    def test_case_only_collision_keeps_the_first_and_reports_the_rest(self):
        # Rails' Sprockets cache holds directories such as `-l` and `-L`; a case-insensitive
        # host (macOS APFS) cannot keep both, so the later one is left out and reported.
        with temporary_directory() as name:
            root = Path(name)
            omitted = extract_workspace(archive(
                ('workspace', None), ('workspace/cache', None),
                ('workspace/cache/-l', None), ('workspace/cache/-l/a.cache', b'a'),
                ('workspace/cache/-L', None), ('workspace/cache/-L/b.cache', b'b'),
                ('workspace/app.rb', b'app')), root / 'out')
            self.assertEqual((root / 'out/cache/-l/a.cache').read_bytes(), b'a')
            self.assertEqual((root / 'out/app.rb').read_bytes(), b'app')
            if case_insensitive(root):
                self.assertEqual(omitted, ['cache/-L'])
                self.assertEqual(os.listdir(root / 'out/cache/-l'), ['a.cache'])
            else:
                self.assertEqual(omitted, [])
                self.assertEqual((root / 'out/cache/-L/b.cache').read_bytes(), b'b')

    def test_an_exact_duplicate_is_still_refused(self):
        with temporary_directory() as name:
            root = Path(name)
            with self.assertRaisesRegex(ValueError, 'appears twice'):
                extract_workspace(archive(('workspace', None), ('workspace/a', b'1'), ('workspace/a', b'2')),
                                  root / 'out')


if __name__ == '__main__':
    unittest.main()
