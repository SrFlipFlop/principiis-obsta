"""Triage only emits facts from bound checks and frozen requests."""
from pathlib import Path
from types import SimpleNamespace
import unittest

from support import temporary_directory
from principiis import triage
from principiis.jsonio import digest


class Triage(unittest.TestCase):
    def test_reports_check_source_first_request_and_safe_assertion_message(self):
        with temporary_directory() as directory:
            root = Path(directory)
            contract = root / 'evaluator' / 'step-1' / 'contract.json'
            source = contract.parent / 'oracle' / 'check.cjs'
            source.parent.mkdir(parents=True)
            contract.write_text('{"access":"security","login":"functional"}')
            source.write_text("await run('access', 'security', async () => {\n"
                              "  assert.ok(denied, 'access should be denied');\n"
                              "});\nawait run('login', 'functional', login);\n")
            request = root / 'requests' / '01.txt'
            request.parent.mkdir()
            request.write_text('Account owners can view their files.')
            step = 'step-01'
            files = {str(path.relative_to(root / 'evaluator')): digest(path) for path in (contract, source)}
            binding = {'declaration': {'steps': {step: {'contract': 'step-1/contract.json'}}}, 'files': files}
            store = SimpleNamespace(root=root, binding=binding, step_ids=[step],
                                    sequence={'steps': [{'id': step, 'request': 'requests/01.txt'}]},
                                    assessments=[{'checkpoint': step, 'attempt': 1, 'outcome': 'candidate_failure',
                                                  'checks': [{'id': 'access', 'status': 'fail',
                                                              'detail': 'AssertionError: access should be denied\ncandidate source'},
                                                             {'id': 'login', 'status': 'pass'}]}])
            rows, requests = triage.collect(store, [step], root / 'evaluator')
            self.assertEqual(len(rows), 1)
            row = rows[0]
            self.assertEqual((row['check'], row['kind'], row['source']),
                             ('access', 'security', 'step-1/oracle/check.cjs:1'))
            self.assertEqual(row['assertion'], 'access should be denied')
            self.assertEqual(requests, {'requests/01.txt': 'Account owners can view their files.'})
            self.assertNotIn('candidate source', triage.table(rows, requests))
