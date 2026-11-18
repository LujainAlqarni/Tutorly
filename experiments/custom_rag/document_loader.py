from pathlib import Path


def load_documents(directory):
    """
    Load text documents from a directory.

    Returns a list of dictionaries containing:
    - text: document content
    - source: document file name
    """

    documents = []
    directory = Path(directory)

    for file_path in directory.glob("*.txt"):
        try:
            text = file_path.read_text(encoding="utf-8")

            if text.strip():
                documents.append({"text": text, "source": file_path.name})

        except Exception as error:
            print(f"Error loading {file_path.name}: {error}")

    return documents
