"""Browser search uses isolated MCP sessions and synthetic sources only."""

import asyncio
from contextlib import asynccontextmanager
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from starlette.testclient import TestClient

from estleg_keys import app, search, store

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
    found = {"result": [{"name": "law_1", "title": "Näidisseadus", "abbrev": "NS"}]}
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


@pytest.fixture
def portal(tmp_path, monkeypatch):
    cfg = tmp_path / "google.json"
    cfg.write_text(
        json.dumps(dict(email="owner.test@gmail.com", client_id="test.apps.googleusercontent.com"))
    )
    monkeypatch.setattr(app, "CONFIG", cfg)
    keys, usage = tmp_path / "keys.db", tmp_path / "usage.db"
    store.initialize(
        keys, usage, {"example": DEMO[7:], **{f"client{i}": f"test-{i}" for i in range(6)}}
    )
    monkeypatch.setattr(app, "KEYS", keys)
    monkeypatch.setattr(app, "USAGE", usage)
    return app.create_app()


def test_public_search_isolated_from_admin(portal, monkeypatch):
    client = TestClient(portal, base_url=SITE)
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


def test_undated_history_has_warning_and_rejects_future_dates():
    graph = dict(GRAPH, corpus_as_of="", source_comparison=None)
    with pytest.raises(search.SearchError, match="Vaatluskuupäev"):
        collect(AsyncMock(return_value=graph))
    for dates in ({"on": "9999-12-30"}, {"on": "2018-01-01", "compare": "9999-12-30"}):
        call = AsyncMock(return_value=graph)
        with pytest.raises(search.SearchError, match="Tulevase"):
            collect(call, **dates)
        assert call.await_count == 1
    result = collect(AsyncMock(side_effect=[graph, VERSION]), on=VERSION["as_of"])
    assert result["unverified"] and "ei ole kinnitatud" in result["warning"]
    assert result["versions"][0]["period"] == "provision"


def test_display_period_follows_each_version_and_not_the_comparison_as_a_whole():
    old = dict(VERSION, as_of="2024-01-01")
    current = dict(VERSION, source_as_of="2025-01-01")
    result = collect(
        AsyncMock(side_effect=[GRAPH, old, current]), on=old["as_of"], compare=current["as_of"]
    )
    assert [v["period"] for v in result["versions"]] == ["provision", "edition"]
    assert not result["warning"] and not result["unverified"]


def test_newer_index_uses_graph_date_for_default_and_limit():
    graph = dict(GRAPH, source_comparison={"as_of": "2026-01-01", "same_redaction": False})
    day = graph["corpus_as_of"]
    call = AsyncMock(side_effect=[graph, dict(VERSION, as_of=day, valid_from=day)])
    result = collect(call)
    assert call.await_args.kwargs["as_of"] == day
    assert "redaktsioon" in result["warning"]
    with pytest.raises(search.SearchError, match=day):
        collect(AsyncMock(return_value=graph), on=day, compare="2024-01-01")
    with pytest.raises(search.SearchError, match="puudub"):
        collect(AsyncMock(return_value=dict(graph, corpus_as_of="")))


def test_pasted_titles_and_choice_identifiers():
    title = "Seadus\u00a0nr\u202f16" + " pikk" * 60
    assert search.inputs({"law": title}, "test")[0] == "Seadus nr 16" + " pikk" * 60
    found = {"result": [{"name": "real_slug", "title": title, "abbrev": ""}]}
    row = collect(AsyncMock(return_value=found), paragraph="")["choices"][0]
    assert row["name"] == "real_slug" and row["title"] == title


def test_only_valid_grants_can_start_search_without_charging_quota(portal, monkeypatch):
    client = TestClient(portal, base_url=SITE)
    fake = AsyncMock(return_value={"choices": []})
    monkeypatch.setattr(search, "search", fake)

    def ask(token):
        return client.post(
            "/api/search", json=REQUEST, headers={"origin": SITE, "authorization": token}
        ).status_code

    assert ask("Bearer invented") == 401
    with store.connect(app.KEYS, "rw") as db:
        db.execute("UPDATE keys SET expires=1 WHERE name='client0'")
        db.execute("UPDATE keys SET state='paused' WHERE name='client1'")
        db.execute("UPDATE keys SET state='revoked' WHERE name='client2'")
    for i in range(3):
        assert ask(f"Bearer test-{i}") == 401
    fake.assert_not_awaited()
    assert ask(DEMO) == 200
    with store.connect(app.USAGE, "ro") as db:
        assert db.execute("SELECT COUNT(*) FROM counters").fetchone()[0] == 0
    monkeypatch.setattr(app, "KEYS", app.KEYS.with_name("missing.db"))
    assert ask(DEMO) == 503
    assert fake.await_count == 1


def test_slots_are_per_key_and_browser_disconnect_cancels_mcp(portal, monkeypatch):
    async def scenario():
        started = asyncio.Queue()
        cancelled = []

        async def hold(data, header):
            started.put_nowait(header)
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.append(header)

        monkeypatch.setattr(search, "search", hold)

        async def request(token, disconnect=None):
            events = []

            async def receive():
                if not events:
                    events.append(1)
                    return {"type": "http.request", "body": json.dumps(REQUEST).encode()}
                await disconnect.wait()
                return {"type": "http.disconnect"}

            sent = []

            async def send(event):
                sent.append(event)

            headers = [
                (b"host", b"estleg.ee"),
                (b"origin", SITE.encode()),
                (b"authorization", f"Bearer {token}".encode()),
                (b"content-type", b"application/json"),
            ]
            scope = {
                "type": "http",
                "method": "POST",
                "scheme": "https",
                "path": "/api/search",
                "headers": headers,
                "query_string": b"",
            }
            await portal(scope, receive, send)
            return sent[0]["status"]

        stop = [asyncio.Event() for _ in range(5)]

        async def reserve(i):
            task = asyncio.create_task(request(f"test-{i}", stop[i]))
            assert await asyncio.wait_for(started.get(), 3) == f"Bearer test-{i}"
            return task

        tasks = [await reserve(0)]
        assert await request("test-0") == 429
        tasks.extend([await reserve(i) for i in range(1, 4)])
        assert await request("invented") == 401
        assert await request("test-4") == 503
        stop[0].set()
        assert await asyncio.wait_for(tasks.pop(0), 3) == 499
        assert cancelled == ["Bearer test-0"]
        tasks.append(await reserve(4))
        for event in stop:
            event.set()
        await asyncio.wait_for(asyncio.gather(*tasks), 3)
        assert len(cancelled) == 5
        monkeypatch.setattr(search, "search", AsyncMock(return_value={}))
        assert await request("test-0", asyncio.Event()) == 200

    asyncio.run(scenario())
