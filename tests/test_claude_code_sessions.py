"""#158: reading Claude Code sessions (tokens, final message, cost) and C5's in-run reviewer under Claude Code."""
import json
from pathlib import Path
import unittest

from support import temporary_directory
import test_review_hook
from test_review_hook import CONDITION, FINDING
from principiis import cost
from principiis.resource import token_usage
from principiis.review import final_message

INIT = {'type': 'system', 'subtype': 'init', 'model': 'claude-fixture-1'}
RESULT = {'type': 'result', 'result': 'All done.', 'is_error': False,
          'usage': {'input_tokens': 5, 'cache_read_input_tokens': 900, 'cache_creation_input_tokens': 95,
                    'output_tokens': 40}}


def stream(*events):
    return ''.join(json.dumps(event) + '\n' for event in events)


class ClaudeCodeStreams(unittest.TestCase):
    def test_usage_counts_every_input_token_and_cache_reads_as_cached(self):
        with temporary_directory() as directory:
            path = Path(directory) / 'codex.stdout'
            path.write_text(stream(INIT, {'type': 'assistant', 'message': {'usage': {'output_tokens': 1}}}, RESULT))
            self.assertEqual(token_usage(path), {'input_tokens': 1000, 'cached_input_tokens': 900, 'output_tokens': 40,
                                                 'reasoning_output_tokens': None, 'total_tokens': 1040})

    def test_the_final_message_is_the_result_or_its_structured_output(self):
        self.assertEqual(final_message(stream(INIT, RESULT)), 'All done.')
        structured = dict(RESULT, structured_output={'findings': [FINDING]})
        self.assertEqual(json.loads(final_message(stream(INIT, structured))), {'findings': [FINDING]})
        self.assertEqual(final_message(stream(INIT, dict(RESULT, is_error=True))), '')

    def test_cost_sums_claude_sessions_without_reasoning_tokens(self):
        class Attempt:
            directory, result = None, {'execution': {'elapsed_seconds': 3.0}}

        with temporary_directory() as directory:
            Attempt.directory = Path(directory)
            (Attempt.directory / 'executor.stdout').write_text(stream(INIT, RESULT))

            class Store:
                attempts = [Attempt]

            developer = cost.run_cost(Store)['developer']
        self.assertEqual((developer['sessions'], developer['sessions_without_tokens']), (1, 0))
        self.assertEqual((developer['input_tokens'], developer['cached_input_tokens'], developer['output_tokens'],
                          developer['reasoning_output_tokens']), (1000, 900, 40, 0))


class ClaudeReviewRuntime:
    """Developer, reviewer (by its agent_args) and repair sessions as Claude Code would run them."""
    harness, config = 'claude-code', {'model': 'claude-fixture-1'}

    def __init__(self):
        self.calls = []

    def execute(self, workspace, request, stdout, stderr, **options):
        self.calls.append(options)
        structured = {'findings': [FINDING]} if options.get('agent_args') else None
        stdout.write(stream(INIT, dict(RESULT, structured_output=structured) if structured else RESULT))
        (Path(workspace) / 'notes').write_text('repaired' if 'reviewer found' in request else 'done')
        return {'exit_status': 0}


class ClaudeReviewHook(test_review_hook.ReviewHook):
    def test_reviewer_sees_a_stripped_copy_and_its_findings_reach_exactly_one_repair_round(self):
        runtime = ClaudeReviewRuntime()
        store, result = self.develop(runtime, CONDITION)
        developer, review, repair = runtime.calls
        schema = json.loads(review['agent_args'][review['agent_args'].index('--json-schema') + 1])
        self.assertEqual(schema['required'], ['findings'])
        self.assertNotIn('codex_args', review)
        self.assertEqual(repair, developer)
        record, = result['post_step']
        self.assertEqual((record['review']['model'], record['review']['cyber_access_program']), ('claude-fixture-1', None))
        self.assertEqual(record['review']['findings'], 1)
        self.assertEqual((store.attempts_for('step-01')[-1].snapshot / 'notes').read_text(), 'repaired')

    # The Codex-only cases are covered by test_review_hook.
    test_no_findings_skips_the_repair = test_a_failed_review_leaves_the_attempt_incomplete = None
    test_conditions_without_an_after_step_get_no_hooks = test_review_hook_condition_declares_its_prompts = None


if __name__ == '__main__':
    unittest.main()
