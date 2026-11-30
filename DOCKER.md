# Run Tutorly with Docker

The existing Streamlit frontend and Python backend run together in `app`.
`memory-worker` runs the existing durable memory processor in a second container.
There are no new backend routes or changes to application behavior. Preparation
continues to use the existing CLI; a preparation page is not part of this change.

## First run

Install Docker with Compose v2, Git, Make, and Python 3 on the host. Python on the
host only exports the frontend; all application dependencies run inside Docker.
From a normal Git clone of this repository:

```bash
make init
# Add GEMINI_API_KEY or OPENROUTER_API_KEY to .env.
make up
```

Open <http://localhost:8501>. Gemini wins when its key is nonblank; otherwise
OpenRouter is used, as described in `MODEL_PROVIDERS.md`. Secrets are injected
at runtime and excluded from the build context/image. Restart both containers
after changing provider settings with `make down` then `make up`.

On first startup the frontend shows unprepared subjects. In another terminal:

```bash
make prepare SUBJECT=python
make status SUBJECT=python
# Optional explicit refresh after changing sources:
make prepare SUBJECT=python ARGS='--refresh'
```

Refresh the browser after preparation finishes, then select the subject and start
learning. Starting/restarting the containers does not prepare subjects or rebuild
indexes. Preparation is billable and can take time for large source collections.
Repeating the same interrupted preparation command resumes saved checkpoints.
`make status` reads them without contacting the model provider.

To choose a different host port:

```bash
TUTORLY_PORT=8502 make up
```

## Daily commands

```bash
make ps         # Service state and published port
make logs       # Follow app and memory-worker logs
make test       # Existing offline regression tests, inside the image
make doctor     # Check storage, frontend identity, and native imports
make restart    # Restart services, preserving data
make down       # Stop/remove containers, preserving data
make up         # Rebuild changed layers and start both services
make shell      # Shell in a one-off container with the same runtime volumes
```

Use `make build` before `make test` or `make prepare` on a fresh clone if you
have not run `make up`. `make help` lists all targets. `COMPOSE='docker compose
-p tutorly-demo'` selects an isolated deployment with its own volumes.

`make smoke` is an explicit, billable preparation test against a tiny generated
Python corpus named `container_smoke`. It uses real curriculum model calls and
real local indexing, preserves normal Python/ML subjects, and leaves the smoke
subject available in the frontend for manual end-to-end verification. It does
not establish that the full production source collection has been prepared.

## Frontend packaging

`main` currently has an empty `app.py`; the frontend is maintained on
`feature/streamlit-frontend`. `make frontend` exports its unchanged `app.py` and
theme from the exact commit in `docker/frontend.ref` into ignored
`.docker/frontend/`. The image overlays those files onto the current backend.
It does not check out, merge, rewrite, or modify either application's source.

The Docker build uses that generated context, so use `make build` rather than
running `docker build` first. If the pinned commit is missing (for example a
single-branch or shallow clone), fetch it first:

```bash
git fetch origin feature/streamlit-frontend
make build
```

To package a newer frontend intentionally, update `docker/frontend.ref` to its
full commit SHA and rebuild. Existing containers keep their image until recreated.
Source files under `data/sources/` are packaged in the image; after changing them,
rebuild and explicitly refresh affected subjects. Production learner data, host
virtual environments, outputs and secrets are excluded from the image.

## Persistence and runtime

Compose manages five named volumes for each deployment:

| Volume | Container path | Contents |
| --- | --- | --- |
| runtime | `/var/lib/tutorly` | SQLite database, chat history, grades, memory jobs |
| prepared | `/app/data/prepared_subjects` | Versioned published sources/indexes, checkpoints |
| curricula | `/app/data/curricula` | Exported curriculum JSON |
| indexes | `/app/data/rag_stores` | Legacy standalone RAG stores |
| models | `/home/tutorly/.cache/huggingface` | Downloaded embedding/reranking models |

Both services use the same database path and volumes. These volumes survive
`make down`, image rebuilds and container recreation. Existing host learner data
is not imported automatically: the container starts with a separate database.
Keep backups of the volumes before moving deployments. Do not use
`docker compose down -v` unless you intend to delete the deployment's data.

The app runs as a non-root user with a Streamlit health check and listens on
`0.0.0.0:8501` inside Docker, published on localhost only. Compose starts the
memory worker after the app becomes healthy. The worker's health check verifies
access to the shared memory-job schema. Worker jobs retain the existing
lease/retry behavior and recover after restarts. A healthy web process means
the frontend is reachable; it does not prove provider credentials are valid or
that subjects are prepared. The first real retrieval may download models into
the persistent cache. Outbound access to the configured model provider and source
sites is still required. Docker standardizes the environment; it does not remove
provider limits, source failures or application-level bugs.

## Verification performed

Verified on 30 November 2026 using Docker Desktop with Linux ARM64 containers:

- `make up` builds the image and waits until both services are healthy.
- `make doctor` passes: UID 10001, writable shared volumes, unchanged frontend,
  CPU-only PyTorch, FAISS and Streamlit imports, no baked `.env` or Git history.
- `make test` passes all 352 existing offline regression tests inside Docker.
- `make smoke` performs real model-backed preparation and local indexing of one
  small source, publishing a course with 3 skills. A separate container with
  networking disabled reloads that artifact successfully.
- Browser verification covers login, starting a prepared session, a verified
  five-question quiz, rejecting empty submissions, grading four correct answers
  as 4/5 (80%), live progress, streamed tutor follow-up, and generating the next
  quiz. The separate worker consumes the queued memory jobs.
- After `make down` followed by `make up`, an exact-state comparison confirms
  the pending batch, session record, attempts and messages are unchanged. Index
  checksums/timestamps and cached-model directories are unchanged. SQLite
  integrity and foreign-key checks pass. The browser reopens the same pending
  quiz with the previous score and chat history, without exceptions.

The live test used the existing OpenRouter configuration. Gemini is covered by
the offline regression suite but was not called live without a configured key.
The full production Python/ML source collections and Linux AMD64 execution were
not rerun as part of this verification. This is container/environment validation,
not a claim that all generated educational content is correct.
