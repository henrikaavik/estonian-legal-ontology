"""Browser search uses isolated MCP sessions and synthetic sources only."""

import asyncio
from contextlib import asynccontextmanager
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from starlette.testclient import TestClient

from estleg_keys import app, search

SITE = "https://estleg.ee"
DEMO = "Bearer fixture-only"
REQUEST = {"law": "Näidisseadus", "paragraph": "1"}
GRAPH = {
    "id": "test",
    "law": "Näidisseadus",
    "paragrahv": "§ 1.",
    "abbrev": "NS",
    "snapshot": {"corpus_ref": "example"},
    "source_comparison": {"as_of": "2025-01-01"},
    "corpus_as_of": "2023-01-01",
    "counts": {"references_out": 0, "referenced_by": 0, "court_decisions": 20},
    "court_decisions": [{"case_number": "example", "decision_link": "https://riigikohus.ee/"}],
}
VERSION = {
    "id": "test",
    "legal_text": "Näide",
    "as_of": "2025-01-01",
    "valid_from": "2024-01-01",
    "rt_url": "https://riigiteataja.ee/latest",
}


@pytest.mark.parametrize(
    "extra",
    [
        {"law": "fixture-only"},
        {"law": "NS § 1"},
        {"law": 123},
        {"question": "private"},
        {"on": "2024-02-31"},
        {"compare": "2024-01-01"},
        {"compare": "2024-01-01", "on": "2024-01-01"},
        {"paragraph": "1 or 2"},
        {"url": "https://example.org/"},
        {"tool": "source_status"},
    ],
)
def test_invalid_query(extra):
    with pytest.raises(search.SearchError):
        search.inputs({**REQUEST, **extra}, "fixture-only")


@pytest.mark.parametrize(
    "url",
    [
        "https://riigiteataja.ee.evil.test/",
        "http://riigiteataja.ee/",
        "https://evil.test@riigiteataja.ee/",
        "javascript:void(0)",
        "https://[bad",
        None,
    ],
)
def test_untrusted_link(url):
    assert not search.source(url)


def collect(call, **changes):
    params = search.inputs({**REQUEST, **changes}, "fixture-only")
    return asyncio.run(search.collect(call, *params))


def test_latest_request_and_references():
    call = AsyncMock(side_effect=[GRAPH, VERSION])
    result = collect(call, paragraph="§ 22¹.")
    assert call.await_args_list[0].kwargs == {"iri": "Näidisseadus § 22¹"}
    assert call.await_args.kwargs["as_of"] == "2025-01-01"
    assert call.await_args.kwargs["full_text"]
    assert result["snapshot"] == "example"
    assert result["case_count"] == 20
    assert len(result["cases"]) == 1
    assert result["versions"][0]["url"] == ""  # never fall back to the latest link


def test_two_dates_and_redaction_urls():
    first = dict(VERSION, as_of="2024-01-01", redaction_rt_url="https://www.riigiteataja.ee/old")
    second = dict(VERSION, redaction_rt_url="https://riigiteataja.ee/new")
    call = AsyncMock(side_effect=[GRAPH, first, second])
    result = collect(call, on=first["as_of"], compare=second["as_of"])
    assert [v["url"] for v in result["versions"]] == [
        row["redaction_rt_url"] for row in (first, second)
    ]


@pytest.mark.parametrize(
    ("changes", "status"),
    [
        ({"note": "no history"}, 422),
        ({"id": "other"}, 502),
        ({"as_of": "2022-01-02"}, 502),
        ({"valid_from": "2025-02-01"}, 502),
        ({"valid_to": "2024-12-31"}, 502),
    ],
)
def test_no_substitute_for_missing_or_wrong_version(changes, status):
    with pytest.raises(search.SearchError) as err:
        collect(AsyncMock(side_effect=[GRAPH, {**VERSION, **changes}]))
    assert err.value.status == status


def test_reject_future_dates_and_offer_choices_for_unresolved_reference():
    with pytest.raises(search.SearchError, match="vaatlus"):
        collect(AsyncMock(return_value=GRAPH), on="2026-01-01")
    found = {"result": [{"title": "Näidisseadus", "abbrev": "NS"}]}
    assert collect(AsyncMock(return_value=found), paragraph="")["choices"][0]["abbrev"] == "NS"
    assert collect(AsyncMock(side_effect=[{"note": "missing"}, found]))["unresolved"]
    with pytest.raises(search.SearchError) as err:
        collect(AsyncMock(return_value={"result": []}), paragraph="")
    assert err.value.status == 404


@pytest.mark.parametrize("status", [401, 429, 502, 503])
def test_upstream_errors_are_private_and_revisions_cannot_mix(monkeypatch, status):
    @asynccontextmanager
    async def transport(endpoint, http_client):
        assert endpoint == "https://mcp.estleg.ee/mcp"
        assert http_client.headers["authorization"] == DEMO
        assert not http_client.follow_redirects
        if status != 503:
            hook = http_client.event_hooks["response"][0]
            await hook(SimpleNamespace(request=SimpleNamespace(method="POST"), status_code=status))
            raise RuntimeError(DEMO)
        yield (None, None)

    @asynccontextmanager
    async def client(*streams):
        def reply(row):
            return SimpleNamespace(model_dump=lambda **kw: {"structuredContent": row})

        yield SimpleNamespace(
            initialize=AsyncMock(),
            call_tool=AsyncMock(
                side_effect=[
                    reply(GRAPH),
                    reply(dict(VERSION, snapshot={"corpus_ref": "changed"})),
                ]
            ),
        )

    monkeypatch.setattr(search, "streamable_http_client", transport)
    monkeypatch.setattr(search, "ClientSession", client)
    with pytest.raises(search.SearchError) as err:
        asyncio.run(search.search(REQUEST, DEMO))
    assert err.value.status == status
    assert DEMO not in str(err.value)


def test_public_search_isolated_from_admin(tmp_path, monkeypatch):
    cfg = tmp_path / "google.json"
    cfg.write_text(
        json.dumps(dict(email="owner.test@gmail.com", client_id="test.apps.googleusercontent.com"))
    )
    monkeypatch.setattr(app, "CONFIG", cfg)
    client = TestClient(app.create_app(), base_url=SITE)
    page = client.get("/otsing")
    assert page.status_code == 200 and "Kopeeri tehisaru jaoks" in page.text
    for label in ("Selgita", "Analüüsi", "Võrdle", "Kohtupraktika", "Vaba küsimus"):
        assert label in page.text
    for resource in ("search.js", "search.css"):
        assert f"/assets/{resource}" in page.text
        assert client.get("/assets/" + resource).status_code == 200
    assert 'type="password"' in page.text
    assert "form-action 'none'" in page.headers["content-security-policy"]
    assert "connect-src 'self'" in page.headers["content-security-policy"]
    assert "accounts.google.com" not in page.headers["content-security-policy"]
    assert "no-store" in page.headers["cache-control"]
    assert 'href="/otsing"' in client.get("/").text
    assert client.get("https://www.estleg.ee/otsing").url == SITE + "/otsing"
    assert client.get(app.ORIGIN + "/otsing").status_code == 404
    assert client.get(app.ORIGIN + "/assets/search.js").status_code == 404
    url = "/api/search"
    headers = {"origin": SITE, "authorization": DEMO}
    assert client.post(app.ORIGIN + url, json=REQUEST, headers=headers).status_code == 404
    assert client.get(url).status_code == 405
    assert client.post(url, json=REQUEST).status_code == 401
    assert client.post(url + "?value=1", json=REQUEST, headers=headers).status_code == 401
    assert (
        client.post(
            url, json=REQUEST, headers=dict(headers, origin="https://elsewhere.test")
        ).status_code
        == 400
    )
    assert (
        client.post(
            url, json=REQUEST, headers=dict(headers, authorization="Basic test")
        ).status_code
        == 401
    )
    assert (
        client.post(url, json=dict(REQUEST, question="private"), headers=headers).status_code == 400
    )
    fake = AsyncMock(return_value={"choices": []})
    monkeypatch.setattr(search, "search", fake)
    response = client.post(url, json=REQUEST, headers=headers)
    assert response.json() == {"choices": []}
    fake.assert_awaited_once_with(REQUEST, DEMO)
