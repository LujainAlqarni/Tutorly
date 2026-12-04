# Tutorly – Adaptive AI Learning Agent

Tutorly is an adaptive learning app. Students sign in, pick a course, take short
verified quizzes, get feedback on every answer, and ask a tutor follow-up
questions grounded in the course sources. The next quiz adapts to how they did.

## Quick start

The recommended way to run Tutorly is Docker Compose (Docker Desktop on Windows/macOS):

```bash
cp .env.example .env        # Windows PowerShell: Copy-Item .env.example .env
# Add GEMINI_API_KEY or OPENROUTER_API_KEY to .env
python docker/export_frontend.py
docker compose build app
docker compose up -d --wait
```

Open <http://localhost:8501>, create an account, choose **Python 1** or **ML 1** and
click **Start learning**. Both courses are bundled and ready, so no preparation or
API cost is needed to start. With Make installed, `make init` and `make up` do the
same. See [Docker guide](DOCKER.md) for daily commands, volumes and tests.

## What students can do

- **Sign in with a password.** Accounts are stored in SQLite with salted
  PBKDF2-SHA256 hashes. Learners created before passwords existed set one on their
  first sign-in and keep all their sessions and progress.
- **Study a ready course.** **Python 1** (33 topics, 70 skills) and **ML 1**
  (9 topics, 38 skills) are bundled under `data/sample_subjects/` and installed
  automatically on first launch.
- **Take verified quizzes.** Each quiz has five multiple-choice questions written
  from retrieved course sources and checked by an independent verifier. Answers are
  clickable, and the answer key stays hidden until submission.
- **Choose what to practice.** By default Tutorly picks the next skill and
  difficulty adaptively. Students can also pick any skill from the **Practice**
  menu; a chosen skill keeps the difficulty they have reached on it.
- **See results and feedback.** Scores, correct answers and explanations, plus
  tutor feedback on mistakes.
- **Ask the tutor.** A streamed, source-grounded chat that uses the conversation
  history. Asking for practice in chat ("quiz me", "another practice round") opens
  the real, graded quiz instead of a text quiz.
- **Track progress and resume.** A sidebar skill map shows practiced skills and
  accuracy. Sessions are saved and can be reopened later.
- **Prepare new subjects.** The sidebar's **Prepare subjects** panel (or the CLI)
  builds a course from the sources in `data/sources/`. This uses the model provider
  and can take a long time for large source collections.

## Guides

| Topic | Guide |
|---|---|
| Running with Docker | [DOCKER.md](DOCKER.md) |
| Production deployment (EC2) | [ops/production/README.md](ops/production/README.md) |
| Model providers (Gemini / OpenRouter) | [MODEL_PROVIDERS.md](MODEL_PROVIDERS.md) |
| Preparing subjects and resuming | [SUBJECT_PREPARATION.md](SUBJECT_PREPARATION.md) |
| Bundled courses | [data/sample_subjects/README.md](data/sample_subjects/README.md) |
| Curriculum planning | [CURRICULUM_PLANNING.md](CURRICULUM_PLANNING.md) |
| Orchestrator and session state | [ORCHESTRATOR.md](ORCHESTRATOR.md) |
| Local workflow and streaming | [LOCAL_WORKFLOW.md](LOCAL_WORKFLOW.md), [STREAMING_PROGRESS.md](STREAMING_PROGRESS.md) |
| Chat context and memory | [CONTEXT_MEMORY.md](CONTEXT_MEMORY.md) |
| Curriculum and verification agents | [CURRICULUM_VERIFICATION.md](CURRICULUM_VERIFICATION.md) |
| Database history | [database/HISTORY.md](database/HISTORY.md) |

## 1. Project Overview

**Tutorly** is an Adaptive AI Learning Agent designed to provide personalized learning experiences based on each student's knowledge level, performance, and learning progress.

The system evaluates students, identifies knowledge gaps, generates targeted questions, verifies generated content, and adapts subsequent learning activities based on student performance.

Instead of providing the same learning experience to every student, Tutorly adjusts the learning path according to individual needs.

## 2. Project Objectives

- Assess students' current knowledge and understanding.
- Identify knowledge gaps and areas that need improvement.
- Retrieve relevant educational content from curated learning sources.
- Generate questions based on the retrieved content.
- Verify generated questions and answers for accuracy.
- Provide explanations and feedback based on student responses.
- Track learning progress and adapt the next learning activities.

## 3. System Architecture

Tutorly consists of several specialized agents and supporting components that work together to deliver an adaptive learning experience. All model-backed agents share one provider selection: Gemini when `GEMINI_API_KEY` is set, otherwise OpenRouter.

### Main Components

| Component | Responsibility | Technology |
|---|---|---|
| Curriculum Agent | Organizes educational content and creates a structured skill map. | Python, configured LLM |
| RAG System | Retrieves relevant information from educational sources using dense, sparse, and re-ranked retrieval. | LlamaIndex, FAISS, BM25, Sentence Transformers |
| Question Generation Agent | Generates questions, options, correct answers, and explanations using retrieved context. | Python, configured LLM, Pydantic |
| Verification Agent | Independently verifies generated questions, answers, and supporting evidence. | Python, configured LLM |
| Tutor Agent | Explains incorrect answers and provides personalized feedback. | Python, configured LLM |
| Conversational Tutor | Answers follow-up questions with retrieved sources and chat memory. | Python, configured LLM (streaming) |
| Assessment Engine | Evaluates student responses and updates learning progress. | Python |
| Adaptation Logic | Determines the next skill and difficulty based on student performance. | Python |
| Orchestrator | Connects the agents into persistent learning sessions. | Python, SQLite |
| Frontend | Student interface for sign-in, quizzes, results, chat and progress. | Streamlit |

**Supporting Components:**
- Database: SQLite stores accounts, sessions, assessments, answers, chat history, memory and learning progress.
- Memory worker: summarizes long conversations in the background.
- Evaluation: measures the quality of generated questions and retrieval results.

## 4. Development Progress

The project is divided into the following development phases.

### Phase 1 – Knowledge Base and RAG System

**Status: Implemented**

The RAG (Retrieval-Augmented Generation) system provides educational context to Tutorly's agents by retrieving relevant information from curated learning sources. It maintains a separate knowledge index for each subject and automatically discovers subject folders inside `data/sources/`.

**Implemented functionality:**
- Automatic discovery of subject folders inside `data/sources/` (the `shared` folder is handled separately).
- Loading educational content from web URLs listed in `urls.json`.
- Loading local PDF and TXT files.
- Extracting web content using Trafilatura.
- Extracting PDF text using PyPDF.
- Splitting documents into chunks using LlamaIndex `SentenceSplitter`.
- Generating embeddings locally using Hugging Face Sentence Transformers.
- Dense retrieval using FAISS.
- Sparse keyword retrieval using BM25.
- Combining dense and sparse retrieval rankings using Reciprocal Rank Fusion (RRF).
- Re-ranking retrieved candidates using a local Cross-Encoder model (optional through configuration).
- Returning the top relevant chunks with source metadata.
- Maintaining separate indexes for each subject.
- Including shared educational sources in each subject's knowledge base.
- Persisting FAISS and BM25 index data locally.
- Tracking source content and indexing configuration with SHA256 manifests.
- Reusing saved indexes when no source or indexing-configuration changes are detected.
- Rebuilding the affected subject index when its sources or index configuration change, keeping FAISS and BM25 synchronized.

**RAG Architecture:**

1. Load and extract subject-specific and shared sources.
2. Split documents into overlapping text chunks.
3. Generate local embeddings for the chunks.
4. Retrieve candidates using FAISS dense search and BM25 keyword search.
5. Merge the ranked results using RRF when hybrid search is enabled.
6. Optionally re-rank candidates using a Cross-Encoder.
7. Return the top results with their source metadata.

**Technologies:**

| Technology | Purpose |
|---|---|
| LlamaIndex | Document processing, chunking, indexing, and retrieval |
| Hugging Face Sentence Transformers | Local embedding and Cross-Encoder models |
| BAAI/bge-small-en-v1.5 | Improved English embedding model |
| sentence-transformers/all-MiniLM-L6-v2 | Baseline embedding model |
| FAISS (CPU) | Dense vector retrieval |
| rank-bm25 | Sparse keyword retrieval |
| cross-encoder/ms-marco-MiniLM-L-6-v2 | Local candidate re-ranking |
| Trafilatura | Web content extraction |
| PyPDF | PDF text extraction |
| Python | Pipeline implementation |

**RAG Configuration:**

The configuration supports two profiles. The default profile is `improved`.

| Parameter | Baseline Profile | Improved Profile (Default) |
|---|---|---|
| Embedding Model | `sentence-transformers/all-MiniLM-L6-v2` | `BAAI/bge-small-en-v1.5` |
| Chunk Size | 128 | 400 |
| Chunk Overlap | 25 | 60 |
| Hybrid Search (FAISS + BM25) | Disabled | Enabled |
| Cross-Encoder Re-ranking | Disabled | Enabled by default; can be disabled |
| Final Top-K | 3 | 3 |

The Cross-Encoder runs locally on CPU. The number of dense and BM25 retrieval candidates can also be configured through environment variables.

**Knowledge Base Organization:**

Each subject has its own source directory and persisted index. Shared sources are included when building each subject's knowledge base; they are not treated as a separate subject index.

Example:

```text
data/
├── sources/
│   ├── python/
│   │   ├── files/
│   │   └── urls.json
│   ├── machine_learning/
│   │   ├── files/
│   │   └── urls.json
│   ├── deep_learning/
│   │   ├── files/
│   │   └── urls.json
│   └── shared/
│       ├── files/
│       └── urls.json
│
└── rag_stores/
    ├── python/
    ├── machine_learning/
    └── deep_learning/
```

The `sources` directory contains the original educational materials. The `rag_stores` directory contains locally generated index files and manifests; it is not intended to be committed to Git.

**Adding a New Subject:**

1. Create a new subject folder inside `data/sources/`.
2. Add a `files/` folder for PDF or TXT files.
3. Add a `urls.json` file containing a JSON list of source URLs (use `[]` if there are no URLs).
4. Run the automatic indexing command. The new subject folder is discovered automatically; no subject list needs to be edited manually.

**Indexing and Updates:**

Run the following command from the project root:

```bash
python -m tests.test_final_rag
```

The script discovers all subject folders and checks each subject index:
- If an index exists and neither its sources nor indexing configuration have changed, the saved index is reused.
- If a source is added, modified, or deleted, the affected subject index is rebuilt so that FAISS and BM25 remain synchronized.
- If the embedding or chunking/index configuration changes, the subject index must be rebuilt.
- Changes to shared sources are included when the subject indexes are checked and updated.

The indexing command prepares or updates the knowledge indexes; it does not prompt for a retrieval query. Retrieval is invoked separately by components such as the Question Generation Agent or dedicated retrieval tests.

### Phase 2 – Curriculum Agent

**Status: Implemented and integrated into subject preparation**

`agents/curriculum_agent.py` uses the configured model provider to draft structured topics, skills,
learning objectives, and prerequisite relationships from caller-supplied source
chunks. It validates requested metadata, source references, unique IDs and acyclic
prerequisites, and supports atomic versioned JSON persistence and loading.

Curricula are AI-generated drafts for review. IDs remain stable within saved
versions. Large subjects are prepared in checkpointed, parallel batches with an
outline-first course plan (see [Curriculum planning](CURRICULUM_PLANNING.md)). See [Curriculum and verification integration](CURRICULUM_VERIFICATION.md)
for setup, limits, contracts and runnable examples.

### Phase 3 – Question Generation Agent

**Status: Implemented**

The Question Generation Agent generates educational assessment questions using learning objectives and relevant context retrieved from the RAG system.

**Implemented functionality:**
- Retrieves relevant educational context from the existing RAG pipeline.
- Generates structured questions using the configured model provider (Gemini or OpenRouter).
- Supports Multiple Choice Questions (MCQ) and True/False questions.
- Supports Easy, Medium, and Hard difficulty levels.
- Generates between 1 and 5 questions per batch (default: 5).
- Provides four options for MCQs and two options for True/False questions.
- Provides a correct answer and an explanation for each question.
- Includes supporting evidence quotations from the retrieved context.
- Validates the generated question structure, answer options, and evidence quotations.
- Supports configurable question language.

**Question Generation Workflow:**

1. Receive the subject, skill, learning objective, difficulty, and question type.
2. Retrieve relevant context from RAG if context has not already been provided.
3. Build the generation prompt using the requested parameters and retrieved context.
4. Send the prompt to the configured model provider.
5. Parse the structured response using Pydantic.
6. Validate the generated questions and evidence.
7. Return the validated question batch.

**Technologies:**

| Technology | Purpose |
|---|---|
| Python | Agent implementation |
| Shared model client | Gemini or OpenRouter (see [MODEL_PROVIDERS.md](MODEL_PROVIDERS.md)) |
| Pydantic | Structured output validation |
| python-dotenv | Local environment configuration |
| Existing RAG Pipeline | Educational context retrieval |

**Configuration:**

The agent uses the shared provider selection from your local `.env` file (see
[Environment variables](#8-environment-variables-and-api-keys)). The old `LLM_PROVIDER`
setting no longer has any effect.

Never commit the `.env` file or personal API keys to GitHub. Use `.env.example` as the configuration template.

**Running the Integration Test:**

```bash
python -m tests.test_question_writer
```

The current test retrieves Python learning content about Lists and Tuples and attempts to generate five Easy MCQs in English.

**Validation Notes:**

Evidence validation checks whether each generated quotation appears as a contiguous sequence in the retrieved context after text normalization. This confirms quotation matching, but does not independently establish the factual correctness of the generated question or answer.

### Phase 4 – Verification Agent

**Status: Implemented and integrated**

`agents/verifier.py` accepts the existing question writer's structured output,
checks each question's structure and exact evidence against supplied source chunks,
and requires an independent semantic review by the configured model before approval. Results
include per-question approval/rejection/error decisions, reasons and matching
source references. Provider failures and malformed reviews cannot approve questions.

MCQ and True/False verification are supported. The orchestrator connects approved
five-question MCQ batches to assessment. See
[Curriculum and verification integration](CURRICULUM_VERIFICATION.md) for contracts,
limitations, offline regression tests and the opt-in live acceptance check.

### Phase 5 – Assessment Engine

**Status: Implemented and integrated**

The original assessment branch implementation is restored under `assessment/`.
The orchestrator grades approved five-question MCQ batches deterministically,
records observed skill accuracy, and updates difficulty using the original policy.
The shared database receives questions, practice rounds, answer attempts and report
progress in the same transaction as private session state. No True/False grading
is claimed by this integrated MCQ policy.

### Phase 6 – Tutor Agent

**Status: Implemented and integrated**

The Part 6 agent provides independent explanations of incorrect answers and
rule-based performance summaries without changing grading. It uses the shared
model client and falls back to verified explanations on provider/output failures. See [Tutor Agent](agents/TUTOR_AGENT.md) and
[staging integration](STAGING.md).

### Phase 7 – Adaptation and Learning Path

**Status: Implemented and integrated with the existing rule-based policy**

Skill selection gives initial exposure, then revisits the lowest observed accuracy.
Prerequisites enforce exposure, not an invented mastery threshold. Difficulty
updates use five-question accuracy and trailing batch-end streaks. The separate
legacy report mastery heuristic is retained for database compatibility; it is not
a validated mastery probability. See [shared persistence](database/ORCHESTRATION.md).

### Phase 8 – Frontend and User Interface

**Status: Implemented**

`app.py` is a Streamlit frontend over `LearningWorkflow`. It streams the workflow's
typed events, renders Markdown replies and shows live agent/tool progress.

**Implemented functionality:**
- Sign in and account creation with passwords.
- Subject selection and learning sessions, with saved sessions that can be reopened.
- Interactive five-question quizzes with clickable answers.
- Adaptive skill recommendation, plus a **Practice** menu to choose any skill.
- Results with scores, corrections, explanations and tutor feedback.
- Streamed tutor chat; practice requests in chat open the graded quiz.
- Sidebar skill map with per-skill accuracy, an up-next skill and a full skill map view.
- In-app subject preparation with live status and resumable jobs.

### Phase 9 – Database and Application Integration

**Status: Implemented**

`orchestration/` connects saved curricula, real RAG retrieval, question writing,
independent verification and the restored assessment/adaptation policy.
`database/shared_store.py` maintains atomic private session state alongside the
team's students, skills, question bank, rounds, attempts and progress tables.
It supports restart/replay, shared history loading, safe question reuse and
concurrent compare-and-swap updates. `database/auth.py` and
`database/workflow.py` provide password sign-in; the `students.password_hash`
column is added automatically to existing databases.

### Phase 10 – Testing, Evaluation and Deployment

**Status: Automated regression, scoped live acceptance and automatic deployment implemented**

Every push runs the offline regression suite in GitHub Actions
(`.github/workflows/agent-tests.yml`). Pushes to `main` that pass the tests are
built into an image, published to GitHub Container Registry and deployed to the
production server automatically. See [production deployment](ops/production/README.md).

Run the offline suite and opt-in real-model checks using
[ORCHESTRATOR.md](ORCHESTRATOR.md). The acceptance harness
`evaluation/integration_acceptance.py` exercises a focused real Python/ML corpus
through BGE embeddings, FAISS/BM25/RRF, Cross-Encoder reranking, the configured
model agents, shared SQLite reports and restart/replay. It does not index the entire
production source list or establish general educational effectiveness.

## 5. Technology Stack

| Category | Technology |
|---|---|
| Programming Language | Python 3.12 (Docker and CI) |
| RAG Framework | LlamaIndex |
| Embedding Models | Hugging Face Sentence Transformers (BGE / MiniLM) |
| Dense Retrieval | FAISS (CPU) |
| Sparse Retrieval | BM25 (`rank-bm25`) |
| Result Fusion | Reciprocal Rank Fusion (RRF) |
| Re-ranking | Sentence Transformers Cross-Encoder |
| Web Extraction | Trafilatura |
| PDF Processing | PyPDF |
| Language Models | Gemini or OpenRouter through a shared client |
| Backend | Python orchestration; no separate HTTP API |
| Database | SQLite with shared reports and atomic session persistence |
| Interface | Streamlit |
| Authentication | Passwords hashed with PBKDF2-SHA256 (standard library) |
| Containers | Docker, Docker Compose |
| CI/CD | GitHub Actions, GitHub Container Registry, EC2 with Caddy |
| Testing | `unittest` |
| RAG Evaluation | RAGAS |
| Version Control | Git and GitHub |

## 6. Project Structure

```text
Tutorly/
├── app.py                    # Streamlit frontend
├── agents/                   # Curriculum, question writer, verifier, tutors, model clients
├── orchestration/            # Learning workflow, orchestrator, preparation, memory worker
├── database/                 # SQLite schema, sessions, history, memory, accounts (auth.py)
├── rag/                      # Source loading, indexing and retrieval
├── assessment/               # Assessment engine
├── part5_assessment_adaptation/  # Assessment and adaptation policy
├── adaptive/                 # Adaptation helpers
├── evaluation/               # Acceptance and quality evaluation
├── tests/                    # Regression tests
├── data/
│   ├── sources/              # Course sources (urls.json and files/ per subject)
│   ├── sample_subjects/      # Bundled prepared courses: python_1, ml_1
│   ├── prepared_subjects/    # Locally prepared courses (not committed)
│   └── rag_stores/           # Local indexes (not committed)
├── docker/                   # Frontend export and container helpers
├── ops/production/           # Production deployment
├── Dockerfile, compose.yaml, Makefile
└── requirements*.txt
```

## 7. Installation and Setup

### With Docker (recommended)

Follow the [Quick start](#quick-start). Data lives in Docker volumes and survives
restarts and rebuilds; see [DOCKER.md](DOCKER.md). After pulling changes, run
`python docker/export_frontend.py`, `docker compose build app` and
`docker compose up -d --wait` again.

### Without Docker

Requires Python 3.12 and Git.

```bash
git clone <repository-url>
cd Tutorly
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

**Windows notes:**
- Running natively on Windows is currently not supported: parts of the preparation
  code use `fcntl`, which exists only on Linux and macOS. Use Docker on Windows.
- `.gitattributes` keeps the bundled course files byte-exact. If **Python 1** or
  **ML 1** reports `PREPARED_ARTIFACT_INVALID` on an older checkout, restore them once:
  `Remove-Item -Recurse -Force data/sample_subjects; git checkout -- data/sample_subjects`

### Preparing other subjects

Add URLs to a subject's `data/sources/<subject>/urls.json` and files to its
`files/` folder (shared sources go in `data/sources/shared/`). Then use the
sidebar's **Prepare subjects** panel, or run:

```bash
python -m orchestration.prepare <subject>            # in Docker: make prepare SUBJECT=<subject>
python -m orchestration.prepare <subject> --status   # read-only progress check
```

Preparation makes many model calls and can take hours for large collections. It
saves checkpoints, so running the same command again resumes where it stopped, as
long as the model configuration is unchanged. See
[SUBJECT_PREPARATION.md](SUBJECT_PREPARATION.md).

## 8. Environment Variables and API Keys

Copy `.env.example` to `.env` and set at least one provider key. Never commit `.env`.

| Variable | Purpose |
|---|---|
| `GEMINI_API_KEY` | Uses Gemini when set (takes priority over OpenRouter) |
| `GEMINI_MODEL`, `GEMINI_TIMEOUT` | Gemini model and request timeout |
| `OPENROUTER_API_KEY` | Used when no Gemini key is set |
| `OPENROUTER_MODEL`, `OPENROUTER_REASONING_EFFORT`, `OPENROUTER_TIMEOUT` | OpenRouter model, reasoning and timeout |
| `CONTEXT_*` | Token budgets for tutor chat context |
| `TUTORLY_PREPARATION_WORKERS` | Parallel requests during preparation (default 4) |

Restart the app after changing keys (`docker compose up -d` recreates the containers).
Free-tier keys have request limits that quizzes, chat and especially preparation
can reach. See [MODEL_PROVIDERS.md](MODEL_PROVIDERS.md).

## 9. Development Workflow

- Work on a feature branch and open a pull request into `main`.
- GitHub Actions runs the regression tests on every push and pull request.
- **Every push to `main` that passes the tests is deployed to production
  automatically.** Only merge changes that are ready to go live.
- Database changes must stay compatible with the previous release, because a
  container rollback does not undo database migrations.
- Run the tests locally inside Docker with `make test`, or a subset with
  `docker compose run --rm --no-deps app python -m unittest tests.test_workflow`.

### Project: Tutorly – Adaptive AI Learning Agent
### Purpose: Personalized and adaptive AI-powered learning.
