"""Reproduce the pilot scoring in a separate RAGAS 0.4.4 environment."""
import argparse
import asyncio
import json
import os
from pathlib import Path
from statistics import mean

async def main(args):
    from dotenv import load_dotenv
    from openai import AsyncOpenAI
    from ragas.llms import llm_factory
    from ragas.embeddings.base import embedding_factory
    from ragas.metrics.collections import Faithfulness, AnswerRelevancy
    load_dotenv(dotenv_path=Path('.env'))
    samples = json.loads(args.input.read_text())
    if not samples: raise ValueError('Empty dataset')
    client = AsyncOpenAI(api_key=os.environ['OPENROUTER_API_KEY'], base_url='https://openrouter.ai/api/v1', timeout=120, max_retries=0)
    llm = llm_factory('openai/gpt-4o-mini', client=client)
    embeddings = embedding_factory('openai', model='openai/text-embedding-3-small', client=client)
    faithfulness = Faithfulness(llm=llm)
    relevancy = AnswerRelevancy(llm=llm, embeddings=embeddings)
    rows = []
    for s in samples:
        print('Evaluating:', s['id'], flush=True)
        f = await faithfulness.ascore(user_input=s['user_input'], response=s['response'], retrieved_contexts=s['retrieved_contexts'])
        r = await relevancy.ascore(user_input=s['user_input'], response=s['response'])
        rows.append({'id': s['id'], 'faithfulness': float(f.value), 'answer_relevancy': float(r.value)})
        print(rows[-1], flush=True)
        result = {'judge_model': 'openai/gpt-4o-mini', 'embedding_model': 'openai/text-embedding-3-small', 'results': rows,
            'summary': {'samples': len(rows), 'mean_faithfulness': mean(x['faithfulness'] for x in rows), 'mean_answer_relevancy': mean(x['answer_relevancy'] for x in rows)}}
        args.output.write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps(result['summary'], indent=2))

if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input', type=Path, default=Path('evaluation/qa/ragas_dataset.json'))
    p.add_argument('--output', type=Path, default=Path('evaluation/qa/rerun_ragas_results.json'))
    p.add_argument('--allow-api', action='store_true')
    args = p.parse_args()
    if not args.allow_api: p.error('Live scoring requires --allow-api; it may incur charges.')
    if args.output.exists(): p.error('Refusing to overwrite existing results.')
    asyncio.run(main(args))
