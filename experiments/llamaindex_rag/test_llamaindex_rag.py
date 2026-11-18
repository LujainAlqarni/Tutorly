from experiments.llamaindex_rag.pipeline import build_index, retrieve_from_index

# 1. Build LlamaIndex RAG
print("\n1. Building LlamaIndex RAG...")

index = build_index()


# 2. Test questions
questions = [
    "What are Python data types?",
    "What is the difference between a list and a tuple?",
    "How do we define a function in Python?",
    "What is a variable in Python?",
    "What is a string in Python?",
]


# 3. Retrieve relevant documents
print("\n2. Testing Retrieval...")

for question in questions:

    print("\n================================")
    print("Question:", question)
    print("================================")

    results = retrieve_from_index(index, question, top_k=3)

    for number, result in enumerate(results, start=1):

        print(f"\nResult {number}")
        print("Source:", result["source"])
        print("Score:", result["score"])
        print("Text:", result["text"][:500])
