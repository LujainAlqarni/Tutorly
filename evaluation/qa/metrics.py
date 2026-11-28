"""Binary relevance at source-unit level. Duplicate units cannot earn extra credit."""
from statistics import mean


def rank_metrics(ranked, relevant, k=3):
    if k < 1 or not relevant:
        raise ValueError('Positive k and at least one gold source unit required')
    relevant = set(relevant)
    seen = set()
    hits = []
    for rank, unit in enumerate(ranked[:k], 1):
        if unit in relevant and unit not in seen:
            hits.append(rank)
        seen.add(unit)
    return {'source_precision_at_k': len(hits)/k,
            'source_recall_at_k': len(hits)/len(relevant),
            'hit_at_k': int(bool(hits)),
            'mrr_at_k': 1/hits[0] if hits else 0.0}


def summarize(rows):
    if not rows:
        raise ValueError('No evaluated queries')
    return {key: mean(row[key] for row in rows) for key in rows[0]}
