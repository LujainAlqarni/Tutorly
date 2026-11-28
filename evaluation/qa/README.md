# Tutorly QA add-on (staging/integration)

Copy the contents of this ZIP into the project root, preserving directories. Only new files are included. Create a separate branch from staging/integration before committing. Do not copy the old main-branch QA package.

## Offline (no API key)
From the project root, in the existing virtual environment:

```bash
python -m pip install -r requirements-agents.txt
python -m unittest tests.test_qa_evaluation -v
python -m evaluation.qa.offline_evaluation --output evaluation/qa/offline_evaluation_results.json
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
Use `question_review.csv` to review actual generated questions and evidence: ideally sample at least 10 per subject, include all difficulty levels where possible, and have a reviewer other than the generator decide correctness, single-answer validity, relevance, grounding and clarity (1 pass / 0 fail). Record the verifier decision independently. Report each metric over reviewed questions only. Do not mark missing cases as passes. This is a rubric, not completed results; RAGAS has not been run.

`QA_SUMMARY.md` and `WBS.md` are the report-ready starting points. The live retrieval evaluator was not executed in the supplied environment due to missing native/model dependencies. Review provisional labels before using the pilot as a formal benchmark.
