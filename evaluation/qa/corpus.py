import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BENCHMARK = Path(__file__).with_name('benchmark.json')


def load_benchmark():
    return json.loads(BENCHMARK.read_text(encoding='utf-8'))


def load_corpus(spec):
    from pypdf import PdfReader
    paragraphs = re.split(r'\n\s*\n', (ROOT/spec['python_file']).read_text(encoding='utf-8').strip())
    reader = PdfReader(ROOT/spec['ml_file'])
    def document(unit, text):
        if not text.strip():
            raise ValueError(f'Empty source unit: {unit}')
        return {'source':unit,'source_id':unit,'text':text}
    docs = {'python':[document(f'python:p{i}', p) for i,p in enumerate(paragraphs,1)],
            'machine_learning':[document(f'ml:p{i}',reader.pages[i-1].extract_text() or '') for i in spec['ml_pages']]}
    for case in spec['queries']:
        available = {d['source_id'] for d in docs[case['subject']]}
        if not set(case['relevant']) <= available:
            raise ValueError(f'Unknown gold unit in {case["id"]}')
    return docs
