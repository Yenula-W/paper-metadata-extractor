"""Turn one scraped paper page into a metadata record."""
from __future__ import annotations

import html
import re
import unicodedata
from datetime import date
from urllib.parse import unquote, urljoin, urlsplit

FIELDS = ["title", "authors", "journal", "published", "doi", "abstract", "license", "pdf_url", "availability_links"]

# Tags to try for each field, best first. Names are lower case, "dc:title" is read as "dc.title".
# <title> and og:title are left out: they carry site names, and a bot check page has them too.
TAGS = {
    "title": ["citation_title", "eprints.title", "dc.title", "dcterms.title", "json-ld name", "json-ld headline"],
    "authors": ["citation_author", "citation_authors", "eprints.creators_name", "dc.creator", "dcterms.creator",
                "json-ld author"],
    "journal": ["citation_journal_title", "prism.publicationname", "prism.publication.name", "json-ld ispartof",
                "citation_conference_title"],
    "doi": ["citation_doi", "prism.doi", "dc.identifier.doi", "dc.identifier", "json-ld identifier", "json-ld sameas",
            "json-ld @id"],
    "abstract": ["citation_abstract", "eprints.abstract", "dcterms.abstract", "json-ld abstract"],
    "license": ["dcterms.license", "dc.rights", "dcterms.rights", "json-ld license"],
    "pdf_url": ["citation_pdf_url"],
}

# Dates are different: the earliest one in the first group that has any. Publishers use "publication date" for
# the issue and "online date" for the article, arXiv uses "online date" for the latest version and Frontiers for the
# day of acceptance. JSON-LD, on sites that have it, agrees with the date printed on the page, so it goes first.
DATE_TAGS = [
    ["json-ld datepublished"],
    ["citation_publication_date", "citation_online_date", "citation_date"],
    ["dc.date.issued", "dcterms.issued", "prism.publicationdate", "dc.date"],
    ["article:published_time"],
]

SUFFIXES = {"jr", "sr", "ii", "iii", "iv"}
_DEGREES = {"PhD", "DPhil", "MD", "MSc", "BSc", "MPH", "MBBS", "DSc", "RN", "FRCP"}  # Md and Ma are names
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_MONTH = re.compile(r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
                    r"sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b", re.I)

# Only real markup, so that "p < 0.05 and q > 2" survives.
_INLINE = "a|b|i|u|em|strong|sub|sup|span|small|italic|bold|sc"
_BLOCK = "p|br|div|section|sec|title|h[1-6]|ul|ol|li|list|list-item"
_ATTRS = r"""(?:\s+[\w:-]+\s*=\s*(?:"[^"]*"|'[^']*'))*\s*/?"""
_INLINE_TAG = re.compile(rf"</?(?:jats:)?(?:{_INLINE}){_ATTRS}>", re.I)
_BLOCK_TAG = re.compile(rf"</?(?:jats:)?(?:{_BLOCK}){_ATTRS}>", re.I)

_DOI = re.compile(r"10\.\d{4,9}(?:\.\d+)*/\S+")
_CC_URL = re.compile(r"creativecommons\.org/(?:licenses|publicdomain)/([a-z-]+)/(\d\.\d)"
                     r"(?:/([a-z]{2,3})(?![\w.]))?", re.I)
_CC_TEXT = re.compile(r"\bCC[\s-]?(0(?!\d)|BY(?:[\s-]NC)?(?:[\s-](?:ND|SA))?)(?![A-Za-z-])(?:[\s-]*v?(\d\.\d))?", re.I)
_CC_LONG = re.compile(r"\bCreative Commons[\s,:-]+Attribution((?:[\s,/-]+(?:Non-?\s?Commercial|"
                      r"No-?\s?Deriv(?:ative|s)*|Share-?\s?Alike)(?:\s+Works)?)*)"
                      r"(?:\s+(?:International|Licen[sc]e))*(?:\s+v?(\d\.\d))?", re.I)
_CC_NAMES = {"by", "by-nc", "by-nd", "by-sa", "by-nc-nd", "by-nc-sa"}
# words that may stand between "this article" and "is licensed under"
_FILLER = (r"(?:[\s,:-]+(?:is|was|has|been|an?|open|access|article|and|also|hereby|freely|available|"
           r"that|which|made|published|distributed|licen[sc]ed)\b){0,12}?")
# The sentence that licenses the paper itself. Pages also have licences for figures, data and the site.
# The first group is there for "the data used in this work is distributed under".
_LICENSED = re.compile(r"(?-i:\b([a-z]+)\s+)?\bthis (?:is an? )?(?:open[ -]access )?"
                       r"(?:article|work|paper|preprint|manuscript|publication)"
                       + _FILLER + r"(?:\s*,[^,.]{1,60},)?" + _FILLER +
                       r"[\s,]+(?:licen[sc]ed|distributed|published|made available)\b"
                       r"(?:(?!\b(?:data\w*|code|software|figures?|images?|not)\b)[^.]){0,60}?\b(?:under|with)\b"
                       r"((?:(?!\.\s).){0,300})", re.I)
_NOT_THE_PAPER = re.compile(r"\b(?:data\w*|code|software|figures?|images?|photo\w*|tables?|videos?|supplementa\w+|"
                            r"adapted|reproduced|reprinted)\b", re.I)

_HEADING = re.compile(r"\s{0,3}(#{1,6})\s+(.+?)[\s#]*$")
# eLife folds its sections, so most titles come out as "[**Results**](https://elifesciences.org/articles/32822#)"
_FOLD = re.compile(r"\s{0,3}\[(?:\*\*|__)([^*_\[\]]+)(?:\*\*|__)\]\([^\s()]*#[^\s()]*\)\s*$")
_LEAD = re.compile(r"\s*(?:\*\*|__)([^*_]+?)[:.]?\s*(?:\*\*|__)[:.]?(.*)$")
_LINK = re.compile(r"(?<!!)\[((?:\\[\s\S]|[^\[\]\\]|\[[^\[\]]*\])*)\]"
                   r"\(\s*<?((?:[^\s()<>]|\([^\s()]*\))*)>?(?:\s+\"[^\"]*\")?\s*\)")
_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_BARE_URL = re.compile(r"https?://[^\s<>\[\]\"|]+")

_IS_AVAILABLE = re.compile(r"\b(?:is|are)\b.{0,80}?\bavailable\b", re.I)
_SENTENCE_END = re.compile(r"(?<=[.?!])\s+(?=[A-Z])")
_AVAILABILITY = {"availability", "accessibility", "deposition", "accession", "sharing"}
_AVAILABILITY_FILLER = set("data code codes software source materials material resource resources supporting "
                           "underlying research analysis numbers statement statements declaration access "
                           "requirements implementation and or of the".split())
_ABSTRACT_PARTS = set("background objective objectives aim aims purpose introduction context motivation methods method "
                      "design setting participants materials and results findings conclusion conclusions discussion "
                      "interpretation significance summary main".split())
_AFTER_ABSTRACT = re.compile(r"(?:how to )?cite (?:this|as)\b|"
                             r"(?:key ?words|citation|issue section|anthology id|subjects?|topics?)\s*(?::|$)", re.I)
_CODE_LINK = re.compile(r"(?:software|source code|code|data) (?:repository|archive)", re.I)
_PDF_LINK_FILLER = set("download view open article full text the this".split())
_ARXIV_LICENSE = "http://arxiv.org/licenses/nonexclusive-distrib/1.0/"
_GROUP = re.compile(r"\b(?:universit\w+|cent(?:er|re)s?|institutes?|organi[sz]ation|school|society|consortium|"
                    r"collaboration|department|ministry|hospital|college|group|network|agency|committee|council|"
                    r"association|foundation)\b", re.I)
# "Abstract We looked at" has a label in front, "Abstract Syntax Trees are" doesn't
_ABSTRACT_LABEL = re.compile(r"^(?:(?:Abstract|ABSTRACT)"
                             r"(?:\s*[:.\u2013\u2014]\s*|\s+(?=(?:We|The|This|These|In|Our|Here|A|An|It|"
                             r"Background|Motivation|Objectives?|Introduction|Purpose|Aims?|Summary|Recent|Many)\b))"
                             r"|Author summary(?:\s*[:.\u2013\u2014]\s*|\s+(?=[^\sa-z])))")
_REFERENCES = re.compile(r"[\d.\s]*(?:references|bibliography|literature cited|works cited)[\s:.]*$", re.I)
_LICENSE_HOSTS = {"creativecommons.org", "opensource.org", "gnu.org"}


# ---- text ----

def clean_text(s: str) -> str:
    s = html.unescape(s)
    s = _INLINE_TAG.sub("", _BLOCK_TAG.sub(" ", s))
    return re.sub(r"\s+", " ", s).strip()


def words(s: str) -> list[str]:
    """Lower case words without punctuation, for comparing two versions of the same text."""
    s = unicodedata.normalize("NFKC", s).casefold()
    return re.findall(r"[^\W_]+", s)


def plain(md: str) -> str:
    """Markdown to text: link targets, images and emphasis marks go, words stay."""
    md = _LINK.sub(r"\1", _IMAGE.sub("", md))
    md = re.sub(r"(?<!\\)[*`]+", "", md)
    md = re.sub(r"(?<![\w\\])_+(?=\S)|(?<=[^\s\\])_+(?!\w)", "", md)
    return clean_text(_unescape(md))


def _unescape(md: str) -> str:
    return re.sub(r"\\([\\`*_{}\[\]()#+.!<>~|&-])", r"\1", md)


# ---- single values ----

def clean_doi(s: str) -> str | None:
    """The DOI if the whole string is one, bare or as doi:... or a doi.org link."""
    s = html.unescape(s).strip()
    link = re.match(r"(?:https?://)?(?:dx\.|www\.)?doi\.org/(.*)", s, re.I)
    if link:
        s = unquote(re.split(r"[?#]", link[1])[0])
    s = re.sub(r"^(?:info:doi/|doi:?\s*(?=10\.))", "", s, flags=re.I)
    if "%2f" in s.lower():
        s = unquote(s)
    if not _DOI.fullmatch(s):
        return None
    return _trim(s).lower()


def _trim(s: str) -> str:
    """Drop punctuation that belongs to the sentence around a DOI or URL."""
    while s:
        if s[-1] in ".,;:!?'\"*":
            s = s[:-1]
        elif (s[-1] == ")" and s.count(")") > s.count("(")) or (s[-1] == "]" and s.count("]") > s.count("[")):
            s = s[:-1]
        else:
            break
    return s


def iso_date(s: str) -> str | None:
    """YYYY, YYYY-MM or YYYY-MM-DD, never more precise than the input."""
    s = s.strip(" \t\r\n.,;")
    m = (re.fullmatch(r"(\d{4})(?:[-/.](\d{1,2})(?:[-/.](\d{1,2})(?:[T\s].*)?)?)?", s)
         or re.fullmatch(r"(\d{4})(\d\d)(\d\d)", s))
    if m:
        return _ymd(m[1], m[2], m[3])
    m = re.match(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})(?!\d)", s)
    if m:
        a, b = int(m[1]), int(m[2])
        if a > 12 or a == b:
            return _ymd(m[3], b, a)
        # 03/04/2021 is March or April depending on the country, so keep the year only
        return _ymd(m[3], a, b) if b > 12 else _ymd(m[3])
    years = set(re.findall(r"(?<!\d)(?:1[6-9]|20)\d\d(?!\d)", s))
    if len(years) != 1:
        return None
    year = years.pop()
    months = _MONTH.findall(s)
    if len(months) != 1:
        return _ymd(year)
    before = re.search(rf"(?<!\d)(\d{{1,2}})(?:st|nd|rd|th)?[\s.,-]*{months[0]}\b", s)
    after = re.search(rf"\b{months[0]}[\s.,-]*(\d{{1,2}})(?!\d)", s)
    day = (before or after)[1] if bool(before) != bool(after) else None
    return _ymd(year, MONTHS.index(months[0][:3].lower()) + 1, day)


def _ymd(y, m=None, d=None) -> str | None:
    y, m, d = int(y), int(m or 0), int(d or 0)
    if not 1600 <= y <= date.today().year + 2:
        return None
    if not 1 <= m <= 12:
        return f"{y}"
    try:
        return date(y, m, d).isoformat()
    except ValueError:
        return f"{y}-{m:02d}"


def license_id(s: str) -> str | None:
    """SPDX style id for a Creative Commons licence, given its URL or name.

    arXiv's own licence has no such id and stays a URL. Anything else is None.
    """
    if "arxiv.org/licenses/nonexclusive-distrib/" in s:
        return _ARXIV_LICENSE
    found = {_cc(*m) for m in _CC_URL.findall(s)}
    if not found:
        s = re.sub(r"[\u2010-\u2013]", "-", s)
        found = {_cc(*m) for m in _CC_TEXT.findall(s)} | {_cc(_cc_short(m[0]), m[1]) for m in _CC_LONG.findall(s)}
    found.discard(None)
    # "Creative Commons Attribution License (CC BY 4.0)" names one licence, not two
    found = {a for a in found if not any(_adds_version(b, a) for b in found)}
    return found.pop() if len(found) == 1 else None


def _cc_short(terms: str) -> str:
    """" Non-Commercial-NoDerivs" to "by-nc-nd"."""
    terms = re.sub(r"[^a-z]", "", terms.lower())
    short = {"noncommercial": "-nc", "noderiv": "-nd", "sharealike": "-sa"}
    return "by" + "".join(short[term] for term in short if term in terms)


def _adds_version(a: str, b: str) -> bool:
    """Whether a is b plus a version: CC-BY-4.0 and CC-BY, but not CC-BY-NC and CC-BY."""
    return a.startswith(f"{b}-") and a[len(b) + 1].isdigit()


def _cc(name: str, version: str, region: str = "") -> str | None:
    name = re.sub(r"\s", "-", name.lower())
    if name in ("0", "zero"):
        return "CC0-1.0"
    if name == "mark":
        return "CC-PDM-1.0"
    return "-".join(p for p in ("CC", name.upper(), version, region.upper()) if p) if name in _CC_NAMES else None


def _name(s: str) -> str | None:
    """'Last, First' to 'First Last'. None if the commas could mean something else."""
    s = clean_text(s).strip(" ,")
    parts = [p.strip() for p in s.split(",")]
    if len(parts) > 1 and _GROUP.search(s):
        # "University of California, San Francisco" stays, "Jane Smith, University of Oxford" has two things in it
        return s if _GROUP.search(parts[0]) else None
    while (len(parts) > 2 or " " in parts[0]) and parts[-1].replace(".", "") in _DEGREES:
        parts.pop()
    suffix = []
    while len(parts) > 1 and parts[-1].lower().replace(".", "") in SUFFIXES:
        suffix.insert(0, parts.pop())
    # "A. Smith, B. Jones" in one tag is a list of people, not "Last, First"
    if len(parts) > 2 or (len(parts) == 2 and re.search(r"\b\w\.\s*\w", parts[0])):
        return None
    name = " ".join(parts[::-1] + suffix)
    return name if re.search(r"[^\W\d_]", name) else None


def _people(s: str) -> list[str]:
    """The names in "Jane Smith, Bob Jones, Ada Osei". Empty if any part is no full name."""
    parts = [re.sub(r"^(?:and|&) ", "", p.strip()) for p in s.split(",")]
    parts = [p for p in parts if p and p.replace(".", "") not in _DEGREES]
    if any(" " not in p or p.lower().startswith("et al") or _GROUP.search(p) for p in parts):
        return []
    return parts


# ---- page tags ----

def page_tags(metadata: dict) -> dict[str, list[str]]:
    """Firecrawl metadata with lower case names and every value as a list, plus the article's JSON-LD."""
    tags: dict[str, list[str]] = {}
    for name, value in metadata.items():
        if name == "jsonLd":
            continue
        name = re.sub(r"^(dc|dcterms|prism|eprints):", r"\1.", name.strip().lower())
        name = re.sub(r"^bepress_", "", name)
        for v in value if isinstance(value, list) else [value]:
            if isinstance(v, str) and v.strip():
                tags.setdefault(name, []).append(v)
    articles = list(_articles(metadata.get("jsonLd")))
    if len(articles) == 1:  # with several there is no telling which one the page is about
        for key, value in articles[0].items():
            values = [v for v in _ld_values(key, value) if v.strip()]
            if values:
                tags[f"json-ld {key.lower()}"] = values
    return tags


def has_paper_tags(tags: dict) -> bool:
    return any(t.startswith(("citation_", "json-ld ", "eprints.", "dc.", "dcterms.", "prism.")) for t in tags)


def _articles(node):
    # Only follow the page's own structure. "citation" and "isPartOf" hold other papers.
    if isinstance(node, list):
        for n in node:
            yield from _articles(n)
    elif isinstance(node, dict):
        if any(t.endswith("ScholarlyArticle") for t in _types(node)):
            yield node
        else:
            yield from _articles(node.get("@graph"))
            yield from _articles(node.get("mainEntity"))


def _types(node: dict) -> set[str]:
    kinds = node.get("@type")
    return {str(k) for k in (kinds if isinstance(kinds, list) else [kinds])}


def _ld_values(key: str, value) -> list[str]:
    if isinstance(value, list):
        return [s for v in value for s in _ld_values(key, v)]
    if isinstance(value, str):
        return [value]
    if not isinstance(value, dict):
        return []
    if key == "author":
        name = value.get("name") or f"{value.get('givenName') or ''} {value.get('familyName') or ''}"
        # a nameless author has to stay visible, _name() then turns the whole list down
        return [name if isinstance(name, str) and name.strip() else "?"]
    if key == "isPartOf":
        if "Periodical" not in _types(value) and _types(value) & {"PublicationIssue", "PublicationVolume"}:
            return _ld_values(key, value.get("isPartOf"))
        return [value["name"]] if isinstance(value.get("name"), str) else []
    return next(([value[k]] for k in ("@value", "value", "url", "@id") if isinstance(value.get(k), str)), [])


def _authors(tags: dict, tag: str) -> list[str] | None:
    raw = [clean_text(v) for v in tags[tag]]
    if len(raw) == 1 and ";" not in raw[0] and "," in raw[0]:
        people = _people(raw[0])
        if len(people) > 2 or (len(people) == 2 and tag == "citation_authors"):
            return people
        if len(people) == 2 or tag == "citation_authors":
            return None  # "Jane Smith, Bob Jones" or "García Márquez, Gabriel José", no way to know
    names = [_name(part) for v in raw for part in v.split(";") if part.strip(" ,")]
    if not names or None in names:
        return None
    # Some pages print the whole block of tags twice. Two co-authors can share a name, so don't just dedupe.
    half = len(names) // 2
    if names[:half] == names[half:] and (half > 1 or len(tags.get("citation_title", [])) > 1):
        names = names[:half]
    return names


def _abstract(s: str) -> str | None:
    s = re.sub(r"^\s*(?:<[^>]+>\s*)+(?:abstract|author summary)[\s.:]*</", "</", s, flags=re.I)  # a heading of its own
    s = _ABSTRACT_LABEL.sub("", clean_text(s))
    if not s or s.endswith(("...", "\u2026", "[...]")):  # cut off by the publisher
        return None
    return s


def _absolute(base_url: str, url: str) -> str | None:
    try:
        url = urljoin(base_url, url)
    except ValueError:
        return None
    return url if re.match(r"https?://", url) and host(url) else None


def _parse(field: str, tag: str, tags: dict, base_url: str):
    if field == "authors":
        return _authors(tags, tag)
    for raw in tags[tag]:
        if field == "doi":
            value = clean_doi(raw)
        elif field == "license":
            value = license_id(raw)
        elif field == "abstract":
            value = _abstract(raw)
        elif field == "pdf_url":
            value = _absolute(base_url, raw.strip().replace("&amp;", "&"))
        else:
            value = clean_text(raw)
        if value:
            return value
    return None


# ---- page text ----

def _heading(line: str) -> tuple[int, str] | None:
    """Level and title. A folded section has no level of its own, 0 stands for that."""
    m = _HEADING.match(line)
    if m:
        return len(m[1]), m[2]
    m = _FOLD.match(line)
    return (0, m[1]) if m else None


def _sections(md: str, wanted, subheading=None):
    """Text under each heading or bold lead-in that `wanted` accepts."""
    lines = md.splitlines()
    for i, line in enumerate(lines):
        head = _heading(line)
        if head:
            if not wanted(plain(head[1])):
                continue
            level = head[0] or 2
            body = []
            for nxt in lines[i + 1:]:
                sub = _heading(nxt)
                if sub and (sub[0] <= level or (subheading and not subheading(plain(sub[1])))):
                    break
                body.append(sub[1] if sub else nxt)
            yield "\n".join(body)
            continue
        lead = _LEAD.match(line)
        if lead and wanted(plain(lead[1])):
            # one paragraph, or the next one when the label sits on its own line
            body = [re.split(r"\*\*[^*]+:\s*\*\*|\*\*[^*]+\*\*:", lead[2])[0]]
            for nxt in lines[i + 1:]:
                if not nxt.strip():
                    if any(b.strip() for b in body):
                        break
                elif _heading(nxt) or _LEAD.match(nxt):
                    break
                body.append(nxt)
            yield "\n".join(body)


def without_references(md: str) -> str:
    """The page minus its reference list, which is full of other papers' titles, names and licenses."""
    kept, level = [], None
    for line in md.splitlines():
        head = _heading(line)
        if head and (level is None or head[0] <= level):
            level = (head[0] or 2) if _REFERENCES.match(plain(head[1])) else None
        if level is None:
            kept.append(line)
    return "\n".join(kept)


def _is_availability(heading: str) -> bool:
    ws = set(re.findall(r"[a-z]+", heading.lower()))
    return bool(ws & _AVAILABILITY) and ws <= _AVAILABILITY | _AVAILABILITY_FILLER


def links(md: str) -> list[str]:
    """http(s) URLs in the order they appear: markdown link targets and bare URLs."""
    found = []

    def take(m):
        found.append((m.start(), _unescape(m[2])))
        # keep the length so that positions of later links stay right
        return " " * len(m[0])

    rest = _LINK.sub(take, _IMAGE.sub(lambda m: " " * len(m[0]), md))
    found += [(m.start(), _trim(_unescape(m[0]))) for m in _BARE_URL.finditer(rest)]
    urls = [u.replace("&amp;", "&") for _, u in sorted(found) if re.match(r"https?://", u) and host(u)]
    return list(dict.fromkeys(urls))


def _target(link: re.Match) -> str:
    return _unescape(link[2]).replace("&amp;", "&")


def split_url(url: str):
    try:
        return urlsplit(url)
    except ValueError:  # "https://[broken"
        return urlsplit("")


def host(url: str) -> str:
    return re.sub(r"^www\.", "", (split_url(url).hostname or "").lower())


def url_key(url: str) -> str:
    """For comparing: http or https, www and a trailing slash make no difference. DOI links also ignore case."""
    doi = clean_doi(url)
    if doi:
        return f"doi.org/{doi}"
    parts = split_url(url.strip())
    if not parts.hostname:
        return url.strip()
    return host(url.strip()) + parts.path.rstrip("/") + (f"?{parts.query}" if parts.query else "")


def availability_links(md: str, page_url: str, doi: str | None, abstract: str | None = None) -> tuple[list[str], bool]:
    """The links, and whether there was an availability section at all."""
    sections = list(_sections(md, _is_availability))
    # doi.org links are never "internal", even when the only address we have for the page is its DOI
    skip = _LICENSE_HOSTS | ({host(page_url)} - {"doi.org"})
    found = [u for text in sections for u in links(text)]
    if not sections:
        # the Journal of Open Source Software has buttons for these and no section
        found = [_target(m) for m in _LINK.finditer(_IMAGE.sub("", md))
                 if _CODE_LINK.fullmatch(plain(m[1]).strip("\\ \n"))]
        # "The package is available at https://..." is often the last sentence of an abstract
        found += [u for sentence in _SENTENCE_END.split(abstract or "") if _IS_AVAILABLE.search(sentence)
                  for u in links(sentence)]
    urls = [u for u in found if re.match(r"https?://", u) and host(u) not in skip and not (doi and clean_doi(u) == doi)]
    seen = {}
    for u in urls:
        seen.setdefault(url_key(u), u)
    return list(seen.values()), bool(sections)


def _abstract_section(md: str) -> str | None:
    def is_part(heading):
        return set(words(heading)) <= _ABSTRACT_PARTS

    for text in _sections(md, lambda h: words(h) == ["abstract"], subheading=is_part):
        text = _abstract(plain(_abstract_lines(text)))
        if text:
            return text
    return None


def _abstract_lines(text: str) -> str:
    """Without what sites put between the abstract and the next heading: citation, keywords, the abstract's own DOI."""
    kept = []
    for line in text.splitlines():
        lead = _LEAD.match(line)
        if _AFTER_ABSTRACT.match(f"{plain(lead[1])}:" if lead else plain(line)):
            break
        if line.strip() and not _BARE_URL.sub("", _LINK.sub("", line)).strip(" <>"):
            continue
        kept.append(line)
    return "\n".join(kept)


def _license_sentence(md: str) -> str | None:
    found = {license_id(m[2]) for line in md.splitlines() for m in _LICENSED.finditer(line) if not m[1]} - {None}
    return found.pop() if len(found) == 1 else None


def _license_link(md: str) -> str | None:
    # a licence notice is short; a link inside a long paragraph can be the paper talking about licences
    notices = [line for line in md.splitlines() if len(plain(line).split()) <= 60]
    sentences = [s for line in notices for s in _SENTENCE_END.split(line) if not _NOT_THE_PAPER.search(plain(s))]
    found = {license_id(u) for u in links("\n".join(sentences)) if host(u) in ("creativecommons.org", "arxiv.org")}
    found -= {None}
    return found.pop() if len(found) == 1 else None


def _arxiv_doi(md: str, tags: dict) -> str | None:
    """arXiv pages show their DOI in the text but have no tag for it, only one for the arXiv id."""
    doi = clean_doi(f"10.48550/arXiv.{tags.get('citation_arxiv_id', [''])[0].strip()}")
    return doi if doi and doi in {clean_doi(u) for u in links(md)} else None


def _pdf_link(md: str, page_url: str) -> str | None:
    """The page's "Download PDF" link, if there is just one and it stays on the site."""
    found = {}
    for m in _LINK.finditer(_IMAGE.sub("", md)):
        text, url = set(words(plain(m[1]))), _target(m)
        if "pdf" in text and text <= _PDF_LINK_FILLER | {"pdf"} and host(url) and host(url) == host(page_url):
            found.setdefault(url_key(url), url)
    return found.popitem()[1] if len(found) == 1 else None


# ---- record ----

def page_url(page: dict) -> str:
    meta = page.get("metadata") or {}
    for key in ("url", "source_url", "sourceURL"):
        if isinstance(meta.get(key), str) and meta[key]:
            return meta[key]
    return page.get("url") or ""


def empty_record(ref: str, url: str = "") -> dict:
    return {"input": ref, "url": url, **{f: None for f in FIELDS},
            "sources": {}, "missing": list(FIELDS), "rejected": {}, "warnings": []}


def extract(page: dict, ref: str = "") -> dict:
    """Build the record for one page: {"url", "markdown", "metadata"}, with metadata as Firecrawl returns it."""
    meta, md, url = page.get("metadata") or {}, page.get("markdown") or "", page_url(page)
    tags = page_tags(meta)
    rec = empty_record(ref or url, url)

    def put(field, value, source):
        if value:
            rec[field] = value
            rec["sources"][field] = source

    for field, names in TAGS.items():
        for tag in names:
            value = _parse(field, tag, tags, url) if tag in tags else None
            if value:
                put(field, value, tag)
                break

    put("published", *_published(tags))

    if not rec["abstract"]:
        put("abstract", _abstract_section(md), "page text")
    if not rec["abstract"] and "dc.description" in tags:  # on nature.com this is the editor's summary
        put("abstract", _parse("abstract", "dc.description", tags, url), "dc.description")

    tagged, stated = rec["license"], _license_sentence(md)
    known = [v for v in (stated, tagged, _license_link(without_references(md))) if v]
    if known:
        value = next((v for v in known if _adds_version(v, known[0])), known[0])
        put("license", value, rec["sources"]["license"] if value == tagged else "page text")
    if not rec["doi"]:
        put("doi", _arxiv_doi(md, tags), "page text")
    if not rec["pdf_url"]:
        put("pdf_url", _pdf_link(md, url), "page text")
    urls, has_section = availability_links(md, url, rec["doi"], rec["abstract"])
    put("availability_links", urls, "page text")

    if tagged and stated and not (tagged == stated or _adds_version(tagged, stated) or _adds_version(stated, tagged)):
        rec["warnings"].append(f"the page is tagged {tagged} but its text says {stated}")
    unread = [v for tag in TAGS["authors"] for v in tags.get(tag, [])]
    if unread and not rec["authors"]:
        rec["warnings"].append(f"could not tell the authors apart in: {clean_text('; '.join(unread))[:200]}")
    if not has_paper_tags(tags):
        rec["warnings"].append("no citation tags on this page, check that it is the paper and not a login or bot check")
    if has_section and not urls:
        rec["warnings"].append("availability section has no external links")
    return finish(rec)


def _published(tags: dict) -> tuple[str | None, str]:
    best = None, ""
    for group in DATE_TAGS:
        dates = [(iso_date(v), tag) for tag in group for v in tags.get(tag, [])]
        dates = [d for d in dates if d[0]]
        if not dates:
            continue
        # oldest first, but an exact date beats a bare month or year that contains it
        first = min(dates, key=lambda d: (_known_part(*d) + "-99-99")[:10])
        if not best[0]:
            best = first
        elif first[0].startswith(_known_part(*best)) and group is not DATE_TAGS[-1]:
            best = first
        if len(_known_part(*best)) == 10:
            break
    return (_known_part(*best), best[1]) if best[0] else best


def _known_part(value: str, tag: str) -> str:
    """bioRxiv has 2021/01/01 as the publication date of a preprint from February, so that says no more than 2021."""
    return value[:4] if tag == "citation_publication_date" and value.endswith("-01-01") else value


def finish(rec: dict) -> dict:
    asked = clean_doi(rec["input"])
    if asked and rec["doi"] and asked != rec["doi"]:
        warning = f"asked for {asked} but the page says {rec['doi']}"
        if warning not in rec["warnings"]:
            rec["warnings"].append(warning)
    rec["missing"] = [f for f in FIELDS if not rec[f]]
    return rec
