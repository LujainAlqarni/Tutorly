"""Render charts from saved evaluation outputs; no network or API calls."""
import csv
import json
from pathlib import Path
import argparse


def main(folder, output):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    output.mkdir(parents=True, exist_ok=True)
    def load(name): return json.loads((folder / name).read_text(encoding='utf-8'))
    def save(fig, name):
        fig.tight_layout(); fig.savefig(output / name, dpi=220, bbox_inches='tight'); plt.close(fig)
    baseline, improved = load('baseline_retrieval.json'), load('improved_retrieval.json')
    keys = ['source_precision_at_k', 'source_recall_at_k', 'hit_at_k', 'mrr_at_k']
    x = np.arange(4)
    fig, ax = plt.subplots(figsize=(8.4, 4.5))
    for offset, data, name in [(-.19, baseline, 'Baseline'), (.19, improved, 'Improved')]:
        bars = ax.bar(x+offset, [100*data['macro'][k] for k in keys], .37, label=name)
        ax.bar_label(bars, fmt='%.1f', padding=3, fontsize=9)
    ax.set(xticks=x, xticklabels=['Source precision@3', 'Source recall@3', 'Hit@3', 'MRR@3'], ylim=(0,115), ylabel='Score (%)', title='Retrieval quality | 14 pilot queries')
    ax.legend(loc='upper left', bbox_to_anchor=(0,1.01)); save(fig, 'retrieval_quality.png')
    fig, ax = plt.subplots(figsize=(6.5, 3.7))
    bars = ax.bar(['Baseline', 'Improved'], [baseline['mean_warm_query_ms'], improved['mean_warm_query_ms']]); ax.bar_label(bars, fmt='%.2f ms', padding=3)
    ax.set(ylim=(0, max(b.get_height() for b in bars)*1.25), ylabel='Milliseconds', title='Mean warm retrieval latency | 14 pilot queries'); save(fig,'retrieval_latency.png')
    rows = list(csv.DictReader((folder/'question_review.csv').open(encoding='utf-8', newline='')))
    if len(rows) != 20: raise ValueError(f'Expected 20 reviewed questions, found {len(rows)}')
    if len({r['question_id'] for r in rows}) != len(rows): raise ValueError('Duplicate question IDs')
    decisions = [r['verifier_decision'] for r in rows]
    if any(d not in ('approved','rejected') for d in decisions): raise ValueError('Unexpected verifier decision')
    fig, ax = plt.subplots(figsize=(6.5, 3.8))
    bars = ax.bar(['Approved', 'Rejected'], [decisions.count('approved'), decisions.count('rejected')]); ax.bar_label(bars, padding=3)
    ax.set(ylim=(0,22), ylabel='Questions', title='Verifier decisions | 20 successfully generated questions'); save(fig,'verification.png')
    ragas = load('ragas_results.json')
    fig, ax = plt.subplots(figsize=(7.5, 4.3))
    x = np.arange(len(ragas['results']))
    for offset, key, label in [(-.19,'faithfulness','Faithfulness'),(.19,'answer_relevancy','Answer relevancy')]:
        bars = ax.bar(x+offset,[100*r[key] for r in ragas['results']],.37,label=label); ax.bar_label(bars, fmt='%.1f', padding=3, fontsize=9)
    ax.set(xticks=x, xticklabels=[r['id'] for r in ragas['results']], ylim=(0,115), ylabel='Score (×100)', title='RAGAS | four conversational responses'); ax.legend(loc='upper left', bbox_to_anchor=(0,1.01)); save(fig,'ragas_scores.png')
    print('Saved 4 charts to', output)

if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--folder', type=Path, default=Path('evaluation/qa'))
    p.add_argument('--output', type=Path, default=Path('evaluation/qa/charts'))
    a=p.parse_args(); main(a.folder,a.output)
