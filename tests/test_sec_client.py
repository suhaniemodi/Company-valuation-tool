"""SEC download code, tested without the internet."""

import json
import time

import pytest

from valuation import sec_client


class FakeResp:
    def __init__(self, status, data=None):
        self.status_code, self._data = status, data

    def json(self):
        return self._data


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(sec_client, "CACHE_DIR", tmp_path)
    return tmp_path


def test_lookup_cik_is_case_insensitive(cache, monkeypatch):
    calls = []

    def fake_get(url, headers, timeout):
        calls.append(headers["User-Agent"])
        return FakeResp(200, {"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}})

    monkeypatch.setattr(sec_client.requests, "get", fake_get)
    assert sec_client.lookup_cik(" aapl ", "Tester t@test.org") == (320193, "Apple Inc.")
    assert calls == ["Tester t@test.org"]
    # Second call is served from the cache, with no download.
    assert sec_client.lookup_cik("AAPL", "Tester t@test.org") == (320193, "Apple Inc.")
    assert len(calls) == 1


def test_unknown_ticker(cache, monkeypatch):
    monkeypatch.setattr(sec_client.requests, "get", lambda *a, **k: FakeResp(200, {}))
    with pytest.raises(sec_client.TickerNotFound):
        sec_client.lookup_cik("ZZZZ", "Tester t@test.org")


def test_http_errors_are_reported(cache, monkeypatch):
    monkeypatch.setattr(sec_client.requests, "get", lambda *a, **k: FakeResp(403))
    with pytest.raises(sec_client.SecDownloadError, match="403"):
        sec_client.get_company_facts(1, "Tester t@test.org")


def test_stale_cache_is_refreshed(cache, monkeypatch):
    f = cache / "companyfacts_0000000001.json"
    f.write_text(json.dumps({"old": True}))
    old = time.time() - sec_client.CACHE_MAX_AGE_SECONDS - 10
    import os
    os.utime(f, (old, old))
    monkeypatch.setattr(sec_client.requests, "get", lambda *a, **k: FakeResp(200, {"new": True}))
    assert sec_client.get_company_facts(1, "Tester t@test.org") == {"new": True}
