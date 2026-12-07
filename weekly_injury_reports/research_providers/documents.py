"""Qualify free publisher articles and bind candidate claims to literal quotes."""
from hashlib import sha256
import json
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from .base import canonical_url, source_tier
from ..claim_validation import unsupported_claim_reason
from ..injury_common import now, timestamp


def document_from_html(body, url, *, clock=now):
    soup = BeautifulSoup(body, "html.parser")
    if soup.select_one(".is-paywalled, .subscription-required"):
        raise ValueError("Publisher marks this article as subscription content; unavailable to the free pipeline.")
    published = None
    title = soup.title.get_text(" ", strip=True) if soup.title else urlparse(url).hostname
    articles = []
    def walk(value):
        if isinstance(value, list):
            for child in value:
                walk(child)
        elif isinstance(value, dict):
            types = value.get("@type", [])
            types = [types] if isinstance(types, str) else types
            if value.get("articleBody") or any(t in {"NewsArticle", "Article", "BlogPosting"} for t in types):
                articles.append(value)
            if "@graph" in value:
                walk(value["@graph"])
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            walk(json.loads(tag.get_text()))
        except (ValueError, TypeError):
            continue
    if articles:
        primary = next((a for a in articles if canonical_url(a.get("url", "")) == canonical_url(url)), articles[0])
        published, title = primary.get("datePublished"), primary.get("headline") or title
        article_body = primary.get("articleBody")
    else:
        article_body = None
    if not published:
        meta = soup.find("meta", attrs={"property": "article:published_time"})
        published = meta.get("content") if meta else None
    for tag in soup(["script", "style", "nav", "footer", "header"]):
        tag.decompose()
    root = soup.select_one('[itemprop="articleBody"], .article__body, .article-body, .article-content, .Story__Body') or soup.find("article") or soup.find("main") or soup
    text = article_body or root.get_text(" ", strip=True)
    text = " ".join(BeautifulSoup(text, "html.parser").get_text(" ", strip=True).split())
    if len(text) < 100:
        raise ValueError("Article body unavailable or too short; search snippets are not evidence.")
    return {"url": url, "title": title, "published_at": published, "text": text, "retrieved_at": clock(), "parser_version": 3}


def acquire_document(url, *, fetch, as_of, clock=now):
    """Use the supplied transport; require a qualifying publisher and time context."""
    if urlparse(url).scheme != "https" or source_tier(url) is None:
        raise ValueError("Unqualified publisher")
    raw, final = fetch(url)
    tier = source_tier(final)
    if urlparse(final).scheme != "https" or tier is None:
        raise ValueError("Unqualified publisher redirect")
    document = document_from_html(raw, canonical_url(final), clock=clock)
    published = document["published_at"]
    if not published or timestamp(published) > timestamp(as_of):
        raise ValueError("Publisher time cannot establish eligibility as of the report")
    digest = sha256(raw).hexdigest()
    return dict(document, tier=tier, sha256=digest, source_id="article_" + digest[:20])


def qualify_claim(document, candidate, *, roster=()):
    """Reapply the original quote-length, literal text, and subject/field gates."""
    quote = candidate.get("quote", "")
    if not 15 <= len(quote) <= 480 or quote not in document["text"]:
        raise ValueError("Claim requires a literal quote from the qualified article")
    source = document["source_id"]
    claim = dict(candidate, tier=document["tier"], effective_at=document["published_at"],
                 source_ids=[source], origin_id=source)
    reason = unsupported_claim_reason(claim, roster)
    if reason:
        raise ValueError(reason)
    return claim
