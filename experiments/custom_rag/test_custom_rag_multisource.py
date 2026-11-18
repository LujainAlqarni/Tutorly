from pathlib import Path
import pickle

import faiss
import numpy as np
from sentence_transformers import SentenceTransformer

from rag.text_chunker import chunk_documents
from experiments.extraction.trafilatura_loader import load_with_trafilatura

# ==========================================
# 1. CONFIGURATION
# ==========================================

EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"

SOURCE_URLS = [
    "https://docs.python.org/3/tutorial/introduction.html",
    "https://docs.python.org/3/tutorial/datastructures.html",
    "https://docs.python.org/3/tutorial/controlflow.html",
]

CHUNK_SIZE = 500
CHUNK_OVERLAP = 100
TOP_K = 3

STORAGE_PATH = Path("data/custom_rag_multisource")

STORAGE_PATH.mkdir(parents=True, exist_ok=True)


# ==========================================
# 2. LOAD SOURCES
# ==========================================


def load_sources():

    documents = []

    for url in SOURCE_URLS:

        print("\nLoading:", url)

        result = load_with_trafilatura(url)

        documents.append({"text": result["text"], "source": result["source"]})

        print("Characters:", len(result["text"]))

    print("\nTotal documents:", len(documents))

    return documents


# ==========================================
# 3. CUSTOM CHUNKING
# ==========================================


def create_chunks(documents):

    chunks = chunk_documents(
        documents, chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP
    )

    print("\nNumber of chunks:", len(chunks))

    return chunks


# ==========================================
# 4. GENERATE EMBEDDINGS
# ==========================================


def create_embeddings(chunks):

    model = SentenceTransformer(EMBEDDING_MODEL)

    texts = [chunk["text"] for chunk in chunks]

    embeddings = model.encode(
        texts, convert_to_numpy=True, normalize_embeddings=True, show_progress_bar=True
    )

    print("\nEmbedding dimensions:", embeddings.shape[1])

    return model, embeddings


# ==========================================
# 5. BUILD AND SAVE FAISS INDEX
# ==========================================


def save_index(chunks, embeddings):

    dimension = embeddings.shape[1]

    # Cosine similarity using normalized vectors
    index = faiss.IndexFlatIP(dimension)

    index.add(embeddings.astype("float32"))

    faiss.write_index(index, str(STORAGE_PATH / "index.faiss"))

    with open(STORAGE_PATH / "metadata.pkl", "wb") as file:
        pickle.dump(chunks, file)

    print("\nIndex saved successfully!")
    print("Stored vectors:", index.ntotal)

    return index


# ==========================================
# 6. RETRIEVAL
# ==========================================


def retrieve_documents(query, model, index, metadata):

    query_embedding = model.encode(
        [query], convert_to_numpy=True, normalize_embeddings=True
    )

    scores, indices = index.search(query_embedding.astype("float32"), TOP_K)

    results = []

    for score, idx in zip(scores[0], indices[0]):

        if idx == -1:
            continue

        results.append(
            {
                "text": metadata[idx]["text"],
                "source": metadata[idx]["source"],
                "chunk_id": metadata[idx]["chunk_id"],
                "score": float(score),
            }
        )

    return results


# ==========================================
# 7. MAIN TEST
# ==========================================


def main():

    print("\n========== CUSTOM RAG EXPERIMENT ==========")

    # Load documents
    documents = load_sources()

    # Create chunks
    chunks = create_chunks(documents)

    # Generate embeddings
    model, embeddings = create_embeddings(chunks)

    # Build FAISS index
    index = save_index(chunks, embeddings)

    # Test questions
    questions = [
        "What are Python data types?",
        "What is the difference between a list and a tuple?",
        "How do we define a function in Python?",
        "What is a variable in Python?",
        "What is a string in Python?",
    ]

    # Run retrieval tests
    print("\n========== RETRIEVAL RESULTS ==========")

    for question in questions:

        print("\n======================================")
        print("Question:", question)
        print("======================================")

        results = retrieve_documents(question, model, index, chunks)

        for number, result in enumerate(results, start=1):

            print(f"\nResult {number}")
            print("Source:", result["source"])
            print("Chunk ID:", result["chunk_id"])
            print("Similarity:", round(result["score"], 4))
            print("Text:", result["text"][:500])


if __name__ == "__main__":
    main()
