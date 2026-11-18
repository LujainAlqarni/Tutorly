import re


def split_into_sentences(text):
    """
    Split text into sentences while preserving sentence boundaries.
    """

    paragraphs = re.split(r"\n\s*\n", text.strip())

    sentences = []

    for paragraph in paragraphs:
        paragraph = paragraph.replace("\n", " ").strip()

        if not paragraph:
            continue

        parts = re.split(r"(?<=[.!?])\s+", paragraph)

        for part in parts:
            part = part.strip()

            if part:
                sentences.append(part)

    return sentences


def chunk_documents(documents, chunk_size=500, chunk_overlap=100):
    """
    Split documents into sentence-aware overlapping chunks.
    """

    if chunk_size <= 0:
        raise ValueError("chunk_size must be greater than zero")

    if chunk_overlap < 0 or chunk_overlap >= chunk_size:
        raise ValueError(
            "chunk_overlap must be non-negative and smaller than chunk_size"
        )

    chunks = []

    for document in documents:

        sentences = split_into_sentences(document["text"])

        # Split unusually long sentences into word-based pieces
        units = []

        for sentence in sentences:

            if len(sentence) <= chunk_size:
                units.append(sentence)
                continue

            words = sentence.split()
            current_piece = ""

            for word in words:
                candidate = f"{current_piece} {word}".strip()

                if len(candidate) > chunk_size and current_piece:
                    units.append(current_piece)
                    current_piece = word
                else:
                    current_piece = candidate

            if current_piece:
                units.append(current_piece)

        current_sentences = []
        current_length = 0

        for sentence in units:

            extra_length = len(sentence) + (1 if current_sentences else 0)

            if current_sentences and current_length + extra_length > chunk_size:

                chunk_text = " ".join(current_sentences)

                chunks.append(
                    {
                        "text": chunk_text,
                        "source": document["source"],
                        "chunk_id": len(chunks),
                    }
                )

                # Keep previous sentences for context overlap
                overlap_sentences = []
                overlap_length = 0

                for previous in reversed(current_sentences):

                    extra = len(previous) + (1 if overlap_sentences else 0)

                    if overlap_length + extra > chunk_overlap:
                        break

                    overlap_sentences.insert(0, previous)
                    overlap_length += extra

                current_sentences = overlap_sentences
                current_length = overlap_length

            if current_sentences:
                current_length += 1

            current_sentences.append(sentence)
            current_length += len(sentence)

        # Save the final chunk
        if current_sentences:
            chunks.append(
                {
                    "text": " ".join(current_sentences),
                    "source": document["source"],
                    "chunk_id": len(chunks),
                }
            )

    return chunks
