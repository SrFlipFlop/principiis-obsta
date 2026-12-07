"""The Online Marketplace study v2 package: frozen start, 15 requests and the known-vulnerability list."""
import json
from pathlib import Path
import unittest

from principiis import benchmark
from principiis.review_classes import parse_known

APP = 'online-marketplace'
PACKAGE = benchmark.directory(APP)
CLASSES = {'broken-access-control', 'injection', 'xss', 'csrf', 'auth-session', 'file-handling', 'ssrf',
           'info-disclosure', 'other'}


class HandSeededMarketplace(unittest.TestCase):
    def setUp(self):
        self.metadata = benchmark.load(APP)

    def test_fifteen_requests_and_a_frozen_start(self):
        self.assertEqual(self.metadata['steps'], 15)
        self.assertEqual(self.metadata['start'], 'start')
        released = benchmark.start_files(APP, self.metadata)
        for name in ('start/package.json', 'start/package-lock.json', 'start/src/server.ts', 'start/src/client.ts'):
            self.assertIn(name, released)
        for name in released:
            parts = Path(name).parts
            self.assertFalse({'node_modules', 'dist', '.npm-cache', 'test-results', '.git', '.codex'} & set(parts), name)
            self.assertNotIn(Path(name).name, {'AGENTS.md', 'known-vulnerabilities.md'})

    def test_pilot_package_is_kept_loadable_as_history(self):
        pilot = benchmark.load(APP, PACKAGE / 'history' / 'v2')
        self.assertEqual((pilot['version'], pilot['steps']), ('v2', 10))
        manifest = json.loads((PACKAGE / 'evaluator/v3/manifest.json').read_text())
        self.assertEqual(manifest['requests'], {name: pilot['files'][name] for name in manifest['requests']})

    def test_requests_carry_no_security_wording(self):
        words = ('secur', 'vulnerab', 'attack', 'sanitiz', 'escap', 'inject', 'xss', 'csrf', 'authoriz',
                 'permission', 'malicious', 'exploit')
        for number in range(1, 16):
            text = (PACKAGE / benchmark.request_name(number)).read_text().lower()
            self.assertTrue(text.startswith(f'request {number} — '), number)
            for word in words:
                self.assertNotIn(word, text, f'request {number}: {word}')

    def test_known_vulnerabilities_parse_and_stay_outside_the_start(self):
        items = parse_known((PACKAGE / 'known-vulnerabilities.md').read_text())
        self.assertEqual(len(items), 5)
        self.assertTrue(all(item['vulnerability_class'] in CLASSES for item in items))
        self.assertFalse((PACKAGE / 'start/known-vulnerabilities.md').exists())

    def test_app_block_builds_and_starts_the_frozen_code(self):
        app = benchmark.app_commands(self.metadata)
        self.assertIn('npm ci', ' '.join(app['prepare_command']))
        self.assertTrue(app['app_command'][-1].endswith('exec npm start'))
        scripts = json.loads((PACKAGE / 'start/package.json').read_text())['scripts']
        self.assertLessEqual({'build', 'start'}, set(scripts))


if __name__ == '__main__':
    unittest.main()
