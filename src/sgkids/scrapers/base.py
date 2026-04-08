from abc import ABC, abstractmethod
import logging
import httpx
from bs4 import BeautifulSoup
from sgkids.models import RawItem

logger = logging.getLogger(__name__)


class AbstractScraper(ABC):
    @abstractmethod
    def scrape(self) -> list[RawItem]:
        """Fetch items from source. Returns list of RawItem."""
        ...


def fetch_article_body(url: str, selector: str | None = None, timeout: int = 15) -> str:
    """Fetch full article body from a URL. Returns plain text.

    If selector is given, extracts that element. Otherwise tries <article>,
    then <main>, then falls back to all <p> tags.
    """
    try:
        response = httpx.get(
            url,
            follow_redirects=True,
            timeout=timeout,
            headers={"User-Agent": "Mozilla/5.0 (compatible; SingaporeForKidsBot/1.0)"},
        )
        response.raise_for_status()
    except Exception as e:
        logger.debug(f"Could not fetch article body from {url}: {e}")
        return ""

    soup = BeautifulSoup(response.text, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
        tag.decompose()

    if selector:
        el = soup.select_one(selector)
        return el.get_text(" ", strip=True) if el else ""

    for tag_name in ["article", "main"]:
        el = soup.find(tag_name)
        if el:
            return el.get_text(" ", strip=True)

    paragraphs = soup.find_all("p")
    return " ".join(p.get_text(strip=True) for p in paragraphs if p.get_text(strip=True))
