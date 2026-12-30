"""Each field from tags, JSON-LD and page text, and what happens when it is missing or malformed."""
import pytest

from paper_meta.extract import (
    DATE_TAGS, FIELDS, TAGS as FIELD_TAGS, clean_doi, clean_text, extract, iso_date, license_id, links, plain, url_key,
    without_references,
)

from synthetic import DOI, TAGS, URL, article, bare, page


def test_broken_urls_are_skipped():
    md = "# Moss\n\n## Data availability\n\nSee https://[broken/x and https://data.example.net/moss.\n"
    rec = extract(page(md, citation_pdf_url="https://[broken/1.pdf"), DOI)
    assert rec["pdf_url"] is None
    assert rec["availability_links"] == ["https://data.example.net/moss"]
    assert extract({**page(), "metadata": {**page()["metadata"], "url": "https://[broken"}})["title"]


def test_complete_page():
    rec = extract(page(), DOI)
    assert {f: rec[f] for f in FIELDS} == {
        "title": "Moss on north walls",
        "authors": ["Jan K. Berg", "Ada Osei"],
        "journal": "Journal of Walls",
        "published": "2022-05-03",
        "doi": DOI,
        "abstract": "We looked at moss on 40 walls.",
        "license": "CC-BY-4.0",
        "pdf_url": "https://journal.example.org/articles/1.pdf",
        "availability_links": ["https://doi.org/10.5555/data.1"],
    }
    assert rec["missing"] == [] and rec["warnings"] == [] and rec["rejected"] == {}
    assert set(rec["sources"]) == set(FIELDS)


@pytest.mark.parametrize("tag, field", [
    ("citation_title", "title"), ("citation_author", "authors"), ("citation_journal_title", "journal"),
    ("citation_publication_date", "published"), ("citation_doi", "doi"), ("citation_abstract", "abstract"),
    ("dc.rights", "license"), ("citation_pdf_url", "pdf_url"),
])
def test_one_tag_missing(tag, field):
    rec = extract(page(drop=[tag]), DOI)
    assert rec[field] is None
    assert rec["missing"] == [field]
    assert field not in rec["sources"]


def test_nothing_on_the_page():
    rec = extract(bare("Please enable cookies.", title="Just a moment...", **{"og:title": "Site"}))
    assert rec["missing"] == FIELDS
    assert all(rec[f] is None for f in FIELDS)
    assert "no citation tags" in rec["warnings"][0]


def test_empty_and_odd_metadata():
    assert extract({"url": URL, "markdown": None, "metadata": None})["missing"] == FIELDS
    rec = extract(bare(citation_title="  ", citation_author=[], citation_doi=None, citation_year=2020, jsonLd="x"))
    assert rec["missing"] == FIELDS


def test_wrong_paper_is_flagged():
    rec = extract(page(), "10.5555/test.2")
    assert rec["warnings"] == ["asked for 10.5555/test.2 but the page says 10.5555/test.1"]


# ---- authors ----

@pytest.mark.parametrize("tags, want", [
    ({"citation_author": "Berg, Jan"}, ["Jan Berg"]),
    ({"citation_author": ["Smith, John, Jr.", "Ada Osei "]}, ["John Smith Jr.", "Ada Osei"]),
    ({"citation_authors": "Berg, Jan; Osei, Ada"}, ["Jan Berg", "Ada Osei"]),
    ({"citation_authors": "Berg, Jan, Osei, Ada"}, None),
    ({"citation_author": "A. Berg, B. Osei"}, None),
    ({"citation_author": ["Smith, Jane, MSc", "Jones, Bob"]}, ["Jane Smith", "Bob Jones"]),
    ({"citation_author": "Jane Smith, PhD"}, ["Jane Smith"]),
    ({"citation_author": ["Rahman, Md", "Yo-Yo Ma"]}, ["Md Rahman", "Yo-Yo Ma"]),
    # an organisation keeps its comma
    ({"citation_author": "Centers for Disease Control and Prevention, US"},
     ["Centers for Disease Control and Prevention, US"]),
    ({"citation_author": ["Osei, Ada", "University of California, San Francisco"]},
     ["Ada Osei", "University of California, San Francisco"]),
    # everybody in one tag
    ({"citation_author": "Jane Smith, Bob Jones, Ada Osei"}, ["Jane Smith", "Bob Jones", "Ada Osei"]),
    ({"citation_authors": "Jane Smith, Bob Jones"}, ["Jane Smith", "Bob Jones"]),
    ({"citation_authors": "Jane Smith, Bob Jones, and Ada Osei"}, ["Jane Smith", "Bob Jones", "Ada Osei"]),
    ({"citation_author": "Garc\u00eda M\u00e1rquez, Gabriel Jos\u00e9"}, None),
    ({"citation_author": "Jane Smith, Bob Jones, et al."}, None),
    ({"DC.Creator": ["M\u00f6lder, Felix"]}, ["Felix M\u00f6lder"]),
    ({"dc:creator": "Ada Osei"}, ["Ada Osei"]),
    ({"bepress_citation_author": "Osei, Ada"}, ["Ada Osei"]),
    # two people with the same name, then a page that prints its tags twice
    ({"citation_author": ["Wei Wang", "Wei Wang"]}, ["Wei Wang", "Wei Wang"]),
    ({"citation_author": ["Ada Osei", "Jan Berg", "Ada Osei", "Jan Berg"]}, ["Ada Osei", "Jan Berg"]),
])
def test_authors(tags, want):
    assert extract(bare(**tags))["authors"] == want


def test_unreadable_authors_are_named_in_a_warning():
    rec = extract(page(citation_author="Jane Smith, Bob Jones"))
    assert rec["authors"] is None and "authors" in rec["missing"]
    assert rec["warnings"] == ["could not tell the authors apart in: Jane Smith, Bob Jones"]


# ---- dates ----

@pytest.mark.parametrize("text, want", [
    ("2021/07/15", "2021-07-15"), ("2021-7-5", "2021-07-05"), ("20210715", "2021-07-15"), ("2021/08", "2021-08"),
    ("2021", "2021"), ("2021-07-15T10:00:00Z", "2021-07-15"), ("Jun 22, 2017", "2017-06-22"),
    ("2017 Jun 22", "2017-06-22"), ("22nd June 2017", "2017-06-22"), ("June 2017", "2017-06"),
    ("15/07/2021", "2021-07-15"), ("07/15/2021", "2021-07-15"),
    ("03/04/2021", "2021"),  # March or April
    ("2021-02-30", "2021-02"), ("2021-13-01", "2021"),
    ("", None), ("in press", None), ("0000-00-00", None), ("3021", None), ("2019-2020", None),
])
def test_iso_date(text, want):
    assert iso_date(text) == want


def test_online_date_beats_issue_date():
    rec = extract(page(citation_publication_date="2021/08", citation_online_date="2021/07/15"))
    assert rec["published"] == "2021-07-15"
    assert rec["sources"]["published"] == "citation_online_date"


def test_latest_arxiv_version_is_not_the_publication_date():
    rec = extract(bare(citation_date="2017/06/12", citation_online_date="2023/08/02"))
    assert rec["published"] == "2017-06-12"


def test_exact_date_beats_its_own_month():
    assert extract(bare(citation_publication_date="2021/07", citation_online_date="2021/07/15"))["published"] == \
        "2021-07-15"


def test_json_ld_date_beats_the_tags():
    # Frontiers: "online date" is the day of acceptance
    rec = extract(page(citation_publication_date="2013/12/26", citation_online_date="2013/12/09",
                       jsonLd=[article(datePublished="2013-12-26T00:00:00Z")]))
    assert rec["published"] == "2013-12-26" and rec["sources"]["published"] == "json-ld datepublished"


@pytest.mark.parametrize("tags, want", [
    ({"citation_publication_date": "2021/01/01", "citation_date": "2021-02-01"}, "2021-02-01"),
    ({"citation_publication_date": "2021/01/01", "dc.date": "2021-02-01"}, "2021-02-01"),
    ({"citation_publication_date": "2021/01/01", "dc.date": "2020-11-30"}, "2021"),
    ({"citation_publication_date": "2021/01/01"}, "2021"),
    ({"citation_date": "2021/01/01", "dc.date": "2021-02-01"}, "2021-01-01"),
])
def test_first_of_january_can_be_a_bare_year(tags, want):
    assert extract(bare(**tags))["published"] == want


@pytest.mark.parametrize("tags, want", [
    ({"citation_publication_date": "2016/12", "dc.date": "2016-12-20"}, "2016-12-20"),
    ({"citation_publication_date": "2016/12", "dc.date": "2017-01-03"}, "2016-12"),
    ({"citation_publication_date": "2016/12", "article:published_time": "2016-12-20"}, "2016-12"),
])
def test_other_tags_can_complete_a_date(tags, want):
    assert extract(bare(**tags))["published"] == want


# ---- DOI ----

@pytest.mark.parametrize("text, want", [
    ("10.5555/ABC.1", "10.5555/abc.1"), ("doi:10.5555/abc.1", "10.5555/abc.1"),
    ("https://doi.org/10.5555/abc.1", "10.5555/abc.1"), ("http://dx.doi.org/10.5555%2Fabc.1", "10.5555/abc.1"),
    ("info:doi/10.5555/abc.1", "10.5555/abc.1"), ("10.5555/s0140-6736(20)1", "10.5555/s0140-6736(20)1"),
    ("doi.org/10.5555/abc.1", "10.5555/abc.1"), ("https://doi.org/10.5555/abc.1?utm_source=x", "10.5555/abc.1"),
    ("https://www.doi.org/10.5555/abc.1#abstract", "10.5555/abc.1"),
    ("https://doi.org/10.1002/(SICI)1097-4636(199823)43:3%3C338::AID-JBM16%3E3.0.CO;2-B",
     "10.1002/(sici)1097-4636(199823)43:3<338::aid-jbm16>3.0.co;2-b"),
    ("10.5555/abc.1.", "10.5555/abc.1"), ("978-3-16-148410-0", None), ("see 10.5555/abc.1", None), ("", None),
])
def test_clean_doi(text, want):
    assert clean_doi(text) == want


def test_identifier_that_is_not_a_doi_is_skipped():
    rec = extract(bare(**{"dc.identifier": ["ISSN 1234-5678", "doi:10.5555/abc.1"]}))
    assert rec["doi"] == "10.5555/abc.1"


def test_arxiv_doi_comes_from_the_page_text():
    doi = "https://doi.org/10.48550/arXiv.2205.00001"
    rec = extract(bare(f"Cite as: [{doi}]({doi})", citation_arxiv_id="2205.00001"))
    assert rec["doi"] == "10.48550/arxiv.2205.00001" and rec["sources"]["doi"] == "page text"
    assert extract(bare(f"See also {doi}", citation_arxiv_id="2205.00002"))["doi"] is None
    assert extract(bare(f"See also {doi}"))["doi"] is None


def test_doi_in_the_references_is_not_the_papers():
    assert extract(page(drop=["citation_doi"]))["doi"] is None


# ---- licence ----

@pytest.mark.parametrize("text, want", [
    ("http://creativecommons.org/licenses/by/4.0/", "CC-BY-4.0"), ("CC BY-NC-ND 4.0", "CC-BY-NC-ND-4.0"),
    ("CC BY NC SA 4.0", "CC-BY-NC-SA-4.0"), ("CC-BY", "CC-BY"),
    ("https://creativecommons.org/publicdomain/zero/1.0/", "CC0-1.0"), ("CC0", "CC0-1.0"),
    ("https://creativecommons.org/licenses/by/3.0/us/", "CC-BY-3.0-US"),
    ("2021 The Author(s)", None), ("All rights reserved", None), ("CC BY 4.0 or CC BY-NC 4.0", None),
])
def test_license_id(text, want):
    assert license_id(text) == want


def test_license_from_a_link_on_the_page():
    md = "Published under a [Creative Commons licence](https://creativecommons.org/licenses/by-sa/4.0/)."
    rec = extract(page(md, drop=["dc.rights"]))
    assert rec["license"] == "CC-BY-SA-4.0" and rec["sources"]["license"] == "page text"


def test_arxiv_licence_link():
    url = "http://arxiv.org/licenses/nonexclusive-distrib/1.0/"
    rec = extract(bare(f"[view license]({url}) [About](https://arxiv.org/about)"))
    assert rec["license"] == url and rec["sources"]["license"] == "page text"


def test_two_different_license_links_settle_nothing():
    md = "https://creativecommons.org/licenses/by/4.0/ and https://creativecommons.org/licenses/by-nc/4.0/"
    assert extract(page(md, drop=["dc.rights"]))["license"] is None


@pytest.mark.parametrize("text, want", [
    ("Creative Commons Attribution License (CC BY)", "CC-BY"),
    ("Creative Commons Attribution (CC BY 4.0) license", "CC-BY-4.0"),
    ("Creative Commons Attribution 4.0 International License", "CC-BY-4.0"),
    ("Creative Commons Attribution-NonCommercial-NoDerivatives 4.0 International", "CC-BY-NC-ND-4.0"),
    ("Creative Commons Attribution Non-Commercial License 3.0", "CC-BY-NC-3.0"),
    ("Creative Commons Attribution-ShareAlike 4.0", "CC-BY-SA-4.0"),
    ("CC BY\u2011NC 4.0", "CC-BY-NC-4.0"),
    ("CC BY 4.0 or CC BY-NC 4.0", None),
    ("a Creative Commons licence", None),
])
def test_licence_names(text, want):
    assert license_id(text) == want


def test_licence_sentence():
    rec = extract(page("This is an open-access article distributed under the terms of the Creative Commons Attribution "
                       "License (CC BY). Figure 2 is CC BY-NC 4.0.", drop=["dc.rights"]))
    assert rec["license"] == "CC-BY" and rec["sources"]["license"] == "page text"


def test_licence_sentence_beats_a_tag_that_disagrees():
    # MDPI tags every paper CC BY 3.0
    rec = extract(page("This article is distributed under the Creative Commons Attribution (CC BY) license "
                       "(http://creativecommons.org/licenses/by/4.0/).", dc__rights="CC BY 3.0"))
    assert rec["license"] == "CC-BY-4.0"
    assert rec["warnings"] == ["the page is tagged CC-BY-3.0 but its text says CC-BY-4.0"]


def test_licence_sentence_without_a_version_keeps_the_tag():
    rec = extract(page("This work is licensed under a Creative Commons Attribution License."))
    assert rec["license"] == "CC-BY-4.0" and rec["sources"]["license"] == "dc.rights" and not rec["warnings"]


def test_licence_discussed_in_the_text_is_not_the_papers():
    md = ("Many journals ask authors for an open licence. " * 12
          + "The best known is [CC BY](https://creativecommons.org/licenses/by/4.0/).")
    assert extract(page(md, dc__rights=None))["license"] is None


@pytest.mark.parametrize("md", [
    "The dataset is made available under a Creative Commons Attribution 4.0 licence.",
    "Data accompanying this article are made available under CC0 1.0.",
    "The dataset used in this work is distributed under [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/).",
    "The code for this paper is published under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).",
    "Figure 1 is reproduced from Doe, licensed under [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/).",
    "This article is not published under a CC BY 4.0 licence.",
    "This article uses images licensed under CC BY-SA 4.0.",
    "This article and the data in it were not made available under CC BY 4.0.",
    "## References\n\n1. Doe. Moss. [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)",
])
def test_licence_of_something_else_is_not_the_papers(md):
    assert extract(page(md, drop=["dc.rights"]))["license"] is None
    rec = extract(page(md, dc__rights="CC BY 3.0"))
    assert rec["license"] == "CC-BY-3.0" and not rec["warnings"]


@pytest.mark.parametrize("md", [
    "**Open Access** This article is licensed under a Creative Commons Attribution 4.0 International License",
    "This is an Open Access article distributed in accordance with the terms of the CC BY 4.0 license",
    "This article is an open access article distributed under the terms and conditions of the CC BY 4.0 license",
    "\u00a9 Author(s) 2016. This work is distributed under the Creative Commons Attribution 4.0 License.",
    "\u00a9 2020 Osei et al. This is an open access article, free of all copyright, made available under CC BY 4.0.",
    "This work, including all of its text, is licensed under CC BY 4.0.",
    # mdpi.com has it below the references, without a heading in between
    "## References\n\n1. Doe. Moss.\n\n\u00a9 2020 by the authors. This article is licensed under CC BY 4.0.",
    "## References\n\n1. Doe. Moss.\n\n## Rights\n\n[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)",
])
def test_ways_to_state_the_licence(md):
    assert extract(page(md, drop=["dc.rights"]))["license"] == "CC-BY-4.0"


# ---- abstract ----

@pytest.mark.parametrize("raw, want", [
    ("<p>Moss &amp; walls, p &lt; 0.05.</p>", "Moss & walls, p < 0.05."),
    ("<jats:p>H<jats:sub>2</jats:sub>O matters.</jats:p>", "H2O matters."),
    ("Abstract: We looked.", "We looked."), ("Abstract We looked.", "We looked."),
    ("Abstract art is old.", "Abstract art is old."),
    ("Abstract Syntax Trees are used.", "Abstract Syntax Trees are used."),
    ("Abstract Meaning Representation (AMR) is a graph.", "Abstract Meaning Representation (AMR) is a graph."),
    ("ABSTRACT\u2014Moss grows.", "Moss grows."), ("<h3>Abstract</h3>\n<p>Moss grows.</p>", "Moss grows."),
    ("Author summary Computers read.", "Computers read."), ("Author summary We looked.", "We looked."),
    ("We looked at moss and\u2026", None), ("We looked at moss and...", None),
])
def test_abstract_tag(raw, want):
    assert extract(bare(citation_abstract=raw))["abstract"] == want


@pytest.mark.parametrize("md, want", [
    ("## Abstract\n\nWe *looked* at [moss](https://x.example/m).\n\n## Methods\n\nLadders.", "We looked at moss."),
    ("**Abstract:** We looked.\n\nMore text.", "We looked."),
    ("**Abstract**\n\nWe looked.\n\nMore text.", "We looked."),
    ("## Abstract\n\n### Background\n\nWalls.\n\n### Results\n\nMoss.\n\n### Share this\n\nX",
     "Background Walls. Results Moss."),
    ("## Abstract\n\nWe looked.\n\n[**Introduction**](https://journal.example.org/articles/1#)\n\nWalls.",
     "We looked."),
    ("[**Abstract**](https://journal.example.org/articles/1#)\n\nWe looked.\n\n## Methods", "We looked."),
    ("## Abstract\n\nWe looked.\n\n**Cite this as**\n\nBerg J. 2022. Moss.", "We looked."),
    ("## Abstract\n\nWe looked.\n\n**Keywords:** moss, walls", "We looked."),
    ("## Abstract\n\nWe looked.\n\n[https://doi.org/10.5555/test.1.001](https://doi.org/10.5555/test.1.001)",
     "We looked."),
    ("## Abstract\n\nCode is at https://code.example/moss.", "Code is at https://code.example/moss."),
    ("## Graphical abstract\n\nA picture.", None),
    ("## Abstract\n\n## Methods\n\nLadders.", None),
])
def test_abstract_section(md, want):
    assert extract(bare(md, citation_title="T"))["abstract"] == want


def test_abstract_section_beats_the_description():
    # on nature.com dc.description is the editor's summary
    md = "## Abstract\n\nWe looked at moss on 40 walls and found it on 31.\n\n## Main\n\nMoss grows."
    rec = extract(page(md, drop=["citation_abstract"], dc__description="Moss likes walls."))
    assert rec["abstract"] == "We looked at moss on 40 walls and found it on 31."
    rec = extract(page(drop=["citation_abstract"], dc__description="Moss likes walls."))
    assert rec["abstract"] == "Moss likes walls." and rec["sources"]["abstract"] == "dc.description"


@pytest.mark.parametrize("line", ["Issue Section:", "**Anthology ID:** N19-1423", "Topics: moss", "**Subjects**"])
def test_abstract_stops_at_the_page_furniture(line):
    assert extract(bare(f"## Abstract\n\nWe looked.\n\n{line}\n\nWalls"))["abstract"] == "We looked."


def test_truncated_tag_falls_back_to_the_page():
    rec = extract(page("## Abstract\n\nThe whole thing.", citation_abstract="The whole..."))
    assert rec["abstract"] == "The whole thing." and rec["sources"]["abstract"] == "page text"


# ---- availability ----

@pytest.mark.parametrize("heading", [
    "## Data availability", "### Code Availability Statement", "## Data and code sharing", "**Data availability:**",
    "## Availability of data and materials",
])
def test_availability_headings(heading):
    md = f"{heading}\n\nSee https://zenodo.example/1.\n\n## References\n\nhttps://other.example/2"
    assert extract(page(md))["availability_links"] == ["https://zenodo.example/1"]


def test_availability_in_a_folded_section():
    md = ("[**Data availability**](https://journal.example.org/articles/1#)\n\nSee https://zenodo.example/1.\n\n"
          "[**References**](https://journal.example.org/articles/1#)\n\nhttps://other.example/2")
    assert extract(page(md))["availability_links"] == ["https://zenodo.example/1"]


def test_availability_skips_site_licence_and_own_links():
    md = ("## Data availability\n\n[Table 1](https://journal.example.org/articles/1#t1), "
          f"https://creativecommons.org/licenses/by/4.0/, https://doi.org/{DOI} and "
          "[the data](https://doi.org/10.5555/DATA.1) (again: http://dx.doi.org/10.5555/data.1).")
    assert extract(page(md))["availability_links"] == ["https://doi.org/10.5555/DATA.1"]


def test_data_on_request():
    rec = extract(page("## Data availability\n\nOn request from the authors."))
    assert rec["availability_links"] is None and rec["missing"] == ["availability_links"]
    assert rec["warnings"] == ["availability section has no external links"]


@pytest.mark.parametrize("abstract, want", [
    ("We made a tool. It is available at https://github.com/x/tool.", ["https://github.com/x/tool"]),
    ("Moss is open source and available as a package (https://a.org/m) and on GitHub (https://github.com/x/m).",
     ["https://a.org/m", "https://github.com/x/m"]),
    ("We compared publicly available maps from https://maps.example.org with ours.", None),
    ("The code is available. We thank https://sponsor.example.org.", None),
])
def test_links_in_the_abstract(abstract, want):
    assert extract(page("", citation_abstract=abstract))["availability_links"] == want


def test_code_buttons():
    md = ("[![](https://j.example/icon.png)\\\nSoftware repository](https://github.com/berg/moss) "
          "[Software archive](https://doi.org/10.5555/archive.1) [Paper review](https://github.com/j/reviews/1)")
    want = ["https://github.com/berg/moss", "https://doi.org/10.5555/archive.1"]
    assert extract(page(md))["availability_links"] == want
    rec = extract(page(f"{md}\n\n## Data availability\n\nSee https://doi.org/10.5555/data.1."))
    assert rec["availability_links"] == ["https://doi.org/10.5555/data.1"]


def test_links_elsewhere_do_not_count():
    md = "## Methods\n\nWe used https://code.example/tool.\n\n## Availability of parking\n\nhttps://p.example"
    rec = extract(page(md))
    assert rec["availability_links"] is None and rec["warnings"] == []


# ---- PDF link ----

@pytest.mark.parametrize("md, want", [
    ("[Download PDF](https://journal.example.org/1.pdf)", "https://journal.example.org/1.pdf"),
    ("[**Article PDF**](https://journal.example.org/get/1) [PDF](https://journal.example.org/get/1)",
     "https://journal.example.org/get/1"),
    ("[PDF](https://journal.example.org/1.pdf) [PDF](https://journal.example.org/2.pdf)", None),
    ("[PDF](https://other.example/1.pdf)", None),
    ("[Figures PDF](https://journal.example.org/figures.pdf)", None),
    ("[Our methods](https://journal.example.org/methods.pdf)", None),
])
def test_pdf_link_in_the_text(md, want):
    assert extract(bare(md))["pdf_url"] == want


def test_pdf_tag_beats_a_link_in_the_text():
    rec = extract(page("[PDF](https://journal.example.org/other.pdf)"))
    assert rec["pdf_url"] == TAGS["citation_pdf_url"] and rec["sources"]["pdf_url"] == "citation_pdf_url"


# ---- JSON-LD ----

def test_json_ld_only():
    rec = extract(bare(jsonLd=[{"@graph": [{"@type": "WebSite", "name": "Site"}, article(
        headline="Moss", author=[{"name": "Ada Osei"}, {"givenName": "Jan", "familyName": "Berg"}],
        datePublished="2022-05-03", license={"@id": "https://creativecommons.org/licenses/by/4.0/"},
        identifier=[{"@type": "PropertyValue", "value": "10.5555/test.1"}], abstract="We looked.",
        isPartOf={"@type": "PublicationIssue", "isPartOf": {"@type": "Periodical", "name": "Journal of Walls"}},
        citation=[article(headline="Another paper")])]}]))
    assert rec["title"] == "Moss" and rec["authors"] == ["Ada Osei", "Jan Berg"]
    assert rec["journal"] == "Journal of Walls" and rec["published"] == "2022-05-03"
    assert rec["license"] == "CC-BY-4.0" and rec["doi"] == "10.5555/test.1"
    assert rec["missing"] == ["pdf_url", "availability_links"]


def test_json_ld_author_without_a_name():
    rec = extract(bare(jsonLd=[article(name="Moss", author=[{"name": "Ada Osei"}, {"@type": "Person"}])]))
    assert rec["title"] == "Moss" and rec["authors"] is None


def test_several_json_ld_articles_are_ignored():
    assert extract(bare(jsonLd=[article(name="One"), article(name="Two")]))["title"] is None


def test_tags_win_over_json_ld():
    assert extract(page(jsonLd=[article(name="MOSS ON NORTH WALLS")]))["title"] == "Moss on north walls"


# ---- text helpers ----

def test_clean_text_keeps_inequalities():
    assert clean_text("a &lt; b and <i>c</i> > d,  p<0.05") == "a < b and c > d, p<0.05"


def test_plain():
    assert plain("**Bold** _it_ snake_case 2\\*3 ![x](y.png)[a [1]](https://x.example/(a))") == \
        "Bold it snake_case 2*3 a [1]"


def test_links():
    md = ("[a](https://a.example/x_(1)) then https://b.example/y. ![i](https://img.example/z.png) [r](/local) "
          "(https://c.example)")
    assert links(md) == ["https://a.example/x_(1)", "https://b.example/y", "https://c.example"]


def test_url_key():
    assert url_key("http://www.a.example/x/") == url_key("https://a.example/x")
    assert url_key("https://a.example/x?id=1") != url_key("https://a.example/x?id=2")
    assert url_key("10.5555/A") == url_key("https://dx.doi.org/10.5555/a")


def test_relative_pdf_link():
    assert extract(page(citation_pdf_url="/1.pdf"))["pdf_url"] == "https://journal.example.org/1.pdf"
    assert extract(page(citation_pdf_url="javascript:open()"))["pdf_url"] is None


def test_body_is_not_needed_when_tags_are_there():
    rec = extract(page(markdown=""))
    assert rec["missing"] == ["availability_links"]


# ---- every tag and which one wins ----

ONE_OF_EACH = {
    "title": "Moss on north walls", "authors": "Ada Osei", "journal": "Journal of Walls", "doi": DOI,
    "abstract": "We looked at moss on 40 walls.", "license": "https://creativecommons.org/licenses/by/4.0/",
    "pdf_url": "https://journal.example.org/articles/1.pdf", "published": "2022-05-03",
}
IN_A_RECORD = {**ONE_OF_EACH, "authors": ["Ada Osei"], "license": "CC-BY-4.0"}


@pytest.mark.parametrize("field, tag", [
    (field, tag) for field, tags in [*FIELD_TAGS.items(), ("published", sum(DATE_TAGS, []))]
    for tag in tags if not tag.startswith("json-ld")
])
def test_each_tag_alone(field, tag):
    rec = extract(bare(**{tag: ONE_OF_EACH[field]}))
    assert rec[field] == IN_A_RECORD[field]
    assert rec["sources"][field] == tag


@pytest.mark.parametrize("prefix", ["dc", "DC", "Dc"])
def test_colon_and_capitals_in_tag_names(prefix):
    assert extract(bare(**{prefix + ":Title": "Moss"}))["title"] == "Moss"


@pytest.mark.parametrize("number, name", list(enumerate(
    "January February March April May June July August September October November December".split(), 1)))
def test_each_month(number, name):
    assert iso_date(f"{name} 7, 2021") == iso_date(f"7 {name[:3]} 2021") == f"2021-{number:02}-07"


def test_sept():
    assert iso_date("7 Sept 2021") == "2021-09-07"


def test_abstract_tag_beats_the_section():
    rec = extract(page("# Moss\n\n## Abstract\n\nAnother text, long enough to be an abstract of its own.\n"))
    assert rec["abstract"] == "We looked at moss on 40 walls."
    assert rec["sources"]["abstract"] == "citation_abstract"


def test_doi_tag_beats_the_arxiv_doi():
    rec = extract(page("Cite as: https://doi.org/10.48550/arXiv.2101.00001", citation_arxiv_id="2101.00001"))
    assert rec["doi"] == DOI and rec["sources"]["doi"] == "citation_doi"


def test_licences_that_agree_give_no_warning():
    rec = extract(page("This article is distributed under the terms of the CC BY 4.0 licence."))
    assert rec["license"] == "CC-BY-4.0" and rec["warnings"] == []


# ---- reference list ----

def test_without_references():
    md = "# Moss\n\nText.\n\n## References\n\n1. Fern\n\n### Books\n\n2. Lichen\n\n## Funding\n\nNone.\n"
    kept = without_references(md)
    assert "Fern" not in kept and "Lichen" not in kept
    assert "Text." in kept and kept.endswith("## Funding\n\nNone.")


@pytest.mark.parametrize("heading", ["## References", "## 7. References", "# Bibliography", "## **Literature cited**"])
def test_reference_headings(heading):
    assert without_references(f"Text.\n\n{heading}\n\n1. Fern\n").strip() == "Text."


def test_licence_printed_below_the_references():
    md = ("# Moss\n\n## References\n\n1. Fern. https://creativecommons.org/licenses/by-nc/3.0/\n\n"
          "© 2022 by the authors. This article is an open access article distributed under the terms of the "
          "Creative Commons Attribution (CC BY) license (https://creativecommons.org/licenses/by/4.0/).\n")
    assert extract(page(md, drop=["dc.rights"]))["license"] == "CC-BY-4.0"


def test_licence_in_the_references_is_not_the_papers():
    md = "# Moss\n\n## References\n\n1. Fern. https://creativecommons.org/licenses/by-nc/3.0/\n"
    assert extract(page(md, drop=["dc.rights"]))["license"] is None
