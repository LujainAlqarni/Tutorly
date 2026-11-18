from pathlib import Path

import faiss

from llama_index.core import (
    Document,
    Settings,
    StorageContext,
    VectorStoreIndex,
    load_index_from_storage,
)

from llama_index.core.node_parser import SentenceSplitter
from llama_index.embeddings.huggingface import HuggingFaceEmbedding
from llama_index.vector_stores.faiss import FaissVectorStore

from rag.web_loader import load_web_page

from experiments.llamaindex_rag.config import (
    EMBEDDING_MODEL,
    SOURCE_URL,
    CHUNK_SIZE,
    CHUNK_OVERLAP,
    TOP_K,
    STORAGE_PATH,
)


def setup_embedding_model():
    """
    Configure the local Hugging Face embedding model.
    """

    embed_model = HuggingFaceEmbedding(model_name=EMBEDDING_MODEL)

    Settings.embed_model = embed_model

    return embed_model


def load_source_documents():
    """
    Load the same Python documentation used in our original RAG.
    """

    raw_documents = load_web_page(SOURCE_URL)

    documents = []

    for item in raw_documents:
        document = Document(text=item["text"], metadata={"source": item["source"]})

        documents.append(document)

    return documents


def build_index():
    """
    Build the LlamaIndex RAG index and save it locally.
    """

    embed_model = setup_embedding_model()

    # Load source documents
    documents = load_source_documents()

    print("Documents loaded:", len(documents))

    # Split documents using LlamaIndex
    splitter = SentenceSplitter(chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP)

    nodes = splitter.get_nodes_from_documents(documents)

    print("Number of chunks:", len(nodes))

    # Determine embedding dimensions
    dimension = len(embed_model.get_text_embedding("dimension check"))

    # Create FAISS index
    faiss_index = faiss.IndexFlatL2(dimension)

    vector_store = FaissVectorStore(faiss_index=faiss_index)

    storage_context = StorageContext.from_defaults(vector_store=vector_store)

    # Build vector index
    index = VectorStoreIndex(nodes, storage_context=storage_context, show_progress=True)

    # Save index locally
    Path(STORAGE_PATH).mkdir(parents=True, exist_ok=True)

    index.storage_context.persist(persist_dir=STORAGE_PATH)

    print("LlamaIndex index saved successfully!")

    return index


def load_saved_index():
    """
    Load an existing LlamaIndex index from local storage.
    """

    setup_embedding_model()

    vector_store = FaissVectorStore.from_persist_dir(STORAGE_PATH)

    storage_context = StorageContext.from_defaults(
        vector_store=vector_store, persist_dir=STORAGE_PATH
    )

    index = load_index_from_storage(storage_context)

    return index


def retrieve_documents(query, top_k=None):
    """
    Retrieve relevant chunks using LlamaIndex.
    """

    index = load_saved_index()

    retriever = index.as_retriever(similarity_top_k=top_k or TOP_K)

    results = retriever.retrieve(query)

    retrieved_documents = []

    for result in results:
        retrieved_documents.append(
            {
                "text": result.node.get_content(),
                "source": result.node.metadata.get("source", ""),
                "score": float(result.score) if result.score is not None else None,
            }
        )

    return retrieved_documents


def retrieve_from_index(index, query, top_k=None):
    """
    Retrieve documents using an already loaded index.
    """

    retriever = index.as_retriever(similarity_top_k=top_k or TOP_K)

    results = retriever.retrieve(query)

    retrieved_documents = []

    for result in results:
        retrieved_documents.append(
            {
                "text": result.node.get_content(),
                "source": result.node.metadata.get("source", ""),
                "score": float(result.score) if result.score is not None else None,
            }
        )

    return retrieved_documents
