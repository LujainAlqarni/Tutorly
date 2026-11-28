"""Opt-in live evaluation using existing Tutorly agents. Run from repository root."""
import argparse
import json
from pathlib import Path
import re

FOLDER = Path('evaluation/qa')
ML_SKILL = 'Supervised and Unsupervised Learning'
PY_SKILL = 'Python fundamentals'
CASES = {
    'python': ('python', PY_SKILL, 'Understand basic Python concepts and data types', 'easy'),
    'python_hard': ('python', PY_SKILL, 'Analyze practical Python scenarios and apply multiple programming concepts', 'hard'),
    'ml': ('machine_learning', ML_SKILL, 'Distinguish supervised and unsupervised learning and apply them to practical scenarios', 'medium'),
    'ml_hard': ('machine_learning', ML_SKILL, 'Analyze complex learning scenarios, compare approaches, and evaluate methodological limitations', 'hard'),
}

def write(name, data):
    path = FOLDER / name
    if path.exists():
        raise SystemExit(f'Refusing to overwrite evidence: {path}')
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding='utf-8')
    print('Saved:', path)

def context_ml():
    from pypdf import PdfReader
    reader = PdfReader('data/sources/machine_learning/files/AnIntroductiontoStatisticalLearning.pdf')
    def clean(text):
        return re.sub(r'\s+', ' ', re.sub(r'(?<=\w)-\s*\n\s*(?=\w)', '', text)).strip()
    def excerpt(text, start, end):
        i = text.index(start)
        return text[i:text.index(end, i)+len(end)]
    p37, p38 = (clean(reader.pages[i].extract_text()) for i in (36, 37))
    return '\n\n'.join([excerpt(p37, 'We wish to fit a model', '(inference).'),
        excerpt(p37, 'It is not possible to fit', 'to predict.'),
        excerpt(p38, 'For example, in a market segmentation study', 'such as spending habits.')])

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode', choices=['generate', 'verify', 'tutor'])
    p.add_argument('--case', choices=CASES)
    p.add_argument('--allow-api', action='store_true', help='Required: live requests may incur charges.')
    args = p.parse_args()
    if not args.allow_api:
        p.error('Live calls require --allow-api')
    if args.mode != 'tutor' and not args.case:
        p.error('--case required for generate/verify')
    from agents.openrouter_client import OpenRouterClient
    from dotenv import load_dotenv
    load_dotenv(dotenv_path=Path('.env'))
    client = OpenRouterClient(timeout=120, retries=0)
    if args.mode == 'tutor':
        from agents.conversation_tutor import ConversationTutor
        name = 'rerun_ragas_dataset.json'
        if (FOLDER / name).exists():
            raise SystemExit(f'Refusing to overwrite {name}')
        selected = {'PY03', 'PY04', 'ML02', 'ML05'}
        data = json.loads((FOLDER / 'improved_retrieval.json').read_text())
        tutor = ConversationTutor(client=client)
        rows = []
        for case in data['queries']:
            if case['id'] not in selected: continue
            print('Generating:', case['id'], flush=True)
            answer = ''.join(tutor.stream(subject=case['subject'], message=case['query'], messages=[], context=case['retrieved']))
            rows.append({'id': case['id'], 'subject': case['subject'], 'user_input': case['query'],
                'response': answer, 'retrieved_contexts': [c['text'] for c in case['retrieved']]})
        write(name, rows)
        return
    from orchestration.adapters import OpenRouterWriter, OpenRouterVerifier
    subject, skill, objective, difficulty = CASES[args.case]
    meta = dict(subject=subject, skill=skill, objective=objective, difficulty=difficulty)
    gen_name = f'rerun_generated_questions_{args.case}.json'
    if args.mode == 'generate':
        if (FOLDER / gen_name).exists(): raise SystemExit(f'Refusing to overwrite {gen_name}')
        context = (Path('data/sources/python/files/python_basics.txt').read_text(encoding='utf-8') if subject == 'python' else context_ml())
        questions = OpenRouterWriter(client=client).generate(**meta, context=context, excluded_prompts=[])
        write(gen_name, {'context': context, 'questions': questions})
    else:
        name = f'rerun_verification_{args.case}.json'
        if (FOLDER / name).exists(): raise SystemExit(f'Refusing to overwrite {name}')
        data = json.loads((FOLDER / gen_name).read_text())
        result = OpenRouterVerifier(client=client).verify(data['questions'], **meta, context=data['context'])
        write(name, result.model_dump())

if __name__ == '__main__': main()
