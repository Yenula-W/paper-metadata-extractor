"""Invented pages in the shape Firecrawl returns, and a stand-in for its client."""
import copy

URL = "https://journal.example.org/articles/1"
DOI = "10.5555/test.1"

TAGS = {
    "citation_title": "Moss on north walls",
    "citation_author": ["Berg, Jan K.", "Ada Osei"],
    "citation_journal_title": "Journal of Walls",
    "citation_publication_date": "2022/05/03",
    "citation_doi": DOI,
    "citation_abstract": "We looked at moss on 40 walls.",
    "citation_pdf_url": "https://journal.example.org/articles/1.pdf",
    "dc.rights": "https://creativecommons.org/licenses/by/4.0/",
}
BODY = """# Moss on north walls

Jan K. Berg, Ada Osei

## Data availability

Counts are at <https://doi.org/10.5555/data.1>.

## References

1. Something else. https://doi.org/10.5555/other.9
"""


def page(markdown=BODY, drop=(), url=URL, **tags):
    """A complete page. `drop` removes tags, keyword arguments add or replace them ("__" stands for ".")."""
    meta = {k: v for k, v in copy.deepcopy(TAGS).items() if k not in drop}
    meta.update({k.replace("__", "."): v for k, v in tags.items()})
    return {"input": DOI, "url": url, "markdown": markdown, "metadata": {**meta, "url": url, "statusCode": 200}}


def bare(markdown="", **metadata):
    """A page with only the given metadata."""
    return {"input": URL, "url": URL, "markdown": markdown, "metadata": {"url": URL, "statusCode": 200, **metadata}}


def article(**fields):
    return {"@context": "https://schema.org", "@type": "ScholarlyArticle", **fields}


class Doc:
    """The attributes of the SDK's Document that the tool reads."""

    def __init__(self, page):
        self.markdown = page["markdown"]
        self.metadata_dict = page["metadata"]
        self.json = page.get("json")


class ApiError(Exception):
    def __init__(self, message, status_code=None):
        super().__init__(message)
        self.status_code = status_code


class Client:
    """Hands out the given answers in order and remembers the calls. Exceptions are raised."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def scrape(self, url, *, formats=None, timeout=None):
        self.calls.append((url, formats))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return Doc(answer)
