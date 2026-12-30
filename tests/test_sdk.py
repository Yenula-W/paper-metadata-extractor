"""The real Firecrawl SDK against a local server, because older versions drop most citation tags on the way."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from firecrawl import Firecrawl

from paper_meta.extract import extract
from paper_meta.pages import PageError, check, scrape

from synthetic import DOI, page


@pytest.fixture
def api():
    """A client and the list of (path, body) it was sent. Put the answer to give in api.answer."""
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            sent.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            status, body = client.answer
            raw = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *args):
            pass

    sent = []
    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    client = Firecrawl(api_key="fc-test", api_url=f"http://127.0.0.1:{server.server_port}")
    client.sent = sent
    yield client
    server.shutdown()
    server.server_close()


def test_every_field_survives_the_sdk(api):
    raw = page()
    api.answer = 200, {"success": True, "data": {"markdown": raw["markdown"], "metadata": raw["metadata"]}}
    got = scrape(api, DOI)
    assert extract(got) == extract(raw)
    assert extract(got)["missing"] == []
    path, body = api.sent[0]
    assert path == "/v2/scrape" and body["url"] == f"https://doi.org/{DOI}" and body["formats"] == ["markdown"]


def test_json_answer_survives_the_sdk(api):
    raw = page()
    data = {"markdown": raw["markdown"], "metadata": raw["metadata"], "json": {"title": "Moss"}}
    api.answer = 200, {"success": True, "data": data}
    assert scrape(api, DOI, fill=True)["json"] == {"title": "Moss"}
    json_format = [f for f in api.sent[0][1]["formats"] if isinstance(f, dict)]
    assert json_format[0]["type"] == "json" and "schema" in json_format[0]


def test_an_error_page_is_an_error(api):
    api.answer = 200, {"success": True, "data": {"markdown": "Not found", "metadata": {"statusCode": 404}}}
    with pytest.raises(PageError, match="404"):
        check(scrape(api, DOI))
