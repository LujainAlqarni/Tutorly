import requests
import trafilatura


def load_with_trafilatura(url):
    """
    Extract the main content of a web page using Trafilatura.
    """

    response = requests.get(url, headers={"User-Agent": "Tutorly/1.0"}, timeout=30)

    response.raise_for_status()

    extracted_text = trafilatura.extract(
        response.text,
        output_format="markdown",
        include_links=True,
        include_tables=True,
        include_comments=False,
    )

    if not extracted_text:
        raise ValueError("No main content could be extracted.")

    return {"text": extracted_text, "source": url}
