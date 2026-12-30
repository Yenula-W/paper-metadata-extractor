# paper-metadata-extractor

[![tests](https://github.com/Yenula-W/paper-metadata-extractor/actions/workflows/ci.yml/badge.svg)](https://github.com/Yenula-W/paper-metadata-extractor/actions/workflows/ci.yml)

`paper-meta` reads the public page of a research paper with [Firecrawl](https://www.firecrawl.dev) and
writes a metadata record: title, authors, journal, date, DOI, abstract, license, PDF link, and the links
in the data/code availability section.

It is for people who build paper lists and need to know what they can trust. Every value says where on
the page it came from, a field that isn't there is `null` and listed under `missing`, and a second
command scores the records against values you checked yourself.

On its first run over ten papers from ten sites it had never seen, it got 70 of the 82 values on those
pages right and left the other 8 fields empty, as it should. The [results](#results-on-real-papers) list
what it got wrong and what has been fixed since.

Try it on the example pages first. This needs no API key:

```bash
git clone https://github.com/Yenula-W/paper-metadata-extractor && cd paper-metadata-extractor
python3 -m venv .venv && source .venv/bin/activate
pip install -e .                          # Python >= 3.9; dependency: firecrawl-py
paper-meta extract --pages examples/pages --out records.json
paper-meta score records.json examples/truth.json
```

The first command prints one line per page, with any warnings below it:

```
FAILED  10.5555/closed.9: the site answered HTTP 403
9/9     10.5555/jes.2024.0101
6/9     https://preprints.example.org/p/312  missing: journal, doi, availability_links
6/9     10.5555/jes.2023.0077  missing: license, pdf_url, availability_links
        availability section has no external links
```

The example papers are made up. One page is complete, one lacks tags, one has only JSON-LD, and one is
a 403 page, so the first command exits with 1.

## Use it on real papers

```bash
export FIRECRAWL_API_KEY=fc-...
paper-meta extract 10.1371/journal.pcbi.1005510              # DOI, record goes to stdout
paper-meta extract arXiv:1706.03762 --out records.json       # arXiv id
paper-meta extract -f refs.txt --save-pages pages/ --out records.json
paper-meta extract --pages pages/ --out records.json         # same pages again, no credits
```

`refs.txt` has one DOI, arXiv id or URL per line; `#` starts a comment line. All of them are checked
before the first request, and repeats are scraped once. A page costs 1 Firecrawl credit, or 5 with
`--fill` ([pricing](https://docs.firecrawl.dev/billing)).

Pages don't always agree with themselves, and then you get a warning. This is a real one:

```
8/9     10.3390/info11020125  missing: availability_links
        the page is tagged CC-BY-3.0 but its text says CC-BY-4.0
```

Exit codes: 0 = every page was read, 1 = at least one page failed (its record has an `error`), 2 = bad
input, no key or no credits left. If a run stops halfway, the records so far are still written.

## The record

This is `examples/pages/missing-fields.json` after extraction:

```json
{
  "input": "10.5555/jes.2023.0077",
  "url": "https://journal.example.org/articles/jes.2023.0077",
  "title": "Counting swifts from a kitchen window",
  "authors": [
    "Marta Lindqvist",
    "Jonas Berg"
  ],
  "journal": "Journal of Example Studies",
  "published": "2023-05-04",
  "doi": "10.5555/jes.2023.0077",
  "abstract": "Two observers counted swifts from the same window for ten weeks. Their counts agreed on most evenings.",
  "license": null,
  "pdf_url": null,
  "availability_links": null,
  "sources": {
    "title": "citation_title",
    "authors": "citation_author",
    "doi": "citation_doi",
    "abstract": "page text",
    "journal": "json format",
    "published": "json format"
  },
  "missing": [
    "license",
    "pdf_url",
    "availability_links"
  ],
  "rejected": {
    "license": "CC BY 4.0"
  },
  "warnings": [
    "availability section has no external links"
  ]
}
```

| Field | Read from, best first |
|---|---|
| `title`, `authors`, `journal`, `doi` | `citation_*` tags, then EPrints, PRISM and Dublin Core tags, then JSON-LD; on arXiv the DOI comes from the page text |
| `published` | JSON-LD `datePublished`, then `citation_*` dates, then Dublin Core/PRISM, then `article:published_time`; the earliest date of the first group found, as `YYYY`, `YYYY-MM` or `YYYY-MM-DD`. A `citation_publication_date` of 1 January counts as the year only |
| `abstract` | abstract tags, JSON-LD, the "Abstract" section of the page, then `dc.description`; versions cut off with "..." are skipped |
| `license` | a sentence like "this article is licensed under ...", then tags and JSON-LD, then a Creative Commons link in a short notice; you get a warning if the text and the tags disagree |
| `pdf_url` | `citation_pdf_url`, then the page's own "Download PDF" link |
| `availability_links` | external links under a data/code availability heading; without one, "Software repository" and "Software archive" buttons and "... is available at" sentences in the abstract |

`<title>` and `og:title` are not used, because a login or bot check page has them too. A page without any
citation tags gets a warning.

### `--fill`

Some pages have the information in the text but not in tags. With `--fill` the scrape also asks for
Firecrawl's JSON format, and the answer is used only for fields that are still missing. A value is kept
only if it is on the page; otherwise it goes under `rejected`. In the record above the journal and date
were filled this way, and the license was turned down because the page never mentions one.

This check shows that the text is on the page. It does not show that it is the right text: a date from
the reference list would pass. `sources` says `json format` for these fields, so they are easy to review.

Try without `--fill` first. On five real papers it had nothing to add: the four fields that were still
empty aren't on those pages, and the JSON answers left them empty too. The JSON answers had the authors,
DOI and abstract right on all five. But for arXiv they gave the date of the last revision (2023) instead
of the first version (2017), and they had no PDF link for PLOS and PeerJ, where it is only in a tag. That
is why the tags go first.

## Accuracy

`paper-meta score` compares records with a JSON file of checked values, one object per paper. Use
`null` for a field the page really doesn't state, and leave out fields you haven't checked.

```json
{"10.5555/jes.2023.0077": {"title": "Counting swifts from a kitchen window", "license": null}}
```

For the examples it prints:

```
                       correct     wrong    missed  invented     blank precision    recall
title                        3         0         1         0         0      1.00      0.75
authors                      3         0         0         0         0      1.00      1.00
journal                      2         0         0         0         1      1.00      1.00
published                    3         0         0         0         0      1.00      1.00
doi                          2         0         1         0         1      1.00      0.67
abstract                     3         0         0         0         0      1.00      1.00
license                      2         0         0         0         1      1.00      1.00
pdf_url                      2         0         0         0         1      1.00      1.00
availability_links           1         0         0         0         2      1.00      1.00

4 papers, 1 not read
  not read: 10.5555/closed.9
```

`missed` is a value that is on the page but not in the record. `invented` is a value for a field the page
doesn't state. `blank` is a field that is rightly empty. Precision is correct / (correct + wrong +
invented) and recall is correct / (correct + wrong + missed). A page that couldn't be read counts as
missed, which is where the two misses here come from.

Case and punctuation don't count as differences. Authors are compared in order by first initial and
surname, and abstracts have to be at least 90% alike. A more exact date than the label is correct, a less
exact one is wrong. A checked abstract can be shortened to `"first words ... last words"`; then only the
two ends are compared.

## Results on real papers

The parser was written against made-up pages and then adjusted on five real ones: PLOS, arXiv, PeerJ,
Genome Biology and eLife. After that it was run once, unchanged, on ten papers from other sites: Nature,
Frontiers, JOSS, BMJ, bioRxiv, Oxford Academic, Geoscientific Model Development, MDPI, the ACL Anthology
and PMLR.

| | correct | wrong | missed | invented | rightly empty |
|---|---|---|---|---|---|
| first run, 10 unseen papers | 70 | 7 | 5 | 0 | 8 |
| same 10 papers after the fixes | 81 | 0 | 1 | 0 | 8 |
| the 5 papers it was adjusted on | 40 | 1 | 0 | 0 | 4 |

The first row is the fair one. The other two show that the fixes work, not how the tool does on a site it
hasn't seen.

The first run got these wrong:

- Three dates: a 1 January placeholder (bioRxiv), the issue date instead of the online date (Oxford) and
  the date the paper was accepted (Frontiers).
- Three abstracts that didn't stop where the abstract stops (Nature, Oxford, ACL).
- Two licenses: MDPI's tag says CC BY 3.0 while its page says 4.0, and Frontiers only has it in a sentence.
- Four sets of code links that are in the abstract, a sidebar or the body, not under a heading.

Two sets of links are still incomplete. MDPI gives its GitHub link only in the body text, and the DESeq2 paper gives its second
link only in the reference list. Taking links from there would also pick up other people's code.

The checked values are in [`examples/live/truth.json`](examples/live/truth.json). They were put
together after the first run and checked against the text and tags of the pages and against Crossref. The
pages themselves aren't in the repo, because they are the publishers' text. To run it again for 15 credits:

```bash
paper-meta extract -f examples/live/refs.txt --save-pages pages/ --out live.json
paper-meta score live.json examples/live/truth.json
```

## Limits

- Fifteen papers is a small sample, one per site, and sites change their pages. Check a few records
  before you trust a site that isn't in the list above.
- `published` is what the page gives. bioRxiv only gives the date of the current version, so a 2016 preprint
  that was revised in 2021 comes out as 2021.
- One page per paper. If the availability section or license is only in the PDF, it will be missing.
- Headings and license sentences are matched in English only.
- It reads public pages. It does not log in or get around paywalls.

## Tests

```bash
pip install -e '.[test]'
python -m pytest
```

The tests use made-up pages and need no network or key. They cover the tag variants, missing and malformed
fields, `--fill` answers that aren't on the page, API errors, and scoring.

MIT license.
