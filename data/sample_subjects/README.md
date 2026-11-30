# Ready-to-use sample subjects

`python_1` appears as **Python 1** in the app. It includes a previously prepared
six-source Python tutorial demo with 33 topics, 70 skills, source text, and its
persisted BGE search index. It is a sample, not the full production Python course.

The default `SubjectPreparer` installs it on first launch into the normal writable
prepared-subject directory, including a fresh Docker volume. No preparation API
calls, source fetching, or indexing are required. Installation never replaces an
existing subject or unfinished preparation job.

Quiz generation and tutoring still use the configured model provider. A fresh
machine may download embedding/reranker model weights on its first search.
Learner sessions and API keys are not part of this bundle.

The snapshot uses the original validated schema-1 acceptance curriculum. It does
not claim the newer outline-first quality review. Integrity checks apply to the
curriculum and every persisted index file when loaded.
