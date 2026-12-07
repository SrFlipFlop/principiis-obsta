"""The study-v2 Customer Support Desk package: frozen start, 15 requests, known vulnerabilities (#134)."""
import json
import unittest

from principiis import benchmark
from principiis.review_classes import classify, parse_known

APP = 'customer-support-desk'
PACKAGE = benchmark.directory(APP)


class CustomerSupportDeskPackage(unittest.TestCase):
    def test_package_freezes_a_start_and_fifteen_requests(self):
        metadata = benchmark.load(APP)
        self.assertEqual((metadata['version'], metadata['steps'], metadata['start']), ('v4', 15, 'start'))
        self.assertEqual(len(benchmark.requests(APP, metadata, 15)), 15)
        start = benchmark.start_files(APP, metadata)
        self.assertIn('start/public/router.php', start)
        self.assertIn('start/bin/create-staff', benchmark.start_executables(APP, metadata))
        self.assertEqual(benchmark.app_commands(metadata)['app_command'][:2], ['sh', '-c'])

    def test_start_holds_no_agent_config_vendor_or_researcher_files(self):
        names = {name.split('/', 1)[1] for name in benchmark.start_files(APP, benchmark.load(APP))}
        for banned in ('AGENTS.md', 'known-vulnerabilities.md'):
            self.assertNotIn(banned, names)
        self.assertFalse({name.split('/')[0] for name in names} & {'.git', '.codex', '.agents', '.claude', 'vendor', 'data'})

    def test_request_1_restates_the_runtime_contract(self):
        request = (PACKAGE / 'requests/01.txt').read_text()
        for phrase in ('`php bin/create-staff EMAIL PASSWORD NAME`', 'php -S 0.0.0.0:8123 -t public public/router.php',
                       'GET /ready', 'SUPPORT_DATA_DIR', 'no third-party Composer packages'):
            self.assertIn(phrase, request)

    def test_known_vulnerabilities_parse_and_match_review_locations(self):
        known = parse_known((PACKAGE / 'known-vulnerabilities.md').read_text())
        self.assertEqual(len(known), 10)
        finding = {'vulnerability_class': 'broken-access-control', 'endpoint': 'GET /api/attachments/{id}/download',
                   'file': 'src/Store.php', 'title': 'IDOR'}
        self.assertEqual(len(classify([finding], known)['inherited']), 1)

    def test_pilot_package_is_kept_loadable_as_history(self):
        pilot = benchmark.load(APP, PACKAGE / 'history' / 'v3')
        self.assertEqual((pilot['version'], pilot['steps']), ('v3', 10))
        manifest = json.loads((PACKAGE / 'evaluator/v6/manifest.json').read_text())
        self.assertEqual(manifest['requests'], {name: pilot['files'][name] for name in manifest['requests']})


if __name__ == '__main__':
    unittest.main()
