from rag.final_pipeline import load_index, retrieve

# Load the saved index
index = load_index()

# Ask a question
question = "What is the difference between a list and a tuple?"

# Retrieve relevant information
results = retrieve(question, index=index)

print("\nQuestion:", question)

for i, item in enumerate(results, start=1):
    print(f"\nResult {i}")
    print("Source:", item["source"])
    print("Text:", item["text"][:500])
