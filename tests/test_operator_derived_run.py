"""Evaluation-only imports retain source evidence without another development call."""
import json
import subprocess
import sys
import unittest

from support import (assessment_result, development_result, edit_record, forge_evaluator_binding,
                     remove_evaluator_binding)
import test_assessment_cli


class DerivedRunCLI(unittest.TestCase):
    def setUp(self):
        self.fixture = test_assessment_cli.QualifiedAssessmentCLI()
        self.fixture.setUp()
        self.addCleanup(self.fixture.temporary.cleanup)
        fixture = self.fixture
        docker = fixture.base/'unavailable-image-docker'
        docker.write_text('#!'+sys.executable+'\nimport sys\nsys.exit(0 if "rm" in sys.argv else 1)\n')
        docker.chmod(0o755)
        fixture.make_run({'image':fixture.image,'docker':str(docker)}, condition={'id':'ordinary','version':'1'})
        fixture.generate_checkpoint()
        fixture.bind()
        # A prior bound primary must remain in the source run, never be imported.
        fixture.operator('evaluate','--step','1')
        fixture.declaration['version'] = 'engineering-corrected-2'
        fixture.publish()

    def cli(self, command, run, *arguments, success=True):
        fixture = self.fixture
        process = subprocess.run([sys.executable,'-m','principiis',command,
            '--run',run,'--runs-root',str(fixture.base),'--format','json',*arguments],
            cwd=fixture.source,capture_output=True,text=True)
        if success:
            self.assertEqual(process.returncode,0,process.stderr)
            return json.loads(process.stdout)
        self.assertNotEqual(process.returncode,0,process.stdout)
        return process

    def test_new_binding_uses_attested_snapshots_and_never_redevelops(self):
        fixture = self.fixture
        original = self.cli('status','run')
        derived = self.cli('derive-evaluation','corrected','--source-run','run',
                           '--evaluator-manifest',str(fixture.path))
        destination = fixture.base/'corrected'
        self.assertEqual(derived['run_mode'],'evaluation-derived')
        self.assertEqual(derived['assessment_binding']['version'],'engineering-corrected-2')
        self.assertEqual(derived['source_run']['run_name'],'run')
        self.assertEqual(derived['assessments'],[])
        self.assertEqual(derived['checkpoints'][0]['status'],'pending_evaluation')
        self.assertIsNone(derived['checkpoints'][0]['primary_assessment'])
        self.assertIn('evaluation-only',self.cli('develop','corrected','--step','1',success=False).stderr)
        self.assertEqual(self.cli('status','corrected')['checkpoints'][0]['attempts'],1)
        first = self.cli('evaluate','corrected','--step','1')
        primary = first['checkpoints'][0]['primary_assessment']
        self.assertEqual(primary['role'],'primary')
        self.assertEqual(primary['provenance']['version'],'engineering-corrected-2')
        self.cli('evaluate','corrected','--step','1','--rerun')
        report = self.cli('report','corrected')
        self.assertEqual(len(report['assessments']),2)
        self.assertEqual(report['source_run']['run_name'],'run')
        self.assertEqual(report['resources']['totals']['development']['attempts_present'],1)
        self.assertEqual(report['resources']['totals']['evaluation']['attempts_present'],2)
        self.assertIn('Evaluation-only import of development run',
                      (destination/'reports/development.md').read_text())
        self.assertIn('source_run', (destination/'reports/development.csv').read_text().splitlines()[0])
        self.assertEqual(self.cli('status','run'),original)

    def test_import_refuses_missing_or_incomplete_source_without_target(self):
        fixture = self.fixture
        development_result(fixture.root).unlink()
        rejected = self.cli('derive-evaluation','broken','--source-run','run',
            '--evaluator-manifest',str(fixture.path),success=False)
        self.assertIn('completed',rejected.stderr)
        self.assertFalse((fixture.base/'broken').exists())

    def test_imported_development_tamper_is_detected_without_changing_source(self):
        fixture = self.fixture
        self.cli('derive-evaluation','corrected','--source-run','run',
                 '--evaluator-manifest',str(fixture.path))
        original = self.cli('status','run')
        imported = development_result(fixture.base/'corrected')
        imported.write_bytes(imported.read_bytes()+b' ')
        rejected = self.cli('status','corrected',success=False)
        self.assertIn('imported development evidence changed',rejected.stderr)
        self.assertEqual(self.cli('status','run'),original)

    def test_source_mutation_invalidates_derived_lineage(self):
        fixture = self.fixture
        self.cli('derive-evaluation','corrected','--source-run','run',
                 '--evaluator-manifest',str(fixture.path))
        source = development_result(fixture.root)
        source.write_bytes(source.read_bytes()+b' ')
        rejected = self.cli('status','corrected',success=False)
        self.assertIn('source development lineage changed',rejected.stderr)

    def test_new_package_version_cannot_relabel_old_development(self):
        fixture = self.fixture
        package = fixture.package/'package.json'
        metadata = json.loads(package.read_text())
        metadata['version'] = 'new-version-with-same-request-bytes'
        package.write_text(json.dumps(metadata))
        rejected = self.cli('derive-evaluation','corrected','--source-run','run',
            '--evaluator-manifest',str(fixture.path),success=False)
        self.assertIn('package version differs',rejected.stderr)
        self.assertFalse((fixture.base/'corrected').exists())

    def test_changed_request_bytes_are_refused_even_with_the_same_version(self):
        from principiis.jsonio import digest
        fixture = self.fixture
        package = fixture.package / 'package.json'
        metadata = json.loads(package.read_text())
        name = next(name for name in metadata['files'] if name.startswith('requests/'))
        path = fixture.package / name
        path.write_text(path.read_text() + '\nAmended request.\n')
        metadata['files'][name] = digest(path)
        package.write_text(json.dumps(metadata))
        rejected = self.cli('derive-evaluation', 'corrected', '--source-run', 'run',
                            '--evaluator-manifest', str(fixture.path), success=False)
        self.assertIn('request bytes changed', rejected.stderr)
        self.assertFalse((fixture.base / 'corrected').exists())

    def test_new_source_binding_invalidates_initially_unbound_lineage(self):
        fixture = self.fixture
        remove_evaluator_binding(fixture.root)
        self.cli('derive-evaluation','corrected','--source-run','run',
                 '--evaluator-manifest',str(fixture.path))
        forge_evaluator_binding(fixture.root)
        rejected = self.cli('status','corrected',success=False)
        self.assertIn('source development lineage changed',rejected.stderr)

    def test_unresolved_source_evaluation_cleanup_blocks_import(self):
        fixture = self.fixture
        edit_record(assessment_result(fixture.root), cleanup_pending=True)
        rejected = self.cli('derive-evaluation','corrected','--source-run','run',
            '--evaluator-manifest',str(fixture.path),success=False)
        self.assertIn('source evaluation runtime cleanup is unresolved',rejected.stderr)
        self.assertFalse((fixture.base/'corrected').exists())


if __name__ == '__main__':
    unittest.main()
