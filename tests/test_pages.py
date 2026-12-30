"""Input parsing, the scrape call and its errors, saved pages. The client is a stand-in, nothing goes out."""
import json

import pytest

from paper_meta import pages
from paper_meta.fill import JSON_FORMAT
from paper_meta.pages import PageError, RunError, check, load, make_client, save, scrape, target_url

from synthetic import DOI, ApiError, Client, bare, page


@pytest.mark.parametrize("ref, want", [
    ("10.5555/Test.1", "https://doi.org/10.5555/test.1"),
    ("doi:10.5555/test.1", "https://doi.org/10.5555/test.1"),
    ("https://dx.doi.org/10.5555/test.1", "https://doi.org/10.5555/test.1"),
    ("10.5555/a<b>#1", "https://doi.org/10.5555/a%3Cb%3E%231"),
    ("1706.03762", "https://arxiv.org/abs/1706.03762"),
    ("arXiv:1706.03762v5", "https://arxiv.org/abs/1706.03762v5"),
    ("hep-th/9901001", "https://arxiv.org/abs/hep-th/9901001"),
    (" https://journal.example.org/a?id=1 ", "https://journal.example.org/a?id=1"),
    ("doi.org/10.5555/test.1", "https://doi.org/10.5555/test.1"),
    ("DX.doi.org/10.5555/test.1", "https://doi.org/10.5555/test.1"),
    ("www.doi.org/10.5555/test.1", "https://doi.org/10.5555/test.1"),
    ("http://www.doi.org/10.5555/test.1?utm_source=x#top", "https://doi.org/10.5555/test.1"),
    ("<https://doi.org/10.5555/test.1>", "https://doi.org/10.5555/test.1"),
    ("arXiv 1706.03762", "https://arxiv.org/abs/1706.03762"),
    ("arxiv: 1706.03762", "https://arxiv.org/abs/1706.03762"),
])
def test_target_url(ref, want):
    assert target_url(ref) == want


@pytest.mark.parametrize("ref", ["", "a title", "10.5555", "journal.example.org/a", "ftp://a.example/x", "http://local",
                                 "https://a.example/x y"])
def test_bad_refs(ref):
    with pytest.raises(ValueError):
        target_url(ref)


def test_no_key(monkeypatch):
    monkeypatch.delenv("FIRECRAWL_API_KEY", raising=False)
    with pytest.raises(RunError, match="FIRECRAWL_API_KEY"):
        make_client()


def test_scrape():
    client = Client(page())
    got = scrape(client, DOI)
    assert client.calls == [(f"https://doi.org/{DOI}", ["markdown"])]
    assert got["input"] == DOI and got["metadata"]["citation_doi"] == DOI and "json" not in got


def test_scrape_with_fill_asks_for_json_too():
    client = Client({**page(), "json": {"title": "x"}})
    assert scrape(client, DOI, fill=True)["json"] == {"title": "x"}
    assert client.calls[0][1] == ["markdown", JSON_FORMAT]


def test_rate_limit_is_retried():
    waits = []
    client = Client(ApiError("slow down", 429), ApiError("slow down", 429), page())
    assert scrape(client, DOI, sleep=waits.append)["input"] == DOI
    assert waits == [10, 30]


def test_scrape_sets_a_timeout():
    class Timed(Client):
        def scrape(self, url, *, formats=None, timeout=None):
            self.timeout = timeout
            return super().scrape(url, formats=formats, timeout=timeout)

    client = Timed(page())
    scrape(client, DOI)
    assert client.timeout == 60_000


@pytest.mark.parametrize("error", [
    ValueError("1 validation error for Document"),  # pydantic's ValidationError is a ValueError
    TypeError("'NoneType' object is not iterable"),  # "data": null
    AttributeError("'list' object has no attribute 'get'"),
    KeyError("data"),
])
def test_malformed_answer_is_a_page_error(error):
    client = Client(error)
    with pytest.raises(PageError, match="could not be read"):
        scrape(client, DOI)
    assert len(client.calls) == 1


def test_interrupt_is_not_swallowed():
    class Stopped(Client):
        def scrape(self, url, *, formats=None, timeout=None):
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        scrape(Stopped(), DOI)


def test_rate_limit_gives_up():
    client = Client(*[ApiError("slow down", 429)] * 3)
    with pytest.raises(PageError, match="slow down"):
        scrape(client, DOI, sleep=lambda s: None)
    assert len(client.calls) == 3


@pytest.mark.parametrize("status, error", [(401, RunError), (402, RunError), (403, PageError), (408, PageError),
                                           (500, PageError), (None, PageError)])
def test_api_errors(status, error):
    client = Client(ApiError("no", status))
    with pytest.raises(error):
        scrape(client, DOI)
    assert len(client.calls) == 1


def test_connection_error_is_a_page_error():
    with pytest.raises(PageError, match="reset"):
        scrape(Client(ConnectionError("reset")), DOI)


def test_bugs_are_not_swallowed():
    with pytest.raises(RuntimeError):
        scrape(Client(RuntimeError("bug")), DOI)


@pytest.mark.parametrize("key", ["statusCode", "status_code"])
def test_check_status(key):
    with pytest.raises(PageError, match="HTTP 404"):
        check({"markdown": "Not found", "metadata": {key: 404}})


def test_check_empty():
    with pytest.raises(PageError, match="empty"):
        check(bare(" \n"))
    check(page(markdown=""))  # tags alone are enough


def test_save_and_load(tmp_path):
    saved = {**page(), "json": {"title": "M\u00f6ss"}}
    path = save(saved, tmp_path / "new")
    assert load(path) == saved
    assert save({**saved, "input": DOI + "/"}, tmp_path / "new") != path


def test_save_and_load_a_failure(tmp_path):
    failed = {"input": DOI, "url": f"https://doi.org/{DOI}", "error": "timed out"}
    path = save(failed, tmp_path)
    assert load(path) == failed
    assert load(save(page(), tmp_path)) == page()
    assert not path.exists()


def test_load_raw_api_response(tmp_path):
    f = tmp_path / "raw.json"
    meta = {"sourceURL": "https://doi.org/10.5555/test.1", "url": "https://j.example/1", "statusCode": 200}
    body = {"markdown": "# x", "metadata": meta}
    f.write_text(json.dumps({"success": True, "data": body}))
    got = load(f)
    assert got["url"] == got["input"] == "https://j.example/1" and got["markdown"] == "# x"


@pytest.mark.parametrize("text", ["", "{", "[]", "{}", '{"data": []}', '{"markdown": "x"}',
                                  '{"success": false, "error": "no"}', '{"metadata": {}, "markdown": 1}',
                                  '{"metadata": {}, "input": 5}'])
def test_load_rejects_other_files(tmp_path, text):
    f = tmp_path / "x.json"
    f.write_text(text)
    with pytest.raises(RunError, match="x.json"):
        load(f)
