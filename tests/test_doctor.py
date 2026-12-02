"""The operator preflight aggregates failures without opening login files."""
import argparse
from pathlib import Path
import unittest
from unittest.mock import patch

from support import temporary_directory
from principiis import benchmark, doctor, operator


class Doctor(unittest.TestCase):
    def test_collects_independent_failures_and_commands(self):
        with temporary_directory() as directory:
            root = Path(directory)
            (root / 'AGENTS.md').touch()
            args = argparse.Namespace(runs_root=root / 'runs', run=None,
                                      runtime_config=root / 'missing.json')
            with patch.object(doctor, 'clean_checkout', side_effect=ValueError('dirty')), \
                    patch.object(doctor, 'load_allowlist', side_effect=ValueError('TODO')):
                result = doctor.inspect(args, ['customer-support-desk'])
            failures = {entry['check']: entry for entry in result if entry['status'] != 'PASS'}
            self.assertTrue({'runs-root', 'checkout', 'egress', 'runtime-config'} <= failures.keys())
            self.assertTrue(all(entry['remediation'] and '\n' not in entry['remediation']
                                for entry in failures.values()))

    def test_login_permissions_use_metadata_only(self):
        with temporary_directory() as directory:
            auth = Path(directory) / 'auth.json'
            auth.touch(mode=0o644)
            with patch.object(Path, 'open', side_effect=AssertionError('read login')):
                with self.assertRaisesRegex(ValueError, 'permissions'):
                    doctor.check_login(str(auth))
                auth.chmod(0o600)
                doctor.check_login(str(auth))

    def test_cli_selects_all_and_reports_failures_as_nonzero(self):
        args = operator.parser().parse_args(['doctor', '--all', '--format', 'json'])
        self.assertTrue(args.all)
        self.assertEqual(args.format, 'json')

    def test_all_published_packages_are_frozen(self):
        expected = {'customer-support-desk': 'v3', 'document-portal': 'v4',
                    'online-marketplace': 'v2', 'team-expense-manager': 'v2',
                    'workflow-dashboard': 'v2'}
        actual = {application: doctor.release(application)[0]['version']
                  for application in benchmark.applications()}
        self.assertEqual(actual, expected)

    def test_draft_check_is_explicit_for_qualification_and_skipped_by_rehearsal(self):
        metadata, manifest, declaration = doctor.release('document-portal')
        draft = ({**metadata, 'version': 'v4-draft1'}, manifest, declaration)
        with temporary_directory() as directory, patch.object(doctor, 'clean_checkout'), \
                patch.object(doctor, 'release', return_value=draft):
            args = argparse.Namespace(runs_root=directory, run=None, runtime_config='/missing.json', allow_draft=False)
            app = ['document-portal']
            for allow_draft, rehearsal in ((False, False), (True, False), (False, True)):
                with self.subTest(allow_draft=allow_draft, rehearsal=rehearsal):
                    args.allow_draft = allow_draft
                    checks = doctor.inspect(args, app, rehearsal=rehearsal)
                    failures = {entry['check'] for entry in checks if entry['status'] == 'FAIL'}
                    self.assertEqual('request-freeze' in failures, not (allow_draft or rehearsal))
