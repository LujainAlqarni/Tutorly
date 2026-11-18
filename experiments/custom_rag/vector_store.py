import faiss
import numpy as np
import json
from pathlib import Path


def save_vector_store(embedded_chunks, storage_path="data/vector_store"):
    """
    Save embeddings in a FAISS index
    and save their metadata in a JSON file.
    """

    storage_path = Path(storage_path)
    storage_path.mkdir(parents=True, exist_ok=True)

    # Convert embeddings into NumPy float32 array
    vectors = np.array(
        [chunk["embedding"] for chunk in embedded_chunks], dtype="float32"
    )

    # Create FAISS index
    dimension = vectors.shape[1]
    index = faiss.IndexFlatIP(dimension)

    # Add vectors to the index
    index.add(vectors)

    # Save FAISS index
    faiss.write_index(index, str(storage_path / "index.faiss"))

    # Save original text and source information
    metadata = []

    for chunk in embedded_chunks:
        metadata.append(
            {
                "text": chunk["text"],
                "source": chunk["source"],
                "chunk_id": chunk["chunk_id"],
            }
        )

    with open(storage_path / "metadata.json", "w", encoding="utf-8") as file:
        json.dump(metadata, file, ensure_ascii=False, indent=4)

    print(f"Saved {index.ntotal} vectors successfully!")


def load_vector_store(storage_path="data/vector_store"):
    """
    Load the FAISS index and its metadata.
    """

    storage_path = Path(storage_path)

    index = faiss.read_index(str(storage_path / "index.faiss"))

    with open(storage_path / "metadata.json", "r", encoding="utf-8") as file:
        metadata = json.load(file)

    return index, metadata
