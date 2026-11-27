"""Run an offline demo or explicit billable OpenRouter acceptance check."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from agents.contracts import Curriculum
from .adapters import LocalChunksRetriever
from .factory import build_orchestrator
from .orchestrator import LearningOrchestrator
from .store import MemoryStore


def demo_curriculum():
    return Curriculum.model_validate({
        'curriculum_id': 'python-basics', 'subject': 'python', 'version': 1,
        'topics': [{'id': 'foundations', 'name': 'Python foundations',
            'sources': [{'source': 'python_basics.txt'}],
            'skills': [{'id': 'basics', 'name': 'Python basics',
                'objectives': [{'id': 'describe', 'text': 'Describe variables, functions and built-in Python collections'}],
                'sources': [{'source': 'python_basics.txt'}], 'prerequisites': []}]}]})


class DemoWriter:
    def generate(self, **kwargs):
        return [{'question': f'Practice {i+1}: what does a variable store?',
            'options': ['Data values', 'Only loops', 'Only files', 'Nothing'],
            'correct_answer': 'Data values', 'explanation': 'Variables store data values.',
            'evidence': 'Variables are used to store data values.'} for i in range(5)]


class DemoVerifier:
    """Hardcoded adapter for the offline demo ONLY; it does not validate content."""
    def verify(self, questions, **kwargs):
        return {'decisions': [{'question_id': q['question_id'], 'status': 'approved', 'reasons': []} for q in questions]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['demo', 'live-smoke'])
    args = parser.parse_args()
    source = Path(__file__).resolve().parents[1] / 'data/sources/python/files/python_basics.txt'
    chunks = [{'text': source.read_text(encoding='utf-8'), 'source': 'python_basics.txt'}]
    with TemporaryDirectory() as directory:
        if args.mode == 'demo':
            orchestrator = LearningOrchestrator(store=MemoryStore(), retriever=LocalChunksRetriever(chunks),
                                                writer=DemoWriter(), verifier=DemoVerifier())
            print('Offline fixture demo: writer and verifier are hardcoded; no AI calls.')
        else:
            orchestrator = build_orchestrator(database=Path(directory)/'sessions.sqlite3', retriever=LocalChunksRetriever(chunks))
            print('Live OpenRouter generation + verification; local source fixture, not vector retrieval.')
        session = orchestrator.start_session('demo-student', 'python', curriculum=demo_curriculum())
        batch = orchestrator.generate_batch(session.session_id)
        print(f'Prepared {len(batch.questions)} approved questions at {batch.difficulty} difficulty.')
        answers = {q.question_id: 'A' for q in batch.questions}
        result = orchestrator.submit_batch(session.session_id, batch.batch_id, answers)
        assert result.total == 5
        assert orchestrator.submit_batch(session.session_id, batch.batch_id, answers) == result
        assert orchestrator.get_session(session.session_id).completed_batches == 1
        if args.mode == 'live-smoke':
            resumed = build_orchestrator(database=Path(directory)/'sessions.sqlite3', retriever=LocalChunksRetriever(chunks))
            assert resumed.submit_batch(session.session_id, batch.batch_id, answers) == result
        print(f'Graded {result.correct}/{result.total}; next difficulty {result.next_difficulty}; replay and persistence checks passed.')


if __name__ == '__main__':
    main()
