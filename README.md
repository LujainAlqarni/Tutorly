# Tutorly – Adaptive AI Learning Agent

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
| RAG System | Retrieves relevant information from educational sources. | LlamaIndex, FAISS, Sentence Transformers |
| Question Generation Agent | Generates questions, options, correct answers, and explanations using retrieved context. | Python, OpenAI API |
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

**Status: Completed**

The RAG (Retrieval-Augmented Generation) component provides educational context to the AI agents by retrieving relevant information from curated learning sources.

**Implemented functionality:**
- Loading educational content from web URLs.
- Loading local PDF and TXT files.
- Extracting web content using Trafilatura.
- Extracting PDF text using PyPDF.
- Splitting documents into smaller chunks.
- Generating embeddings using a local Sentence Transformers model.
- Storing and retrieving vectors using FAISS.
- Searching within subject-specific knowledge bases.
- Including shared educational sources in every subject's knowledge base.
- Supporting incremental indexing for newly added sources.

**Technologies:**

| Technology | Purpose |
|---|---|
| LlamaIndex | Document processing, indexing, and retrieval |
| Trafilatura | Web content extraction |
| PyPDF | PDF text extraction |
| Sentence Transformers | Text embeddings |
| all-MiniLM-L6-v2 | Embedding model |
| FAISS | Vector storage and similarity search |
| Python | Pipeline implementation |

**RAG Configuration:**

| Parameter | Value |
|---|---|
| Embedding Model | sentence-transformers/all-MiniLM-L6-v2 |
| Chunk Size | 128 |
| Chunk Overlap | 25 |
| Top-K Retrieval | 3 |

**Knowledge Base Organization:**

Each subject has its own collection of educational sources and its own vector index. Shared sources are automatically included in every subject's knowledge base.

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

The `sources` directory contains the original educational materials. The `rag_stores` directory contains generated vector indexes and is created locally.

**Adding a New Subject:**

1. Create a new subject folder inside `data/sources/`.
2. Create a `files/` folder inside it.
3. Create a `urls.json` file containing the subject's source URLs.
4. Add PDF or TXT files if needed.
5. Run the RAG pipeline and select the new subject to build its index.

New sources can be indexed without regenerating embeddings for unchanged sources. If an existing source is modified or removed, the affected subject index may need to be rebuilt.

### Phase 2 – Curriculum Agent

**Status: Planned**

The Curriculum Agent will organize the educational materials into a structured learning map.

**Expected responsibilities:**
- Identify topics and subtopics.
- Organize topics into skills and learning objectives.
- Define relationships and dependencies between skills.
- Create a structured representation of the curriculum.

**Planned technologies:**
- Python
- LLM API
- Pydantic for structured outputs
- RAG System

**Implementation Approaches:**

The curriculum can be developed using either of the following approaches:

AI-Based Approach: Use an LLM to analyze educational content, identify skills, and automatically organize them into a structured learning map.

Static Approach: Define the topics, skills, subskills, and learning objectives manually in advance and store them in a predefined structure. This approach does not require AI-based curriculum generation.

**Expected output:**
A structured skill map that represents the learning content and its relationships.

**Note:** The implementation approach will depend on the available development time and project requirements. If time is limited, a predefined static curriculum can be used as an alternative to simplify implementation while maintaining the core adaptive learning functionality.

### Phase 3 – Question Generation Agent

**Status: Planned**

This agent will generate questions based on the student's selected subject, target skill, and retrieved educational context.

**Expected responsibilities:**
- Receive the target skill and learning objective.
- Retrieve relevant context from the RAG system.
- Generate questions and multiple-choice options.
- Provide the correct answer and explanation.
- Generate questions at appropriate difficulty levels.

**Planned technologies:**
- Python
- OpenAI API
- LlamaIndex
- Pydantic

### Phase 4 – Verification Agent

**Status: Planned**

The Verification Agent will independently evaluate the generated questions and answers before presenting them to students.

**Expected responsibilities:**
- Verify question accuracy.
- Check whether the correct answer is supported by the retrieved context.
- Identify incorrect or unsupported information.
- Extract supporting evidence.
- Return a verification result.

**Planned technologies:**
- Python
- Gemini API
- RAG context
- Python-based validation logic

### Phase 5 – Assessment Engine

**Status: Planned**

This component will evaluate student responses and determine their performance.

**Expected responsibilities:**
- Evaluate submitted answers.
- Calculate scores.
- Track performance for individual skills.
- Identify strengths and weaknesses.
- Update student progress.

**Planned technologies:**
- Python
- Rule-based evaluation
- Database

Answer grading will be deterministic whenever possible, rather than relying on an LLM to decide whether an objective answer is correct.

### Phase 6 – Tutor Agent

**Status: Planned**

The Tutor Agent will provide personalized explanations and feedback based on student performance.

**Expected responsibilities:**
- Explain incorrect answers.
- Clarify misunderstood concepts.
- Provide examples and additional explanations.
- Adapt explanations to the student's knowledge level.

**Planned technologies:**
- Python
- LLM API
- RAG System
- Student performance data

### Phase 7 – Adaptation and Learning Path

**Status: Planned**

This component will determine what the student should learn or practice next.

**Expected responsibilities:**
- Analyze student performance.
- Identify knowledge gaps.
- Select the next skill or topic.
- Adjust question difficulty.
- Recommend targeted learning activities.
- Update the student's learning path.

**Planned technologies:**
- Python
- Rule-based decision logic
- Assessment Engine
- Student progress data
- 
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

**Status: Planned**

Integrate the different components into a complete application.

**Expected responsibilities:**
- Store student profiles and learning progress.
- Store assessment results and generated questions.
- Connect the agents and supporting components.
- Manage communication between system components.
- Provide an interface for students to interact with Tutorly.

**Potential technologies:**
- Python
- SQLite or MySQL
- FastAPI
- Streamlit

The final technology choices will be confirmed during implementation.

### Phase 10 – Testing and Evaluation

**Status: Planned**

Evaluate the complete system and measure its performance.

**Expected evaluation areas:**
- Retrieval quality.
- Question generation quality.
- Answer accuracy.
- Verification reliability.
- Feedback quality.
- Adaptation effectiveness.
- Overall system performance.

**Planned technologies:**
- Pytest
- RAGAS
- Custom evaluation metrics

## 5. Technology Stack

| Category | Technology |
|---|---|
| Programming Language | Python |
| RAG Framework | LlamaIndex |
| Embedding Model | Sentence Transformers |
| Vector Database | FAISS |
| Web Extraction | Trafilatura |
| PDF Processing | PyPDF |
| Question Generation | OpenAI API |
| Question Verification | Gemini API |
| Backend | FastAPI (planned) |
| Database | SQLite / MySQL (to be finalized) |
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
├── rag/
│   ├── config.py
│   ├── loader.py
│   └── final_pipeline.py
│
├── experiments/
│   ├── custom_rag/
│   ├── llamaindex_rag/
│   ├── extraction/
│   ├── legacy_tests/
│   └── data/
│
├── tests/
│   └── test_final_rag.py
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

4. Build the RAG Index

Run:

python -m rag.final_pipeline

Enter the subject name when prompted, for example:

python

The system will build or update the selected subject's index.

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
