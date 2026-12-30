"""Get paper pages from Firecrawl, or from files saved by an earlier run."""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import quote

from paper_meta.extract import clean_doi, has_paper_tags, page_tags, page_url, split_url
from paper_meta.fill import JSON_FORMAT

RETRY_WAITS = [10, 30]  # seconds, after "too many requests"
_ARXIV = re.compile(r"(?:arxiv(?::\s*|\s+))?(\d{4}\.\d{4,5}(?:v\d+)?|[a-z-]+(?:\.[a-z]{2})?/\d{7}(?:v\d+)?)", re.I)


class PageError(Exception):
    """One page could not be read. The others may still work."""


class RunError(Exception):
    """No point in going on: missing key, no credits left, unreadable input."""


def unwrap(ref: str) -> str:
    """Without surrounding space, and without the <> that mail and Markdown put around links."""
    ref = ref.strip()
    return ref[1:-1].strip() if ref.startswith("<") and ref.endswith(">") else ref


def target_url(ref: str) -> str:
    """Address to scrape for a DOI, an arXiv id or a URL."""
    ref = unwrap(ref)
    doi = clean_doi(ref)
    if doi:
        return "https://doi.org/" + quote(doi, safe="/:;()")
    m = _ARXIV.fullmatch(ref)
    if m:
        return f"https://arxiv.org/abs/{m[1]}"
    if re.fullmatch(r"https?://\S+", ref, re.I) and "." in (split_url(ref).hostname or ""):
        return ref
    raise ValueError(f"not a DOI, arXiv id or URL: {ref}")


def make_client():
    key = os.environ.get("FIRECRAWL_API_KEY", "").strip()
    if not key:
        raise RunError("FIRECRAWL_API_KEY is not set (get a key at https://www.firecrawl.dev/app/api-keys)")
    try:
        from firecrawl import Firecrawl
    except ImportError:
        raise RunError("the Firecrawl SDK is not installed, run: pip install firecrawl-py") from None
    return Firecrawl(api_key=key)


def scrape(client, ref: str, fill: bool = False, sleep=time.sleep) -> dict:
    """Scrape one page. 1 credit, or 5 with fill because that asks for the JSON format too."""
    url = target_url(ref)
    formats = ["markdown", JSON_FORMAT] if fill else ["markdown"]
    waits = list(RETRY_WAITS)
    while True:
        try:
            doc = client.scrape(url, formats=formats, timeout=60_000)
            break
        except Exception as e:
            # SDK errors carry the HTTP status, connection errors from requests are OSErrors.
            if not hasattr(e, "status_code") and not isinstance(e, OSError):
                # an answer the SDK can't parse fails in one of these ways, anything else is a bug
                if isinstance(e, (AttributeError, KeyError, TypeError, ValueError)):
                    text = " ".join(str(e).split())[:200]
                    raise PageError(f"the answer could not be read: {type(e).__name__}: {text}") from e
                raise
            status = getattr(e, "status_code", None)
            if status == 401:
                raise RunError("Firecrawl did not accept the API key") from e
            if status == 402:
                raise RunError("not enough Firecrawl credits left") from e
            if status == 429 and waits:
                sleep(waits.pop(0))
                continue
            raise PageError(" ".join(str(e).split())[:300] or type(e).__name__) from e
    page = {"input": ref, "url": url, "markdown": doc.markdown or "", "metadata": doc.metadata_dict}
    if fill:
        page["json"] = doc.json
    return page


def check(page: dict) -> None:
    """Raise PageError if the site answered with an error or nothing at all."""
    meta = page["metadata"]
    status = meta.get("statusCode") or meta.get("status_code")
    if isinstance(status, int) and status >= 400:
        raise PageError(f"the site answered HTTP {status}")
    if not page["markdown"].strip() and not has_paper_tags(page_tags(meta)):
        raise PageError("the page came back empty")


def save(page: dict, folder: Path) -> Path:
    ref = page["input"]
    slug = re.sub(r"[^a-z0-9]+", "-", re.sub(r"^https?://", "", ref.lower())).strip("-")[:60]
    name = f"{slug}-{hashlib.sha1(ref.encode()).hexdigest()[:8]}"
    failed = folder / f"{name}.error.json"
    # a failure has its own file, so that it never replaces a page that was paid for
    path = failed if "error" in page else folder / f"{name}.json"
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(page, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if path != failed and failed.exists():
        failed.unlink()
    return path


def load(path: Path) -> dict:
    """Read a page or a failure written by save(), or a raw /v2/scrape response."""
    try:
        page = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise RunError(f"{path}: {e}") from None
    if isinstance(page, dict) and isinstance(page.get("data"), dict):
        page = page["data"]
    if isinstance(page, dict) and all(isinstance(page.get(k), str) for k in ("input", "url", "error")):
        return page
    if not (isinstance(page, dict) and isinstance(page.get("metadata"), dict)
            and isinstance(page.get("markdown") or "", str) and isinstance(page.get("input", ""), str)):
        raise RunError(f"{path}: not a saved page")
    page = {**page, "markdown": page.get("markdown") or ""}
    page["url"] = page_url(page)
    page.setdefault("input", page["url"] or path.name)
    return page
