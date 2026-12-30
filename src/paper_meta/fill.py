"""Fill gaps from Firecrawl's JSON format, keeping only values that can be found on the page."""
from __future__ import annotations

from paper_meta.extract import (FIELDS, _DOI, _name, _trim, availability_links, clean_doi, clean_text, finish,
                                iso_date, license_id, links, page_url, plain, url_key, without_references, words)

LISTS = {"authors", "availability_links"}

JSON_FORMAT = {
    "type": "json",
    "prompt": ("This is the page of one research paper. Copy these values about that paper exactly as they are written "
               "on the page. Do not rephrase, reformat, translate or guess. Use null for anything the page does not "
               "state. Ignore the reference list and links to other papers. published is the publication date, not the "
               "date received or accepted. license is the licence of the paper itself, as its URL or a short name "
               "like CC BY 4.0. availability_links are the URLs where the authors say their data or code can be "
               "found."),
    "schema": {
        "type": "object",
        "properties": {f: {"type": "array", "items": {"type": "string"}} if f in LISTS else {"type": "string"}
                       for f in FIELDS},
    },
}

BLANKS = {"", "n a", "na", "none", "null", "nil", "unknown", "missing", "not available", "not stated", "not specified",
          "not provided", "not found", "not given", "not mentioned", "not applicable", "no license", "no licence"}


# the reference list has other papers' values for these
_NOT_FROM_REFERENCES = {"title", "authors", "journal", "published", "doi", "license"}


def fill(rec: dict, page: dict) -> dict:
    """Use page["json"] for the fields still missing. What fails the check goes to rec["rejected"]."""
    answer = page.get("json")
    if not isinstance(answer, dict):
        return rec
    md = page.get("markdown") or ""
    whole, body = _Checker(md), _Checker(without_references(md))
    for field in rec["missing"]:
        said = _said(answer.get(field), field in LISTS)
        if not said:
            continue
        check = body if field in _NOT_FROM_REFERENCES else whole
        if field == "availability_links":
            if availability_links(md, page_url(page), rec["doi"])[1]:
                continue  # the page has the section and it names no links, so these come from somewhere else
            good = [u for u in said if check.url(u)]
            bad = [u for u in said if u not in good]
        else:
            good = check.value(field, said)
            bad = None if good else said
        if good:
            rec[field] = good
            rec["sources"][field] = "json format"
        if bad:
            rec["rejected"][field] = bad
    return finish(rec)


def _said(value, as_list: bool):
    """The answer without placeholders like "N/A"."""
    values = value if isinstance(value, list) else [value]
    values = [v.strip() for v in values if isinstance(v, str) and " ".join(words(v)) not in BLANKS]
    if as_list:
        return values
    return values[0] if len(values) == 1 else None


class _Checker:
    def __init__(self, md: str):
        self.text = f" {' '.join(words(plain(md)))} "
        self.urls = {url_key(u) for u in links(md)}
        found = [_trim(m) for m in _DOI.findall(plain(md))] + links(md)
        self.dois = {clean_doi(d) for d in found} - {None}

    def stated(self, s: str) -> bool:
        w = words(clean_text(s))
        return bool(w) and f" {' '.join(w)} " in self.text

    def url(self, s: str) -> bool:
        return s.startswith(("http://", "https://")) and url_key(s) in self.urls

    def value(self, field: str, said):
        """The value in the form a record uses, or None if the page does not back it up."""
        if field == "authors":
            names = [_name(a) if self.stated(a) else None for a in said]
            return names if all(names) else None  # half an author list is worse than none
        if field == "doi":
            doi = clean_doi(said)
            return doi if doi in self.dois else None
        if field == "pdf_url":
            return said if self.url(said) else None
        if field == "license" and self.url(said):
            return license_id(said)
        if not self.stated(said):
            return None
        return {"published": iso_date, "license": license_id}.get(field, clean_text)(said)
