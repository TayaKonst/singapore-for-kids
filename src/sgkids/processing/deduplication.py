import hashlib
from urllib.parse import urlparse, urlunparse


def normalise_url(url: str) -> str:
    parsed = urlparse(url.strip())
    normalised = parsed._replace(
        scheme=parsed.scheme.lower(),
        netloc=parsed.netloc.lower(),
        fragment="",
    )
    return urlunparse(normalised)


def make_url_hash(url: str) -> str:
    return hashlib.sha256(normalise_url(url).encode()).hexdigest()


def make_content_hash(source_name: str, title: str, body: str) -> str:
    fingerprint = f"{source_name}|{title or ''}|{body[:200]}"
    return hashlib.sha256(fingerprint.encode()).hexdigest()
