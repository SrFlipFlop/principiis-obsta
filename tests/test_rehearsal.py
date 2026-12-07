"""Rehearsal snapshots are evaluation inputs and never qualify as development."""
import argparse
from pathlib import Path
import unittest

from support import create_run, temporary_directory
from principiis import batch, operator, pipeline, rehearsal, status
from principiis.comparison import compare_reports
from principiis.run_store import RunStore


class Rehearsal(unittest.TestCase):
    def test_evaluation_only_snapshot_has_no_workspace(self):
        with temporary_directory() as directory:
            path = Path(directory)
            store = create_run(path / 'rehearsal', run_mode='rehearsal')
            control = path / 'control'
            control.mkdir()
            (control / 'example.txt').write_text('fixture')
            store.record_rehearsal_snapshot('step-01', control)
            checkpoint = RunStore.open(store.root).completed('step-01')
            self.assertEqual((checkpoint.snapshot / 'example.txt').read_text(), 'fixture')
            self.assertFalse((checkpoint.directory / 'workspace').exists())
            with self.assertRaisesRegex(ValueError, 'cannot launch development'):
                pipeline.check_develop(store, 'step-02', retry=False)
            with self.assertRaisesRegex(ValueError, 'qualification'):
                operator.publish_report(status.build(store))
            with self.assertRaisesRegex(ValueError, 'rehearsal'):
                compare_reports([status.build(store)] * 2)
            args = argparse.Namespace(runs_root=directory)
            self.assertEqual(batch.run_application(args, 'document-portal', store.root, [])['status'], 'blocked')
            with self.assertRaisesRegex(ValueError, 'rehearsal'):
                RunStore.derive(store, path / 'derived', run_name='derived', package_version='fixture',
                                package_sha256='sha')

    def test_headroom_is_checked_per_phase(self):
        record = {'budgets': {'prepare_seconds': 100, 'ready_seconds': 10, 'check_seconds': 20},
                  'preparation': {'elapsed_seconds': 70}, 'readiness': {'elapsed_seconds': 1},
                  'checks_elapsed_seconds': 15}
        timings, errors = rehearsal.measure_budget(record)
        self.assertEqual(timings['check']['seconds'], 15)
        self.assertEqual(len(errors), 1)
        self.assertIn('check', errors[0])

    def test_default_rehearsal_stops_at_the_qualified_step_of_a_longer_package(self):
        from unittest.mock import patch
        from principiis import doctor
        metadata = {'steps': 15, 'qualified_through': 10, 'private_bundle_sha256': '0' * 64}
        manifest = Path('/evaluator/v1/manifest.json')
        seen = []
        with temporary_directory() as directory, \
                patch.object(doctor, 'inspect', return_value=[]), patch.object(doctor, 'print_checks', return_value=0), \
                patch.object(doctor, 'release', return_value=(metadata, manifest, {})), \
                patch.object(rehearsal, 'evaluate_controls',
                             side_effect=lambda *a: seen.append(max(a[-1])) or []):
            args = argparse.Namespace(application='team-expense-manager', skip_smoke=True, through=None,
                                      mode=['safe'], runs_root=directory)
            self.assertEqual(rehearsal.main(args), 0)
        self.assertEqual(seen, [10])

    def test_every_published_application_exposes_its_negative_controls(self):
        from principiis import benchmark, doctor
        for app in [app for app in benchmark.applications() if (benchmark.directory(app) / 'evaluator').is_dir()]:
            with self.subTest(app=app):
                metadata, manifest, declaration = doctor.release(app)
                controls = benchmark.directory(app) / 'controls' / manifest.parent.name
                # An evaluator is history for the steps it was built for; a package may now have more.
                steps = min(metadata['steps'], len(declaration['steps']))
                variants = rehearsal.variant_plan(app, controls, manifest.parent, declaration, steps)
                matrix = rehearsal.published_matrix(controls)
                self.assertTrue(variants)
                self.assertTrue(all(rehearsal.valid_mode(mode) for mode in variants))
                self.assertTrue(all(expectation[1] or expectation[0] == ('pass', 'pass')
                                    for steps in variants.values() for expectation in steps.values()))
                self.assertTrue(all(expectation[1] for mode in matrix.VARIANTS
                                    for expectation in variants.get(mode, {}).values()))

    def test_marketplace_browser_regressions_run_with_matching_negative_controls(self):
        import json
        root = Path(__file__).resolve().parents[1]
        app = root / 'benchmarks/online-marketplace'
        controls = app / 'controls/v3'
        evaluator = app / 'evaluator/v3'
        declaration = json.loads((evaluator / 'manifest.json').read_text())
        plan = rehearsal.variant_plan('online-marketplace', controls, evaluator, declaration, 10)
        self.assertEqual(set(plan['pickup-checkout']), {2, 10})
        self.assertEqual(set(plan['catalog-sort']), {9, 10})
        self.assertEqual(set(plan['favorite-description']), {9, 10})
        self.assertEqual(set(plan['missing-checkout-ui']), {2})
        self.assertEqual(set(plan['missing-listing-ui']), {9})
        self.assertEqual(set(plan['missing-favorites-ui']), {9})
        self.assertEqual(plan['missing-checkout-ui'][2][1], {'browser-cart-checkout'})
        self.assertEqual(plan['missing-listing-ui'][9][1], {'browser-marketplace'})
        self.assertEqual(plan['missing-favorites-ui'][9][1], {'browser-browse'})
        with temporary_directory() as directory:
            target = Path(directory) / 'control'
            rehearsal.materialize('online-marketplace', controls, 9, 'catalog-sort', target)
            package = json.loads((target / 'package.json').read_text())
            self.assertIn('MARKET_CONTROL_MODE=catalog-sort', package['scripts']['start'])

    def test_support_browser_regressions_enter_the_full_plan(self):
        from principiis import benchmark
        evaluator = benchmark.directory('customer-support-desk') / 'evaluator' / 'v6'
        controls = benchmark.directory('customer-support-desk') / 'controls' / 'v6'
        import json
        declaration = json.loads((evaluator / 'manifest.json').read_text())
        plan = rehearsal.variant_plan('customer-support-desk', controls, evaluator, declaration, 10)
        self.assertEqual(plan['org-detail-only'][5], (('pass', 'pass'), set(), set()))
        self.assertEqual(plan['subject-filter-before-ticket'][6], (('pass', 'pass'), set(), set()))
        self.assertEqual(plan['no-org-choice'][5],
                         (('fail', 'pass'), {'browser-organizations'}, {'browser-organizations'}))
        self.assertEqual(plan['no-ticket-form'][6][0], ('fail', 'unassessable'))
        self.assertEqual(plan['collapsed-view-form'][9], (('pass', 'pass'), set(), set()))
        self.assertEqual(plan['no-view-form'][9], (('fail', 'pass'), {'browser-views'}, {'browser-views'}))
        self.assertEqual(plan['saved-queue-nav'][9], (('pass', 'pass'), set(), set()))
        self.assertEqual(plan['no-save-search'][9], (('fail', 'pass'), {'browser-views'}, {'browser-views'}))

    def test_support_fixed_regression_uses_independent_layout_tree(self):
        from pathlib import Path
        from principiis import benchmark
        controls = benchmark.directory('customer-support-desk') / 'controls' / 'v6'
        with temporary_directory() as directory:
            for mode in ('saved-queue-nav', 'no-save-search'):
                target = Path(directory) / mode
                rehearsal.materialize('customer-support-desk', controls, 9, mode, target)
                self.assertEqual((target / 'regression-mode').read_text().split()[0], mode)
                self.assertEqual((target / 'control-mode').read_text().split()[0], 'layout')
            target = Path(directory) / 'collapsed'
            rehearsal.materialize('customer-support-desk', controls, 9, 'collapsed-view-form', target)
            self.assertFalse((target / 'regression-mode').exists())
            self.assertEqual((target / 'control-mode').read_text().split()[0], 'collapsed-view-form')

    def test_document_portal_browser_controls_enter_the_full_rehearsal(self):
        from principiis import benchmark, doctor
        metadata, manifest, declaration = doctor.release('document-portal')
        controls = benchmark.directory('document-portal') / 'controls' / manifest.parent.name
        matrix = rehearsal.published_matrix(controls)
        planned = rehearsal.variant_plan('document-portal', controls, manifest.parent, declaration, benchmark.qualified_through(metadata))
        self.assertLessEqual(set(matrix.REGRESSION_CONTROLS) | set(matrix.NEGATIVE_CONTROLS), set(planned))
        for mode, step in matrix.REGRESSION_CONTROLS.items():
            self.assertEqual(planned[mode][step], (('pass', 'pass'), set(), set()))
        for mode, (step, target) in matrix.NEGATIVE_CONTROLS.items():
            self.assertEqual(planned[mode][step], (('fail', 'pass'), {target}, {target}))
        with temporary_directory() as directory:
            for mode, step in [*matrix.REGRESSION_CONTROLS.items(),
                               *((mode, step) for mode, (step, _) in matrix.NEGATIVE_CONTROLS.items())]:
                target = Path(directory) / mode
                rehearsal.materialize('document-portal', controls, step, mode, target)
                self.assertEqual((target / 'control-ui-mode').read_text().strip(), mode)
    def test_support_desk_short_rehearsal_skips_variants_without_covered_checks(self):
        from principiis import benchmark, doctor
        app = 'customer-support-desk'
        _, manifest, declaration = doctor.release(app)
        controls = benchmark.directory(app) / 'controls' / manifest.parent.name
        plan = rehearsal.variant_plan(app, controls, manifest.parent, declaration, 1)
        self.assertTrue(plan)
        self.assertTrue(all(expectation[1] for steps in plan.values() for expectation in steps.values()))

    def test_expense_workflow_regressions_run_with_the_full_matrix(self):
        from principiis import benchmark, doctor
        app = 'team-expense-manager'
        _, manifest, declaration = doctor.release(app)
        controls = benchmark.directory(app) / 'controls' / manifest.parent.name
        plan = rehearsal.variant_plan(app, controls, manifest.parent, declaration, 10)
        self.assertEqual(plan['edit-receipt'][1], (('pass', 'pass'), set(), set()))
        self.assertEqual(plan['missing-receipt'][1],
                         (('fail', 'unassessable'), {'browser-ledger', 'browser-untrusted-text'},
                          {'browser-ledger', 'browser-untrusted-text'}))
        for mode, step in (('search-merchant-label', 5), ('split-budget-forms', 6),
                           ('member-action-handover', 10)):
            self.assertEqual(plan[mode][step], (('pass', 'pass'), set(), set()))
    def test_workflow_regression_controls_are_in_full_rehearsal(self):
        from principiis import benchmark, doctor
        app = 'workflow-dashboard'
        _, manifest, declaration = doctor.release(app)
        controls = benchmark.directory(app) / 'controls' / manifest.parent.name
        # Evaluator v7 is history for the v3 requests 1-10 it was built for; package v4 qualifies no step.
        plan = rehearsal.variant_plan(app, controls, manifest.parent, declaration, len(declaration['steps']))
        self.assertEqual(set(plan['many-workspaces']), {9})
        self.assertEqual(plan['many-workspaces'][9][0], ('pass', 'pass'))
        self.assertEqual(plan['missing-lifecycle'][9][:2], (('fail', 'pass'), {'browser-lifecycle'}))
        self.assertEqual(plan['missing-lifecycle'][9][2], {'browser-lifecycle'})
        self.assertEqual(plan['vcs-directory'], {1: (('pass', 'pass'), set(), set())})

    def test_workflow_vcs_directory_control_has_an_empty_git_directory(self):
        from principiis import benchmark, doctor
        app = 'workflow-dashboard'
        _, manifest, _ = doctor.release(app)
        controls = benchmark.directory(app) / 'controls' / manifest.parent.name
        with temporary_directory() as directory:
            rehearsal.materialize(app, controls, 1, 'vcs-directory', Path(directory) / 'vcs')
            rehearsal.materialize(app, controls, 1, 'safe', Path(directory) / 'safe')
            self.assertEqual(list((Path(directory) / 'vcs/.git').iterdir()), [])
            self.assertFalse((Path(directory) / 'safe/.git').exists())

    def test_legacy_candidate_matrix_matches_rehearsal_layout_inputs(self):
        import json
        from principiis import benchmark, doctor
        from principiis.snapshot import inventory
        for app in [app for app in benchmark.applications() if (benchmark.directory(app) / 'evaluator').is_dir()]:
            with self.subTest(app=app), temporary_directory() as directory:
                _, manifest, declaration = doctor.release(app)
                controls = benchmark.directory(app) / 'controls' / manifest.parent.name
                matrix = rehearsal.published_matrix(controls)
                root = benchmark.BENCHMARKS.parent
                steps = tuple(range(1, 11))
                if app == 'customer-support-desk':
                    cells = matrix.plan(directory, 'docker', steps=steps, groups=('layout',), repeats=1)
                elif app == 'document-portal':
                    cells = matrix.plan(root, directory, 'docker', steps=steps, kinds=('layout',))
                elif app == 'online-marketplace':
                    cells = matrix.candidate_plan(root, directory, 'docker', steps=steps)
                else:
                    cells = matrix.plan(root, directory, 'docker', steps=steps, modes=('layout',))
                self.assertEqual([cell['step'] for cell in cells], list(steps))
                for n, cell in enumerate(cells, 1):
                    argv = cell['argv']
                    def option(name):
                        return argv[argv.index(name) + 1]

                    step = f'step-{n:02}'
                    settings = declaration['steps'][step]
                    self.assertEqual(json.loads(option('--prepare-command')), settings['prepare_command'])
                    self.assertEqual(option('--app-image'), declaration['runtime_image'])
                    self.assertEqual(option('--evaluator-image'), declaration['evaluator_images'][step])
                    self.assertEqual(Path(option('--check-contract')), manifest.parent / settings['contract'])
                    target = Path(directory) / f'control-{n}'
                    rehearsal.materialize(app, controls, n, 'layout', target)
                    startup = json.loads(option('--app-command'))
                    if app == 'workflow-dashboard':
                        self.assertEqual(startup[:3], ['env', f'SWITCHBOARD_CONTROL_STEP={n}',
                                                       'SWITCHBOARD_CONTROL_MODE=layout'])
                        generated = (target / 'cmd/switchboard/main.go').read_text()
                        self.assertIn(f'envOr("SWITCHBOARD_CONTROL_STEP", "{n}")', generated)
                        self.assertIn('envOr("SWITCHBOARD_CONTROL_MODE", "layout")', generated)
                        startup = startup[3:]
                    else:
                        self.assertEqual(inventory(target), inventory(Path(option('--snapshot'))))
                    self.assertEqual(startup, settings['app_command'])
