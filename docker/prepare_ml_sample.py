"""Explicitly prepare ML 1 from half the configured ML sources (model API calls)."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

from agents.curriculum_batches import atomic_json
from orchestration.preparation import SubjectPreparer
from rag.loader import load_web_page

ROOT = Path(__file__).resolve().parents[1]
SUBJECT = 'ml_1'


def sample_selection():
    sources = ROOT / 'data/sources/machine_learning'
    urls = json.loads((sources / 'urls.json').read_text())
    files = sorted(p for p in (sources / 'files').rglob('*') if p.suffix.lower() in ('.pdf', '.txt'))
    # Overview plus foundational lessons 1–6; keep the source collection unchanged.
    selected = urls[:7]
    return dict(subject=SUBJECT, display_name='ML 1',
                selection_basis='source_count', total_source_count=len(urls) + len(files),
                selected_source_count=len(selected), selected_urls=selected,
                omitted_urls=urls[7:], omitted_files=[p.name for p in files])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--allow-api', action='store_true', required=True)
    args = parser.parse_args()
    selection = sample_selection()
    preparer = SubjectPreparer(subjects=[SUBJECT],
        curriculum_policy=dict(target_skills=35, max_skills=60, max_topics=12,
            scope='Foundational practical machine learning: pandas data analysis, visualization, decision trees, nearest neighbors, linear regression, bias and variance, bagging, feature engineering and feature selection. Consolidate specialist examples into broader assessable abilities.'))
    snapshot = preparer.artifacts / SUBJECT / 'selected_sources.json'
    if snapshot.exists():
        documents = json.loads(snapshot.read_text())
    else:
        with ThreadPoolExecutor(max_workers=7) as pool:
            documents = list(pool.map(load_web_page, selection['selected_urls']))
        atomic_json(snapshot, documents)
    print(json.dumps(dict(selection=selection, source_characters=sum(len(d['text']) for d in documents))), flush=True)
    preparer.document_loader = lambda subject: documents
    result = preparer.prepare(SUBJECT)
    atomic_json(preparer.artifacts / SUBJECT / 'sample_selection.json', selection)
    print(json.dumps(dict(state='ready', subject=SUBJECT, version=result.version,
        topics=len(result.topics), skills=sum(len(t.skills) for t in result.topics))), flush=True)


if __name__ == '__main__':
    main()
