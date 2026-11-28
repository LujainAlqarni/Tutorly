Runtime provider configuration: [Gemini-first selection, OpenRouter fallback, and streaming](MODEL_PROVIDERS.md). All default agents and the standalone question writer use this shared selection.

# Tutorly – Adaptive AI Learning Agent

Persistent chat context, summary-worker setup, memory tables and prompt budgets:
[Context integration guide](CONTEXT_MEMORY.md).

Live agent/tool updates and backend stream handling:
[Streaming progress guide](STREAMING_PROGRESS.md).

Course scope, outline-first skill generation, quality reports and regeneration:
[Curriculum planning guide](CURRICULUM_PLANNING.md).

## Session orchestration

A persistent learning-session orchestrator is implemented under `orchestration/`.
It connects saved curricula, existing RAG retrieval, OpenRouter question generation,
independent verification, and the restored assessment/adaptation implementation.
See [Orchestrator setup and integration](ORCHESTRATOR.md) for public interfaces,
teammate adapters, SQLite persistence, tests and demos. The frontend remains future work; the Tutor Agent is integrated on staging.

The local `LearningWorkflow` loads explicitly prepared subjects, returns Markdown quizzes,
accepts learner answers, grades them, saves transcripts and streams explanations
through OpenRouter. It exposes typed Python events without HTTP routes or frontend
connections. See [local workflow, streaming and inspected examples](LOCAL_WORKFLOW.md).
Prepare a subject with `python -m orchestration.prepare python`; learner startup
loads its published curriculum/index without rebuilding or downloading sources.
Large sources are processed in checkpointed batches. See
[persistent preparation and restart](SUBJECT_PREPARATION.md).

The shared schema also includes conversations/messages and agent/tool execution
history. Default orchestration records stage runs and available OpenRouter usage;
chat/tool storage interfaces are ready for future agents. See
[History interfaces](database/HISTORY.md).

## 1. Project Overview

**Tutorly** is an Adaptive AI Learning Agent designed to provide personalized learning experiences based on each student's knowledge level, performance, and learning progress.

The system evaluates students, identifies knowledge gaps, generates targeted questions, verifies generated content, and adapts subsequent learning activities based on student performance.

Instead of providing the same learning experience to every student, Tutorly aims to adjust the learning path according to individual needs.

## 2. Project Objectives

- Assess students' current knowledge and understanding.
- Identify knowledge gaps and areas that need improvement.
- Retrieve relevant educational content from curated learning sources.
- Generate questions based on the retrieved content.
- Verify generated questions and answers for accuracy.
- Provide explanations and feedback based on student responses.
- Track learning progress and adapt the next learning activities.

## 3. System Architecture

Tutorly consists of several specialized agents and supporting components that work together to deliver an adaptive learning experience.

### Main Components

| Component | Responsibility | Planned Technology |
|---|---|---|
| Curriculum Agent | Organizes educational content and creates a structured skill map. | Python, LLM API |
| RAG System | Retrieves relevant information from educational sources using dense, sparse, and re-ranked retrieval. | LlamaIndex, FAISS, BM25, Sentence Transformers |
| Question Generation Agent | Generates questions, options, correct answers, and explanations using retrieved context. | Python, Gemini API, Pydantic |
| Verification Agent | Independently verifies generated questions, answers, and supporting evidence. | Python, Gemini API |
| Tutor Agent | Explains incorrect answers and provides personalized feedback. | Python, LLM API |
| Assessment Engine | Evaluates student responses and updates learning progress. | Python |
| Adaptation Logic | Determines the next skill or learning activity based on student performance. | Python |

**Supporting Components:**
- Database: Stores student information, assessments, answers, and learning progress.
- Evaluation: Measures the quality of generated questions and retrieval results.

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

**Status: Implemented as a standalone module**

`agents/curriculum_agent.py` uses OpenRouter to draft structured topics, skills,
learning objectives, and prerequisite relationships from caller-supplied source
chunks. It validates requested metadata, source references, unique IDs and acyclic
prerequisites, and supports atomic versioned JSON persistence and loading.

Curricula are AI-generated drafts for review. IDs remain stable within saved
versions; large-subject partitioning and learner-progress migration are future
integration work. See [Curriculum and verification integration](CURRICULUM_VERIFICATION.md)
for setup, limits, contracts and runnable examples.

### Phase 3 – Question Generation Agent

**Status: Implemented**

The Question Generation Agent generates educational assessment questions using learning objectives and relevant context retrieved from the RAG system.

**Implemented functionality:**
- Retrieves relevant educational context from the existing RAG pipeline.
- Generates structured questions using the Gemini API.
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
4. Send the prompt to Gemini.
5. Parse the structured response using Pydantic.
6. Validate the generated questions and evidence.
7. Return the validated question batch.

**Technologies:**

| Technology | Purpose |
|---|---|
| Python | Agent implementation |
| Google Gen AI SDK | Gemini API integration |
| Gemini | Question generation |
| Pydantic | Structured output validation |
| python-dotenv | Local environment configuration |
| Existing RAG Pipeline | Educational context retrieval |

**Configuration:**

The agent reads its configuration from a local `.env` file. Each developer must provide their own Gemini API key.

```env
LLM_PROVIDER=gemini
GEMINI_API_KEY=your_gemini_api_key_here
GEMINI_MODEL=gemini-3.1-flash-lite
```

Never commit the `.env` file or personal API keys to GitHub. Use `.env.example` as the configuration template.

**Running the Integration Test:**

```bash
python -m tests.test_question_writer
```

The current test retrieves Python learning content about Lists and Tuples and attempts to generate five Easy MCQs in English.

**Validation Notes:**

Evidence validation checks whether each generated quotation appears as a contiguous sequence in the retrieved context after text normalization. This confirms quotation matching, but does not independently establish the factual correctness of the generated question or answer.

### Phase 4 – Verification Agent

**Status: Implemented as a standalone module**

`agents/verifier.py` accepts the existing question writer's structured output,
checks each question's structure and exact evidence against supplied source chunks,
and requires an independent OpenRouter semantic review before approval. Results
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

**Status: Implemented and integrated on staging**

The Part 6 agent provides independent explanations of incorrect answers and
rule-based performance summaries without changing grading. The staging factory
uses the shared OpenRouter client and falls back to verified explanations on
provider/output failures. See [Tutor Agent](agents/TUTOR_AGENT.md) and
[staging integration](STAGING.md).

### Phase 7 – Adaptation and Learning Path

**Status: Implemented and integrated with the existing rule-based policy**

Skill selection gives initial exposure, then revisits the lowest observed accuracy.
Prerequisites enforce exposure, not an invented mastery threshold. Difficulty
updates use five-question accuracy and trailing batch-end streaks. The separate
legacy report mastery heuristic is retained for database compatibility; it is not
a validated mastery probability. See [shared persistence](database/ORCHESTRATION.md).

### Phase 8 – Frontend and User Interface

**Status: Planned**

The Frontend will provide the user interface through which students interact with Tutorly and access its adaptive learning features.

**Expected responsibilities:**
- Provide a student interface to select subjects and learning topics.
- Display generated questions and answer options.
- Allow students to submit their answers.
- Display feedback, explanations, and corrections.
- Show student performance, scores, and learning progress.
- Display recommended skills and upcoming learning activities.
- Provide a clear and user-friendly learning experience.

**Planned technologies:**
- Streamlit (potential framework for rapid frontend development)
- Python
- FastAPI (for backend communication, if a separate API layer is adopted)

**Implementation Note:**

The frontend framework will be selected based on the project requirements and available development time. Streamlit is a potential option for building the initial prototype quickly, while a separate frontend and backend architecture can be considered if more advanced interface requirements arise.

### Phase 9 – Database and Application Integration

**Status: Backend learning workflow and shared SQLite persistence implemented**

`orchestration/` connects saved curricula, real RAG retrieval, OpenRouter question
writing, independent verification and the restored assessment/adaptation policy.
`database/shared_store.py` maintains atomic private session state alongside the
team's students, skills, question bank, rounds, attempts and progress tables.
It supports restart/replay, shared history loading, safe question reuse and
concurrent compare-and-swap updates. Frontend, authenticated access remain separate future work.

### Phase 10 – Testing and Evaluation

**Status: Automated regression and scoped live acceptance implemented**

Run the offline suite and opt-in real-model checks using
[ORCHESTRATOR.md](ORCHESTRATOR.md). The acceptance harness
`evaluation/integration_acceptance.py` exercises a focused real Python/ML corpus
through BGE embeddings, FAISS/BM25/RRF, Cross-Encoder reranking, OpenRouter agents,
shared SQLite reports and restart/replay. It does not index the entire production
source list or establish general educational effectiveness.

## 5. Technology Stack

| Category | Technology |
|---|---|
| Programming Language | Python |
| RAG Framework | LlamaIndex |
| Embedding Models | Hugging Face Sentence Transformers (BGE / MiniLM) |
| Dense Retrieval | FAISS (CPU) |
| Sparse Retrieval | BM25 (`rank-bm25`) |
| Result Fusion | Reciprocal Rank Fusion (RRF) |
| Re-ranking | Sentence Transformers Cross-Encoder |
| Web Extraction | Trafilatura |
| PDF Processing | PyPDF |
| Question Generation | Gemini API (Google Gen AI SDK) |
| Question Verification | Gemini API |
| Backend | Python orchestration; no HTTP framework yet |
| Database | SQLite with shared reports and atomic session persistence |
| Interface | Streamlit (planned) |
| Testing | Pytest |
| RAG Evaluation | RAGAS |
| Version Control | Git and GitHub |

## 6. Project Structure

```text
Tutorly/
│
├── data/
│   ├── sources/
│   │   ├── python/
│   │   ├── machine_learning/
│   │   ├── deep_learning/
│   │   └── shared/
│   │
│   └── rag_stores/
│
├── agents/
│   ├── __init__.py
│   └── question_writer.py
|
├── rag/
│   ├── config.py
│   ├── loader.py
│   └── final_pipeline.py
│
│
├── tests/
│   ├── test_final_rag.py
│   └── test_question_writer.py
│
├── requirements.txt
├── .gitignore
└── README.md
```
The project structure will be extended as additional agents and application components are implemented.

## 7. Installation and Setup

Prerequisites

Python 3.10 or later (Python 3.13 has been used during development).

Git.

Internet connection for downloading dependencies, embedding models, and web sources.

1. Clone the Repository

git clone <repository-url>
cd Tutorly

2. Create a Virtual Environment

python -m venv .venv

Activate it on Windows:

.venv\Scripts\activate

3. Install Dependencies

pip install -r requirements.txt

4. Build or Update All RAG Indexes

Run the automatic indexing script from the project root:

```bash
python -m tests.test_final_rag
```

The script discovers all subject folders under `data/sources/` and builds or updates their indexes. Existing indexes are reused when no source or indexing-configuration changes are detected.

## 5. Add Educational Sources

Add URLs to the relevant subject's urls.json file and place PDF or TXT files inside its files/ directory.

Shared educational sources can be placed inside data/sources/shared/.

## 8. Environment Variables and API Keys

API keys will be managed through environment variables and stored in a local .env file.

## 9. Development Workflow

**The implementation order is:**

Complete and validate the RAG knowledge base.

Implement the Curriculum Agent.

Implement the Question Generation Agent.

Implement the Verification Agent.

Implement the Assessment Engine.

Implement the Tutor Agent.

Implement the Adaptation Logic.

Integrate the database and application interface.

Test and evaluate the complete system.

Each component should be developed and tested independently before integration.


### Project: Tutorly – Adaptive AI Learning Agent
### Purpose: Personalized and adaptive AI-powered learning.
