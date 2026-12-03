"""The operator preflight aggregates failures without opening login files."""
import argparse
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from support import temporary_directory
from principiis import benchmark, doctor, operator


class Doctor(unittest.TestCase):
    def test_qualification_requires_current_manifest_and_completed_rehearsal(self):
        with temporary_directory() as directory:
            root = Path(directory)
            manifest = root / 'evaluator' / 'v9' / 'manifest.json'
            manifest.parent.mkdir(parents=True)
            manifest.write_text('{}')
            record = root / 'controls' / 'v9' / 'records' / 'qualification.json'
            record.parent.mkdir(parents=True)
            pin = 'a' * 64
            with self.assertRaisesRegex(ValueError, 'missing'):
                doctor.qualification_evidence({'private_bundle_sha256': pin}, manifest)
            record.write_text('[]')
            with self.assertRaisesRegex(ValueError, 'invalid'):
                doctor.qualification_evidence({'private_bundle_sha256': pin}, manifest)
            data = {'manifest_sha256': 'b' * 64, 'rehearsal': {'unexpected': 0, 'cells': [1]}}
            record.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, 'different manifest'):
                doctor.qualification_evidence({'private_bundle_sha256': pin}, manifest)
            data['manifest_sha256'] = pin
            data['rehearsal'] = None
            record.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, 'incomplete'):
                doctor.qualification_evidence({'private_bundle_sha256': pin}, manifest)
            data['rehearsal'] = {'unexpected': 1, 'cells': [1]}
            record.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, 'unexpected'):
                doctor.qualification_evidence({'private_bundle_sha256': pin}, manifest)
            data['rehearsal'] = {'unexpected': 0}
            record.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, 'incomplete'):
                doctor.qualification_evidence({'private_bundle_sha256': pin}, manifest)
            data['rehearsal'] = {'unexpected': 0, 'cells': [1]}
            record.write_text(json.dumps(data))
            self.assertEqual(doctor.qualification_evidence({'private_bundle_sha256': pin}, manifest), data)
            data['rehearsal'] = {'unexpected': 0, 'rows': 99}
            record.write_text(json.dumps(data))
            self.assertEqual(doctor.qualification_evidence({'private_bundle_sha256': pin}, manifest), data)
            data['rehearsal'] = {'cells': [1]}
            record.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, 'incomplete'):
                doctor.qualification_evidence({'private_bundle_sha256': pin}, manifest)
            data['rehearsal'] = {'cells': [1], 'all_as_expected': True}
            record.write_text(json.dumps(data))
            self.assertEqual(doctor.qualification_evidence({'private_bundle_sha256': pin}, manifest), data)
            data['rehearsal']['unexpected'] = 1
            record.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, 'unexpected'):
                doctor.qualification_evidence({'private_bundle_sha256': pin}, manifest)
            data = {'manifest_sha256': pin, 'unexpected': 0, 'cells': [1]}
            record.write_text(json.dumps(data))
            self.assertEqual(doctor.qualification_evidence({'private_bundle_sha256': pin}, manifest), data)

    def test_doctor_reports_missing_qualification_evidence(self):
        with temporary_directory() as directory:
            root = Path(directory)
            manifest = root / 'evaluator' / 'v9' / 'manifest.json'
            manifest.parent.mkdir(parents=True)
            manifest.write_text('{}')
            metadata = {'version': 'v2', 'private_bundle_sha256': 'a' * 64}
            args = argparse.Namespace(runs_root=root / 'runs', run=None,
                                      runtime_config=root / 'missing.json', allow_draft=False)
            with patch.object(doctor, 'clean_checkout'), \
                    patch.object(doctor, 'release', return_value=(metadata, manifest, {})), \
                    patch.object(benchmark, 'require_frozen_package'):
                checks = doctor.inspect(args, ['team-expense-manager'])
            evidence, = [item for item in checks if item['check'] == 'qualification-evidence']
            self.assertEqual(evidence['status'], 'FAIL')
            self.assertIn('missing', evidence['detail'])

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

    def test_runtime_config_directory_selects_each_application_file(self):
        with temporary_directory() as directory:
            root = Path(directory)
            args = argparse.Namespace(runtime_config=root)
            self.assertEqual(doctor.runtime_path(args, 'online-marketplace'),
                             root / 'runtime-online-marketplace.json')
            self.assertEqual(doctor.runtime_path(args, 'team-expense-manager'),
                             root / 'runtime-team-expense-manager.json')
            args.runtime_config = root / 'single.json'
            self.assertEqual(doctor.runtime_path(args, 'online-marketplace'), args.runtime_config)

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
