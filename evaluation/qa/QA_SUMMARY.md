# Tutorly - Testing and Evaluation

**Historical pilot snapshot:** the measurements and test counts below predate
the outline-first curriculum update (`f5965ec`). They are retained as the QA
author's original evidence, not current staging test totals. Integration reruns
the current CI selection and the 12 QA tests; it does not rerun billable/model
benchmarks or independently validate the pilot's semantic labels.

**Integration verification (28 Nov 2026):** the current CI module selection,
including the 12 QA tests, passed all 339 tests in the project's Python 3.12
environment. A separate offline evaluator rerun passed 96/96 adaptation cases
and 16/16 grading cases; these cases are already exercised within the unit tests
and are not additional unittest totals. The source audit reproduced the URL and
identical-PDF findings below. Original JSON/CSV results and charts were preserved.

## 1. Automated Testing

- Existing regression suite: 298/298 passed.
- Local execution time: 3.596 seconds.
- Additional unit tests: 12/12 passed.
- Additional test execution time: 0.003 seconds.
- No failures were reported.

## 2. Assessment and Adaptation

| Evaluation | Passed | Total |
|---|---:|---:|
| Deterministic grading | 16 | 16 |
| Difficulty adaptation | 96 | 96 |

Adaptation was evaluated across all 32 binary
answer patterns at three starting difficulty levels.
The evaluation follows the trailing-streak
interpretation of the documented adaptation policy.

These cases are covered by the additional unit tests
and should not be counted as separate unittest totals.

## 3. Data Quality

- Configured URLs: 135
- Unique URLs: 115
- Duplicate Python URL entries: 20
- Two ML PDF files have identical SHA-256 hashes.

Content-based deduplication is recommended.
The effect of duplicates on retrieval was not measured.

## 4. RAG Retrieval Evaluation

A fixed local corpus and 14 benchmark queries
(6 Python and 8 Machine Learning) were used.

| Metric | Baseline | Improved |
|---|---:|---:|
| Source Precision@3 | 0.4048 | 0.4048 |
| Source Recall@3 | 0.9762 | 0.9762 |
| Hit Rate@3 | 1.0000 | 1.0000 |
| MRR@3 | 0.9643 | 1.0000 |
| Mean warm query latency (ms) | 8.118 | 299.862 |

The improved profile achieved better first-result
ranking, while precision and recall remained unchanged.
Retrieval latency increased approximately 37 times.

The relevance labels are provisional source-unit
labels, not independently reviewed chunk-level labels.

## 5. Question Generation and Verification

| Subject and difficulty | Generated | Approved | Rejected |
|---|---:|---:|---:|
| Python - Easy | 5 | 4 | 1 |
| Python - Hard | 5 | 5 | 0 |
| ML - Medium | 5 | 5 | 0 |
| ML - Hard | 5 | 5 | 0 |
| Total | 20 | 19 | 1 |

Question approval rate: 95%.

The verifier correctly rejected an ambiguous Python
question containing two potentially valid answers.

Two ML generation attempts failed evidence validation.
A subsequent attempt using cleaned and selected
source passages succeeded.

The experiment suggests that input text quality
may influence generation reliability, but does not
establish a single root cause.

## 6. Difficulty Alignment

| Subject | Hard-aligned | Total |
|---|---:|---:|
| Python | 0 | 5 |
| Machine Learning | 2 | 5 |
| Overall | 2 | 10 |

Estimated hard difficulty alignment: 20%.

Several questions required basic knowledge despite
being labeled hard. Question diversity was also limited.

These findings are based on preliminary AI-assisted
review, not independent human or learner evaluation.

## 7. RAGAS Evaluation

Four actual conversational tutor responses were
evaluated using RAGAS 0.4.4.

Judge model: openai/gpt-4o-mini
Embedding model: openai/text-embedding-3-small

| Sample | Faithfulness | Answer Relevancy |
|---|---:|---:|
| PY03 | 0.7500 | 0.2987 |
| PY04 | 1.0000 | 0.7977 |
| ML02 | 1.0000 | 0.6806 |
| ML05 | 1.0000 | 0.9141 |
| Mean | 0.9375 | 0.6728 |

The pilot results indicate strong source grounding
and opportunities to improve answer relevancy.

## 8. Recommendations

1. Introduce content-hash source deduplication.
2. Improve PDF text preprocessing and evidence extraction.
3. Evaluate question difficulty using an explicit rubric.
4. Increase question and scenario diversity.
5. Investigate retrieval quality-latency trade-offs.
6. Improve conversational answer relevancy.
7. Expand evaluation with independent human reviewers.

## 9. Environment and Limitations

- Local Python version: 3.13.0.
- FAISS version: 1.10.0 for macOS compatibility.
- RAGAS version: 0.4.4 in a separate environment.
- Generation model: openai/gpt-6-luna via OpenRouter.
- Evaluation used limited pilot samples.
- Question review was AI-assisted.
- Question generation was tested with supplied contexts.
- Full frontend end-to-end testing remains unverified.
- Real learner outcomes have not been measured.
- Results are not guarantees of production performance.

The QA work adds evaluation files and tests without
requiring changes to existing team implementation files.
