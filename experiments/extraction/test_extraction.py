from rag.web_loader import load_web_page
from experiments.extraction.trafilatura_loader import load_with_trafilatura

url = "https://docs.python.org/3/tutorial/introduction.html"

# Method A: BeautifulSoup
print("\n========== BEAUTIFULSOUP ==========")

bs_documents = load_web_page(url)
bs_text = bs_documents[0]["text"]

print("Characters:", len(bs_text))
print(bs_text[:1500])


# Method B: Trafilatura
print("\n========== TRAFILATURA ==========")

trafilatura_document = load_with_trafilatura(url)
trafilatura_text = trafilatura_document["text"]

print("Characters:", len(trafilatura_text))
print(trafilatura_text[:1500])


# Comparison
print("\n========== COMPARISON ==========")

print("BeautifulSoup:", len(bs_text))
print("Trafilatura:", len(trafilatura_text))

print("\n========== END OF TEST ==========")
