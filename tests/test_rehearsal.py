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

    def test_every_published_application_exposes_its_negative_controls(self):
        from principiis import benchmark, doctor
        for app in benchmark.applications():
            with self.subTest(app=app):
                metadata, manifest, declaration = doctor.release(app)
                controls = benchmark.directory(app) / 'controls' / manifest.parent.name
                variants = rehearsal.variant_plan(app, controls, manifest.parent, declaration, metadata['steps'])
                self.assertTrue(variants)
                self.assertTrue(all(rehearsal.valid_mode(mode) for mode in variants))
                self.assertTrue(all(expectation[1] or expectation[0] == ('pass', 'pass')
                                    for steps in variants.values() for expectation in steps.values()))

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

    def test_legacy_candidate_matrix_matches_rehearsal_layout_inputs(self):
        import json
        from principiis import benchmark, doctor
        from principiis.snapshot import inventory
        for app in benchmark.applications():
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
