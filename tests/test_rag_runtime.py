"""Opt-in real model regression: TUTORLY_TEST_RAG=1 python -m unittest tests.test_rag_runtime."""
import os
import subprocess
import sys
import unittest


@unittest.skipUnless(os.getenv('TUTORLY_TEST_RAG') == '1', 'requires downloaded real RAG models')
class RAGRuntimeTests(unittest.TestCase):
    def test_faiss_and_torch_embed_in_same_process(self):
        environment = os.environ.copy()
        environment.pop('OMP_NUM_THREADS', None)
        result = subprocess.run([sys.executable, '-X', 'faulthandler', '-c',
            "from rag.final_pipeline import setup_model; "
            "vector=setup_model().get_text_embedding('A Python list is mutable.'); "
            "assert len(vector)==384; print('embedding-ok')"], capture_output=True, text=True, timeout=120, env=environment)
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])
        self.assertIn('embedding-ok', result.stdout)
