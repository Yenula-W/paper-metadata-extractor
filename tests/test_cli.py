"""The commands from end to end, with the example pages or a stand-in client."""
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

from paper_meta import cli
from paper_meta.extract import FIELDS
from paper_meta.score import check_truth

from synthetic import DOI, ApiError, Client, Doc, page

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


def inputs(path):
    return sorted(r["input"] for r in json.loads(path.read_text(encoding="utf-8")))


@pytest.mark.parametrize("refs, requests", [
    (["10.5555/test.1", "doi.org/10.5555/TEST.1", "<https://dx.doi.org/10.5555/test.1>"], 1),
    (["1706.03762", "arXiv 1706.03762", "10.48550/arXiv.1706.03762", "https://arxiv.org/abs/1706.03762",
      "https://arxiv.org/pdf/1706.03762", "https://www.arxiv.org/pdf/1706.03762.pdf",
      "https://arxiv.org/html/1706.03762#S1"], 1),
    (["hep-th/9901001", "https://doi.org/10.48550/arXiv.hep-th/9901001"], 1),
    (["1706.03762", "1706.03762v1", "https://arxiv.org/pdf/1706.03762v2"], 3),
])
def test_one_paper_is_scraped_once(client, refs, requests):
    client.answers = [page() for _ in refs]
    cli.main(["extract", *refs])
    assert len(client.calls) == requests


def test_reference_file_with_bom(client, tmp_path):
    refs = tmp_path / "refs.txt"
    refs.write_text(f"# one paper\n{DOI}\n", encoding="utf-8-sig")
    client.answers = [page()]
    assert cli.main(["extract", "-f", str(refs)]) == 0
    assert len(client.calls) == 1


def test_stdout_is_utf8(client, monkeypatch):
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="ascii"))
    client.answers = [page(citation_title="M\u00f6ss \u2013 \u82d4")]
    assert cli.main(["extract", DOI]) == 0
    sys.stdout.flush()
    assert json.loads(raw.getvalue().decode("utf-8"))[0]["title"] == "M\u00f6ss \u2013 \u82d4"


@pytest.mark.parametrize("option", ["--out", "--save-pages"])
def test_unwritable_target_costs_nothing(client, tmp_path, option, capsys):
    locked = tmp_path / "locked"
    locked.mkdir(mode=0o500)
    if sys.platform == "win32":  # ignores the mode; deny everyone (S-1-1-0) new files and folders instead
        subprocess.run(["icacls", str(locked), "/deny", "*S-1-1-0:(WD,AD)"], check=True, capture_output=True)
    target = locked / "out.json" if option == "--out" else locked
    assert cli.main(["extract", DOI, option, str(target)]) == 2
    assert client.calls == [] and capsys.readouterr().err.startswith("error: ")


@pytest.mark.parametrize("old", [None, "old"])
def test_failed_run_leaves_out_as_it_was(client, tmp_path, old):
    out = tmp_path / "out.json"
    if old:
        out.write_text(old)
    client.answers = [ApiError("payment required", 402)]
    assert cli.main(["extract", DOI, "--out", str(out)]) == 2
    assert (out.read_text() if out.exists() else None) == old


def test_failed_write_prints_the_records(client, tmp_path, monkeypatch, capsys):
    def full(self, *args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_text", full)
    client.answers = [page()]
    assert cli.main(["extract", DOI, "--out", str(tmp_path / "out.json")]) == 2
    captured = capsys.readouterr()
    assert json.loads(captured.out)[0]["input"] == DOI
    assert "disk full" in captured.err


def test_failures_are_replayed_until_a_later_run_succeeds(client, tmp_path):
    first, second, folder = tmp_path / "1.json", tmp_path / "2.json", tmp_path / "pages"
    live = ["extract", DOI, "10.5555/test.2", "--save-pages", str(folder), "--out", str(first)]
    replay = ["extract", "--pages", str(folder), "--out", str(second)]
    client.answers = [ApiError("timed out", 408), page()]
    assert cli.main(live) == 1 and cli.main(replay) == 1
    by_input = lambda path: sorted(json.loads(path.read_text()), key=lambda r: r["input"])
    assert by_input(first) == by_input(second)

    client.answers = [page(), page()]
    assert cli.main(live) == 0 and cli.main(replay) == 0
    assert len(list(folder.iterdir())) == 2


def test_a_failure_does_not_replace_a_saved_page(client, tmp_path):
    args = ["extract", DOI, "--save-pages", str(tmp_path), "--out", str(tmp_path / "out")]
    client.answers = [page(), ApiError("timed out", 408)]
    assert cli.main(args) == 0 and cli.main(args) == 1
    assert cli.main(["extract", "--pages", str(tmp_path), "--out", str(tmp_path / "out")]) == 0


def test_bad_saved_files_are_skipped(tmp_path, capsys):
    (tmp_path / "a.json").write_text("{")
    (tmp_path / "b.json").write_text("[]")
    (tmp_path / "c.json").write_text(json.dumps(page()))
    out = tmp_path / "out"
    assert cli.main(["extract", "--pages", str(tmp_path), "--out", str(out)]) == 0
    assert inputs(out) == [DOI]
    err = capsys.readouterr().err
    assert "a.json" in err and "b.json" in err
    (tmp_path / "c.json").unlink()
    assert cli.main(["extract", "--pages", str(tmp_path)]) == 2


def test_interrupt_keeps_what_was_paid_for(client, tmp_path, monkeypatch, capsys):
    answers = [page(), KeyboardInterrupt()]

    def scrape(url, **kwargs):
        answer = answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return Doc(answer)

    monkeypatch.setattr(client, "scrape", scrape)
    out = tmp_path / "out.json"
    assert cli.main(["extract", DOI, "10.5555/test.2", "--out", str(out)]) == 130
    assert inputs(out) == [DOI]
    assert "interrupted" in capsys.readouterr().err


def test_score_names_records_without_labels(tmp_path, capsys):
    records, truth = tmp_path / "r.json", tmp_path / "t.json"
    records.write_text(json.dumps([{"input": DOI}, {"input": "10.5555/test.2"}]))
    truth.write_text(json.dumps({DOI: {}}))
    assert cli.main(["score", str(records), str(truth)]) == 0
    assert "1 record without labels, ignored\n  no labels: 10.5555/test.2" in capsys.readouterr().out


@pytest.mark.parametrize("records, truth, message", [
    ([{"input": DOI}, {"input": "doi.org/" + DOI}], {}, DOI),
    ([{"input": 1}], {}, "input should be a string"),
    ([{"input": DOI, "authors": "Jan Berg"}], {}, "authors should be a list"),
    ([{"input": DOI, "title": 7}], {}, "title should be a string"),
    ([], {DOI: {"authors": [1]}}, "authors should be a list"),
    ([], {DOI: {"title": 7}}, "title should be a string"),
])
def test_score_bad_values(tmp_path, capsys, records, truth, message):
    r, t = tmp_path / "r.json", tmp_path / "t.json"
    r.write_text(json.dumps(records))
    t.write_text(json.dumps(truth))
    assert cli.main(["score", str(r), str(t)]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: ") and message in err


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
