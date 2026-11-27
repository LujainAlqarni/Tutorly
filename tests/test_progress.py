"""Progress is observable during blocking calls, private, scoped and cancellable."""
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Event
import unittest
from unittest.mock import Mock

from agents.conversation_tutor import ConversationTutor
from agents.memory_extractor import MemoryUpdate
from agents.openrouter_client import OpenRouterClient
from orchestration.context import ContextManager
from orchestration.contracts import StreamEvent
from orchestration.progress import progress_step, stream_execution
from orchestration.workflow import LearningWorkflow
from tests.test_context_memory import ContextFixture
from tests.test_workflow import Chat
from tests.test_streaming import event as sse
from tests.test_orchestration import curriculum


class ProgressTests(ContextFixture,unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.app=LearningWorkflow(orchestrator=self.core,repository=self.workflow,preparer=Mock(),
            chat_tutor=Chat(),context_manager=ContextManager(self.repo))

    @staticmethod
    def updates(events):return [event.progress for event in events if event.type=='progress']

    def assert_lifecycle(self,events):
        updates=self.updates(events)
        self.assertEqual([p.sequence for p in updates],list(range(1,len(updates)+1)))
        self.assertEqual(len({p.stream_id for p in updates}),1)
        active=[];starts={}
        for step in updates:
            if step.status=='started':
                self.assertNotIn(step.step_id,starts)
                self.assertEqual(step.parent_step_id,active[-1] if active else None)
                active.append(step.step_id);starts[step.step_id]=step
            else:
                self.assertEqual(active.pop(),step.step_id)
                self.assertGreaterEqual(step.duration_ms,0)
        self.assertFalse(active)

    def test_quiz_has_ordered_steps_before_verified_markdown_without_history(self):
        events=list(self.app.stream_quiz(self.student,self.sid))
        self.assertEqual(events[-1].type,'complete')
        starts=[p.operation for p in self.updates(events) if p.status=='started']
        self.assertEqual(starts,['generate_batch','select_skill','retrieve_context','generate_questions',
                                 'verify_questions','save_session','publish_transcript'])
        self.assert_lifecycle(events)
        first_delta=next(i for i,e in enumerate(events) if e.type=='delta')
        self.assertTrue(all(e.type!='progress' for e in events[first_delta:]))
        progress=json.dumps([p.model_dump() for p in self.updates(events)])
        for private in ('Variables store data.','correct_answer','data, loop','api_key','question_id'):
            self.assertNotIn(private,progress)
        replay=list(self.app.stream_quiz(self.student,self.sid))
        self.assertFalse(any(p.operation=='generate_questions' for p in self.updates(replay)))

    def test_progress_arrives_while_retrieval_or_generation_is_still_blocked(self):
        for adapter,method,operation in [('retriever','retrieve','retrieve_context'),('writer','generate','generate_questions')]:
            with self.subTest(operation=operation):
                original=getattr(getattr(self.core,adapter),method)
                entered=Event();release=Event();observed=Event();events=[]
                def blocked(*args,**kwargs):
                    entered.set()
                    if not release.wait(3):raise RuntimeError('test gate timed out')
                    return original(*args,**kwargs)
                setattr(getattr(self.core,adapter),method,blocked)
                def consume():
                    for item in self.app.stream_quiz(self.student,self.sid):
                        events.append(item)
                        if item.type=='progress' and item.progress.operation==operation and item.progress.status=='started':
                            observed.set()
                with ThreadPoolExecutor(1) as pool:
                    future=pool.submit(consume)
                    try:
                        self.assertTrue(observed.wait(2))
                        self.assertTrue(entered.wait(2))
                        self.assertFalse(future.done())
                        self.assertFalse(any(e.type in ('delta','complete') for e in events))
                        self.assertFalse(any(p.operation==operation and p.status=='succeeded' for p in self.updates(events)))
                    finally:release.set()
                    future.result(timeout=3)
                setattr(getattr(self.core,adapter),method,original)
                batch=events[-1].reply.batch
                self.app.submit(self.student,self.sid,batch.batch_id,'A A A A A')

    def test_generation_retry_reports_failure_then_new_attempt(self):
        original=self.core.writer.generate;calls=[]
        def flaky(**kwargs):
            calls.append(1)
            if len(calls)==1:raise RuntimeError('private provider response')
            return original(**kwargs)
        self.core.writer.generate=flaky
        events=list(self.app.stream_quiz(self.student,self.sid))
        steps=[p for p in self.updates(events) if p.operation=='generate_questions']
        self.assertEqual([(p.status,p.attempt) for p in steps],[('started',1),('failed',1),('started',2),('succeeded',2)])
        self.assertNotIn('private provider response',json.dumps([e.model_dump() for e in events]))
        self.assertEqual(events[-1].type,'complete')
        self.assert_lifecycle(events)

    def test_failed_retrieval_is_reported_without_private_error_or_partial_quiz(self):
        self.core.retriever.retrieve=Mock(side_effect=RuntimeError('PRIVATE-KEY-123'))
        events=list(self.app.stream_quiz(self.student,self.sid))
        self.assertEqual(events[-1].error_code,'RETRIEVAL_FAILED')
        self.assertTrue(any(p.operation=='retrieve_context' and p.status=='failed' for p in self.updates(events)))
        self.assertNotIn('PRIVATE-KEY-123',json.dumps([e.model_dump() for e in events]))
        self.assertFalse(any(e.type=='delta' for e in events))
        self.assert_lifecycle(events)

    def test_validation_rejection_is_followed_by_a_second_attempt(self):
        original=self.core.verifier.verify;calls=[]
        def reject_once(*args,**kwargs):
            result=original(*args,**kwargs);calls.append(1)
            if len(calls)==1:
                for decision in result.decisions:
                    decision.status='rejected'
                    decision.reasons=['Fixture rejection']
            return result
        self.core.verifier.verify=reject_once
        events=list(self.app.stream_quiz(self.student,self.sid))
        self.assertEqual(events[-1].type,'complete')
        verification=[p for p in self.updates(events) if p.operation=='verify_questions' and p.status=='started']
        self.assertEqual([p.attempt for p in verification],[1,2])
        self.assert_lifecycle(events)

    def test_tutor_failure_progress_preserves_durable_grade_and_replay(self):
        self.core.tutor=Mock();self.core.tutor.feedback.side_effect=RuntimeError('PRIVATE tutor body')
        batch=self.app.quiz(self.student,self.sid).batch
        events=list(self.app.stream_submit(self.student,self.sid,batch.batch_id,'A B A B A'))
        self.assertEqual(events[-1].reply.result.correct,3)
        self.assertTrue(any(p.operation=='provide_feedback' and p.status=='failed' for p in self.updates(events)))
        self.assertNotIn('PRIVATE',json.dumps([e.model_dump() for e in events]))
        self.assert_lifecycle(events)
        replay=list(self.app.stream_submit(self.student,self.sid,batch.batch_id,'A B A B A'))
        self.assertEqual(replay[-1].reply.markdown,events[-1].reply.markdown)
        self.assertFalse(any(p.operation in ('grade_batch','provide_feedback') for p in self.updates(replay)))

    def test_provider_stream_progress_interleaves_with_real_sse_deltas(self):
        response=Mock();response.iter_lines.return_value=iter([sse('Hello'),sse(' learner'),sse(finish='stop'),'data: [DONE]'])
        client=OpenRouterClient(model='fixture',api_key='PRIVATE_API_KEY',transport=Mock(return_value=response))
        self.app.chat_tutor=ConversationTutor(client)
        events=list(self.app.stream_chat(self.student,self.sid,'PRIVATE_USER_INPUT',request_id='live'))
        steps=self.updates(events)
        self.assert_lifecycle(events)
        self.assertEqual(''.join(e.text or '' for e in events if e.type=='delta'),'Hello learner')
        start=next(i for i,e in enumerate(events) if e.type=='progress' and e.progress.operation=='openrouter_stream' and e.progress.status=='started')
        end=next(i for i,e in enumerate(events) if e.type=='progress' and e.progress.operation=='openrouter_stream' and e.progress.status=='succeeded')
        self.assertTrue(all(start<i<end for i,e in enumerate(events) if e.type=='delta'))
        raw=json.dumps([p.model_dump() for p in steps])
        self.assertNotIn('PRIVATE',raw)
        response.close.assert_called_once()
        replay=list(self.app.stream_chat(self.student,self.sid,'PRIVATE_USER_INPUT',request_id='live'))
        self.assertFalse(self.updates(replay))

    def test_simultaneous_streams_have_independent_sequences_and_parent_ids(self):
        second=self.core.start_session(str(self.other),'python',curriculum=curriculum()).session_id
        with ThreadPoolExecutor(2) as pool:
            first=pool.submit(lambda:list(self.app.stream_chat(self.student,self.sid,'Explain variables',request_id='same')))
            other=pool.submit(lambda:list(self.app.stream_chat(self.other,second,'Explain lists',request_id='same')))
            left,right=first.result(timeout=3),other.result(timeout=3)
        self.assert_lifecycle(left);self.assert_lifecycle(right)
        self.assertNotEqual(self.updates(left)[0].stream_id,self.updates(right)[0].stream_id)
        self.assertTrue({p.step_id for p in self.updates(left)}.isdisjoint({p.step_id for p in self.updates(right)}))

    def test_cancelling_on_step_started_prevents_calling_the_adapter(self):
        stream=self.app.stream_quiz(self.student,self.sid)
        for item in stream:
            if item.type=='progress' and item.progress.operation=='generate_questions' and item.progress.status=='started':break
        stream.close()
        self.assertEqual(self.core.writer.calls,0)
        self.assertIsNone(self.core.get_session(self.sid).pending_batch)

    def test_cancelling_after_grade_commit_keeps_grade_and_skips_later_tutoring(self):
        self.core.tutor=Mock()
        batch=self.app.quiz(self.student,self.sid).batch
        stream=self.app.stream_submit(self.student,self.sid,batch.batch_id,'A B A B A')
        for item in stream:
            if item.type=='progress' and item.progress.operation=='save_session' and item.progress.status=='succeeded':break
        stream.close()
        self.assertEqual(self.core.get_session(self.sid).completed_batches,1)
        self.core.tutor.feedback.assert_not_called()
        replay=self.app.submit(self.student,self.sid,batch.batch_id,'A B A B A')
        self.assertEqual(replay.result.correct,3)
        self.core.tutor.feedback.assert_not_called()


class ProgressBridgeTests(unittest.TestCase):
    def test_unexpected_worker_failure_has_a_sanitized_terminal_error(self):
        def run():
            yield StreamEvent(type='status',stage='starting')
            raise RuntimeError('PRIVATE failure body')
        events=list(stream_execution(run))
        self.assertEqual([e.type for e in events],['status','error'])
        self.assertEqual(events[-1].error_code,'WORKFLOW_FAILED')
        self.assertNotIn('PRIVATE',json.dumps([e.model_dump() for e in events]))

    def test_actual_transport_retries_are_nested_and_redacted(self):
        retry=Mock(status_code=429)
        good=Mock(status_code=200)
        good.json.return_value={'choices':[{'finish_reason':'stop','message':{'content':'{"summary":[],"items":[]}'}}]}
        transport=Mock(side_effect=[retry,good])
        client=OpenRouterClient(model='test',api_key='PRIVATE KEY',transport=transport,sleep=lambda _:None)
        def run():
            client.complete(system='PRIVATE SYSTEM',user='PRIVATE PROMPT',schema=MemoryUpdate,max_tokens=1000)
            yield StreamEvent(type='delta',text='Ready')
        events=list(stream_execution(run))
        requests=[e.progress for e in events if e.type=='progress' and e.progress.operation=='openrouter_request']
        self.assertEqual([(p.status,p.attempt) for p in requests],[('started',1),('failed',1),('started',2),('succeeded',2)])
        self.assertEqual(transport.call_count,2)
        self.assertNotIn('PRIVATE',json.dumps([e.model_dump() for e in events]))

    def test_unknown_step_names_are_never_exposed(self):
        def run():
            with progress_step('PRIVATE COMPONENT','PRIVATE TOOL'):
                yield StreamEvent(type='delta',text='Safe')
        events=list(stream_execution(run))
        self.assertEqual([e.type for e in events],['delta'])

    def test_backpressure_and_close_stop_the_producer_and_run_cleanup(self):
        cleaned=Event();advanced=Event()
        def run():
            try:
                yield StreamEvent(type='delta',text='First')
                advanced.set()
                yield StreamEvent(type='delta',text='Second')
            finally:cleaned.set()
        stream=stream_execution(run)
        self.assertEqual(next(stream).text,'First')
        self.assertFalse(advanced.is_set())
        stream.close()
        self.assertTrue(cleaned.wait(1))
        self.assertFalse(advanced.is_set())

    def test_context_does_not_leak_to_later_or_synchronous_calls(self):
        def run():
            with progress_step('retrieval','retrieve_context'):
                yield StreamEvent(type='delta',text='First')
        first=list(stream_execution(run))
        with progress_step('retrieval','retrieve_context'):pass
        second=list(stream_execution(lambda:iter([StreamEvent(type='delta',text='Second')])))
        self.assertTrue(any(e.type=='progress' for e in first))
        self.assertEqual([e.type for e in second],['delta'])


if __name__=='__main__':unittest.main()
