from rag.web_loader import load_web_page
from rag.text_chunker import chunk_documents

# Python official documentation
url = "https://docs.python.org/3/tutorial/introduction.html"

# 1. Load web page
documents = load_web_page(url)

print("Number of documents:", len(documents))
print("Source:", documents[0]["source"])
print("Extracted characters:", len(documents[0]["text"]))

# 2. Create chunks
chunks = chunk_documents(documents, chunk_size=500, chunk_overlap=100)

print("\nNumber of chunks:", len(chunks))

# 3. Display chunks
for chunk in chunks:
    print("\n----------------------")
    print("Chunk ID:", chunk["chunk_id"])
    print("Source:", chunk["source"])
    print("Text:", chunk["text"])
