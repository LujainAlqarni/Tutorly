"""Offline integration tests of public orchestration and real Part 5 grading."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import Mock, patch
import json
import subprocess
import sys
import unittest

from agents.contracts import Curriculum, ReviewBatch, ReviewItem
from agents.verifier import VerificationAgent
from orchestration import LearningOrchestrator, MemoryStore, SQLiteStore, OrchestrationError
from orchestration.adapters import ExistingAssessment, OpenRouterVerifier, OpenRouterWriter
from agents.question_writer import QuestionBatch

TEXT = 'Variables store data. Lists are ordered and mutable. Tuples are immutable.'


def curriculum():
    return Curriculum.model_validate({'curriculum_id':'python', 'subject':'python', 'version':1, 'topics':[
        {'id':'basics','name':'Basics','sources':[{'source':'book'}], 'skills':[
            {'id':'variables','name':'Variables','objectives':[{'id':'store','text':'Explain variables'}],
             'sources':[{'source':'book'}], 'prerequisites':[]},
            {'id':'lists','name':'Lists','objectives':[{'id':'ordered','text':'Explain lists'}],
             'sources':[{'source':'book'}], 'prerequisites':['variables']}]}]})


class Retriever:
    def __init__(self): self.calls = 0
    def retrieve(self, subject, query):
        self.calls += 1
        return [{'text':TEXT, 'source':'book'}]


class Writer:
    def __init__(self): self.calls = 0
    def generate(self, **kwargs):
        self.calls += 1
        return [{'question':f'Question {self.calls}-{i}?', 'options':['data','loop','network','file'],
                 'correct_answer':'data','explanation':'Variables store data.', 'evidence':'Variables store data.'}
                for i in range(5)]


class SemanticClient:
    def complete(self, **kwargs):
        return ReviewBatch(reviews=[ReviewItem(question_id=q['question_id'], supported=True,
            unambiguous=True, explanation_aligned=True, skill_aligned=True, reason='supported')
            for q in json.loads(kwargs['user'])['questions']])


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.store = MemoryStore()
        self.writer = Writer()
        self.retriever = Retriever()
        self.verifier = OpenRouterVerifier(SemanticClient())
        self.orch = self.make()
        self.sid = self.orch.start_session('student', 'python', curriculum=curriculum()).session_id

    def make(self, **kwargs):
        defaults = dict(store=self.store, writer=self.writer, retriever=self.retriever, verifier=self.verifier)
        defaults.update(kwargs)
        return LearningOrchestrator(**defaults)

    def answers(self, batch, option='A'):
        return {q.question_id:option for q in batch.questions}

    def test_full_loop_real_assessment_and_verifier(self):
        batch = self.orch.generate_batch(self.sid)
        self.assertEqual(batch.skill_id, 'variables')
        result = self.orch.submit_batch(self.sid, batch.batch_id, self.answers(batch))
        self.assertEqual((result.correct, result.accuracy, result.updated_skill_difficulty), (5,1,'medium'))
        self.assertEqual(result.next_skill_id, 'lists')
        self.assertEqual(result.next_difficulty, 'easy')
        next_batch = self.orch.generate_batch(self.sid)
        self.assertEqual((next_batch.skill_id, next_batch.difficulty), ('lists','easy'))

    def test_learner_can_choose_skill_to_practice(self):
        # Adaptive selection would start with 'variables'; the learner picks 'lists' instead.
        chosen = self.orch.generate_batch(self.sid, skill_id='lists')
        self.assertEqual((chosen.skill_id, chosen.difficulty), ('lists', 'easy'))
        self.orch.submit_batch(self.sid, chosen.batch_id, self.answers(chosen))
        # A chosen skill keeps the difficulty the learner reached on it.
        again = self.orch.generate_batch(self.sid, skill_id='lists')
        self.assertEqual((again.skill_id, again.difficulty), ('lists', 'medium'))
        self.orch.submit_batch(self.sid, again.batch_id, self.answers(again))
        # Without a choice, adaptive selection still applies.
        self.assertEqual(self.orch.generate_batch(self.sid).skill_id, 'variables')

    def test_unknown_chosen_skill_is_rejected(self):
        with self.assertRaises(OrchestrationError) as error:
            self.orch.generate_batch(self.sid, skill_id='not_a_skill')
        self.assertEqual(error.exception.code, 'UNKNOWN_SKILL')

    def test_private_answers_never_in_public_views(self):
        batch = self.orch.generate_batch(self.sid)
        for output in [batch.model_dump(), self.orch.get_session(self.sid).model_dump()]:
            serialized = json.dumps(output)
            for forbidden in ['correct_answer','correct_option','explanation','evidence','context','progress','sources']:
                self.assertNotIn('"'+forbidden+'"', serialized)
        # Public object mutation cannot modify private persisted state.
        batch.questions[0].options['A'] = 'changed'
        self.assertEqual(self.orch.get_session(self.sid).pending_batch.questions[0].options['A'], 'data')

    def test_pending_generation_idempotent(self):
        batch = self.orch.generate_batch(self.sid)
        self.assertEqual(self.orch.generate_batch(self.sid), batch)
        self.assertEqual((self.retriever.calls,self.writer.calls), (1,1))

    def test_submission_replay_and_older_batch_after_next_generation(self):
        batch = self.orch.generate_batch(self.sid); answers = self.answers(batch)
        result = self.orch.submit_batch(self.sid, batch.batch_id, answers)
        self.orch.generate_batch(self.sid)
        self.assertEqual(self.orch.submit_batch(self.sid,batch.batch_id,answers), result)
        self.assertEqual(self.orch.get_session(self.sid).completed_batches,1)
        with self.assertRaises(OrchestrationError) as error:
            self.orch.submit_batch(self.sid,batch.batch_id,self.answers(batch,'B'))
        self.assertEqual(error.exception.code,'REPLAY_CONFLICT')

    def test_invalid_submissions_atomic(self):
        batch = self.orch.generate_batch(self.sid); original = self.store.read(self.sid)
        cases = [('wrong',self.answers(batch)), ([],self.answers(batch)), (batch.batch_id,{}),
                 (batch.batch_id,self.answers(batch,'Z')), (batch.batch_id,{str(i):'A' for i in range(5)}),
                 (batch.batch_id,list(self.answers(batch).items()))]
        for bid, answers in cases:
            with self.subTest(bid=bid):
                with self.assertRaises(OrchestrationError): self.orch.submit_batch(self.sid,bid,answers)
                self.assertEqual(self.store.read(self.sid),original)

    def test_metadata_and_curriculum_fail_early(self):
        for kwargs in [dict(question_type='TRUE_FALSE'), dict(subject='other')]:
            arguments = dict(student_id='s',subject='python',curriculum=curriculum());arguments.update(kwargs)
            with self.assertRaises(OrchestrationError): self.orch.start_session(**arguments)

    def test_stage_errors_do_not_advance_progress(self):
        for stage in ['retriever','writer','verifier']:
            with self.subTest(stage=stage):
                adapter = Mock()
                getattr(adapter, {'retriever':'retrieve','writer':'generate','verifier':'verify'}[stage]).side_effect = RuntimeError('secret')
                original = self.store.read(self.sid)
                orch = self.make(**{stage:adapter})
                with self.assertRaises(OrchestrationError) as error: orch.generate_batch(self.sid)
                self.assertNotIn('secret',str(error.exception))
                self.assertEqual(self.store.read(self.sid),original)

    def test_failed_generation_can_be_retried(self):
        failing = self.make(writer=Mock(generate=Mock(side_effect=RuntimeError())))
        with self.assertRaises(OrchestrationError): failing.generate_batch(self.sid)
        self.assertEqual(len(self.orch.generate_batch(self.sid).questions),5)

    def test_rejected_replacements_keep_approved_and_retrieve_once(self):
        wrapped = self.verifier
        calls = []
        class Partial:
            def verify(inner, questions, **kwargs):
                result = wrapped.verify(questions,**kwargs)
                if not calls:
                    result.decisions[0].status = 'rejected'
                calls.append(1)
                return result
        batch = self.make(verifier=Partial()).generate_batch(self.sid)
        self.assertEqual(len(batch.questions),5)
        self.assertEqual((len(calls),self.retriever.calls), (2,1))

    def test_budget_rejected_and_duplicate_decisions(self):
        for mode in ['rejected','duplicate','foreign']:
            wrapped = self.verifier
            class Broken:
                def verify(inner, questions, **kwargs):
                    result = wrapped.verify(questions,**kwargs)
                    if mode=='rejected':
                        for d in result.decisions:d.status='rejected'
                    elif mode=='duplicate':result.decisions=[result.decisions[0]]*len(result.decisions)
                    else:result.decisions[0].question_id='foreign'
                    return result
            with self.subTest(mode=mode):
                before = self.store.read(self.sid)
                with self.assertRaises(OrchestrationError): self.make(verifier=Broken()).generate_batch(self.sid)
                self.assertEqual(self.store.read(self.sid),before)

    def test_duplicates_across_attempts_cannot_fill_batch(self):
        class Repeater(Writer):
            def generate(inner,**kwargs):
                inner.calls=0
                return super().generate(**kwargs)[:1]
        with self.assertRaises(OrchestrationError): self.make(writer=Repeater()).generate_batch(self.sid)

    def test_invalid_generated_data_even_if_verifier_approves(self):
        for changes in [dict(correct_answer='absent'),dict(options=['same']*4),dict(evidence='invented')]:
            class Invalid(Writer):
                def generate(inner,**kwargs):return [{**q,**changes} for q in super().generate(**kwargs)]
            with self.assertRaises(OrchestrationError):self.make(writer=Invalid()).generate_batch(self.sid)

    def test_tutor_fallback_and_no_repeated_calls(self):
        tutor = Mock(); tutor.feedback.side_effect=RuntimeError('upstream')
        orch=self.make(tutor=tutor); batch=orch.generate_batch(self.sid)
        result=orch.submit_batch(self.sid,batch.batch_id,self.answers(batch))
        self.assertTrue(result.feedback[0].explanation)
        self.assertEqual(orch.submit_batch(self.sid,batch.batch_id,self.answers(batch)),result)
        self.assertEqual(tutor.feedback.call_count,1)

    def test_successful_tutor_feedback_persisted(self):
        tutor=Mock();tutor.feedback.return_value='Practice lists next.'
        orch=self.make(tutor=tutor);batch=orch.generate_batch(self.sid)
        result=orch.submit_batch(self.sid,batch.batch_id,self.answers(batch))
        self.assertEqual(result.tutor_feedback,'Practice lists next.')
        self.assertEqual(orch.submit_batch(self.sid,batch.batch_id,self.answers(batch)),result)

    def test_grade_save_failure_does_not_grade_twice(self):
        batch=self.orch.generate_batch(self.sid); original=self.store.read(self.sid)
        with patch.object(self.store,'cas',side_effect=OSError('disk')):
            with self.assertRaises(OrchestrationError):self.orch.submit_batch(self.sid,batch.batch_id,self.answers(batch))
        self.assertEqual(self.store.read(self.sid),original)
        self.orch.submit_batch(self.sid,batch.batch_id,self.answers(batch))
        self.assertEqual(len(self.store.read(self.sid)[1]['progress']['attempts']),5)

    def test_sqlite_resume_and_snapshot(self):
        with TemporaryDirectory() as directory:
            database=Path(directory)/'nested'/'sessions.sqlite3'
            first=self.make(store=SQLiteStore(database))
            c=curriculum();sid=first.start_session('s','python',curriculum=c).session_id
            c.version=9
            batch=first.generate_batch(sid)
            second=self.make(store=SQLiteStore(database))
            self.assertEqual(second.get_session(sid).curriculum_version,1)
            self.assertEqual(second.generate_batch(sid),batch)
            result=second.submit_batch(sid,batch.batch_id,self.answers(batch))
            third=self.make(store=SQLiteStore(database))
            self.assertEqual(third.submit_batch(sid,batch.batch_id,self.answers(batch)),result)

    def test_concurrent_sqlite_submissions_grade_once(self):
        with TemporaryDirectory() as directory:
            path=Path(directory)/'sessions.sqlite3'
            first=self.make(store=SQLiteStore(path));sid=first.start_session('s','python',curriculum=curriculum()).session_id
            batch=first.generate_batch(sid);second=self.make(store=SQLiteStore(path))
            barrier=Barrier(2)
            def submit(orch):
                barrier.wait()
                return orch.submit_batch(sid,batch.batch_id,self.answers(batch))
            with ThreadPoolExecutor(2) as pool:
                results=list(pool.map(submit,[first,second]))
            self.assertEqual(results[0],results[1])
            self.assertEqual(len(first.store.read(sid)[1]['progress']['attempts']),5)

    def test_concurrent_generation_publishes_one_batch(self):
        barrier=Barrier(2)
        class ConcurrentRetriever(Retriever):
            def retrieve(inner,*args):
                barrier.wait()
                return super().retrieve(*args)
        with TemporaryDirectory() as directory:
            path=Path(directory)/'sessions.sqlite3'
            first=self.make(store=SQLiteStore(path),retriever=ConcurrentRetriever())
            sid=first.start_session('s','python',curriculum=curriculum()).session_id
            second=self.make(store=SQLiteStore(path),retriever=ConcurrentRetriever())
            with ThreadPoolExecutor(2) as pool:
                results=list(pool.map(lambda o:o.generate_batch(sid),[first,second]))
            self.assertEqual(results[0],results[1])

    def test_openrouter_writer_passes_context_without_retrieval(self):
        client=Mock();client.complete.return_value=QuestionBatch.model_validate({'questions':Writer().generate()})
        writer=OpenRouterWriter(client)
        writer.generate(subject='python',skill='Variables',objective='Explain variables',difficulty='easy',context=TEXT,excluded_prompts=['prior'])
        self.assertIn('prior',client.complete.call_args.kwargs['user'])
        self.assertEqual(client.complete.call_count,1)

    def test_heavy_dependencies_not_imported(self):
        code="import sys; import orchestration; assert 'google.genai' not in sys.modules; assert 'rag.final_pipeline' not in sys.modules; assert 'sentence_transformers' not in sys.modules"
        subprocess.run([sys.executable,'-c',code],check=True,capture_output=True)


if __name__=='__main__':unittest.main()
