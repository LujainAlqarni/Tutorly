# Ready-to-use sample subjects

`python_1` appears as **Python 1** in the app. It includes a previously prepared
six-source Python tutorial demo with 33 topics, 70 skills, source text, and its
persisted BGE search index. It is a sample, not the full production Python course.

`ml_1` appears as **ML 1**. It is prepared from seven of the fourteen
configured machine-learning sources: the course overview and lessons 1–6.
The 50% figure is by source count, not pages, characters, or skill count.
Topics include pandas, visualization, trees/kNN, linear models, bagging, and
feature engineering/selection. The full ML source collection is unchanged.
It contains 9 topics, 38 skills, and 86 learning objectives. Its snapshot includes
the source text, curriculum quality report, and search index. `sample_selection.json` records the included and omitted sources.

The default `SubjectPreparer` installs these samples on first launch into the normal writable
prepared-subject directory, including a fresh Docker volume. No preparation API
calls, source fetching, or indexing are required. Installation never replaces an
existing subject or unfinished preparation job.

Quiz generation and tutoring still use the configured model provider. A fresh
machine may download embedding/reranker model weights on its first search.
Learner sessions and API keys are not part of this bundle.

The Python snapshot uses the original validated schema-1 acceptance curriculum. It does
not claim the newer outline-first quality review. Integrity checks apply to the
curriculum and every persisted index file when loaded.

ML 1 is newly prepared with the outline-first pipeline and its publication
quality checks. To run initial preparation in a clean working volume with model API calls, run
`docker compose run --rm --no-deps app python -m docker.prepare_ml_sample --allow-api`.
Normal project startup only installs the bundled artifact and does not run this command.
