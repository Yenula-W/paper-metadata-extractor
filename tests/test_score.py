"""What counts as correct, wrong, missed and invented."""
import pytest

from paper_meta.extract import empty_record
from paper_meta.score import outcome, same, score, table

from synthetic import DOI


@pytest.mark.parametrize("field, got, want, ok", [
    ("title", "Moss on north walls", "Moss on North Walls.", True),
    ("title", "Moss on north walls", "Moss on walls", False),
    ("authors", ["J. Berg", "Ada Osei"], ["Jan K. Berg", "Ada Osei"], True),
    ("authors", ["Jan Sm\u00f8r\u00e5s"], ["Jan Sm\u00f8ras"], True),
    ("authors", ["John Smith Jr."], ["John Smith"], True),
    ("authors", ["Ada Osei", "Jan Berg"], ["Jan Berg", "Ada Osei"], False),
    ("authors", ["Jan Berg"], ["Jan Berg", "Ada Osei"], False),
    ("journal", "The Journal of Walls & Roofs", "Journal of Walls and Roofs", True),
    ("published", "2022-05-03", "2022-05", True),
    ("published", "2022-05", "2022-05-03", False),
    ("published", "2022-05-04", "2022-05-03", False),
    ("doi", "10.5555/test.1", "https://doi.org/10.5555/TEST.1", True),
    ("license", "CC-BY-4.0", "cc-by-4.0", True),
    ("license", "CC-BY-4.0", "CC-BY-NC-4.0", False),
    ("pdf_url", "http://www.j.example/1.pdf", "https://j.example/1.pdf", True),
    ("availability_links", ["https://b.example", "http://a.example/"], ["https://a.example", "https://b.example"],
     True),
    ("availability_links", ["https://a.example"], ["https://a.example", "https://b.example"], False),
    ("abstract", "a b c d e f g h i j k l", "a b c d e f x h i j k l", True),
    ("abstract", "moss " * 30 + "Issue Section:", "moss " * 30, False),
    ("abstract", "one two three", "one two three four five six", False),
    ("abstract", "We mapped every moss in town by hand.", "We mapped ... by hand.", True),
    ("abstract", "We mapped every moss in town by hand. Keywords: moss", "We mapped ... by hand.", False),
    ("authors", ["ATLAS Collaboration"], ["ALICE Collaboration"], False),
    ("authors", ["The ATLAS Collaboration"], ["ATLAS collaboration"], True),
    ("authors", ["Moss Study Group"], ["Lichen Study Group"], False),
    ("title", "Programming in C", "Programming in C++", False),
    ("title", "Cases with p < 0.05", "Cases with p > 0.05", False),
    ("title", "C++: a survey", "C++ \u2013 A Survey", True),
    # 90 of 100 words agree, then 89
    ("abstract", "a " * 20 + "x " * 10 + "b " * 70, "a " * 20 + "y " * 10 + "b " * 70, True),
    ("abstract", "a " * 20 + "x " * 11 + "b " * 69, "a " * 20 + "y " * 11 + "b " * 69, False),
])
def test_same(field, got, want, ok):
    assert same(field, got, want) is ok


def test_outcomes():
    assert outcome("title", "a", "a") == "correct"
    assert outcome("title", "b", "a") == "wrong"
    assert outcome("title", None, "a") == "missed"
    assert outcome("title", "a", None) == "invented"
    assert outcome("title", None, None) == "blank"


def test_counts():
    records = [
        {**empty_record(DOI), "title": "Moss", "journal": "Walls", "license": "CC-BY-4.0"},
        {**empty_record("10.5555/test.2"), "title": "Not moss"},
    ]
    truth = {
        "https://doi.org/" + DOI: {"title": "Moss", "journal": None, "license": "CC-BY-4.0", "pdf_url": None},
        "10.5555/test.2": {"title": "Lichen", "license": "CC0-1.0"},
    }
    result = score(records, truth)
    f = result["fields"]
    assert (f["title"]["correct"], f["title"]["wrong"]) == (1, 1)
    assert f["title"]["precision"] == f["title"]["recall"] == 0.5
    assert f["journal"]["invented"] == 1 and f["journal"]["precision"] == 0 and f["journal"]["recall"] is None
    assert (f["license"]["correct"], f["license"]["missed"]) == (1, 1)
    assert f["license"]["precision"] == 1 and f["license"]["recall"] == 0.5
    assert f["pdf_url"]["blank"] == 1 and f["pdf_url"]["precision"] is None
    assert sum(f["doi"][k] for k in ("correct", "wrong", "missed", "invented", "blank")) == 0  # not labelled
    assert [m["outcome"] for m in result["mismatches"]] == ["invented", "wrong", "missed"]
    assert "journal" in table(result)


def test_unread_papers_count_as_missed_and_get_no_credit_for_blanks():
    failed = {**empty_record(DOI), "error": "the site answered HTTP 403"}
    result = score([failed], {DOI: {"title": "Moss", "license": None}, "10.5555/test.2": {"title": "Lichen"}})
    assert result["unread"] == [DOI, "10.5555/test.2"]
    assert result["fields"]["title"]["missed"] == 2 and result["fields"]["title"]["recall"] == 0
    assert result["fields"]["license"]["blank"] == 0


@pytest.mark.parametrize("truth, message", [
    ([], "object"),
    ({DOI: "Moss"}, "object"),
    ({DOI: {"titel": "Moss"}}, "unknown field 'titel'"),
    ({DOI: {"authors": "Jan Berg"}}, "should be a list"),
    ({DOI: {"title": ["Moss"]}}, "should be a string"),
    ({DOI: {"title": ""}}, "or null"),
    ({DOI: {"published": "3 May 2022"}}, "YYYY-MM-DD"),
    ({DOI: {}, "https://doi.org/" + DOI: {}}, "listed twice"),
])
def test_bad_truth_files(truth, message):
    with pytest.raises(ValueError, match=message):
        score([], truth)
