"""Cross-branch tests: real tutor, updated assessment, orchestration and history."""
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from agents.tutor_agent import TutorAgent, TutorLLMOutput
from database.history import HistoryRepository
from database.shared_store import SharedDatabaseStore
from orchestration import LearningOrchestrator, OrchestrationError
from orchestration.adapters import OpenRouterVerifier
from orchestration.factory import build_orchestrator
from orchestration.tracing import ExecutionHistory
from tests.test_orchestration import Writer, Retriever, SemanticClient, curriculum


class TutorProvider:
    def __init__(self, fail=False):self.calls=0;self.fail=fail
    def complete(self, *, system, user, schema):
        self.calls+=1
        if self.fail:raise RuntimeError('unavailable')
        data=json.loads(re.search(r'<data>\s*(.*?)\s*</data>',user,re.S).group(1))
        return TutorLLMOutput(mistakes=[{'question_id':q['question_id'],
            'explanation': 'The correct answer is '+q['correct']['option']+': '+q['correct']['text']+'.',
            'tip':'Review the supporting evidence.'} for q in data['mistakes']],encouragement='Keep practicing.')


class StagingIntegrationTests(unittest.TestCase):
    def test_single_canonical_assessment_implementation(self):
        import assessment.assessment as compatible
        import part5_assessment_adaptation.assessment as canonical
        self.assertIs(compatible.complete_batch,canonical.complete_batch)
        self.assertIs(compatible.Question,canonical.Question)

    def test_factory_default_tutor_and_explicit_disable(self):
        with TemporaryDirectory() as directory:
            default=build_orchestrator(database=Path(directory)/'default.db',retriever=Retriever())
            self.assertIsInstance(default.tutor,TutorAgent)
            self.assertIs(default.tutor._provider,default.writer.client)
            disabled=build_orchestrator(database=Path(directory)/'disabled.db',retriever=Retriever(),tutor=None)
            self.assertIsNone(disabled.tutor)

    def test_merged_tutor_receives_real_assessment_and_replay(self):
        with TemporaryDirectory() as directory:
            path=Path(directory)/'merged.db'
            provider=TutorProvider()
            repo=HistoryRepository(path)
            orch=LearningOrchestrator(store=SharedDatabaseStore(path),retriever=Retriever(),writer=Writer(),
                verifier=OpenRouterVerifier(SemanticClient()),tutor=TutorAgent(provider),history=ExecutionHistory(repo))
            session=orch.start_session('student','python',curriculum=curriculum())
            batch=orch.generate_batch(session.session_id)
            answers={q.question_id:'B' for q in batch.questions}
            result=orch.submit_batch(session.session_id,batch.batch_id,answers)
            self.assertEqual(result.correct,0)
            self.assertIn('The correct answer is A',result.tutor_feedback)
            self.assertEqual(provider.calls,1)
            self.assertEqual(orch.submit_batch(session.session_id,batch.batch_id,answers),result)
            self.assertEqual(provider.calls,1)
            self.assertEqual([r['status'] for r in repo.list_runs(session_id=session.session_id) if r['component']=='tutor'],['succeeded'])

    def test_tutor_failure_uses_verified_explanations(self):
        with TemporaryDirectory() as directory:
            path=Path(directory)/'fallback.db'
            provider=TutorProvider(fail=True)
            orch=LearningOrchestrator(store=SharedDatabaseStore(path),retriever=Retriever(),writer=Writer(),
                verifier=OpenRouterVerifier(SemanticClient()),tutor=TutorAgent(provider))
            sid=orch.start_session('student','python',curriculum=curriculum()).session_id
            batch=orch.generate_batch(sid)
            result=orch.submit_batch(sid,batch.batch_id,{q.question_id:'B' for q in batch.questions})
            self.assertEqual(result.correct,0)
            self.assertIn('Variables store data.',result.tutor_feedback)

    def test_equivalent_options_rejected_before_publication(self):
        class EquivalentWriter(Writer):
            def generate(self,**kwargs):
                return [dict(q,options=['1','1.0','1/1','4'],correct_answer='1') for q in super().generate(**kwargs)]
        with TemporaryDirectory() as directory:
            orch=LearningOrchestrator(store=SharedDatabaseStore(Path(directory)/'eq.db'),retriever=Retriever(),
                writer=EquivalentWriter(),verifier=OpenRouterVerifier(SemanticClient()))
            sid=orch.start_session('student','python',curriculum=curriculum()).session_id
            with self.assertRaises(OrchestrationError):orch.generate_batch(sid)
            self.assertIsNone(orch.get_session(sid).pending_batch)


if __name__=='__main__':unittest.main()
