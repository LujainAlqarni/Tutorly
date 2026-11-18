import requests
from bs4 import BeautifulSoup


def load_web_page(url):
    """
    Extract educational text from a web page.
    """

    headers = {"User-Agent": "TutorlyLearningProject/1.0"}

    response = requests.get(url, headers=headers, timeout=20)

    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")

    # Remove unnecessary page elements
    for element in soup.select("script, style, nav, footer, header, aside"):
        element.decompose()

    # Extract the main educational content
    content = soup.select_one("div.body") or soup.find("main")

    if content is None:
        raise ValueError("Could not find the main page content.")

    text = content.get_text(separator="\n", strip=True)

    return [{"text": text, "source": url}]
