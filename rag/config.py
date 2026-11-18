from pathlib import Path

# Project paths
BASE_DIR = Path(__file__).resolve().parents[1]

DATA_DIR = BASE_DIR / "data"
SOURCES_DIR = DATA_DIR / "sources"
STORES_DIR = DATA_DIR / "rag_stores"

# Supported subjects
SUBJECTS = [
    "python",
    "machine_learning",
]  # NOTE: We may add more subjects here  "deep_learning"

# Shared sources are automatically included in every subject
SHARED_SOURCES_DIR = SOURCES_DIR / "shared"

# Embedding model
EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"

# Chunking
CHUNK_SIZE = 128
CHUNK_OVERLAP = 25

# Retrieval
TOP_K = 3

# Supported local file types
SUPPORTED_EXTENSIONS = {".txt", ".pdf"}
