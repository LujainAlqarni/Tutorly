import json
from pathlib import Path

import trafilatura
from pypdf import PdfReader


def load_web_page(url):
    """Extract readable text from a web page."""

    downloaded = trafilatura.fetch_url(url)

    if not downloaded:
        raise ValueError(f"Could not download: {url}")

    text = trafilatura.extract(
        downloaded, include_links=False, include_images=False, include_tables=True
    )

    if not text or not text.strip():
        raise ValueError(f"Could not extract text from: {url}")

    return {"text": text, "source": url, "source_id": url}


def load_text_file(file_path):
    """Read a local TXT file."""

    path = Path(file_path)

    text = path.read_text(encoding="utf-8")

    return {"text": text, "source": str(path), "source_id": str(path.resolve())}


def load_pdf_file(file_path):
    """Extract text from a local PDF file."""

    path = Path(file_path)
    reader = PdfReader(str(path))

    pages = []

    for page_number, page in enumerate(reader.pages, start=1):
        page_text = page.extract_text() or ""

        if page_text.strip():
            pages.append(f"[Page {page_number}]\n{page_text}")

    text = "\n\n".join(pages)

    if not text.strip():
        raise ValueError(f"No extractable text found in PDF: {path}")

    return {"text": text, "source": str(path), "source_id": str(path.resolve())}


def load_urls(urls_file):
    """Read URLs from a subject's urls.json file."""

    path = Path(urls_file)

    if not path.exists():
        return []

    content = json.loads(path.read_text(encoding="utf-8"))

    if not isinstance(content, list):
        raise ValueError(f"{path} must contain a JSON list of URLs.")

    return content


def load_local_files(folder):
    """Load supported TXT and PDF files recursively."""

    folder = Path(folder)

    if not folder.exists():
        return []

    documents = []

    for path in sorted(folder.rglob("*")):

        if not path.is_file():
            continue

        extension = path.suffix.lower()

        if extension == ".txt":
            documents.append(load_text_file(path))

        elif extension == ".pdf":
            documents.append(load_pdf_file(path))

    return documents


def load_subject_documents(subject_dir, shared_dir):
    """
    Load subject-specific URLs and files,
    then automatically include shared URLs and files.
    """

    subject_dir = Path(subject_dir)
    shared_dir = Path(shared_dir)

    documents = []

    # Subject URLs
    subject_urls = load_urls(subject_dir / "urls.json")

    # Shared URLs
    shared_urls = load_urls(shared_dir / "urls.json")

    # Load both URL groups
    for url in subject_urls + shared_urls:
        print("Loading web source:", url)
        documents.append(load_web_page(url))

    # Load subject and shared local files
    documents.extend(load_local_files(subject_dir / "files"))

    documents.extend(load_local_files(shared_dir / "files"))

    # Avoid loading the same source twice
    unique_documents = {}
    for document in documents:
        unique_documents[document["source_id"]] = document

    result = list(unique_documents.values())

    print("Total unique documents loaded:", len(result))

    return result
