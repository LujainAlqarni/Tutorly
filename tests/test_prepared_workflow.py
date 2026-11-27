"""Durable conversation/quiz/progress across restarts and prepared-version refresh."""
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from agents.curriculum_batches import atomic_json
from orchestration.factory import build_workflow
from orchestration.orchestrator import OrchestrationError
from orchestration.preparation import SubjectPreparer
from orchestration.adapters import OpenRouterVerifier
from tests.test_curriculum_batches import DraftAgent
from tests.test_orchestration import Writer, SemanticClient, TEXT
from tests.test_workflow import Chat


class SnapshotRetriever:
    def __init__(self,preparer):self.preparer=preparer;self.calls=[]
    def retrieve_prepared(self,subject,query,artifact_id):
        self.calls.append(artifact_id)
        bundle=self.preparer.artifact(subject,artifact_id)
        return json.loads((bundle.index_dir/'fixture.json').read_text())
    def retrieve(self,*args):raise AssertionError('Must retrieve the pinned version')


class PreparedWorkflowTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.agent=DraftAgent()
        self.loader=Mock(return_value=[dict(text=TEXT,source='book')])
        def build(subject,*,documents,store_dir,force_rebuild):
            store_dir.mkdir(parents=True)
            atomic_json(store_dir/'fixture.json',documents)
        self.index=Mock(side_effect=build)
        self.preparer=self.new_preparer()
        self.workflow=self.new_workflow()
        self.student=self.workflow.register_student('Durable learner')

    def new_preparer(self):
        return SubjectPreparer(curriculum_agent=self.agent,curriculum_dir=self.root/'curricula',
            document_loader=self.loader,index_builder=self.index,subjects=['python'])

    def new_workflow(self):
        prep=self.new_preparer()
        result=build_workflow(database=self.root/'shared.db',preparer=prep,
            retriever=SnapshotRetriever(prep),chat_tutor=Chat(),tutor=None)
        result.orchestrator.writer=Writer()
        result.orchestrator.verifier=OpenRouterVerifier(SemanticClient())
        result.orchestrator.shuffle_options=False
        return result

    def test_start_requires_preparation_without_any_external_work(self):
        with self.assertRaises(OrchestrationError) as error:self.workflow.start(self.student,'python')
        self.assertEqual(error.exception.code,'SUBJECT_NOT_PREPARED')
        self.loader.assert_not_called();self.index.assert_not_called()
        events=list(self.workflow.stream_start(self.student,'python'))
        self.assertEqual(events[-1].error_code,'SUBJECT_NOT_PREPARED')

    def test_same_chat_pending_quiz_answers_and_grade_survive_restarts(self):
        self.workflow.prepare_subject('python')
        started=self.workflow.start(self.student,'python')
        sid=started.session_id
        quiz=self.workflow.quiz(self.student,sid)
        self.loader.side_effect=AssertionError('Runtime must not download')
        self.index.side_effect=AssertionError('Runtime must not rebuild')
        restarted=self.new_workflow()
        self.assertEqual(restarted.resume(self.student,sid).batch,quiz.batch)
        result=restarted.submit(self.student,sid,quiz.batch.batch_id,'A B A B A')
        self.assertEqual(result.result.correct,3)
        explanation=restarted.chat(self.student,sid,'Explain variables',request_id='first-turn')
        count=len(restarted.repository.history.list_messages(self.student,started.conversation_id))
        again=self.new_workflow()
        replay=again.submit(self.student,sid,quiz.batch.batch_id,'A B A B A')
        self.assertEqual(replay.markdown,result.markdown)
        self.assertEqual(again.chat(self.student,sid,'Explain variables',request_id='first-turn').markdown,explanation.markdown)
        self.assertFalse(again.chat_tutor.calls)
        self.assertEqual(len(again.repository.history.list_messages(self.student,started.conversation_id)),count)
        followup=again.chat(self.student,sid,'Explain that again',request_id='second-turn')
        self.assertEqual(followup.conversation_id,started.conversation_id)
        self.assertTrue(any(m['content']==explanation.markdown for m in again.chat_tutor.calls[-1]['messages']))
        self.assertEqual(again.orchestrator.get_session(sid).completed_batches,1)
        _,record=again.orchestrator.store.read(sid)
        self.assertEqual(len(record['progress']['attempts']),5)
        again.quiz(self.student,sid)
        self.assertEqual(self.index.call_count,1)
        self.assertEqual(self.loader.call_count,1)

    def test_session_retrieval_stays_pinned_after_refresh(self):
        self.preparer.prepare('python')
        first=self.workflow.start(self.student,'python')
        old=self.preparer.load('python').artifact_id
        self.loader.return_value=[dict(text=TEXT+' Additional material.',source='book')]
        self.preparer.prepare('python',refresh=True)
        new=self.preparer.load('python').artifact_id
        self.assertNotEqual(old,new)
        restarted=self.new_workflow()
        restarted.quiz(self.student,first.session_id)
        self.assertEqual(restarted.orchestrator.retriever.calls[-1],old)
        second=restarted.start(self.student,'python')
        restarted.quiz(self.student,second.session_id)
        self.assertEqual(restarted.orchestrator.retriever.calls[-1],new)
        # Explicit old curriculum requests are pinned to the old index too.
        pinned=restarted.start(self.student,'python',curriculum_version=1)
        restarted.quiz(self.student,pinned.session_id)
        self.assertEqual(restarted.orchestrator.retriever.calls[-1],old)

    def test_prepared_identity_cannot_be_changed_by_store_update(self):
        self.preparer.prepare('python')
        sid=self.workflow.start(self.student,'python').session_id
        version,data=self.workflow.orchestrator.store.read(sid)
        data['prepared_id']='a'*32
        with self.assertRaises(ValueError):self.workflow.orchestrator.store.cas(sid,version,data)

    def test_separate_process_grades_existing_pending_quiz(self):
        self.preparer.prepare('python')
        sid=self.workflow.start(self.student,'python').session_id
        quiz=self.workflow.quiz(self.student,sid)
        script='''
import json,sys
from pathlib import Path
from unittest.mock import Mock
from orchestration.factory import build_workflow
from orchestration.preparation import SubjectPreparer
from tests.test_prepared_workflow import SnapshotRetriever
from tests.test_workflow import Chat
root=Path(sys.argv[1])
prep=SubjectPreparer(curriculum_dir=root/'curricula',subjects=['python'],
    document_loader=Mock(side_effect=AssertionError('No download')),
    index_builder=Mock(side_effect=AssertionError('No embedding')))
w=build_workflow(database=root/'shared.db',preparer=prep,
    retriever=SnapshotRetriever(prep),chat_tutor=Chat(),tutor=None)
sid=sys.argv[2];student=int(sys.argv[3])
pending=w.resume(student,sid).batch
reply=w.submit(student,sid,pending.batch_id,'A B A B A')
print(json.dumps({'correct':reply.result.correct,'cid':reply.conversation_id}))
'''
        child=subprocess.run([sys.executable,'-c',script,str(self.root),sid,str(self.student)],
                             capture_output=True,text=True,timeout=10)
        self.assertEqual(child.returncode,0,child.stderr)
        self.assertEqual(json.loads(child.stdout)['correct'],3)
        replay=self.workflow.submit(self.student,sid,quiz.batch.batch_id,'A B A B A')
        self.assertEqual(replay.result.correct,3)
        self.assertEqual(len(self.workflow.orchestrator.store.read(sid)[1]['progress']['attempts']),5)


if __name__=='__main__':unittest.main()
