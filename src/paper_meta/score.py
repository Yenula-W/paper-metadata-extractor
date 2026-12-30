"""Compare records with checked values, field by field."""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

from paper_meta.extract import FIELDS, SUFFIXES, clean_doi, iso_date, url_key, words
from paper_meta.pages import target_url

OUTCOMES = ["correct", "wrong", "missed", "invented", "blank"]
_LISTS = ("authors", "availability_links")
_GROUP = {"collaboration", "committee", "consortium", "group", "initiative", "investigators", "network", "team"}
# the addresses of one arXiv paper; a version number stays part of the key
_ARXIV_KEY = re.compile(
    r"(?:doi\.org/10\.48550/arxiv\.|(?:export\.)?arxiv\.org/(?:abs|pdf|html)/)([^?]+?)(?:\.pdf)?(?:\?.*)?", re.I)


def ref_key(ref: str) -> str:
    """The same for every way of writing one paper."""
    try:
        key = url_key(target_url(ref))
    except ValueError:
        return ref.strip()
    m = _ARXIV_KEY.fullmatch(key)
    return f"arxiv:{m[1].lower()}" if m else key


def _person(name: str):
    """First initial and surname, so that "Jan K. Berg" and "J. Berg" agree. Groups keep their whole name."""
    name = "".join(c for c in unicodedata.normalize("NFKD", name) if not unicodedata.combining(c))
    parts = words(name)
    if _GROUP.intersection(parts):
        return tuple(parts[1:] if parts[0] == "the" else parts)
    while len(parts) > 2 and parts[-1] in SUFFIXES:
        parts.pop()
    return (parts[0][0], parts[-1]) if parts else ()


def _title(s: str) -> list[str]:
    for sign, word in (("+", " plus "), ("<", " lessthan "), (">", " greaterthan ")):
        s = s.replace(sign, word)
    return words(s)


def same(field: str, got, want) -> bool:
    if field == "authors":
        return [_person(a) for a in got] == [_person(a) for a in want]
    if field == "availability_links":
        return {url_key(u) for u in got} == {url_key(u) for u in want}
    if field == "pdf_url":
        return url_key(got) == url_key(want)
    if field == "published":
        return got.startswith(want)  # more precise than the label is fine, less is not
    if field == "doi":
        return clean_doi(got) == clean_doi(want)
    if field == "license":
        return got.casefold() == want.casefold()
    if field == "abstract":
        if " ... " in want:  # shortened: only the two ends can be compared
            first, last = (words(part) for part in want.split(" ... ", 1))
            got = words(got)
            return got[:len(first)] == first and got[-len(last):] == last
        got, want = words(got), words(want)
        # an extra line at the end hardly moves the ratio, so both ends have to agree as well
        ends = got[:3] == want[:3] and got[-3:] == want[-3:]
        return ends and SequenceMatcher(None, got, want, autojunk=False).ratio() >= 0.9
    if field == "title":
        return _title(got) == _title(want)
    if field == "journal":
        got, want = (re.sub(r"^the\s", "", s.strip().replace("&", " and "), flags=re.I) for s in (got, want))
    return words(got) == words(want)


def outcome(field: str, got, want) -> str:
    if want is None:
        return "invented" if got else "blank"
    if not got:
        return "missed"
    return "correct" if same(field, got, want) else "wrong"


def _kind(field: str) -> str:
    return "list of strings" if field in _LISTS else "string"


def _typed(field: str, value) -> bool:
    if field in _LISTS:
        return isinstance(value, list) and all(isinstance(v, str) for v in value)
    return isinstance(value, str)


def _by_ref(records: list[dict]) -> dict:
    by_ref = {}
    for rec in records:
        ref = rec["input"]
        if not isinstance(ref, str):
            raise ValueError(f"a record's input should be a string, not {ref!r}")
        for field in FIELDS:
            if rec.get(field) is not None and not _typed(field, rec[field]):
                raise ValueError(f"{ref}: {field} should be a {_kind(field)}")
        if ref_key(ref) in by_ref:
            raise ValueError(f"there are two records for {ref}")
        by_ref[ref_key(ref)] = rec
    return by_ref


def check_truth(truth) -> None:
    if not isinstance(truth, dict) or not all(isinstance(v, dict) for v in truth.values()):
        raise ValueError("truth file should be an object with one object of fields per paper")
    seen = set()
    for ref, labels in truth.items():
        if ref_key(ref) in seen:
            raise ValueError(f"{ref} is listed twice")
        seen.add(ref_key(ref))
        for field, want in labels.items():
            if field not in FIELDS:
                raise ValueError(f"{ref}: unknown field {field!r}")
            if want is not None and not (_typed(field, want) and want):
                raise ValueError(f"{ref}: {field} should be a {_kind(field)}, or null "
                                 "when the page does not state it")
            if field == "published" and want and iso_date(want) != want:
                raise ValueError(f"{ref}: published should be YYYY, YYYY-MM or YYYY-MM-DD, not {want!r}")


def score(records: list[dict], truth: dict) -> dict:
    """truth: {doi or url: {field: value}}. null means the page does not state it, no key means not checked."""
    check_truth(truth)
    by_ref = _by_ref(records)
    labelled = {ref_key(ref) for ref in truth}
    unlabelled = [rec["input"] for key, rec in by_ref.items() if key not in labelled]
    counts = {f: dict.fromkeys(OUTCOMES, 0) for f in FIELDS}
    mismatches, unread = [], []
    for ref, labels in truth.items():
        rec = by_ref.get(ref_key(ref))
        if rec is None or rec.get("error"):
            unread.append(ref)
        for field, want in labels.items():
            if ref in unread:
                # a page that was never read gets no credit for leaving fields blank
                if want is not None:
                    counts[field]["missed"] += 1
                continue
            got = rec.get(field)
            result = outcome(field, got, want)
            counts[field][result] += 1
            if result not in ("correct", "blank"):
                mismatches.append({"input": ref, "field": field, "outcome": result, "got": got, "want": want})
    for c in counts.values():
        c["precision"] = _ratio(c["correct"], c["wrong"] + c["invented"])
        c["recall"] = _ratio(c["correct"], c["wrong"] + c["missed"])
    return {"papers": len(truth), "unread": unread, "unlabelled": unlabelled, "fields": counts, "mismatches": mismatches}


def _ratio(good: int, bad: int) -> float | None:
    return good / (good + bad) if good + bad else None


def table(result: dict) -> str:
    columns = OUTCOMES + ["precision", "recall"]
    lines = [" " * 20 + "".join(f"{c:>10}" for c in columns)]
    for field, c in result["fields"].items():
        cells = [f"{c[k]:>10}" for k in OUTCOMES]
        cells += [f"{'-' if c[k] is None else format(c[k], '.2f'):>10}" for k in ("precision", "recall")]
        lines.append(f"{field:<20}" + "".join(cells))
    return "\n".join(lines)
