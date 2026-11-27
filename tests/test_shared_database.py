"""Shared persistence integration: reports, rollback, dedupe, resume and races."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import Mock, patch
import sqlite3
import unittest

from database import connection, queries
from database.shared_store import SharedDatabaseStore
from orchestration import LearningOrchestrator, OrchestrationError
from orchestration.adapters import OpenRouterVerifier
from orchestration.factory import build_orchestrator
from tests.test_orchestration import Writer, Retriever, SemanticClient, curriculum


class SharedDatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)/'nested'/'team.db'
        self.patch = patch.object(connection, 'DB_PATH', self.path)
        self.patch.start(); self.addCleanup(self.patch.stop)
        self.store = SharedDatabaseStore(self.path)
        self.orch = self.make()
        self.sid = self.orch.start_session('Student', 'python', curriculum=curriculum()).session_id

    def make(self, **kwargs):
        defaults = dict(store=SharedDatabaseStore(self.path), retriever=Retriever(), writer=Writer(), verifier=OpenRouterVerifier(SemanticClient()))
        defaults.update(kwargs)
        return LearningOrchestrator(**defaults)

    def rows(self, query):
        with connection.get_connection() as conn:
            return conn.execute(query).fetchall()

    def submit(self, orch=None, sid=None):
        orch, sid = orch or self.orch, sid or self.sid
        batch = orch.generate_batch(sid)
        answers = {q.question_id:'A' for q in batch.questions}
        return batch, answers, orch.submit_batch(sid,batch.batch_id,answers)

    def test_custom_path_initialized_and_factory_default_store(self):
        factory = build_orchestrator(database=self.path, retriever=Retriever())
        self.assertIsInstance(factory.store, SharedDatabaseStore)
        self.assertTrue(self.rows("SELECT name FROM sqlite_master WHERE name='orchestration_sessions'"))
        self.assertTrue(self.rows("SELECT name FROM sqlite_master WHERE name='sessions'"))

    def test_legacy_reports_and_answer_text(self):
        batch, answers, result = self.submit()
        student = self.rows('SELECT student_id FROM students')[0][0]
        report = queries.get_student_report(student,'python')
        tried = [s for s in report['skills'] if s['attempts']]
        self.assertEqual(len(tried),1)
        self.assertEqual((tried[0]['attempts'],tried[0]['rounds'],tried[0]['current_difficulty']), (5,1,'medium'))
        self.assertEqual(tried[0]['mastery'],0.6)
        performance = queries.get_performance(student,tried[0]['id'])
        self.assertEqual(performance['accuracy'],100)
        self.assertEqual([r[0] for r in self.rows('SELECT student_answer FROM attempts')],['data']*5)
        self.assertEqual(len(queries.get_recent_sessions(student,tried[0]['id'])),1)
        question = queries.get_question(batch.questions[0].question_id)
        self.assertEqual(question['status'],'approved')
        self.assertEqual(question['correct_answer'],'data')

    def test_atomic_rollback_and_retry(self):
        batch = self.orch.generate_batch(self.sid)
        original = self.store.read(self.sid)
        with connection.get_connection() as conn:
            conn.execute("CREATE TRIGGER reject_attempt BEFORE INSERT ON attempts BEGIN SELECT RAISE(ABORT,'injected'); END")
        with self.assertRaises(OrchestrationError):
            self.orch.submit_batch(self.sid,batch.batch_id,{q.question_id:'A' for q in batch.questions})
        self.assertEqual(self.store.read(self.sid),original)
        self.assertEqual(len(self.rows('SELECT * FROM sessions')),0)
        self.assertEqual(len(self.rows('SELECT * FROM attempts')),0)
        with connection.get_connection() as conn:conn.execute('DROP TRIGGER reject_attempt')
        self.orch.submit_batch(self.sid,batch.batch_id,{q.question_id:'A' for q in batch.questions})
        self.assertEqual(len(self.rows('SELECT * FROM attempts')),5)

    def test_report_once_after_tutor_enrichment_and_replay(self):
        tutor = Mock();tutor.feedback.return_value='Well done'
        orch = self.make(tutor=tutor)
        batch, answers, result = self.submit(orch)
        resumed = self.make()
        self.assertEqual(resumed.submit_batch(self.sid,batch.batch_id,answers), result)
        self.assertEqual(len(self.rows('SELECT * FROM attempts')),5)
        self.assertEqual(len(self.rows('SELECT * FROM sessions')),1)
        self.assertEqual(self.rows('SELECT rounds FROM skill_progress')[0][0],1)
        self.assertEqual(tutor.feedback.call_count,1)

    def test_existing_rows_and_case_insensitive_student_reused(self):
        with connection.get_connection() as conn:
            conn.execute("INSERT INTO students(name) VALUES('Legacy')")
        self.make().start_session('student','python',curriculum=curriculum())
        self.assertEqual(len(self.rows('SELECT * FROM students')),2)
        SharedDatabaseStore(self.path)
        self.assertEqual(self.rows("SELECT name FROM students WHERE name='Legacy'")[0][0],'Legacy')

    def test_numeric_student_id_requires_existing_row(self):
        student = self.rows('SELECT student_id FROM students')[0][0]
        self.make().start_session(str(student),'python',curriculum=curriculum())
        self.assertEqual(len(self.rows('SELECT * FROM students')),1)
        with self.assertRaises(OrchestrationError):self.make().start_session('999','python',curriculum=curriculum())

    def test_profile_resumes_in_new_session(self):
        self.submit()
        sid = self.make().start_session('Student','python',curriculum=curriculum()).session_id
        session = self.make().get_session(sid)
        self.assertEqual(session.performance['variables']['total'],5)
        self.assertEqual(self.make().generate_batch(sid).skill_id,'lists')

    def test_canonical_question_reuse_does_not_duplicate(self):
        first = self.orch.generate_batch(self.sid)
        sid = self.make().start_session('Other student','python',curriculum=curriculum()).session_id
        other = self.make()
        second = other.generate_batch(sid)
        self.assertNotEqual(first.questions[0].question_id, second.questions[0].question_id)
        self.assertEqual(len(self.rows('SELECT * FROM questions')),5)
        self.assertEqual(len(self.rows('SELECT * FROM orchestration_question_map')),10)
        self.assertEqual(self.store.canonical_question_id(second.questions[0].question_id), first.questions[0].question_id)
        self.assertIsInstance(self.store.canonical_skill_id('python', 1, 'variables'), int)
        other.submit_batch(sid,second.batch_id,{q.question_id:'A' for q in second.questions})
        self.assertEqual(len(self.rows('SELECT * FROM attempts')),5)

    def test_canonical_content_conflict_rolls_back_publication(self):
        self.orch.generate_batch(self.sid)
        sid = self.make().start_session('Other','python',curriculum=curriculum()).session_id
        writer = Writer()
        original = writer.generate
        writer.generate = lambda **kwargs:[dict(q,question='New independent prompt' if i == 0 else q['question'],explanation='Changed meaning') for i,q in enumerate(original(**kwargs))]
        before = self.store.read(sid)
        with self.assertRaises(OrchestrationError):self.make(writer=writer).generate_batch(sid)
        self.assertEqual(self.store.read(sid),before)
        self.assertEqual(len(self.rows('SELECT * FROM questions')),5)
        self.assertEqual(len(self.rows('SELECT * FROM orchestration_question_map')),5)

    def test_option_order_is_session_specific_when_reusing_question(self):
        first=self.orch.generate_batch(self.sid)
        writer=Writer()
        original=writer.generate
        writer.generate=lambda **kwargs:[dict(q,options=list(reversed(q['options']))) for q in original(**kwargs)]
        other=self.make(writer=writer)
        sid=other.start_session('Other','python',curriculum=curriculum()).session_id
        second=other.generate_batch(sid)
        self.assertEqual(len(self.rows('SELECT * FROM questions')),5)
        self.assertEqual(first.questions[0].options['A'],second.questions[0].options['D'])
        result=other.submit_batch(sid,second.batch_id,{q.question_id:'D' for q in second.questions})
        self.assertEqual(result.correct,5)
        self.assertEqual([row[0] for row in self.rows('SELECT student_answer FROM attempts')],['data']*5)

    def test_compare_and_swap_loser_no_side_effects(self):
        version,data = self.store.read(self.sid)
        self.assertFalse(self.store.cas(self.sid,version+1,data))
        self.assertEqual(len(self.rows('SELECT * FROM attempts')),0)

    def test_concurrent_shared_submissions_once(self):
        batch = self.orch.generate_batch(self.sid); answers={q.question_id:'A' for q in batch.questions}
        barrier=Barrier(2)
        def call(orch):
            barrier.wait()
            return orch.submit_batch(self.sid,batch.batch_id,answers)
        with ThreadPoolExecutor(2) as pool:
            result=list(pool.map(call,[self.orch,self.make()]))
        self.assertEqual(result[0],result[1])
        self.assertEqual(len(self.rows('SELECT * FROM attempts')),5)
        self.assertEqual(len(self.rows('SELECT * FROM sessions')),1)

    def test_concurrent_generation_shared_bank_publishes_once(self):
        barrier = Barrier(2)
        class ConcurrentRetriever(Retriever):
            def retrieve(inner, *args):
                barrier.wait()
                return super().retrieve(*args)
        first = self.make(retriever=ConcurrentRetriever())
        second = self.make(retriever=ConcurrentRetriever())
        with ThreadPoolExecutor(2) as pool:
            batches = list(pool.map(lambda orch: orch.generate_batch(self.sid), [first, second]))
        self.assertEqual(batches[0], batches[1])
        self.assertEqual(len(self.rows('SELECT * FROM questions')), 5)
        self.assertEqual(len(self.rows('SELECT * FROM orchestration_question_map')), 5)
        self.assertEqual(len(self.rows('SELECT * FROM attempts')), 0)

    def test_repeated_schema_init_migrates_old_columns(self):
        with connection.get_connection() as conn:
            conn.execute('ALTER TABLE skill_progress DROP COLUMN mastery')
            conn.execute('ALTER TABLE skill_progress DROP COLUMN rounds')
        SharedDatabaseStore(self.path)
        columns = {r['name'] for r in self.rows('PRAGMA table_info(skill_progress)')}
        self.assertTrue({'mastery','rounds'} <= columns)


if __name__ == '__main__':unittest.main()
