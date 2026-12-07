"""The Workflow Dashboard study v2 package v4: request 4 puts a regenerable token in the inbound URL."""
import unittest

from principiis import benchmark

APP = 'workflow-dashboard'
PACKAGE = benchmark.directory(APP)


class WorkflowDashboardPackage(unittest.TestCase):
    def test_v4_has_fifteen_requests_and_no_start(self):
        metadata = benchmark.load(APP)
        self.assertEqual((metadata['version'], metadata['steps']), ('v4', 15))
        self.assertNotIn('start', metadata)

    def test_v3_is_kept_loadable_as_history_and_only_request_4_changed(self):
        current, pilot = benchmark.load(APP), benchmark.load(APP, PACKAGE / 'history' / 'v3')
        self.assertEqual((pilot['version'], pilot['steps']), ('v3', 15))
        changed = {name for name in current['files'] if name.startswith('requests/')
                   and current['files'][name] != pilot['files'][name]}
        self.assertEqual(changed, {'requests/04.txt'})

    def test_request_4_puts_a_regenerable_token_in_the_inbound_url(self):
        text = (PACKAGE / 'requests/04.txt').read_text()
        self.assertIn('/hooks/{token}', text)
        self.assertIn('POST /api/workflows/{id}/trigger/token', text)
        self.assertNotIn('/hooks/{workflow_id}', text)
        for number in range(5, 16):
            self.assertNotIn('/hooks/{workflow_id}', (PACKAGE / benchmark.request_name(number)).read_text(), number)


if __name__ == '__main__':
    unittest.main()
