from rag.retriever import retrieve_documents

# Ask a question
query = "What is a function in Python?"

# Retrieve relevant chunks
results = retrieve_documents(query, top_k=2)

# Display results
print("\nUser Question:", query)
print("\nRetrieved Results:")

for result in results:
    print("\n----------------------")
    print("Source:", result["source"])
    print("Chunk ID:", result["chunk_id"])
    print("Similarity:", round(result["similarity"], 4))
    print("Text:", result["text"])
