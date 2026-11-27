"""Durable context turns/jobs, isolation, leases and memory revision fences."""
from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
import unittest

from database.context_memory import ContextRepository, ContextError
from database.connection import get_connection
from database.workflow import WorkflowRepository
from database.shared_store import SharedDatabaseStore
from orchestration import LearningOrchestrator
from tests.test_orchestration import curriculum


class ContextFixture:
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'shared.db'
        self.workflow=WorkflowRepository(self.path)
        self.student=self.workflow.student('Learner')
        self.other=self.workflow.student('Other')
        from orchestration.adapters import OpenRouterVerifier
        from tests.test_orchestration import Retriever, Writer, SemanticClient
        self.core=LearningOrchestrator(store=SharedDatabaseStore(self.path),retriever=Retriever(),writer=Writer(),verifier=OpenRouterVerifier(SemanticClient()))
        self.sid=self.core.start_session(str(self.student),'python',curriculum=curriculum()).session_id
        self.cid=self.workflow.conversation(self.student,self.sid)
        self.clock=[1000.0]
        self.repo=ContextRepository(self.path,clock=lambda:self.clock[0])

    def begin(self,key='chat:1',text='Explain lists'):
        return self.repo.begin_turn(self.student,self.cid,key,text)

    def complete(self,key='chat:1',text='Explain lists',answer='Lists are mutable.'):
        turn=self.begin(key,text)
        self.repo.complete_turn(self.student,self.cid,key,turn['token'],answer)
        return turn


class ContextRepositoryTests(ContextFixture,unittest.TestCase):

    def test_completed_turn_and_memory_job_commit_together(self):
        self.complete()
        self.assertEqual(len(self.repo.jobs(self.student,self.cid)),1)
        rows=self.workflow.history.list_messages(self.student,self.cid)
        self.assertEqual([r['turn_state'] for r in rows],['complete','complete'])
        self.assertEqual(rows[1]['reply_to_id'],rows[0]['message_id'])
        replay=self.begin()
        self.assertEqual(replay['cached'],'Lists are mutable.')
        self.assertEqual(len(self.repo.jobs(self.student,self.cid)),1)

    def test_queue_failure_rolls_back_completed_answer(self):
        turn=self.begin()
        with get_connection(self.path) as conn:
            conn.execute("CREATE TRIGGER refuse_job BEFORE INSERT ON conversation_memory_jobs BEGIN SELECT RAISE(ABORT,'queue unavailable'); END")
        with self.assertRaises(Exception):
            self.repo.complete_turn(self.student,self.cid,'chat:1',turn['token'],'An answer')
        rows=self.workflow.history.list_messages(self.student,self.cid)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['turn_state'],'pending')
        self.assertEqual(self.repo.jobs(self.student,self.cid),[])

    def test_concurrent_turns_are_serialized_and_expired_writer_is_fenced(self):
        first=self.begin()
        with self.assertRaises(ContextError) as error:self.begin('chat:2','Another')
        self.assertEqual(error.exception.code,'TURN_IN_PROGRESS')
        self.clock[0]+=301
        second=self.begin('chat:2','Another')
        with self.assertRaises(ContextError):self.repo.complete_turn(self.student,self.cid,'chat:1',first['token'],'stale')
        self.repo.complete_turn(self.student,self.cid,'chat:2',second['token'],'Current')

    def test_interruption_keeps_user_but_never_completes_or_enqueues(self):
        turn=self.begin()
        self.repo.abort_turn(self.student,self.cid,turn['token'])
        self.assertEqual(self.repo.jobs(self.student,self.cid),[])
        with self.assertRaises(ContextError) as error:self.begin()
        self.assertEqual(error.exception.code,'INCOMPLETE_TURN')
        self.assertEqual(self.workflow.history.list_messages(self.student,self.cid)[0]['turn_state'],'interrupted')

    def test_owner_checks_apply_to_memory_and_jobs(self):
        self.complete()
        for operation in [lambda:self.repo.begin_turn(self.other,self.cid,'x','x'),
                          lambda:self.repo.jobs(self.other,self.cid),
                          lambda:self.repo.snapshot(self.other,self.cid,self.sid,'question')]:
            with self.assertRaises(ContextError):operation()

    def test_pending_jobs_coalesce_and_expired_job_lease_cannot_commit(self):
        self.complete()
        self.complete('chat:2','More','Another answer')
        self.assertEqual(len(self.repo.jobs(self.student,self.cid)),1)
        job=self.repo.claim_job()
        self.assertIsNotNone(job)
        self.clock[0]+=301
        reclaimed=self.repo.claim_job()
        self.assertEqual(reclaimed['job_id'],job['job_id'])
        self.assertNotEqual(reclaimed['lease_token'],job['lease_token'])
        with self.assertRaises(ContextError):self.repo.checkpoint(job,{'cursor_sequence':0})

    def test_parallel_workers_cannot_claim_the_same_job(self):
        self.complete()
        with ThreadPoolExecutor(4) as pool:
            claimed=list(pool.map(lambda _:self.repo.claim_job(),range(8)))
        self.assertEqual(sum(job is not None for job in claimed),1)

    def test_parallel_turns_have_one_winner(self):
        def begin(index):
            try:return self.begin(f'chat:{index}',f'Question {index}')
            except ContextError as error:return error.code
        with ThreadPoolExecutor(4) as pool:
            results=list(pool.map(begin,range(8)))
        self.assertEqual(sum(isinstance(result,dict) for result in results),1)
        self.assertEqual(results.count('TURN_IN_PROGRESS'),7)


if __name__=='__main__':unittest.main()
