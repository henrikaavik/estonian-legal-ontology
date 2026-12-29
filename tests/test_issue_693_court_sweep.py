"""#693: the Riigikohus year sweep is current, retried, and loud when partial."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from estleg import generate_court_decisions as gcd


class _Resp:
    def __init__(self, text: str, status: int = 200):
        self.text = text
        self.status_code = status

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


@pytest.fixture
def rk_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    out = tmp_path / "riigikohus"
    out.mkdir()
    monkeypatch.setattr(gcd, "RK_DIR", out)
    monkeypatch.setattr(gcd.time, "sleep", lambda *_a, **_k: None)
    return out


def test_end_year_follows_the_evaluation_date() -> None:
    assert gcd.default_end_year(date(2027, 1, 3)) == 2027
    assert gcd.default_end_year(date(2026, 10, 8)) == 2026


def test_end_year_defaults_to_today(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FakeDate(date):
        @classmethod
        def today(cls) -> date:
            return date(2031, 2, 1)

    monkeypatch.setattr(gcd, "date", _FakeDate)
    assert gcd.default_end_year() == 2031


def test_fetch_year_retries_a_failed_page(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gcd.time, "sleep", lambda *_a, **_k: None)
    calls: list[dict] = []
    responses = [_Resp("busy", 503), _Resp("Tulemusi leiti kokku: 0")]

    def fake_get(url, params=None, **kwargs):
        calls.append(dict(params or {}))
        return responses.pop(0)

    monkeypatch.setattr(gcd.requests, "get", fake_get)
    assert gcd.fetch_year(2026) == []
    assert len(calls) == 2


def test_fetch_year_raises_partial_year_after_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gcd.time, "sleep", lambda *_a, **_k: None)
    calls: list[int] = []

    def fake_get(url, params=None, **kwargs):
        calls.append(1)
        return _Resp("down", 500)

    monkeypatch.setattr(gcd.requests, "get", fake_get)
    with pytest.raises(gcd.PartialYearError, match="year 2026"):
        gcd.fetch_year(2026)
    assert len(calls) == gcd.YEAR_RETRIES


def _fake_fetch_year(failing: set[int]):
    def fake(year: int) -> list[dict]:
        if year in failing:
            raise gcd.PartialYearError(f"rikos page 1 for year {year} failed")
        return []

    return fake


def test_sweep_covers_through_the_evaluation_year(
    rk_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[int] = []

    def fake(year: int) -> list[dict]:
        seen.append(year)
        return []

    monkeypatch.setattr(gcd, "fetch_year", fake)
    gcd.main(["--evaluation-date", "2028-02-01"])
    assert seen[0] == 2028 and seen[-1] == gcd.START_YEAR
    index = json.loads((rk_dir / "RIIGIKOHUS_INDEX.json").read_text(encoding="utf-8"))
    assert index["fetched"] == "2028-02-01"
    assert index["partial"] is False
    assert "partial_years" not in index


def test_failed_year_aborts_without_allow_partial(
    rk_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gcd, "fetch_year", _fake_fetch_year({2025}))
    with pytest.raises(gcd.PartialYearError):
        gcd.main(["--evaluation-date", "2026-10-08"])
    # The previous index must not be overwritten by a truncated sweep.
    assert not (rk_dir / "RIIGIKOHUS_INDEX.json").exists()


def test_allow_partial_marks_index_and_exits_2(
    rk_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gcd, "fetch_year", _fake_fetch_year({2026, 2019}))
    with pytest.raises(SystemExit) as excinfo:
        gcd.main(["--evaluation-date", "2026-10-08", "--allow-partial"])
    assert excinfo.value.code == 2
    index = json.loads((rk_dir / "RIIGIKOHUS_INDEX.json").read_text(encoding="utf-8"))
    assert index["partial"] is True
    assert index["partial_years"] == [2026, 2019]


def test_bad_evaluation_date_is_a_usage_error() -> None:
    with pytest.raises(SystemExit) as excinfo:
        gcd.parse_args(["--evaluation-date", "soon"])
    assert excinfo.value.code == 2


@pytest.mark.parametrize("body", ["<html>Maintenance</html>", "Tulemusi leiti kokku: 2"])
def test_successful_http_response_must_contain_the_advertised_results(
    monkeypatch: pytest.MonkeyPatch, body: str
) -> None:
    monkeypatch.setattr(gcd, "_get_search_page", lambda _params: body)
    with pytest.raises(gcd.PartialYearError, match="year 2026"):
        gcd.fetch_year(2026)


def test_missing_later_page_is_not_a_complete_sweep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gcd, "PAGE_SIZE", 1)
    monkeypatch.setattr(gcd.time, "sleep", lambda *_a: None)
    row = "<table><tr><td>01.01.2026</td><td>1-26-1</td><td>Otsus</td><td>123</td></tr></table>"
    pages = iter(["Tulemusi leiti kokku: 2" + row, "<html>Maintenance</html>"])
    monkeypatch.setattr(gcd, "_get_search_page", lambda _params: next(pages))
    with pytest.raises(gcd.PartialYearError, match="year 2026"):
        gcd.fetch_year(2026)


def test_repeated_object_id_restarts_pagination(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gcd, "PAGE_SIZE", 1)
    monkeypatch.setattr(gcd.time, "sleep", lambda *_a: None)
    first = "Tulemusi leiti kokku: 2"
    row = "<table><tr><td>01.01.2026</td><td>1-26-1</td><td>Otsus</td><td>123</td></tr></table>"
    pages = iter([first + row, row, first + row, row.replace("123", "456")])
    monkeypatch.setattr(gcd, "_get_search_page", lambda _params: next(pages))
    assert [r["object_id"] for r in gcd.fetch_year(2026)] == ["123", "456"]


def test_persistent_duplicate_is_partial_even_at_advertised_total(monkeypatch):
    row = {"object_id": "123"}
    monkeypatch.setattr(gcd, "_fetch_year_pages", lambda _year: [row, row])
    monkeypatch.setattr(gcd.time, "sleep", lambda *_a: None)
    with pytest.raises(gcd.PartialYearError, match="1 distinct object IDs in 2 rows"):
        gcd.fetch_year(2026)


def test_official_court_origin_preserves_published_queries(monkeypatch):
    calls = []

    def get(url, **kwargs):
        assert kwargs["allow_redirects"] is False
        calls.append(url)
        return _Resp("Tulemusi leiti kokku: 0")

    monkeypatch.setattr(gcd.requests, "get", get)
    assert gcd.fetch_year(1997) == []
    old = gcd.rikos_url_from_object_id("123", "3-1-1-11/97")
    assert old.startswith("https://rikos.rik.ee/")
    gcd._http_get_decision_page(old)
    assert calls == [
        "https://rikos.riigikohus.ee/",
        "https://rikos.riigikohus.ee/LahendiOtsingEriVaade?asjaNr=3-1-1-11%2F97&failObjektId=123",
    ]
    with pytest.raises(ValueError):
        gcd._http_get_decision_page("https://rikos.rik.ee.example.org/")
    assert len(calls) == 2


def test_court_does_not_parse_redirect_body_as_evidence(monkeypatch):
    monkeypatch.setattr(gcd.time, "sleep", lambda *_: None)
    monkeypatch.setattr(gcd.requests, "get", lambda *a, **k: _Resp("Tulemusi leiti kokku: 0", 302))
    with pytest.raises(gcd.PartialYearError):
        gcd.fetch_year(1997)
    with pytest.raises(RuntimeError):
        gcd._http_get_decision_page(gcd.rikos_url_from_object_id("123", "3-1-1-11/97"))
