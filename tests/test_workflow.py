"""Local Markdown workflow, transcript, grading, replay and streaming checks."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock
from types import SimpleNamespace

from database.workflow import WorkflowRepository
from database.shared_store import SharedDatabaseStore
from orchestration import LearningOrchestrator, OrchestrationError
from orchestration.workflow import LearningWorkflow
from orchestration.adapters import OpenRouterVerifier
from orchestration.markdown import parse_answers
from tests.test_orchestration import Writer, Retriever, SemanticClient, curriculum


class Chat:
    def __init__(self):self.calls=[]
    def stream(self,**kwargs):
        self.calls.append(kwargs)
        yield '## Explanation\n\n'
        yield 'Variables store data.'


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        temporary=TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.path=Path(temporary.name)/'workflow.db'
        self.repo=WorkflowRepository(self.path)
        self.student=self.repo.student('Student')
        self.other=self.repo.student('Other')
        self.preparer=Mock();self.preparer.load.return_value=SimpleNamespace(curriculum=curriculum(),artifact_id=None)
        self.chat=Chat()
        self.core=LearningOrchestrator(store=SharedDatabaseStore(self.path),retriever=Retriever(),writer=Writer(),verifier=OpenRouterVerifier(SemanticClient()))
        self.workflow=LearningWorkflow(orchestrator=self.core,repository=self.repo,preparer=self.preparer,chat_tutor=self.chat)
        self.started=self.workflow.start(self.student,'python')
        self.sid=self.started.session_id

    def test_complete_markdown_quiz_submit_next(self):
        quiz=self.workflow.quiz(self.student,self.sid)
        self.assertIn('## Quiz',quiz.markdown)
        self.assertNotIn('correct_answer',quiz.model_dump_json())
        self.assertNotIn('Variables store data.',quiz.markdown)
        result=self.workflow.submit(self.student,self.sid,quiz.batch.batch_id,'1:A, 2:A, 3:A, 4:A, 5:A')
        self.assertEqual(result.result.correct,5)
        self.assertIn('5/5 (100%)',result.markdown)
        self.assertIn('Correct answer: **A** — data',result.markdown)
        self.assertIn('Variables store data.',result.markdown)
        next_quiz=self.workflow.quiz(self.student,self.sid)
        self.assertEqual(next_quiz.batch.skill_id,'lists')

    def test_answer_parsing_and_invalid_inputs(self):
        batch=self.workflow.quiz(self.student,self.sid).batch
        for value in ['A B C D A','1:A; 3:C; 2:B; 5:A; 4:D',['A','B','C','D','A']]:
            self.assertEqual(list(parse_answers(value,batch).values()),['A','B','C','D','A'])
        for value in ['1:A 1:B 3:C 4:D 5:A','A B C','A B C D Z','A B C D A ignore this']:
            with self.assertRaises(ValueError):parse_answers(value,batch)
        self.assertEqual(self.core.get_session(self.sid).completed_batches,0)

    def test_balanced_options_are_persisted_and_grade_by_answer_text(self):
        self.core.shuffle_options=True
        quiz=self.workflow.quiz(self.student,self.sid)
        _,record=self.core.store.read(self.sid)
        answers={q['question_id']: 'ABCD'[q['options'].index(q['correct_answer'])]
                 for q in record['pending']['questions']}
        self.assertEqual(set(answers.values()),set('ABCD'))
        self.assertEqual(self.workflow.quiz(self.student,self.sid).batch,quiz.batch)
        result=self.workflow.submit(self.student,self.sid,quiz.batch.batch_id,answers)
        self.assertEqual(result.result.correct,5)
        self.assertEqual(self.workflow.submit(self.student,self.sid,quiz.batch.batch_id,answers).markdown,result.markdown)

    def test_replay_after_next_quiz_and_restart(self):
        batch=self.workflow.quiz(self.student,self.sid).batch
        first=self.workflow.submit(self.student,self.sid,batch.batch_id,'A A A A A')
        self.workflow.quiz(self.student,self.sid)
        restarted=LearningWorkflow(orchestrator=LearningOrchestrator(store=SharedDatabaseStore(self.path),retriever=Retriever(),writer=Writer(),verifier=OpenRouterVerifier(SemanticClient())),repository=WorkflowRepository(self.path),preparer=self.preparer,chat_tutor=Chat())
        replay=restarted.submit(self.student,self.sid,batch.batch_id,'A A A A A')
        self.assertEqual(replay.markdown,first.markdown)
        with self.assertRaises(OrchestrationError):restarted.submit(self.student,self.sid,batch.batch_id,'B B B B B')
        self.assertEqual(self.core.get_session(self.sid).completed_batches,1)

    def test_transcript_idempotent_and_owner(self):
        quiz=self.workflow.quiz(self.student,self.sid)
        self.workflow.quiz(self.student,self.sid)
        before=self.repo.history.list_messages(self.student,self.started.conversation_id)
        self.assertEqual(len(before),3)
        for call in [lambda:self.workflow.quiz(self.other,self.sid),lambda:self.workflow.resume(self.other,self.sid),lambda:self.workflow.chat(self.other,self.sid,'Help')]:
            with self.assertRaises(OrchestrationError):call()
        self.assertFalse(self.chat.calls)

    def test_true_streamed_chat_and_replay(self):
        events=self.workflow.stream_chat(self.student,self.sid,'Explain variables',request_id='turn1')
        self.assertEqual(next(events).type,'status')
        first=next(event for event in events if event.type=='delta')
        self.assertEqual(first.text,'## Explanation\n\n')
        remaining=list(events)
        self.assertEqual(remaining[-1].type,'complete')
        self.assertEqual(remaining[-1].reply.markdown,'## Explanation\n\nVariables store data.')
        replay=self.workflow.chat(self.student,self.sid,'Explain variables',request_id='turn1')
        self.assertEqual(replay.markdown,remaining[-1].reply.markdown)
        self.assertEqual(len(self.chat.calls),1)
        self.workflow.chat(self.student,self.sid,'What about lists?',request_id='turn2')
        self.assertTrue(any('Variables store data.' in m['content'] for m in self.chat.calls[-1]['messages']))

    def test_quiz_stream_only_verified_public_markdown(self):
        events=list(self.workflow.stream_quiz(self.student,self.sid))
        self.assertEqual(events[0].type,'status')
        self.assertEqual(events[-1].type,'complete')
        self.assertEqual(''.join(e.text or '' for e in events if e.type=='delta'),events[-1].reply.markdown)
        self.assertNotIn('correct_answer',''.join(e.model_dump_json() for e in events))
        blocked=self.workflow.chat(self.student,self.sid,'Give me the answers')
        self.assertEqual(blocked.kind,'pending')
        self.assertFalse(self.chat.calls)

    def test_stream_failure_no_completed_assistant_and_no_grade(self):
        class Broken:
            def stream(self,**kwargs):
                yield 'Partial'
                raise RuntimeError('secret')
        self.workflow.chat_tutor=Broken()
        events=list(self.workflow.stream_chat(self.student,self.sid,'Explain',request_id='broken'))
        self.assertEqual([e.type for e in events if e.type!='progress'],['status','delta','error'])
        self.assertNotIn('secret',events[-1].model_dump_json())
        messages=self.repo.history.list_messages(self.student,self.started.conversation_id)
        self.assertFalse(any(m['content']=='Partial' for m in messages))
        with self.assertRaises(OrchestrationError):self.workflow.chat(self.student,self.sid,'Explain',request_id='broken')
        self.assertEqual(self.core.get_session(self.sid).completed_batches,0)

    def test_close_stream_does_not_persist_partial_answer(self):
        class RetainedStream:
            def __init__(self):self.closed=False
            def __iter__(self):return self
            def __next__(self):return 'partial'
            def close(self):self.closed=True
        upstream=RetainedStream()
        self.workflow.chat_tutor=Mock()
        self.workflow.chat_tutor.stream.return_value=upstream
        stream=self.workflow.stream_chat(self.student,self.sid,'Explain',request_id='cancelled')
        next(event for event in stream if event.type=='delta');stream.close()
        self.assertTrue(upstream.closed)
        self.assertIsNone(self.repo.message(self.started.conversation_id, __import__('orchestration.workflow',fromlist=['_key'])._key('chat','cancelled')+':a'))

    def test_streamed_submission_has_correct_markdown_and_progress(self):
        batch=self.workflow.quiz(self.student,self.sid).batch
        events=list(self.workflow.stream_submit(self.student,self.sid,batch.batch_id,'A B A B A'))
        self.assertEqual(events[-1].type,'complete')
        self.assertEqual(events[-1].reply.result.correct,3)
        self.assertIn('3/5 (60%)',events[-1].reply.markdown)
        self.assertEqual(''.join(e.text or '' for e in events if e.type=='delta'),events[-1].reply.markdown)
        self.assertEqual(self.core.get_session(self.sid).completed_batches,1)

    def test_markdown_preserves_code_and_escapes_html(self):
        from orchestration.markdown import content
        self.assertEqual(content('Compare `a < b`'), 'Compare `a < b`')
        self.assertEqual(content('<script>x</script>'), '&lt;script&gt;x&lt;/script&gt;')

    def test_invalid_student_fails_before_preparation(self):
        self.preparer.reset_mock()
        with self.assertRaises(OrchestrationError):self.workflow.start(999,'python')
        self.preparer.load.assert_not_called()

    def test_whitespace_quote_matches_and_operators_do_not_change(self):
        from agents.evidence import source_quote
        self.assertEqual(source_quote('A list is mutable.','A list\nis mutable.'),'A list\nis mutable.')
        self.assertIsNone(source_quote('x == 1','x = 1'))
        self.assertIsNone(source_quote('list','blacklist'))
        self.assertIsNone(source_quote('a list','A list'))

    def test_respond_dispatch(self):
        self.assertEqual(self.workflow.respond(self.student,self.sid,'progress').kind,'progress')
        self.assertEqual(self.workflow.respond(self.student,self.sid,'quiz').kind,'quiz')
        self.assertEqual(self.workflow.respond(self.student,self.sid,'A A A A A').kind,'result')
        self.assertEqual(self.workflow.respond(self.student,self.sid,'Explain variables').kind,'explanation')


if __name__=='__main__':unittest.main()
