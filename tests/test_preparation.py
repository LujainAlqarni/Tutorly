from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock
from orchestration.preparation import SubjectPreparer, SubjectPreparationError
from tests.test_orchestration import curriculum


class PreparationTests(unittest.TestCase):
    def setUp(self):
        temporary=TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.directory=Path(temporary.name)
        self.agent=Mock()
        def build(**kwargs):
            result=curriculum();result.curriculum_id=kwargs['curriculum_id'];result.subject=kwargs['subject'];result.version=kwargs['version'];return result
        self.agent.build.side_effect=build
        self.builder=Mock();self.loader=Mock(return_value=[{'text':'Variables store data.','source':'book'}])
        self.preparer=SubjectPreparer(curriculum_agent=self.agent,curriculum_dir=self.directory,index_builder=self.builder,document_loader=self.loader,subjects=['python'])

    def test_build_reuse_and_rebuild(self):
        first=self.preparer.prepare('python')
        self.assertEqual(self.preparer.prepare('python'),first)
        self.assertEqual(self.agent.build.call_count,1)
        self.assertEqual(self.builder.call_count,1)
        self.preparer.prepare('python',rebuild_index=True)
        self.assertEqual(self.builder.call_count,2)
        self.assertTrue(self.builder.call_args.kwargs['force_rebuild'])

    def test_regenerate_new_immutable_version(self):
        self.preparer.prepare('python')
        original=(self.directory/'python/v1.json').read_bytes()
        updated=self.preparer.prepare('python',regenerate_curriculum=True)
        self.assertEqual(updated.version,2)
        self.assertEqual((self.directory/'python/v1.json').read_bytes(),original)
        with self.assertRaises(SubjectPreparationError):self.preparer.prepare('python',version=1,regenerate_curriculum=True)

    def test_explicit_version_and_corrupt_latest(self):
        self.preparer.prepare('python',version=4)
        self.assertEqual(self.preparer.prepare('python').version,4)
        (self.directory/'python/v4.json').write_text('corrupt')
        with self.assertRaises(SubjectPreparationError):self.preparer.prepare('python')

    def test_unsafe_subject_and_bad_version_before_builder(self):
        for name in ['../python','unknown','Python','shared']:
            with self.assertRaises(SubjectPreparationError):self.preparer.prepare(name)
        for version in [0,True,'1']:
            with self.assertRaises(SubjectPreparationError):self.preparer.prepare('python',version=version)
        self.builder.assert_not_called()

    def test_splits_all_bounded_source_text(self):
        self.loader.return_value=[{'text':'a'*24001,'source':'book'}]
        self.preparer.prepare('python')
        chunks=self.agent.build.call_args.kwargs['chunks']
        self.assertEqual(''.join(c['text'] for c in chunks),'a'*24001)
        self.assertTrue(all(len(c['text'])<=12000 for c in chunks))

    def test_oversize_and_bad_sources_never_generate(self):
        for docs in [[],[{'text':'x'*100001,'source':'book'}],[{'text':None,'source':'book'}],[{'text':'x','source':None}]]:
            self.loader.return_value=docs
            with self.assertRaises(SubjectPreparationError):self.preparer.prepare('python')
        self.agent.build.assert_not_called()

    def test_provider_and_index_failures_preserve_versions(self):
        self.preparer.prepare('python')
        self.agent.build.side_effect=RuntimeError('secret')
        with self.assertRaises(SubjectPreparationError) as error:self.preparer.prepare('python',regenerate_curriculum=True)
        self.assertNotIn('secret',str(error.exception))
        self.assertTrue((self.directory/'python/v1.json').exists())
        self.builder.side_effect=RuntimeError('secret')
        with self.assertRaises(SubjectPreparationError):self.preparer.prepare('python',rebuild_index=True)


if __name__=='__main__':unittest.main()
