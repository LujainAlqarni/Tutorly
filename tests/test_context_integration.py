"""Live workflow seam: context packets, stream cancellation, state fencing and worker isolation."""
import json
import unittest
from unittest.mock import Mock
from database.context_memory import ContextRepository
from orchestration.context import ContextManager
from orchestration.workflow import LearningWorkflow
from orchestration.orchestrator import OrchestrationError
from tests.test_context_memory import ContextFixture
from tests.test_memory_worker import Extractor
from tests.test_workflow import Chat


class ContextIntegrationTests(ContextFixture,unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.extractor=Extractor();self.chat=Chat()
        self.app=LearningWorkflow(orchestrator=self.core,repository=self.workflow,preparer=Mock(),
            chat_tutor=self.chat,context_manager=ContextManager(self.repo),memory_extractor=self.extractor)

    def test_long_chat_recall_and_saved_memory_are_in_stream_prompt_after_restart(self):
        self.app.chat(self.student,self.sid,'Our spacecraft fuel helper is orbit_total.',request_id='old')
        self.app.chat(self.student,self.sid,'Use Arabic for explanations.',request_id='arabic')
        for i in range(22):self.app.chat(self.student,self.sid,f'Practice {i}',request_id=f'turn{i}')
        self.assertFalse(self.extractor.calls)  # Compaction is off the answer stream.
        self.app.process_memory()
        restarted_chat=Chat()
        restarted=LearningWorkflow(orchestrator=self.core,repository=self.workflow,preparer=Mock(),chat_tutor=restarted_chat,
                                  context_manager=ContextManager(ContextRepository(self.path)),memory_extractor=self.extractor)
        events=list(restarted.stream_chat(self.student,self.sid,'What was our spacecraft fuel helper?',request_id='recall'))
        self.assertEqual(events[-1].type,'complete')
        payload=json.loads(restarted_chat.calls[-1]['context_packet'].user)
        self.assertEqual(payload['memory_items'][0]['quote'],'Use Arabic for explanations.')
        self.assertTrue(any('orbit_total' in m['content'] for m in payload['older_excerpts']))

    def test_cancelled_stream_never_enqueues_memory_or_stores_assistant(self):
        stream=self.app.stream_chat(self.student,self.sid,'Explain lists',request_id='cancel')
        next(event for event in stream if event.type=='delta');stream.close()
        rows=self.workflow.history.list_messages(self.student,self.cid)
        self.assertEqual([r['role'] for r in rows],['user'])
        self.assertEqual(rows[0]['turn_state'],'interrupted')
        self.assertEqual(self.repo.jobs(self.student,self.cid),[])
        self.app.chat(self.student,self.sid,'A fresh question',request_id='new')

    def test_concurrent_different_turn_is_rejected_until_stream_finishes(self):
        stream=self.app.stream_chat(self.student,self.sid,'First question',request_id='one')
        next(event for event in stream if event.type=='delta')
        with self.assertRaises(OrchestrationError) as error:self.app.chat(self.student,self.sid,'Second question',request_id='two')
        self.assertEqual(error.exception.code,'TURN_IN_PROGRESS')
        self.assertEqual(list(stream)[-1].type,'complete')
        self.app.chat(self.student,self.sid,'Second question',request_id='two')

    def test_changed_assessment_state_prevents_accepting_a_stale_stream(self):
        stream=self.app.stream_chat(self.student,self.sid,'Explain variables',request_id='one')
        next(event for event in stream if event.type=='delta')
        self.core.generate_batch(self.sid)
        events=list(stream)
        self.assertEqual(events[-1].type,'error')
        self.assertEqual(events[-1].error_code,'SESSION_CHANGED')
        rows=self.workflow.history.list_messages(self.student,self.cid)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['turn_state'],'interrupted')
        self.assertEqual(self.app.resume(self.student,self.sid).kind,'quiz')


if __name__=='__main__':unittest.main()
