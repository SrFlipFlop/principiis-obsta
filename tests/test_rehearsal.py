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
                self.assertTrue(all(expectation[1] for steps in variants.values() for expectation in steps.values()))
