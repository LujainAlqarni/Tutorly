"""Opt-in live integration check: OpenRouter writer/verifier/tutor and shared DB.

Run python -m evaluation.staging_acceptance. Uses local text retrieval, not FAISS.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
from agents.tutor_agent import TutorAgent
from database.history import HistoryRepository
from orchestration.__main__ import demo_curriculum
from orchestration.adapters import LocalChunksRetriever
from orchestration.factory import build_orchestrator


class CapturingTutor(TutorAgent):
    def explain(self, payload):
        self.last = super().explain(payload)
        return self.last


def main():
    root=Path(__file__).resolve().parents[1]
    chunks=[{'text':(root/'data/sources/python/files/python_basics.txt').read_text(), 'source':'python_basics.txt'}]
    with TemporaryDirectory() as directory:
        path=Path(directory)/'staging.db'
        orch=build_orchestrator(database=path,retriever=LocalChunksRetriever(chunks))
        orch.tutor=CapturingTutor(provider=orch.writer.client)
        sid=orch.start_session('staging-check','python',curriculum=demo_curriculum()).session_id
        batch=orch.generate_batch(sid)
        _, private=orch.store.read(sid)
        answers={q['question_id']:next(letter for letter,option in zip('ABCD',q['options']) if option!=q['correct_answer'])
                 for q in private['pending']['questions']}
        result=orch.submit_batch(sid,batch.batch_id,answers)
        assert result.correct==0 and result.tutor_feedback
        assert not orch.tutor.last.used_fallback, orch.tutor.last.fallback_reason
        assert all(item.source=='tutor_llm' for item in orch.tutor.last.items)
        resumed=build_orchestrator(database=path,retriever=LocalChunksRetriever(chunks))
        assert resumed.submit_batch(sid,batch.batch_id,answers)==result
        runs=HistoryRepository(path).list_runs(session_id=sid)
        tutor_runs=[r for r in runs if r['component']=='tutor']
        assert len(tutor_runs)==1 and tutor_runs[0]['status']=='succeeded'
        assert tutor_runs[0]['input_tokens'] is not None
        print('Live staging acceptance passed: generation, verification, updated grading, real tutor explanations, usage history and replay.')


if __name__=='__main__':main()
