from sentence_transformers import SentenceTransformer
from rag.vector_store import load_vector_store

# Load the same embedding model used before
model = SentenceTransformer("all-MiniLM-L6-v2")


def retrieve_documents(query, top_k=2):
    """
    Retrieve the most relevant chunks for a user query.
    """

    # Load saved FAISS index and metadata
    index, metadata = load_vector_store()

    # Convert query into an embedding
    query_vector = model.encode([query], normalize_embeddings=True)

    # Search for the most similar vectors
    scores, indices = index.search(query_vector, min(top_k, index.ntotal))

    results = []

    for score, idx in zip(scores[0], indices[0]):

        if idx == -1:
            continue

        results.append(
            {
                "text": metadata[idx]["text"],
                "source": metadata[idx]["source"],
                "chunk_id": metadata[idx]["chunk_id"],
                "similarity": float(score),
            }
        )

    return results
