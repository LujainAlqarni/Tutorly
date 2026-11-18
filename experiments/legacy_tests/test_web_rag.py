from rag.web_loader import load_web_page
from rag.text_chunker import chunk_documents
from rag.embeddings import generate_embeddings
from rag.vector_store import save_vector_store
from rag.retriever import retrieve_documents

# 1. Load Python official documentation
url = "https://docs.python.org/3/tutorial/introduction.html"
documents = load_web_page(url)

# 2. Create chunks
chunks = chunk_documents(documents, chunk_size=500, chunk_overlap=100)

print("Number of chunks:", len(chunks))

# 3. Generate embeddings
embedded_chunks = generate_embeddings(chunks)

# 4. Save vectors
save_vector_store(embedded_chunks)

# 5. Test retrieval
query = "What are Python data types?"

results = retrieve_documents(query, top_k=3)

# 6. Display results
print("\nUser Question:", query)
print("\nRetrieved Results:")

for result in results:
    print("\n----------------------")
    print("Source:", result["source"])
    print("Chunk ID:", result["chunk_id"])
    print("Similarity:", round(result["similarity"], 4))
    print("Text:", result["text"])
