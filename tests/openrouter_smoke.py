"""Opt-in live acceptance check (billable): python -m tests.openrouter_smoke."""
from pathlib import Path
import tempfile

from agents.curriculum_agent import CurriculumAgent
from agents.verifier import VerificationAgent


def main():
    source = Path(__file__).resolve().parents[1] / 'data/sources/python/files/python_basics.txt'
    text = source.read_text(encoding='utf-8')
    chunks = [{'text': text, 'source': 'python_basics.txt'}]
    agent = CurriculumAgent()
    curriculum = agent.build(subject='python', chunks=chunks)
    assert curriculum.topics
    assert agent.ordered_skills(curriculum)
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / 'python-v1.json'
        agent.persist(curriculum, path)
        assert agent.load(path) == curriculum
    supported = {
        'question_id': 'supported', 'subject': 'python', 'skill_name': 'lists',
        'difficulty': 'easy', 'question_type': 'MCQ',
        'question': 'Which statement describes a Python list?',
        'options': ['Ordered and mutable', 'Ordered and immutable', 'Unordered and immutable', 'Only stores integers'],
        'correct_answer': 'Ordered and mutable',
        'explanation': 'The source describes lists as ordered and mutable.',
        'evidence': 'A list is an ordered and mutable collection of elements.',
    }
    unsupported = {
        **supported, 'question_id': 'unsupported',
        'question': 'Which statement correctly describes list mutability?',
        'correct_answer': 'Ordered and immutable',
        'explanation': 'Lists are immutable.',
    }
    true_false = {
        'question_id': 'true_false', 'subject': 'python', 'skill_name': 'tuples',
        'difficulty': 'easy', 'question_type': 'TRUE_FALSE',
        'question': 'A Python tuple is ordered but immutable.',
        'options': ['True', 'False'], 'correct_answer': 'True',
        'explanation': 'The source explicitly states tuples are ordered but immutable.',
        'evidence': 'A tuple is ordered but immutable.',
    }
    result = VerificationAgent().verify([supported, unsupported, true_false], context=chunks, subject='python')
    statuses = {d.question_id: d.status for d in result.decisions}
    assert statuses == {'supported': 'approved', 'unsupported': 'rejected', 'true_false': 'approved'}, statuses
    assert all(d.sources for d in result.decisions)
    print('Live checks passed: source-grounded curriculum, persistence roundtrip, MCQ approval, unsupported answer rejection, True/False approval.')


if __name__ == '__main__':
    main()
