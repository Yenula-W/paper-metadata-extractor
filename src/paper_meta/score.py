"""Compare records with checked values, field by field."""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

from paper_meta.extract import FIELDS, SUFFIXES, clean_doi, iso_date, url_key, words
from paper_meta.pages import target_url

OUTCOMES = ["correct", "wrong", "missed", "invented", "blank"]


def ref_key(ref: str) -> str:
    try:
        return url_key(target_url(ref))
    except ValueError:
        return ref.strip()


def _person(name: str):
    """First initial and surname, so that "Jan K. Berg" and "J. Berg" agree."""
    name = "".join(c for c in unicodedata.normalize("NFKD", name) if not unicodedata.combining(c))
    parts = words(name)
    while len(parts) > 2 and parts[-1] in SUFFIXES:
        parts.pop()
    return (parts[0][0], parts[-1]) if parts else ()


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
    if field == "journal":
        got, want = (re.sub(r"^the\s", "", s.strip().replace("&", " and "), flags=re.I) for s in (got, want))
    return words(got) == words(want)


def outcome(field: str, got, want) -> str:
    if want is None:
        return "invented" if got else "blank"
    if not got:
        return "missed"
    return "correct" if same(field, got, want) else "wrong"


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
            kind = list if field in ("authors", "availability_links") else str
            if want is not None and not (isinstance(want, kind) and want):
                raise ValueError(f"{ref}: {field} should be a {'list' if kind is list else 'string'}, or null "
                                 "when the page does not state it")
            if field == "published" and want and iso_date(want) != want:
                raise ValueError(f"{ref}: published should be YYYY, YYYY-MM or YYYY-MM-DD, not {want!r}")


def score(records: list[dict], truth: dict) -> dict:
    """truth: {doi or url: {field: value}}. null means the page does not state it, no key means not checked."""
    check_truth(truth)
    by_ref = {ref_key(r["input"]): r for r in records}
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
    return {"papers": len(truth), "unread": unread, "fields": counts, "mismatches": mismatches}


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
