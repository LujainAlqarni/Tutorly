from pathlib import Path

import faiss

from llama_index.core import Document, Settings, StorageContext, VectorStoreIndex

from llama_index.core.node_parser import SentenceSplitter
from llama_index.embeddings.huggingface import HuggingFaceEmbedding
from llama_index.vector_stores.faiss import FaissVectorStore

from experiments.extraction.trafilatura_loader import load_with_trafilatura

from experiments.llamaindex_rag.config import (
    EMBEDDING_MODEL,
    SOURCE_URLS,
    CHUNK_SIZE,
    CHUNK_OVERLAP,
    TOP_K,
)

# Separate storage to protect the previous experiment
STORAGE_PATH = "data/llamaindex_trafilatura_store"


def setup_embedding_model():
    """Load the same local embedding model."""

    embed_model = HuggingFaceEmbedding(model_name=EMBEDDING_MODEL)

    Settings.embed_model = embed_model

    return embed_model


def load_source_documents():
    """Load multiple Python documentation pages using Trafilatura."""

    documents = []

    for url in SOURCE_URLS:

        print("\nLoading source:", url)

        item = load_with_trafilatura(url)

        document = Document(text=item["text"], metadata={"source": item["source"]})

        documents.append(document)

        print("Extracted characters:", len(item["text"]))

    print("\nTotal documents loaded:", len(documents))

    return documents


def build_index():
    """Build and save a new LlamaIndex FAISS index."""

    embed_model = setup_embedding_model()

    # 1. Load documents
    documents = load_source_documents()

    print("Documents loaded:", len(documents))

    # 2. Split documents
    splitter = SentenceSplitter(chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP)

    nodes = splitter.get_nodes_from_documents(documents)

    print("Number of chunks:", len(nodes))

    # 3. Create FAISS index
    dimension = len(embed_model.get_text_embedding("dimension check"))

    faiss_index = faiss.IndexFlatL2(dimension)

    vector_store = FaissVectorStore(faiss_index=faiss_index)

    storage_context = StorageContext.from_defaults(vector_store=vector_store)

    # 4. Build vector index
    index = VectorStoreIndex(nodes, storage_context=storage_context, show_progress=True)

    # 5. Save in a separate folder
    Path(STORAGE_PATH).mkdir(parents=True, exist_ok=True)

    index.storage_context.persist(persist_dir=STORAGE_PATH)

    print("Trafilatura LlamaIndex saved successfully!")

    return index


def retrieve_from_index(index, query, top_k=None):
    """Retrieve relevant chunks."""

    retriever = index.as_retriever(similarity_top_k=top_k or TOP_K)

    results = retriever.retrieve(query)

    retrieved_documents = []

    for result in results:
        retrieved_documents.append(
            {
                "text": result.node.get_content(),
                "source": result.node.metadata.get("source", ""),
                "score": (float(result.score) if result.score is not None else None),
            }
        )

    return retrieved_documents
