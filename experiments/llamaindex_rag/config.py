EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"

# Multiple official Python documentation sources
SOURCE_URLS = [
    "https://docs.python.org/3/tutorial/introduction.html",
    "https://docs.python.org/3/tutorial/datastructures.html",
    "https://docs.python.org/3/tutorial/controlflow.html",
]

# LlamaIndex chunking settings (tokens)
CHUNK_SIZE = 128
CHUNK_OVERLAP = 25

TOP_K = 3

STORAGE_PATH = "data/llamaindex_store"
