"""The shipped sample is usable on a clean checkout without preparation."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from orchestration.preparation import SubjectPreparer
from orchestration.sample_subjects import install_samples


class SampleSubjectTests(unittest.TestCase):
    def test_first_launch_installs_valid_course_without_provider_or_source_calls(self):
        source_loader = Mock(side_effect=AssertionError('No sources'))
        with TemporaryDirectory() as directory, patch('rag.config.DATA_DIR', Path(directory)), \
                patch('requests.post', side_effect=AssertionError('No provider calls')):
            preparer = SubjectPreparer(document_loader=source_loader)
            self.assertIn('python_1', preparer.available_subjects())
            bundle = preparer.load('python_1')
            self.assertEqual(bundle.curriculum.subject, 'python_1')
            self.assertEqual(sum(len(t.skills) for t in bundle.curriculum.topics), 70)
            self.assertEqual(preparer.status('python_1')['state'], 'ready')
            self.assertTrue((bundle.index_dir / 'bm25_store.pkl').is_file())
            self.assertTrue((Path(directory) / 'curricula/python_1/v1.json').is_file())
            source_loader.assert_not_called()

    def test_ml_sample_is_half_the_sources_and_has_validated_index(self):
        import json
        with TemporaryDirectory() as directory, patch('rag.config.DATA_DIR', Path(directory)), \
                patch('requests.post', side_effect=AssertionError('No provider calls')):
            preparer = SubjectPreparer()
            self.assertIn('ml_1', preparer.available_subjects())
            sample = preparer.load('ml_1')
            self.assertGreater(sum(len(t.skills) for t in sample.curriculum.topics), 0)
            selection = json.loads((preparer.artifacts / 'ml_1/sample_selection.json').read_text())
            self.assertEqual(selection['selected_source_count'] / selection['total_source_count'], 0.5)
            self.assertEqual(len(selection['selected_urls']), selection['selected_source_count'])
            snapshot = sample.index_dir.parent
            sources = json.loads((snapshot / 'sources.json').read_text())
            self.assertEqual({doc['source'] for doc in sources}, set(selection['selected_urls']))
            quality = json.loads((snapshot / 'curriculum_quality.json').read_text())
            self.assertEqual(quality['pipeline'], 'outline_first_v2')
            self.assertTrue((sample.index_dir / 'bm25_store.pkl').exists())

    def test_concurrent_install_is_idempotent_and_preserves_user_data(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            def install(_):
                install_samples(root / 'prepared', root / 'curricula')
            with ThreadPoolExecutor(max_workers=4) as pool:
                list(pool.map(install, range(4)))
            pointer = root / 'prepared/python_1/active.json'
            stamp = pointer.stat().st_mtime_ns
            marker = root / 'prepared/python_1/user-note.txt'
            marker.write_text('keep')
            install(0)
            self.assertEqual(pointer.stat().st_mtime_ns, stamp)
            self.assertEqual(marker.read_text(), 'keep')

    def test_incomplete_existing_subject_is_not_overwritten(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            subject = root / 'prepared/python_1'
            subject.mkdir(parents=True)
            (subject / 'status.json').write_text('{"state":"preparing"}')
            install_samples(root / 'prepared', root / 'curricula')
            self.assertFalse((subject / 'active.json').exists())
