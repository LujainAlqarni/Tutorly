from rag.document_loader import load_documents
from rag.text_chunker import chunk_documents
from rag.embeddings import generate_embeddings
from rag.vector_store import save_vector_store, load_vector_store

# 1. Load documents
documents = load_documents("data/sources/python")

print("\n1. Document Loading Test")
print("Number of documents:", len(documents))


# 2. Create chunks
chunks = chunk_documents(documents, chunk_size=500, chunk_overlap=100)

print("\n2. Text Chunking Test")
print("Number of chunks:", len(chunks))

for chunk in chunks:
    print("\nChunk ID:", chunk["chunk_id"])
    print("Source:", chunk["source"])
    print("Characters:", len(chunk["text"]))
    print("Text:", chunk["text"])


# 3. Generate embeddings
embedded_chunks = generate_embeddings(chunks)

print("\n3. Embeddings Test")
for chunk in embedded_chunks:
    print(f"Chunk {chunk['chunk_id']} - " f"Dimensions: {len(chunk['embedding'])}")


# 4. Save vectors
save_vector_store(embedded_chunks)

print("\n4. Vector Storage Test")
print("Vectors saved successfully!")


# 5. Load saved vectors
index, metadata = load_vector_store()

print("\n5. Vector Loading Test")
print("Number of stored vectors:", index.ntotal)
print("Number of metadata records:", len(metadata))


# 6. Display results
print("\n6. Final Results")

for item in metadata:
    print("\n----------------------")
    print("Source:", item["source"])
    print("Chunk ID:", item["chunk_id"])
    print("Text:", item["text"][:200])
