from sentence_transformers import SentenceTransformer

# Load the embedding model
model = SentenceTransformer("all-MiniLM-L6-v2")


def generate_embeddings(chunks):
    """
    Convert text chunks into numerical embeddings.
    """

    texts = [chunk["text"] for chunk in chunks]

    vectors = model.encode(texts, normalize_embeddings=True, show_progress_bar=True)

    results = []

    for chunk, vector in zip(chunks, vectors):
        results.append({**chunk, "embedding": vector})

    return results
