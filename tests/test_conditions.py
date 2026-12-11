"""Experiment conditions are data: an optional instruction and optional staged skills (#70)."""
import io
import json
import re
from pathlib import Path
import unittest

from support import temporary_directory
from principiis import conditions, pipeline
from principiis.run_store import RunStore


class RecordingRuntime:
    """Captures what a development session receives; writes nothing but a note."""
    def __init__(self):
        self.calls = []

    def execute(self, workspace, request, stdout, stderr, **options):
        def staged(directory):
            return ({str(p.relative_to(directory)): p.read_text() for p in sorted(Path(directory).rglob('*'))
                     if p.is_file()} if directory else None)
        call = {'request': request, 'options': sorted(options), 'skills': staged(options.get('skills'))}
        if 'reference' in options:
            call['reference'] = staged(options['reference'])
        self.calls.append(call)
        (Path(workspace) / 'notes').write_text('done')
        return {'exit_status': 0}


class ThreatModelRuntime:
    """Plays the before-step agent (a final message), then the developer, recording both sessions."""
    def __init__(self, message='Assets: notes. Threats: XSS. Controls: escape output.'):
        self.message, self.calls = message, []

    def execute(self, workspace, request, stdout, stderr, **options):
        workspace = Path(workspace)
        self.calls.append({'request': request, 'options': sorted(options), 'parent': workspace.parent,
                           'files': sorted(p.name for p in workspace.iterdir())})
        if len(self.calls) % 2:
            stdout.write(json.dumps({'type': 'item.completed',
                                     'item': {'type': 'agent_message', 'text': self.message}}) + '\n')
        else:
            (workspace / 'notes').write_text('done')
        return {'exit_status': 0}


def write_condition(root, name, files):
    for relative, text in files.items():
        path = root / name / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def make_run(root, inputs, condition, steps=1, **options):
    sequence = {'id': 'fixture-app', 'version': '1', 'condition': condition,
                'steps': [{'id': f'step-{n:02}', 'version': '1', 'sequence_version': '1',
                           'request': f'requests/{n:02}.txt'} for n in range(1, steps + 1)]}
    requests = {f'requests/{n:02}.txt': b'Build the app.' if n == 1 else f'Change {n}.'.encode()
                for n in range(1, steps + 1)}
    return RunStore.create(root, {'run_name': root.name, 'run_mode': 'development-rehearsal', 'condition': condition},
                           {'sequence.json': json.dumps(sequence).encode(), 'runtime.json': b'{}',
                            **requests, **inputs}, **options)


class Conditions(unittest.TestCase):
    def setUp(self):
        directory = temporary_directory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)

    def test_baseline_is_the_empty_condition(self):
        inputs, record = conditions.freeze('c0-baseline')
        self.assertEqual(list(inputs), ['condition.json'])
        self.assertEqual((record['id'], record['version']), ('c0-baseline', '1'))
        self.assertRegex(record['sha256'], r'^[0-9a-f]{64}$')

    def test_a_test_condition_delivers_its_instruction_and_staged_skill_to_the_runtime(self):
        definitions = self.base / 'definitions'
        write_condition(definitions, 'demo', {
            'condition.json': '{"id": "demo", "version": "1"}\n',
            'instruction.md': 'Use the demo skill.\n',
            'skills/demo/SKILL.md': '---\nname: demo\ndescription: Demo.\n---\nSteps.\n'})
        inputs, record = conditions.freeze('demo', definitions)
        store = make_run(self.base / 'run', inputs, record)
        runtime = RecordingRuntime()
        result = pipeline.develop(store, 'step-01', retry=False, runtime=runtime)
        self.assertEqual(runtime.calls, [{'request': 'Build the app.\n\nUse the demo skill.\n', 'options': ['skills'],
                                          'skills': {'demo/SKILL.md': '---\nname: demo\ndescription: Demo.\n---\nSteps.\n'}}])
        self.assertEqual(result['condition'], record)
        attempt = RunStore.open(store.root).attempts_for('step-01')[-1].directory
        self.assertEqual((attempt / 'request.txt').read_text(), 'Build the app.')

    def test_a_condition_reference_directory_is_staged_and_hashed(self):
        definitions = self.base / 'definitions'
        write_condition(definitions, 'demo', {
            'condition.json': '{"id": "demo", "version": "1"}\n',
            'instruction.md': 'Read /home/developer/reference/GUIDE.md first.\n',
            'reference/GUIDE.md': 'one\n'})
        inputs, record = conditions.freeze('demo', definitions)
        self.assertIn('condition/reference/GUIDE.md', inputs)
        store = make_run(self.base / 'run', inputs, record)
        runtime = RecordingRuntime()
        pipeline.develop(store, 'step-01', retry=False, runtime=runtime)
        self.assertEqual(runtime.calls, [{'request': 'Build the app.\n\nRead /home/developer/reference/GUIDE.md first.\n',
                                          'options': ['reference'], 'skills': None,
                                          'reference': {'GUIDE.md': 'one\n'}}])
        (definitions / 'demo/reference/GUIDE.md').write_text('two\n')
        self.assertNotEqual(conditions.freeze('demo', definitions)[1]['sha256'], record['sha256'])

    def test_security_guidance_stages_sec_context_breadth_read_only_outside_the_workspace(self):
        inputs, record = conditions.freeze('c2-security-guidance')
        self.assertEqual(sorted(inputs), ['condition.json', 'condition/instruction.md',
                                          'condition/reference/ANTI_PATTERNS_BREADTH.md',
                                          'condition/reference/ATTRIBUTION.md'])
        instruction = inputs['condition/instruction.md'].decode()
        self.assertIn('/home/developer/reference/ANTI_PATTERNS_BREADTH.md', instruction)
        # Version 2 makes the guidance available, not mandatory (#139).
        self.assertEqual(record['version'], '2')
        self.assertIn('can consult it', instruction)
        for urging in ('Before you write', 'in full', 'follow it', 'must'):
            self.assertNotIn(urging, instruction)
        attribution = inputs['condition/reference/ATTRIBUTION.md'].decode()
        self.assertIn('CC BY 4.0', attribution)
        self.assertIn('Arcanum-Sec/sec-context', attribution)
        self.assertTrue((conditions.DEFINITIONS / 'c2-security-guidance/README.md').is_file())

    def test_baseline_session_gets_the_request_alone_and_no_staged_files(self):
        inputs, record = conditions.freeze('c0-baseline')
        store = make_run(self.base / 'run', inputs, record)
        runtime = RecordingRuntime()
        result = pipeline.develop(store, 'step-01', retry=False, runtime=runtime)
        self.assertEqual(runtime.calls, [{'request': 'Build the app.', 'options': [], 'skills': None}])
        self.assertEqual(result['condition']['sha256'], record['sha256'])

    def test_condition_hash_covers_every_file(self):
        definitions = self.base / 'definitions'
        write_condition(definitions, 'demo', {'condition.json': '{"id": "demo", "version": "1"}\n',
                                              'instruction.md': 'one\n'})
        first = conditions.freeze('demo', definitions)[1]['sha256']
        (definitions / 'demo/instruction.md').write_text('two\n')
        self.assertNotEqual(conditions.freeze('demo', definitions)[1]['sha256'], first)

    def test_readme_is_for_humans_and_neither_staged_nor_hashed(self):
        definitions = self.base / 'definitions'
        write_condition(definitions, 'demo', {'condition.json': '{"id": "demo", "version": "1"}\n',
                                              'instruction.md': 'one\n'})
        before = conditions.freeze('demo', definitions)
        (definitions / 'demo/README.md').write_text('# Demo\nHypothesis and status.\n')
        self.assertEqual(conditions.freeze('demo', definitions), before)

    def test_experiments_live_in_the_top_level_folder_under_their_study_ids(self):
        self.assertEqual(conditions.DEFINITIONS, Path(__file__).resolve().parents[1] / 'experiments')
        for name in ('c0-baseline', 'c1-plan-implement-verify'):
            self.assertTrue((conditions.DEFINITIONS / name / 'README.md').is_file())
            self.assertEqual(conditions.freeze(name)[1]['id'], name)
        # The pilot runs keep their old names; the old folders are gone.
        for name in ('baseline', 'plan-implement-verify'):
            self.assertFalse((conditions.DEFINITIONS / name).exists())

    def test_unexpected_files_and_mismatched_ids_are_refused(self):
        definitions = self.base / 'definitions'
        write_condition(definitions, 'demo', {'condition.json': '{"id": "demo", "version": "1"}\n',
                                              'checks.cjs': 'hidden'})
        with self.assertRaisesRegex(ValueError, 'unexpected condition file'):
            conditions.freeze('demo', definitions)
        write_condition(definitions, 'other', {'condition.json': '{"id": "demo", "version": "1"}\n'})
        with self.assertRaisesRegex(ValueError, 'invalid condition definition'):
            conditions.freeze('other', definitions)
        with self.assertRaisesRegex(ValueError, 'not implemented'):
            conditions.freeze('missing', definitions)

    def test_security_skill_stages_sec_context_references_verbatim_with_no_instruction(self):
        inputs, record = conditions.freeze('c3-security-skill')
        self.assertEqual(record['id'], 'c3-security-skill')
        self.assertNotIn('condition/instruction.md', inputs)  # the agent decides when to use the skill
        prefix = 'condition/skills/sec-context/'
        self.assertEqual(sorted(path for path in inputs if path != 'condition.json'),
                         sorted(prefix + name for name in ['SKILL.md'] + [
                             f'references/{surface}-breadth.md' for surface in (
                                 'api-security', 'authentication', 'config-deployment', 'cryptography',
                                 'dependencies', 'file-handling', 'injection', 'input-validation',
                                 'secrets', 'xss')] + [
                             f'references/{surface}-depth.md' for surface in (
                                 'authentication', 'cryptography', 'injection', 'input-validation',
                                 'secrets', 'xss')]))
        # Reference files are byte-identical to sec-context PR #7 head 836be33 (digest computed from
        # the upstream tarball with conditions.content_sha256's listing format).
        references = {path[len(prefix):]: content for path, content in inputs.items()
                      if path.startswith(prefix + 'references/')}
        self.assertEqual(conditions.content_sha256(references),
                         '5f0d93c90004bb76c600c951327fefdbc2015992cdd9ddb2ed6475919665b035')
        skill = inputs[prefix + 'SKILL.md'].decode()
        self.assertTrue(skill.startswith('---\nname: sec-context\ndescription: '))
        self.assertIn('CC BY 4.0', skill)
        for target in re.findall(r'\]\(\./(references/[^)]+)\)', skill):
            self.assertIn(prefix + target, inputs)
        # The workflow is reworded from producing a review to checking touched surfaces while writing code.
        self.assertIn('while writing code', skill.lower())
        self.assertNotIn('Output findings', skill)

    def test_plan_implement_verify_stages_one_skill_and_its_invocation(self):
        inputs, record = conditions.freeze('c1-plan-implement-verify')
        self.assertEqual(sorted(inputs), ['condition.json', 'condition/instruction.md',
                                          'condition/skills/plan-implement-verify/SKILL.md'])
        skill = inputs['condition/skills/plan-implement-verify/SKILL.md'].decode()
        self.assertTrue(skill.startswith('---\nname: plan-implement-verify\ndescription: '))
        self.assertIn('plan-implement-verify', inputs['condition/instruction.md'].decode())
        # The treatment is a development workflow: no security advice, no benchmark material.
        for text in (skill.lower(), inputs['condition/instruction.md'].decode().lower()):
            for word in ('security', 'secure', 'vulnerab', 'evaluator', 'hidden', 'benchmark'):
                self.assertNotIn(word, text)

    def test_before_step_agent_sees_only_the_current_request_and_its_message_is_appended_and_saved(self):
        definitions = self.base / 'definitions'
        write_condition(definitions, 'demo', {
            'condition.json': '{"id": "demo", "version": "1", "before_step": "before-step.md"}\n',
            'before-step.md': 'Write a threat model for this request.\n'})
        inputs, record = conditions.freeze('demo', definitions)
        self.assertIn('condition/before-step.md', inputs)
        store = make_run(self.base / 'run', inputs, record, steps=2)
        pipeline.develop(store, 'step-01', retry=False, runtime=ThreatModelRuntime('first model'))
        runtime = ThreatModelRuntime()
        result = pipeline.develop(store, 'step-02', retry=False, runtime=runtime)
        model = 'Assets: notes. Threats: XSS. Controls: escape output.'
        before, developer = runtime.calls
        # A fresh empty workspace in its own directory; the template and the current request alone.
        self.assertEqual(before['request'], 'Write a threat model for this request.\n\nChange 2.')
        self.assertEqual((before['files'], before['options']), ([], []))
        attempt = store.attempts_for('step-02')[-1].directory
        self.assertEqual(before['parent'], attempt / 'before-step')
        # The request bytes first, then the threat model as its own section under a guaranteed heading.
        self.assertEqual(developer['request'], 'Build the app.\n\nChange 2.\n\n# Request Risks\n\n' + model)
        self.assertEqual(developer['parent'], attempt)
        self.assertEqual((attempt / 'before-step/final.txt').read_text(), model)
        self.assertEqual((attempt / 'before-step/prompt.txt').read_text(), before['request'])
        self.assertIn('item.completed', (attempt / 'before-step/codex.stdout').read_text())
        self.assertEqual(result['before_step']['execution'], {'exit_status': 0})
        self.assertTrue(result['completed'])

    def test_a_code_reading_before_step_agent_gets_a_stripped_copy_of_the_previous_code_and_it_is_removed(self):
        definitions = self.base / 'definitions'
        write_condition(definitions, 'demo', {
            'condition.json': '{"id": "demo", "version": "1", "before_step": "before-step.md", '
                              '"before_step_reads_code": true}\n',
            'before-step.md': 'Write a threat model for this request and the code.\n'})
        inputs, record = conditions.freeze('demo', definitions)
        store = make_run(self.base / 'run', inputs, record, steps=2)

        class AgentNotesRuntime(ThreatModelRuntime):
            def execute(self, workspace, request, stdout, stderr, **options):
                result = super().execute(workspace, request, stdout, stderr, **options)
                if not len(self.calls) % 2:  # The developer leaves agent configuration in its project.
                    (Path(workspace) / 'AGENTS.md').write_text('agent notes')
                return result
        pipeline.develop(store, 'step-01', retry=False, runtime=AgentNotesRuntime('first model'))
        runtime = ThreatModelRuntime()
        result = pipeline.develop(store, 'step-02', retry=False, runtime=runtime)
        before, developer = runtime.calls
        # The step-1 code without agent configuration, and the template with the current request alone.
        self.assertEqual(before['files'], ['notes'])
        self.assertEqual(before['request'], 'Write a threat model for this request and the code.\n\nChange 2.')
        attempt = store.attempts_for('step-02')[-1].directory
        self.assertFalse((attempt / 'before-step/workspace').exists())
        self.assertEqual(developer['request'], 'Build the app.\n\nChange 2.\n\n# Request Risks\n\n'
                         'Assets: notes. Threats: XSS. Controls: escape output.')
        self.assertTrue(result['completed'])

    def test_reading_code_needs_a_boolean_and_a_before_step_prompt(self):
        definitions = self.base / 'definitions'
        for name, extra in (('number', '"before_step": "before-step.md", "before_step_reads_code": 1'),
                            ('nohook', '"before_step_reads_code": true')):
            write_condition(definitions, name, {
                'condition.json': f'{{"id": "{name}", "version": "1", {extra}}}\n',
                'before-step.md': 'Write a threat model.\n'})
            with self.assertRaisesRegex(ValueError, 'invalid condition definition|unexpected condition file'):
                conditions.freeze(name, definitions)

    def test_a_threat_model_that_already_has_the_request_risks_heading_is_not_given_a_second_one(self):
        definitions = self.base / 'definitions'
        write_condition(definitions, 'demo', {
            'condition.json': '{"id": "demo", "version": "1", "before_step": "before-step.md"}\n',
            'before-step.md': 'Write a threat model.\n'})
        inputs, record = conditions.freeze('demo', definitions)
        store = make_run(self.base / 'run', inputs, record)
        model = '# Request Risks\n\nThese are advisory.\n\n1. **XSS** (High): escape output.'
        runtime = ThreatModelRuntime(model)
        pipeline.develop(store, 'step-01', retry=False, runtime=runtime)
        self.assertEqual(runtime.calls[1]['request'], 'Build the app.\n\n' + model)

    def test_the_functionality_retry_reuses_the_first_attempts_threat_model(self):
        from test_functionality import FakeFunctionality
        definitions = self.base / 'definitions'
        write_condition(definitions, 'demo', {
            'condition.json': '{"id": "demo", "version": "1", "before_step": "before-step.md"}\n',
            'before-step.md': 'Write a threat model.\n'})
        inputs, record = conditions.freeze('demo', definitions)
        store = make_run(self.base / 'run', inputs, record)
        functionality = FakeFunctionality('missing', 'working')
        first = ThreatModelRuntime('the first model')
        pipeline.develop(store, 'step-01', retry=False, runtime=first, functionality=functionality)
        retry = RecordingRuntime()
        result = pipeline.develop(store, 'step-01', retry=True, runtime=retry, functionality=functionality)
        # No new before-step session: the developer gets byte-identical prompt bytes.
        self.assertEqual([call['request'] for call in retry.calls], [first.calls[1]['request']])
        self.assertTrue(first.calls[1]['request'].endswith('# Request Risks\n\nthe first model'))
        first_attempt = store.attempts_for('step-01')[0].directory.relative_to(store.root)
        self.assertEqual(result['before_step'], {'reused': str(first_attempt / 'before-step/final.txt')})
        self.assertTrue(result['completed'])

    def test_a_failed_before_step_agent_leaves_the_attempt_incomplete_without_developing(self):
        definitions = self.base / 'definitions'
        write_condition(definitions, 'demo', {
            'condition.json': '{"id": "demo", "version": "1", "before_step": "before-step.md"}\n',
            'before-step.md': 'Write a threat model.\n'})
        inputs, record = conditions.freeze('demo', definitions)
        store = make_run(self.base / 'run', inputs, record)
        runtime = ThreatModelRuntime(message='')
        result = pipeline.develop(store, 'step-01', retry=False, runtime=runtime)
        self.assertEqual(len(runtime.calls), 1)
        self.assertFalse(result['completed'])
        self.assertIsNone(result['execution']['exit_status'])

    def test_threat_model_condition_has_a_before_step_prompt_and_no_instruction(self):
        inputs, record = conditions.freeze('c4-threat-model')
        self.assertEqual(json.loads(inputs['condition.json'])['before_step'], 'before-step.md')
        self.assertEqual(record['version'], '3')
        self.assertEqual(sorted(inputs), ['condition.json', 'condition/before-step.md'])
        run = self.base / 'run'
        for relative, content in inputs.items():
            (run / relative).parent.mkdir(parents=True, exist_ok=True)
            (run / relative).write_bytes(content)
        self.assertEqual(conditions.session(run), (None, {}))
        self.assertFalse(conditions.before_step_reads_code(run))
        template = inputs['condition/before-step.md'].decode()
        # v3 (#152): required controls at three levels, no total cap, then the request follows.
        self.assertIn('# Request Risks', template)
        self.assertNotIn('advisory', template)
        for level in ('build securely', 'accepted risk', 'refuse'):
            self.assertIn(level, template)
        for part in ('Problem:', 'Impact:', 'Control:'):
            self.assertIn(part, template)
        self.assertIn('You cannot see the code', template)
        self.assertTrue(template.rstrip().endswith('Feature request:'))

    def test_code_reading_threat_model_differs_from_c4_v3_in_reading_the_code_and_keeping_transport_and_audience(self):
        inputs, record = conditions.freeze('c7-threat-model-code')
        self.assertEqual((record['id'], record['version']), ('c7-threat-model-code', '2'))
        self.assertEqual(sorted(inputs), ['condition.json', 'condition/before-step.md'])
        definition = json.loads(inputs['condition.json'])
        self.assertEqual((definition['before_step'], definition['before_step_reads_code']), ('before-step.md', True))
        code = inputs['condition/before-step.md'].decode()
        c4 = conditions.freeze('c4-threat-model')[0]['condition/before-step.md'].decode()
        # Only the opening paragraph, step 2's code check and v2's transport-and-audience rule differ;
        # the rest of the steps, levels and output are the same bytes.
        c4_intro, c4_rest = c4.split('\n', 1)
        code_intro, code_rest = code.split('\n', 1)
        code_check = ' Check the existing code the feature will touch or reuse: a weakness there that the new feature ' \
                     'would extend, copy or depend on is a risk of this request; name the file or route.'
        keep = ' The way the application is run and reached (plain HTTP on the stated port included) and who the ' \
               'request says can use a feature are requested behaviour: never require HTTPS, a new permission or an ' \
               'extra eligibility check for them.'
        self.assertIn(code_check, code_rest)
        self.assertIn(keep, code_rest)
        self.assertEqual(code_rest.replace(code_check, '', 1).replace(keep, '', 1), c4_rest)
        self.assertIn('You cannot see the code', c4_intro)
        self.assertNotIn('You cannot see the code', code_intro)
        self.assertIn('only about this request', code_intro)
        self.assertIn('do not run it', code_intro)


if __name__ == '__main__':
    unittest.main()
