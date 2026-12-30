"""The commands from end to end, with the example pages or a stand-in client."""
import json
from pathlib import Path

import pytest

from paper_meta import cli
from paper_meta.extract import FIELDS
from paper_meta.score import check_truth

from synthetic import DOI, ApiError, Client, page

EXAMPLES = Path(__file__).parent.parent / "examples"


@pytest.fixture
def client(monkeypatch):
    c = Client()
    monkeypatch.setattr(cli, "make_client", lambda: c)
    return c


@pytest.fixture
def example_records(tmp_path, capsys):
    out = tmp_path / "records.json"
    assert cli.main(["extract", "--pages", str(EXAMPLES / "pages"), "--out", str(out)]) == 1  # blocked.json
    assert "FAILED  10.5555/closed.9: the site answered HTTP 403" in capsys.readouterr().err
    return out


def test_example_pages(example_records):
    recs = {r["input"]: r for r in json.loads(example_records.read_text(encoding="utf-8"))}
    assert len(recs) == 4
    assert recs["10.5555/jes.2024.0101"]["missing"] == []
    assert recs["https://preprints.example.org/p/312"]["missing"] == ["journal", "doi", "availability_links"]
    swifts = recs["10.5555/jes.2023.0077"]
    assert swifts["missing"] == ["license", "pdf_url", "availability_links"]
    assert swifts["sources"]["published"] == "json format" and swifts["rejected"] == {"license": "CC BY 4.0"}


def test_example_score(example_records, capsys):
    assert cli.main(["score", str(example_records), str(EXAMPLES / "truth.json")]) == 0
    out = capsys.readouterr().out
    assert "4 papers, 1 not read\n  not read: 10.5555/closed.9" in out
    assert "wrong:" not in out and "missed:" not in out and "invented:" not in out


def test_stdout_is_json_only(client, capsys):
    client.answers = [page()]
    assert cli.main(["extract", DOI]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out)[0]["title"] == "Moss on north walls"
    assert captured.err == f"9/9     {DOI}\n"


def test_file_input_skips_comments_and_repeats(client, tmp_path):
    refs = tmp_path / "refs.txt"
    refs.write_text(f"# two papers\n{DOI}\n\nhttps://doi.org/{DOI}\n10.5555/test.2\n")
    client.answers = [page(), page()]
    out = tmp_path / "out.json"
    assert cli.main(["extract", DOI, "-f", str(refs), "--out", str(out)]) == 0
    assert [u for u, _ in client.calls] == [f"https://doi.org/{DOI}", "https://doi.org/10.5555/test.2"]


def test_one_failure_does_not_stop_the_run(client, tmp_path):
    client.answers = [ApiError("timed out", 408), page()]
    out = tmp_path / "out.json"
    assert cli.main(["extract", "10.5555/test.0", DOI, "--out", str(out)]) == 1
    failed, ok = json.loads(out.read_text())
    assert failed["error"] == "timed out" and failed["missing"] == FIELDS
    assert ok["doi"] == DOI and "error" not in ok


def test_out_of_credits_keeps_what_was_paid_for(client, tmp_path, capsys):
    client.answers = [page(), ApiError("payment required", 402)]
    out = tmp_path / "out.json"
    assert cli.main(["extract", DOI, "10.5555/test.2", "10.5555/test.3", "--out", str(out)]) == 2
    assert [r["input"] for r in json.loads(out.read_text())] == [DOI]
    assert len(client.calls) == 2
    assert "error: not enough Firecrawl credits left" in capsys.readouterr().err


def test_saved_pages_give_the_same_records(client, tmp_path):
    answer = {**page(drop=["citation_journal_title"]), "json": {"journal": "Not on the page"}}
    client.answers = [answer]
    first, second, folder = tmp_path / "1.json", tmp_path / "2.json", tmp_path / "pages"
    assert cli.main(["extract", DOI, "--fill", "--save-pages", str(folder), "--out", str(first)]) == 0
    assert cli.main(["extract", "--pages", str(folder), "--out", str(second)]) == 0
    assert first.read_text() == second.read_text()
    assert json.loads(first.read_text())[0]["rejected"] == {"journal": "Not on the page"}


@pytest.mark.parametrize("args", [
    [], ["not a paper"], [DOI, "not a paper"], ["-f", "nowhere.txt"], ["--pages", "nowhere"],
    ["--pages", str(EXAMPLES / "pages"), DOI], ["--pages", str(EXAMPLES / "pages"), "--fill"],
    [DOI, "--out", "nowhere/out.json"], [DOI, "--out", str(EXAMPLES)],
    [DOI, "--save-pages", str(EXAMPLES / "truth.json")],
])
def test_bad_input_costs_nothing(client, args, capsys):
    assert cli.main(["extract", *args]) == 2
    assert client.calls == []
    assert capsys.readouterr().err.startswith("error: ")


def test_score_bad_files(tmp_path, capsys):
    bad, empty = tmp_path / "bad.json", tmp_path / "empty.json"
    bad.write_text("{")
    empty.write_text("[]")
    assert cli.main(["score", str(bad), str(EXAMPLES / "truth.json")]) == 2
    assert cli.main(["score", str(EXAMPLES / "truth.json"), str(EXAMPLES / "truth.json")]) == 2
    assert cli.main(["score", str(empty), str(empty)]) == 2
    assert cli.main(["score", str(empty), "nowhere.json"]) == 2


def test_live_example_files_match():
    refs = (EXAMPLES / "live/refs.txt").read_text().split()
    truth = json.loads((EXAMPLES / "live/truth.json").read_text())
    check_truth(truth)
    assert refs == list(truth)
    assert all(set(values) == set(FIELDS) for values in truth.values())
