# Tutorly QA and evaluation tools

These tools are integrated with `staging/integration`. The evaluation branch was
rebased onto the outline-first curriculum update (`f5965ec`). The 12 QA unit tests
are included in `.github/workflows/agent-tests.yml`; the runner below reads that
module list so it also includes curriculum, context-memory and streaming tests.

Saved JSON/CSV results, charts and captured test logs are historical pilot evidence
from before the outline-first curriculum optimization. They do not evaluate the
new curriculum flow or establish current production quality. See `QA_SUMMARY.md`
for pilot findings and `RUNBOOK.md` for reproduction commands. Preserve original
results and use a separate output path when rerunning evaluations.

## Offline (no API key)
From the project root, in the existing virtual environment:

```bash
python -m pip install -r requirements-agents.txt
python -m unittest tests.test_qa_evaluation -v
python -m evaluation.qa.offline_evaluation --output /tmp/tutorly_offline_rerun.json
```

For existing tests, run the command in `.github/workflows/agent-tests.yml` or use:

```bash
python -m evaluation.qa.run_regression
```

## Real retrieval comparison (no LLM API key)
Install project dependencies with `python -m pip install -r requirements.txt` (the team's working environment is preferable; CI uses Python 3.12). The first run may download public embedding/reranking models. On macOS/Linux, run each profile in its own process:

```bash
RAG_PROFILE=baseline python -m evaluation.qa.retrieval_eval --output evaluation/qa/baseline_retrieval.json
RAG_PROFILE=improved RAG_ENABLE_RERANKER=true python -m evaluation.qa.retrieval_eval --output evaluation/qa/improved_retrieval.json
python -m evaluation.qa.compare_profiles evaluation/qa/baseline_retrieval.json evaluation/qa/improved_retrieval.json
```

Both use the same fixed input corpus and 14 provisional query labels. Temporary indexes are used; production indexes are untouched. Profile comparison measures combined changes (embedding, chunking, hybrid retrieval and reranking), not an isolated reranker ablation. Output stores ranks, retrieved texts, per-query scores and latency. Source Precision@3 is unique relevant source units within first three chunks divided by three; Recall@3 divides by number of labeled units; MRR@3 uses first relevant rank; Hit@3 indicates any relevant result. These metrics are source-level approximations. Human review of retrieved chunks is required for semantic chunk precision.

## Question quality
`question_review.csv` contains preliminary AI-assisted annotations for the saved
pilot questions. Independent human review remains outstanding. For a new review,
sample at least 10 questions per subject and include all difficulty levels where
possible. A reviewer other than the generator should judge correctness,
single-answer validity, relevance, grounding and clarity (1 pass / 0 fail). Record
the verifier decision independently and report metrics over reviewed questions
only; missing cases are not passes.

The branch includes completed pilot retrieval comparisons and RAGAS scores for
four conversational responses. Those historical runs used the environment
documented in `RUNBOOK.md`; they were not rerun during this integration. Optional
RAGAS/OpenAI dependencies belong in the separate evaluation environment described
there and are not required by the application or offline CI suite. Review the
provisional labels before using this pilot as a formal benchmark. `WBS.md` is a
proposed work breakdown, not an approved schedule.
