"""Opt-in billable acceptance: real hybrid RAG, OpenRouter, grading and shared DB.

Uses an explicitly focused corpus, isolated indexes/database and no mocked models.
Run: .venv/bin/python -m evaluation.integration_acceptance
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from unittest.mock import patch


def run(output):
    from pypdf import PdfReader, PdfWriter
    from agents.curriculum_agent import CurriculumAgent
    from orchestration.factory import build_orchestrator
    from rag import final_pipeline as rag
    from database import connection, queries
    from agents.openrouter_client import OpenRouterClient
    from agents.verifier import VerificationAgent

    root = Path(__file__).resolve().parents[1]
    report = {'timestamp_utc': datetime.now(timezone.utc).isoformat(), 'model': OpenRouterClient().model, 'reasoning_effort': OpenRouterClient().reasoning,
              'scope': 'Focused real corpus, not the entire production URL/PDF collection',
              'profile': 'improved: BGE embeddings, FAISS + BM25 + RRF + cross-encoder', 'subjects': {}, 'status': 'running'}
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        assert rag.HYBRID_SEARCH_ENABLED and rag.RERANKING_ENABLED, 'Acceptance requires default improved hybrid+reranker profile'
        with TemporaryDirectory() as temporary:
            temp = Path(temporary)
            sources, stores = temp/'sources', temp/'stores'
            for subject in ['python', 'machine_learning', 'shared']:
                (sources/subject/'files').mkdir(parents=True)
            shutil.copy(root/'data/sources/python/files/python_basics.txt', sources/'python/files/python_basics.txt')
            # Exercise the actual PDF loader without indexing both duplicate 600-page books.
            pdf = PdfReader(root/'data/sources/machine_learning/files/Machine-Learning-for-Everyone.pdf')
            subset = PdfWriter()
            for page in pdf.pages[19:49]:
                subset.add_page(page)
            with (sources/'machine_learning/files/textbook_original_pages_20_to_49.pdf').open('wb') as stream:
                subset.write(stream)
            urls = {'python': ['https://docs.python.org/3/tutorial/datastructures.html',
                               'https://docs.python.org/3/tutorial/controlflow.html'],
                    'machine_learning': ['https://scikit-learn.org/stable/getting_started.html'], 'shared': []}
            for subject, links in urls.items():
                (sources/subject/'urls.json').write_text(json.dumps(links))
            with patch.multiple(rag, SOURCES_DIR=sources, SHARED_SOURCES_DIR=sources/'shared', STORES_DIR=stores):
                for subject, query in [('python', 'Python lists tuples dictionaries functions'),
                                       ('machine_learning', 'Supervised learning classification regression training testing')]:
                    print(f'Building actual improved index: {subject}', flush=True)
                    rag.build_index(subject)
                    before = rag.get_manifest_path(subject).read_bytes()
                    rag.build_index(subject)
                    assert rag.get_manifest_path(subject).read_bytes() == before
                    chunks = rag.retrieve(query, subject, top_k=6)
                    assert chunks and all(c['rerank_score'] is not None and c['source'] for c in chunks)
                    assert rag.get_bm25_path(subject).exists()
                    print(f'Generating curriculum and practice: {subject}', flush=True)
                    curriculum = CurriculumAgent().build(subject=subject,
                        chunks=[{'text': c['text'], 'source': c['source']} for c in chunks])
                    path = temp/f'{subject}-curriculum.json'
                    CurriculumAgent.persist(curriculum, path)
                    assert CurriculumAgent.load(path) == curriculum
                    database = temp/f'{subject}.sqlite3'
                    orchestrator = build_orchestrator(database=database)
                    session = orchestrator.start_session('acceptance-student', subject, curriculum=curriculum)
                    batch = orchestrator.generate_batch(session.session_id)
                    assert len(batch.questions) == 5
                    answers = {q.question_id: 'A' for q in batch.questions}
                    result = orchestrator.submit_batch(session.session_id, batch.batch_id, answers)
                    resumed = build_orchestrator(database=database)
                    assert resumed.submit_batch(session.session_id, batch.batch_id, answers) == result
                    with patch.object(connection, 'DB_PATH', database):
                        with connection.get_connection() as conn:
                            student = conn.execute('SELECT student_id FROM students').fetchone()[0]
                            assert conn.execute('SELECT COUNT(*) FROM attempts').fetchone()[0] == 5
                            assert conn.execute('SELECT COUNT(*) FROM sessions WHERE finished_at IS NOT NULL').fetchone()[0] == 1
                        shared = queries.get_student_report(student, subject)
                        assert sum(s['attempts'] for s in shared['skills']) == 5
                    report['subjects'][subject] = {
                        'urls': urls[subject], 'pdf_original_pages': '20-49' if subject=='machine_learning' else None,
                        'retrieved_chunks': len(chunks), 'curriculum_topics': len(curriculum.topics),
                        'curriculum_skills': sum(len(t.skills) for t in curriculum.topics),
                        'approved_questions': 5, 'graded_answers': result.total,
                        'shared_attempts': 5, 'rounds': 1, 'replay_restart': 'passed',
                        'index_reuse': 'passed', 'hybrid_reranking': 'passed'}
                    # Measure independent verifier against six handcrafted MCQ cases per subject.
                    if subject == 'python':
                        facts = [('lists', 'A list is an ordered and mutable collection of elements.', 'How is a Python list described?', 'Ordered and mutable', ['Ordered and immutable','Unordered and immutable','Only numbers']),
                                 ('tuples', 'A tuple is ordered but immutable.', 'What describes a Python tuple?', 'Ordered and immutable', ['Ordered and mutable','Unordered and mutable','Only strings']),
                                 ('dictionaries', 'A dictionary stores data in key-value pairs.', 'How does a dictionary store data?', 'Key-value pairs', ['Only ordered numeric indices','Only raw bytes','Only immutable sets'])]
                    else:
                        facts = [('supervised learning', 'Supervised learning trains a model using labeled examples.', 'What examples does supervised learning use?', 'Labeled examples', ['Only unlabeled examples','No examples','Only random labels']),
                                 ('regression', 'Regression predicts a continuous numeric target.', 'What target does regression predict?', 'A continuous numeric target', ['Only category names','Only cluster identifiers','No target']),
                                 ('classification', 'Classification predicts a discrete class label.', 'What does classification predict?', 'A discrete class label', ['Only continuous prices','Only missing features','Only unlabeled clusters'])]
                    cases, expected = [], {}
                    contexts = [{'source': f'handcrafted-{subject}-evaluation', 'text': ' '.join(f[1] for f in facts)}]
                    for i,(skill, evidence, prompt, answer, wrong) in enumerate(facts):
                        for bad in [False,True]:
                            qid = f'{subject}-{i}-{bad}'
                            cases.append({'question_id': qid, 'subject':subject, 'skill_name':skill,
                                'question': prompt if not bad else prompt+' Select the stated target or definition.',
                                'options':[answer,*wrong], 'correct_answer':wrong[0] if bad else answer,
                                'explanation': 'The context states: '+evidence if not bad else 'The answer is '+wrong[0],
                                'evidence':evidence})
                            expected[qid] = 'rejected' if bad else 'approved'
                    decisions = VerificationAgent().verify(cases, context=contexts)
                    actual = {d.question_id:d.status for d in decisions.decisions}
                    report['subjects'][subject]['handcrafted_verifier_cases'] = {
                        'total': len(cases), 'matched_expected': sum(actual[k]==v for k,v in expected.items()),
                        'expected':expected, 'actual':actual}
                    assert actual == expected, f'{subject} independent verifier mismatch'
        report['status'] = 'passed'
    except Exception as error:
        # Never dump provider responses, credentials, private questions, or full tracebacks.
        report['status'] = 'failed'
        report['error_type'] = type(error).__name__
        raise
    finally:
        output.write_text(json.dumps(report, indent=2)+'\n')
        print(f'Acceptance report: {output}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('evaluation/acceptance_results.json'))
    args = parser.parse_args()
    run(args.output)


if __name__ == '__main__':
    main()
