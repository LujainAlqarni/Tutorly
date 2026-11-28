# QA reproducibility runbook

Run commands from the repository root. `QA_SUMMARY.md`, saved results and charts
describe the historical pilot before the outline-first curriculum update. Current
CI includes the 12 QA tests as well as the existing agent/workflow suites.
Optional benchmark dependencies remain separate from application requirements.

## Offline and retrieval

```bash
python -m unittest tests.test_qa_evaluation -v
python -m evaluation.qa.run_regression
python -m evaluation.qa.offline_evaluation --output /tmp/tutorly_offline_rerun.json
RAG_PROFILE=baseline python -m evaluation.qa.retrieval_eval --output /tmp/tutorly_baseline_rerun.json
RAG_PROFILE=improved python -m evaluation.qa.retrieval_eval --output /tmp/tutorly_improved_rerun.json
python -m evaluation.qa.compare_profiles /tmp/tutorly_baseline_rerun.json /tmp/tutorly_improved_rerun.json
```

The local pilot used Python 3.13.0 and FAISS 1.10.0 for macOS compatibility. Use the team environment where possible; no dependency file is changed. Verify `reranking` and profile metadata in the saved JSON files. The comparison changes multiple settings together; it is not an isolated ablation.

## Live experiments (optional; may cost money)

The commands below use OpenRouter credentials from the ignored `.env`. Never commit the key. The original runs used `openai/gpt-6-luna` for generation and verification. Outputs may vary. The scripts produce separate `rerun_` artifacts and refuse to overwrite originals. Reviewers should not rerun live calls merely to reproduce the charts.

```bash
python -m evaluation.qa.reproduce_live generate --case python --allow-api
python -m evaluation.qa.reproduce_live verify --case python --allow-api
```

Repeat with `--case python_hard`, `--case ml`, or `--case ml_hard`. ML cases use selected, whitespace-normalized passages of the existing PDF, not the full raw extracted text. Two prior raw-context ML attempts failed quotation validation; the exact rejected evidence was not retained. These scripts reproduce the successful setup rather than the failed attempts. Question quality and difficulty judgments in `question_review.csv` are preliminary AI-assisted annotations and must be reviewed separately; they are not automated by these scripts.

```bash
python -m evaluation.qa.reproduce_live tutor --allow-api
```

This uses saved improved retrieval results, not the graphical UI, and produces `rerun_ragas_dataset.json`. To score in a separate Python environment with `ragas==0.4.4`, `openai` and `python-dotenv` installed:

```bash
python -m evaluation.qa.ragas_scoring --allow-api --input evaluation/qa/rerun_ragas_dataset.json
```

Judge: `openai/gpt-4o-mini`; embedding: `openai/text-embedding-3-small`. Four responses only. The original dataset and scores remain unchanged.

## Charts (no API)

The included PNG charts are rendered from the reported pilot results. To regenerate them directly from the original JSON/CSV files on the team machine, use an environment with matplotlib installed:

```bash
python -m evaluation.qa.plot_results
```

The script expects 20 unique reviewed question IDs. RAGAS scores are shown on a score ×100 scale, not factual accuracy percentages. Source-level retrieval metrics are not semantic chunk-level labels.

## Remaining scope

Independent human review, full frontend end-to-end evaluation, and educational outcomes with real learners remain unverified. Review source excerpts and artifacts for redistribution permissions and secrets before committing. Keep `.env`, virtual environments, personal learner data and caches out of Git.
