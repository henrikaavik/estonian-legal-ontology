"""Source-specific gates for the EstLeg trial. All HTTP responses are synthetic."""

from contextlib import closing
import hashlib
import sqlite3

import pytest
import requests

from estleg import build_source_index as builder
from estleg import curia_notices as notices
from estleg import eis_listings as eis
from estleg import trial_updater as trial

DAY = "2026-12-27"
ID = "62023CC0423"
URI = "http://publications.europa.eu/resource/cellar/00000000-0000-0000-0000-000000000001"
XML = f"""<NOTICE><WORK><URI><VALUE>{URI}</VALUE></URI>
<RESOURCE_LEGAL_ID_CELEX><VALUE>{ID}</VALUE></RESOURCE_LEGAL_ID_CELEX>
<WORK_HAS_RESOURCE-TYPE><URI><VALUE>{notices.AUTHORITY}resource-type/OPIN_AG</VALUE></URI></WORK_HAS_RESOURCE-TYPE>
</WORK><EXPRESSION>
<EXPRESSION_BELONGS_TO_WORK><URI><VALUE>{URI}</VALUE></URI></EXPRESSION_BELONGS_TO_WORK>
<EXPRESSION_USES_LANGUAGE><URI><VALUE>{notices.AUTHORITY}language/EST</VALUE></URI></EXPRESSION_USES_LANGUAGE>
<EXPRESSION_TITLE><VALUE>Ettepanek</VALUE><LANG>et</LANG></EXPRESSION_TITLE>
</EXPRESSION></NOTICE>""".encode()


def response(content, media="text/html", status=200):
    obj = requests.Response()
    obj.status_code = status
    obj.headers["Content-Type"] = media
    obj._content = content
    obj._content_consumed = True
    return obj


def opinion_page(n=2):
    entries = "".join(
        f'<div class="views-row"><div class="list-item doc"><div class="list-title">'
        f'<a href="/arvamus-{i}.pdf">Pealkiri {i}</a></div><div class="list-body"></div>'
        '<div class="list-meta"><div class="list-tags"></div>01.12.2026</div></div></div>'
        for i in range(n)
    )
    return f"<span>Leitud vasteid: 1 – 2 / 2</span>{entries}".encode()


def test_opinions_identifies_client_and_checks_listing(tmp_path, monkeypatch):
    def get(url, **kw):
        assert url.startswith("https://www.oiguskantsler.ee/")
        assert kw["headers"]["User-Agent"].startswith("EstLeg/")
        return response(opinion_page())

    monkeypatch.setattr(builder, "allowed_get", get)
    builder.fetch_opinions(tmp_path)
    assert len(builder._read(tmp_path / "opinions.json")) == 2


@pytest.mark.parametrize(
    "body",
    [
        b"blocked",
        opinion_page(1),
        opinion_page().replace(b"arvamus-1", b"arvamus-0"),
        opinion_page().replace(b"/ 2", b"/ 4000"),
        opinion_page().replace(b'"/arvamus', b'"https://example.org/arvamus'),
        opinion_page().replace(b"01.12.2026", b""),
    ],
)
def test_bad_opinion_page_is_never_saved(tmp_path, monkeypatch, body):
    monkeypatch.setattr(builder, "allowed_get", lambda *a, **k: response(body))
    with pytest.raises(ValueError):
        builder.fetch_opinions(tmp_path)
    assert not (tmp_path / "opinions.json").exists()


def test_opinions_preserves_http_error(tmp_path, monkeypatch):
    monkeypatch.setattr(builder, "allowed_get", lambda *a, **k: response(b"", status=403))
    with pytest.raises(requests.HTTPError) as error:
        builder.fetch_opinions(tmp_path)
    assert error.value.response.status_code == 403


def test_cellar_notice_only_follows_official_https_branch(monkeypatch):
    seen = []

    def fetch(url, **kw):
        assert kw["headers"]["Accept-Language"] == "est" and kw["stream"]
        seen.append(url)
        if len(seen) == 1:
            redirect = response(b"", status=303)
            redirect.headers["Location"] = URI + ".0001/xml/branch?decoding=et"
            return redirect
        return response(XML, "application/xml;charset=UTF-8")

    monkeypatch.setattr(notices, "allowed_get", fetch)
    result = notices.verify(ID, notices.download(ID))
    assert seen == [
        notices.notice_url(ID),
        URI.replace("http:", "https:") + ".0001/xml/branch?decoding=et",
    ]
    assert result["sha256"] == hashlib.sha256(XML).hexdigest()
    assert result["work"] == URI and result["language"] == "EST"


@pytest.mark.parametrize(
    "url",
    [
        URI + ".01/xml/branch?x=1",
        URI.replace(".eu/", ".eu.example.com/") + ".1/xml/branch",
        URI + ".01/xml/anything",
        "https://example.com/",
    ],
)
def test_notice_rejects_unexpected_location(url):
    with pytest.raises(ValueError):
        notices.resolve_location(url)


@pytest.mark.parametrize(
    "before,after",
    [
        (ID.encode(), b"62023CC0001"),
        (b"OPIN_AG", b"ORDER"),
        (b"language/EST", b"language/ENG"),
        (b"<LANG>et", b"<LANG>en"),
        (b"Ettepanek", b" "),
        (URI.encode(), b"another-work"),
    ],
)
def test_notice_must_match_document_and_expression(before, after):
    with pytest.raises(ValueError):
        notices.verify(ID, XML.replace(before, after, 1))


def test_notice_rate_and_volume_limits(tmp_path, monkeypatch):
    seen = []

    def limited(key):
        seen.append(key)
        response(b"", status=429).raise_for_status()

    monkeypatch.setattr(notices, "download", limited)
    monkeypatch.setattr(notices.time, "sleep", lambda _: None)
    assert not notices.reconcile(tmp_path, {str(n) for n in range(notices.MAX_GAPS + 1)})
    assert not seen
    assert not notices.reconcile(tmp_path, {ID, "62025TO0886"})
    assert seen == [ID]
    assert builder._read(tmp_path / "curia-notices.json")["failed"] == {ID: 429}


def export():
    rows = [
        dict(
            code="XX26-0001",
            title="Eelnõu",
            phase=p,
            stage="Esitatud",
            kind="",
            date=DAY,
            deadline=None,
        )
        for p in eis.PHASES
    ]
    return dict(as_of=DAY, source=eis.EIS_HOME, totals=dict.fromkeys(eis.PHASES, 1), rows=rows)


@pytest.mark.parametrize(
    "case", ["missing_phase", "wrong_source", "wrong_day", "wrong_total", "empty_code", "bad_date"]
)
def test_eis_requires_complete_current_export(tmp_path, case):
    payload = export()
    if case == "missing_phase":
        payload["rows"].pop()
        del payload["totals"]["submission"]
    elif case == "wrong_source":
        payload["source"] = "https://example.com/"
    elif case == "wrong_day":
        payload["as_of"] = "2026-12-26"
    elif case == "wrong_total":
        payload["totals"]["review"] = 2
    elif case == "empty_code":
        payload["rows"][0]["code"] = ""
    else:
        payload["rows"][0]["date"] = "2026-02-31"
    path = tmp_path / "export.json"
    builder.save_json(path, payload)
    with pytest.raises(ValueError):
        eis.import_snapshot(path, DAY)


@pytest.fixture
def db(tmp_path):
    p = tmp_path / "prior.db"
    with closing(sqlite3.connect(p)) as old, old:
        old.executescript(builder.SCHEMA)
        builder._record(old, "curia", ID, ID, ID)
        builder._mark(old, "curia", "2026-12-26", "identifiers")
        builder.save_json(tmp_path / "eis.json", export())
        builder.index_eis(old, tmp_path, "2026-12-26")
    with closing(sqlite3.connect(":memory:", uri=True)) as db:
        db.executescript(builder.SCHEMA)
        trial.attach(db, "prior", p)
        yield db


@pytest.mark.parametrize("accepted", [False, True])
def test_curia_requires_positive_evidence_for_losses(db, tmp_path, monkeypatch, accepted):
    new = "62023CJ0497"

    def fetch(folder):
        builder.save_json(folder / "curia.json", [new])

    monkeypatch.setattr(notices, "discover_by_type", lambda: {new})
    monkeypatch.setattr(builder.cellar_inventory, "confirm_titles", lambda keys: {})
    monkeypatch.setitem(trial.LISTS, "curia", (fetch, builder.index_curia))
    monkeypatch.setattr(notices.time, "sleep", lambda _: None)
    monkeypatch.setattr(notices, "download", lambda key: XML if accepted else b"<NOTICE/>")
    result = trial.collect(db, "curia", tmp_path, DAY, tmp_path / "xml")
    assert result["status"] == ("fetched" if accepted else "fallback")
    assert {r[0] for r in db.execute("SELECT identifier FROM records")} == (
        {ID, new} if accepted else {ID}
    )
    if accepted:
        assert result["confirmed_by_notice"] == result["sparql_missing"] == 1
        assert builder._read(tmp_path / "curia-by-class.json") == [new]
    else:
        assert result["rejected_missing"] == 1


@pytest.mark.parametrize("case", ["absent", "valid", "loss"])
def test_eis_inbox_preserves_repeated_stages_and_original_date(db, tmp_path, case):
    folder = tmp_path / "run" / "inputs"
    folder.mkdir(parents=True)
    inbox = tmp_path / "inbox" / "eis"
    inbox.mkdir(parents=True)
    if case != "absent":
        data = export()
        data["rows"].append(data["rows"][1])
        data["totals"]["review"] += 1
        if case == "loss":
            data["rows"][0]["code"] = "XX26-0002"
        builder.save_json(inbox / f"{DAY}.json", data)
    result = trial.collect(db, "eis", folder, DAY, folder.parent / "xml")
    stamp, count = db.execute("SELECT as_of,records FROM inventory").fetchone()
    if case == "valid":
        assert (stamp, count) == (DAY, 4)
        assert result["status"] == "fetched" and result["method"] == "verified_export"
    else:
        assert (stamp, count) == ("2026-12-26", 3)
        assert result["error"] == (
            "identifier_loss" if case == "loss" else "awaiting_authorized_export"
        )


def test_type_query_finds_new_entries_and_recovers_known_gaps(db, tmp_path, monkeypatch):
    def query(text):
        assert "language/EST" in text and "expression_title" in text
        assert "rt:JUDG rt:OPIN_AG rt:ORDER" in text
        return [{"celex": {"value": key}} for key in (ID, "62023CJ0497")]

    monkeypatch.setattr(notices, "sparql_query_with_retry", query)
    monkeypatch.setattr(notices.time, "sleep", lambda _: None)
    monkeypatch.setattr(notices, "reconcile", lambda *a: pytest.fail("No residual gaps"))
    builder.save_json(tmp_path / "curia.json", ["62025TO0886"])
    stats = trial.complete_curia(db, tmp_path)
    assert stats["additional_by_type"] == 2
    assert stats["sparql_missing"] == 0
    assert builder._read(tmp_path / "curia.json") == sorted([ID, "62023CJ0497", "62025TO0886"])
    assert builder._read(tmp_path / "curia-by-class.json") == ["62025TO0886"]
    assert builder._read(tmp_path / "curia-by-type.json") == [ID, "62023CJ0497"]


@pytest.mark.parametrize(
    "records", [[], [{"celex": {"value": "not-a-curia-id"}}], [{"celex": {"value": "32023L0001"}}]]
)
def test_type_query_rejects_bad_response(monkeypatch, records):
    monkeypatch.setattr(notices, "sparql_query_with_retry", lambda _: records)
    monkeypatch.setattr(notices.time, "sleep", lambda _: None)
    with pytest.raises(ValueError):
        notices.discover_by_type()


def test_eis_cannot_use_unverified_first_run_inputs(tmp_path):
    folder = tmp_path / "bootstrap"
    folder.mkdir()
    builder.save_json(folder / "ready.json", {"as_of": DAY, "sources": ["eis"], "sha256": {}})
    assert trial.first_inputs(tmp_path, trial.date.fromisoformat(DAY)) == {}


def test_exact_title_confirmation_precedes_document_lookup(db, tmp_path, monkeypatch):
    builder.save_json(tmp_path / "curia.json", ["62026CJ0001"])
    monkeypatch.setattr(notices, "discover_by_type", lambda: set())
    monkeypatch.setattr(notices, "reconcile", lambda *args: pytest.fail("No residual gaps"))

    def confirm(keys):
        assert keys == {ID}
        return {ID: "Kohtujuristi ettepanek"}

    monkeypatch.setattr(builder.cellar_inventory, "confirm_titles", confirm)
    result = trial.complete_curia(db, tmp_path)
    assert result["confirmed_celex"] == 1
    assert result["sparql_missing"] == 0
    assert builder._read(tmp_path / "curia.json") == sorted([ID, "62026CJ0001"])


ACT = "32000R0001"
REG_XML = XML.replace(ID.encode(), ACT.encode()).replace(b"OPIN_AG", b"REG_DEL")


def test_small_eurlex_gap_recovers_by_verified_notice(tmp_path, monkeypatch):
    for kind, letter in builder._EU_TYPES.items():
        builder.save_json(tmp_path / f"{kind}-titles.json", {f"32000{letter}0002": "Test"})
    monkeypatch.setattr(notices.time, "sleep", lambda _: None)
    monkeypatch.setattr(notices, "download", lambda key: REG_XML if key == ACT else pytest.fail())
    monkeypatch.setattr(builder.cellar_inventory, "confirm_titles", lambda keys: {})
    assert builder.supplement_cellar(tmp_path, "eurlex", {ACT}, report=True) == 1
    assert builder._read(tmp_path / "supplement-titles.json") == {ACT: "Ettepanek"}
    verified = builder._read(tmp_path / "eurlex-notices.json")["verified"]
    assert verified[ACT]["sha256"] == hashlib.sha256(REG_XML).hexdigest()
    assert not (tmp_path / "eurlex-missing.json").exists()


@pytest.mark.parametrize(
    "bad",
    [
        XML,
        REG_XML.replace(b"REG_DEL", b"DIR"),
        REG_XML.replace(b"language/EST", b"language/ENG"),
        REG_XML.replace(b"<LANG>et", b"<LANG>en"),
        REG_XML.replace(URI.encode(), b"https://example.org/", 1),
        REG_XML.replace(URI.encode(), b"https://example.org/"),
        REG_XML.replace(b"</WORK>", b"<RESOURCE_LEGAL_ID_CELEX><VALUE>x</VALUE></RESOURCE_LEGAL_ID_CELEX></WORK>"),
    ],
)
def test_mismatched_legislation_notice_rejected(bad):
    with pytest.raises(ValueError):
        notices.verify(ACT, bad, legislation=True)


def test_notice_budgets_and_namespaces_stay_separate(tmp_path, monkeypatch):
    monkeypatch.setattr(notices.time, "sleep", lambda _: None)
    monkeypatch.setattr(notices, "download", lambda _: pytest.fail())
    assert not notices.reconcile(tmp_path, {ACT})
    assert not notices.reconcile(tmp_path, {ID}, legislation=True)
    many = {f"32000R{k:04d}" for k in range(notices.MAX_ACT_GAPS + 1)}
    assert not notices.reconcile(tmp_path, many, legislation=True)


def test_opinion_second_page_requires_correct_range(monkeypatch):
    def get(url, **kw):
        assert url.endswith("?page=1")
        return response(opinion_page().replace("1 – 2 / 2".encode(), b"21 - 22 / 22"))

    monkeypatch.setattr(builder, "allowed_get", get)
    total, rows = builder.fetch_opinion_page(1)
    assert total == 22 and len(rows) == 2
    monkeypatch.setattr(builder, "allowed_get", lambda *a, **k: response(opinion_page()))
    with pytest.raises(ValueError):
        builder.fetch_opinion_page(1)


@pytest.mark.parametrize(
    "change", ["none", "title", "url", "date", "boundary", "duplicate", "total", "shift", "loss"]
)
def test_rotation_only_accepts_verified_displaced_opinions(tmp_path, monkeypatch, change):
    def opinion(i):
        return dict(
            opinion_id=f"opinion_{i}",
            title=f"Arvamus {i}",
            date_iso=DAY,
            url=f"https://www.oiguskantsler.ee/{i}.pdf",
        )

    prior = tmp_path / "live.db"
    with closing(sqlite3.connect(prior)) as old, old:
        old.executescript(builder.SCHEMA)
        builder.save_json(tmp_path / "opinions.json", [opinion(i) for i in range(1, 21)])
        builder.index_opinions(old, tmp_path, DAY)

    first = [opinion(i) for i in range(20)]
    second = [opinion(i) for i in range(20, 40)]
    if change in ("url", "title"):
        second[0][change] += "2"
    if change == "date":
        second[0]["date_iso"] = "2026-12-26"
    if change == "boundary":
        second.reverse()
    if change == "duplicate":
        second[-1] = first[-1]
    if change == "loss":
        second[0] = opinion(99)
    repeat = first[::-1] if change == "shift" else first
    responses = iter([(40, first), (41 if change == "total" else 40, second), (40, repeat)])
    monkeypatch.setattr(builder, "fetch_opinion_page", lambda n: next(responses))
    with closing(sqlite3.connect(":memory:", uri=True)) as db:
        db.executescript(builder.SCHEMA)
        for key in ("live", "prior"):
            trial.attach(db, key, prior)
        result = trial.collect(db, "oiguskantsler", tmp_path, DAY, tmp_path)
        proof = tmp_path / "opinions-next.json"
        if change == "none":
            assert result["rotation"] == ["opinion_20"]
            assert builder._read(proof)["rows"] == second
            assert db.execute("SELECT COUNT(*) FROM records").fetchone() == (20,)
        else:
            assert result["status"] == "fallback"
            assert not proof.exists()
            assert not any(trial.differences(db, "oiguskantsler").values())


def test_eis_export_rejects_future_initiation(tmp_path):
    payload = export()
    payload["rows"][0]["date"] = "2026-12-28"
    path = tmp_path / "eis.json"
    builder.save_json(path, payload)
    with pytest.raises(ValueError):
        eis.import_snapshot(path, DAY)
