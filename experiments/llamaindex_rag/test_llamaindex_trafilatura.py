from experiments.llamaindex_rag.pipeline_trafilatura import (
    build_index,
    retrieve_from_index,
)

# 1. Build the new RAG index
print("\n1. Building Trafilatura + LlamaIndex RAG")

index = build_index()


# 2. Use the same questions as the previous experiment
questions = [
    "What are Python data types?",
    "What is the difference between a list and a tuple?",
    "How do we define a function in Python?",
    "What is a variable in Python?",
    "What is a string in Python?",
]


# 3. Test retrieval
print("\n2. Testing Retrieval")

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
