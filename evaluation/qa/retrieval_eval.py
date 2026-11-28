"""Run real Tutorly retrieval on fixed local sources; no OpenRouter calls."""
import argparse
import json
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from .corpus import load_benchmark, load_corpus
from .metrics import rank_metrics, summarize


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', required=True, type=Path)
    args=p.parse_args()
    from rag import config
    from rag.final_pipeline import build_index, retrieve
    spec=load_benchmark(); docs=load_corpus(spec); rows=[]
    with TemporaryDirectory(prefix='tutorly-eval-') as tmp:
        for subject, documents in docs.items():
            path=Path(tmp)/subject
            index=build_index(subject, documents=documents, store_dir=path)
            retrieve('warmup query', subject, index, top_k=3, store_dir=path)
            for case in (q for q in spec['queries'] if q['subject']==subject):
                start=time.perf_counter()
                results=retrieve(case['query'],subject,index,top_k=3,store_dir=path)
                elapsed=(time.perf_counter()-start)*1000
                ranks=[x['source'] for x in results]
                if any(x.get('subject')!=subject for x in results):
                    raise AssertionError('Cross-subject leakage')
                rows.append({**case,'retrieved':results,'latency_ms':elapsed,
                             'metrics':rank_metrics(ranks,case['relevant'],3)})
    from statistics import mean
    report={'profile':config.RAG_PROFILE,'embedding_model':config.EMBEDDING_MODEL,
            'reranking':config.RERANKING_ENABLED,'chunk_size':config.CHUNK_SIZE,
            'chunk_overlap':config.CHUNK_OVERLAP,'k':3,'query_count':len(rows),
            'scope':spec['description'],'macro':summarize([x['metrics'] for x in rows]),
            'mean_warm_query_ms':mean(x['latency_ms'] for x in rows),
            'by_subject':{s:summarize([x['metrics'] for x in rows if x['subject']==s]) for s in docs},
            'queries':rows}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k!='queries'},indent=2))

if __name__=='__main__': main()
