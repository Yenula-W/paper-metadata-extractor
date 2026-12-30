"""The JSON format answer only fills gaps, and only with values that are on the page."""
import pytest

from paper_meta.extract import FIELDS, extract
from paper_meta.fill import JSON_FORMAT, fill

from synthetic import bare

MD = """# Moss on north walls

Jan K. Berg and Ada Osei

Journal of Walls, published 3 May 2022, doi:10.5555/test.1

We looked at moss on 40 walls.

[Print version](https://journal.example.org/1.pdf) | Licence: CC BY 4.0
"""


def run(answer, md=MD, **tags):
    page = {**bare(md, **tags), "json": answer}
    return fill(extract(page), page)


def test_schema_asks_for_every_field():
    assert JSON_FORMAT["type"] == "json"
    assert list(JSON_FORMAT["schema"]["properties"]) == FIELDS


def test_values_on_the_page_are_used():
    rec = run({
        "title": "Moss on North Walls", "authors": ["Jan K. Berg", "Ada Osei"], "journal": "Journal of Walls",
        "published": "3 May 2022", "doi": "https://doi.org/10.5555/TEST.1", "license": "CC BY 4.0",
        "abstract": "We looked at moss on 40 walls.", "pdf_url": "https://journal.example.org/1.pdf",
        "availability_links": None,
    })
    assert rec["published"] == "2022-05-03" and rec["doi"] == "10.5555/test.1" and rec["license"] == "CC-BY-4.0"
    assert rec["authors"] == ["Jan K. Berg", "Ada Osei"]
    assert rec["missing"] == ["availability_links"] and rec["rejected"] == {}
    assert set(rec["sources"].values()) == {"json format"}


@pytest.mark.parametrize("field, said", [
    ("title", "Moss on south walls"),
    ("authors", ["Jan K. Berg", "Eve Made-Up"]),
    ("journal", "Nature"),
    ("published", "2022-05-03"),  # the page writes it differently, so it was not copied
    ("doi", "10.5555/test.2"),
    ("doi", "10.5555/test"),
    ("abstract", "We looked at moss on 400 walls."),
    ("license", "CC BY-NC 4.0"),
    ("pdf_url", "https://journal.example.org/2.pdf"),
    ("availability_links", ["https://zenodo.example/1"]),
])
def test_values_not_on_the_page_are_rejected(field, said):
    rec = run({field: said})
    assert rec[field] is None and field in rec["missing"] and field not in rec["sources"]
    assert rec["rejected"] == {field: said}


@pytest.mark.parametrize("said", [None, "", " ", "N/A", "null", "Not stated", [], {}, 7, ["a", "b"]])
def test_blank_answers_leave_the_field_missing(said):
    rec = run({"journal": said})
    assert rec["journal"] is None and rec["rejected"] == {}


def test_tags_are_never_overwritten():
    rec = run({"title": "Journal of Walls"}, citation_title="Moss on north walls")
    assert rec["title"] == "Moss on north walls" and rec["sources"]["title"] == "citation_title"


def test_only_the_links_that_are_there_are_kept():
    md = MD + "\nOur counts: https://zenodo.example/1"
    rec = run({"availability_links": ["https://zenodo.example/1", "https://zenodo.example/2"]}, md)
    assert rec["availability_links"] == ["https://zenodo.example/1"]
    assert rec["rejected"] == {"availability_links": ["https://zenodo.example/2"]}


def test_section_without_links_is_not_filled_from_elsewhere():
    md = MD + "\n## Data availability\n\nOn request.\n\n## References\n\nhttps://zenodo.example/9"
    assert run({"availability_links": ["https://zenodo.example/9"]}, md)["availability_links"] is None


@pytest.mark.parametrize("answer", [None, "text", ["title"]])
def test_no_usable_answer(answer):
    assert run(answer)["missing"] == FIELDS


@pytest.mark.parametrize("field, said", [
    ("title", "Lichen on south roofs"),
    ("authors", ["Eve Roe"]),
    ("journal", "Annals of Roofs"),
    ("published", "7 June 2019"),
    ("doi", "10.5555/other.9"),
    ("license", "CC BY-NC 4.0"),
    ("license", "https://creativecommons.org/licenses/by-nc/4.0/"),
])
def test_values_from_the_reference_list_are_rejected(field, said):
    md = ("Moss.\n\n## References\n\nEve Roe. Lichen on south roofs. Annals of Roofs, 7 June 2019. "
          "https://doi.org/10.5555/other.9 CC BY-NC 4.0 https://creativecommons.org/licenses/by-nc/4.0/")
    rec = run({field: said}, md)
    assert rec[field] is None and rec["rejected"] == {field: said}


def test_other_fields_may_come_from_the_whole_page():
    md = "Moss.\n\n## References\n\n[PDF](https://journal.example.org/1.pdf)"
    url = "https://journal.example.org/1.pdf"
    assert run({"pdf_url": url}, md)["pdf_url"] == url


def test_licence_given_as_a_link():
    url = "https://creativecommons.org/licenses/by/4.0/"
    md = f"# Moss\n\n[Some rights reserved]({url})" + " and more words" * 200
    rec = run({"license": url}, md)
    assert rec["license"] == "CC-BY-4.0" and rec["sources"]["license"] == "json format"


def test_doi_mismatch_is_warned_once():
    page = {**bare(MD, citation_doi="10.5555/test.1"), "input": "10.5555/other.1",
            "json": {"journal": "Journal of Walls"}}
    rec = fill(extract(page, page["input"]), page)
    assert rec["warnings"].count("asked for 10.5555/other.1 but the page says 10.5555/test.1") == 1
