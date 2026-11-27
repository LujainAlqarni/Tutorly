import os
from pathlib import Path

# Project paths (same layout as the existing project: project/rag/config.py)
BASE_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = BASE_DIR / "data"
SOURCES_DIR = DATA_DIR / "sources"
STORES_DIR = DATA_DIR / "rag_stores"
SHARED_SOURCES_DIR = SOURCES_DIR / "shared"


def discover_subjects():
    """
    Automatically discover subject folders inside data/sources.
    The shared folder is excluded because it is included in every subject.
    """
    if not SOURCES_DIR.exists():
        return []

    return sorted(
        folder.name
        for folder in SOURCES_DIR.iterdir()
        if folder.is_dir() and folder.name.lower() != "shared"
    )


SUBJECTS = discover_subjects()

SUPPORTED_EXTENSIONS = {".txt", ".pdf"}

# Select "baseline" to reproduce the old MiniLM + vector-only setup.
# Select "improved" for BGE + hybrid retrieval + optional reranking.
RAG_PROFILE = os.getenv("RAG_PROFILE", "improved").strip().lower()
if RAG_PROFILE not in {"baseline", "improved"}:
    raise ValueError("RAG_PROFILE must be 'baseline' or 'improved'.")

BASELINE_EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
IMPROVED_EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"

if RAG_PROFILE == "baseline":
    EMBEDDING_MODEL = BASELINE_EMBEDDING_MODEL
    CHUNK_SIZE = 128
    CHUNK_OVERLAP = 25
    HYBRID_SEARCH_ENABLED = False
    RERANKING_ENABLED = False
else:
    EMBEDDING_MODEL = IMPROVED_EMBEDDING_MODEL
    CHUNK_SIZE = 400
    CHUNK_OVERLAP = 60
    HYBRID_SEARCH_ENABLED = True
    RERANKING_ENABLED = os.getenv("RAG_ENABLE_RERANKER", "true").lower() in {
        "1",
        "true",
        "yes",
    }

# Retrieval candidates and final results
DENSE_CANDIDATES = int(os.getenv("RAG_DENSE_CANDIDATES", "10"))
BM25_CANDIDATES = int(os.getenv("RAG_BM25_CANDIDATES", "10"))
TOP_K = int(os.getenv("RAG_TOP_K", "3"))
RRF_K = int(os.getenv("RAG_RRF_K", "60"))

RERANKER_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"
RERANKER_DEVICE = "cpu"

# Change this value whenever chunking/embedding/index construction semantics change.
INDEX_SCHEMA_VERSION = 2


def index_config_signature():
    """Lightweight fingerprint; safe to inspect without importing embedding models."""
    import hashlib
    import json
    payload = {'schema': INDEX_SCHEMA_VERSION, 'embedding_model': EMBEDDING_MODEL,
               'chunk_size': CHUNK_SIZE, 'chunk_overlap': CHUNK_OVERLAP}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
