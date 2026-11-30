"""Concurrent source work stays bounded, ordered, and resumable."""
from contextvars import ContextVar
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Lock, get_ident
import unittest

from agents.curriculum_batches import BatchedCurriculumBuilder
from tests.test_curriculum_batches import DraftAgent


class ConcurrencyTests(unittest.TestCase):
    def test_parallel_batches_preserve_order_context_and_caller_progress(self):
        with TemporaryDirectory() as directory:
            builder = BatchedCurriculumBuilder(DraftAgent(), checkpoint_dir=directory, workers=4)
            barrier = Barrier(4)
            lock = Lock()
            active = 0
            peak = 0
            context = ContextVar('batch_test', default=None)
            context.set('inherited')
            caller = get_ident()
            progress = []

            def work(value):
                nonlocal active, peak
                self.assertEqual(context.get(), 'inherited')
                with lock:
                    active += 1
                    peak = max(peak, active)
                barrier.wait(timeout=5)
                with lock:
                    active -= 1
                return value * 2

            def report(done, total):
                self.assertEqual(get_ident(), caller)
                progress.append((done, total))

            self.assertEqual(builder.parallel_batches(work, list(range(8)), report), list(range(0, 16, 2)))
            self.assertEqual(peak, 4)
            self.assertEqual(progress, [(i, 8) for i in range(1, 9)])

    def test_failure_keeps_completed_checkpoints_for_resume(self):
        with TemporaryDirectory() as directory:
            agent = DraftAgent()
            builder = BatchedCurriculumBuilder(agent, checkpoint_dir=directory, workers=4, batch_chars=100)
            docs = [dict(source='book', text='a' * 1000)]
            original = agent.planner.request

            def fail_mapping(phase, payload, schema):
                if phase == 'mapping':
                    raise RuntimeError('provider unavailable')
                return original(phase, payload, schema)

            agent.planner.request = fail_mapping
            with self.assertRaises(RuntimeError):
                builder.build(subject='python', documents=docs, version=1)
            stamps = {p: p.stat().st_mtime_ns for p in Path(directory).glob('*.json')}
            calls = len(agent.calls)
            agent.planner.request = original
            builder.build(subject='python', documents=docs, version=1)
            self.assertEqual(len(agent.calls), calls)
            self.assertTrue(all(p.stat().st_mtime_ns == stamp for p, stamp in stamps.items()))

    def test_outline_updates_combine_concepts_across_sources(self):
        with TemporaryDirectory() as directory:
            agent = DraftAgent()
            original = agent.build

            def inventory(**kwargs):
                draft = original(**kwargs)
                draft.topics[0].skills[0].name = kwargs['chunks'][0]['source']
                return draft

            agent.build = inventory
            builder = BatchedCurriculumBuilder(agent, checkpoint_dir=directory, workers=4, batch_chars=10)
            docs = [dict(source=f'concept {i}', text='x' * 10) for i in range(20)]
            result = builder.build(subject='python', documents=docs, version=1)
            outlines = [payload for phase, payload in agent.planner.calls if phase == 'outline']
            self.assertEqual(len(outlines), 1)
            self.assertEqual(len(outlines[0]['concepts']), 20)
            self.assertEqual(len(result.topics[0].skills), 20)

    def test_invalid_worker_limit(self):
        for workers in (0, 9, True):
            with self.assertRaises(ValueError):
                BatchedCurriculumBuilder(DraftAgent(), checkpoint_dir='unused', workers=workers)
