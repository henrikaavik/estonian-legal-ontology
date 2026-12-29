"""A publication URL may move without a change to the text or decision IRI."""

from contextlib import closing
import hashlib
import json
import sqlite3

import pytest

from estleg import build_source_index as builder
from estleg import generate_court_decisions as rk
from estleg import trial_updater as t

CASE = "1-22-0000/1"
IRI = rk.rk_short_iri(CASE)
TEXT = "Synthetic text of the same decision."
KIND = "Kohtuotsus"
DAY = "2024-01-03"


def scenario(root, monkeypatch, fault=""):
    krr = root / "krr_outputs"
    path = krr / "riigikohus/riigikohus_2024_peep.json"
    path.parent.mkdir(parents=True)
    node = {
        "@id": IRI,
        "@type": ["estleg:CourtDecision"],
        "estleg:caseNumber": CASE,
        "estleg:decisionDate": {"@value": DAY},
        "estleg:decisionType": {"@id": "estleg:DecisionType_" + rk.DECISION_TYPES[KIND][0]},
        "estleg:rikObjectId": "11",
        "estleg:legalText": TEXT,
    }
    builder.save_json(path, {"@graph": [node]})
    (root / "SHA256SUMS").write_text(f"{t.sha(path)}  {path.relative_to(root)}\n")
    if fault == "manifest":
        path.write_bytes(path.read_bytes() + b"\n")
    target = root / "live.db"
    with closing(sqlite3.connect(target)) as db, db:
        db.executescript(builder.SCHEMA)
        builder._record(
            db,
            "riigikohus",
            "11",
            CASE,
            CASE,
            date=DAY,
            kind=KIND,
            canonical_object_id="11",
            has_full_text=True,
            graph_id=IRI if fault != "collision" else IRI + "_11",
        )
        builder._mark(db, "riigikohus", DAY, "graph_metadata")
    row = dict(case_nr=CASE, date="03.01.2024", decision_type=KIND, object_id="22")
    if fault == "date":
        row["date"] = "04.01.2024"
    if fault == "kind":
        row["decision_type"] = "Kohtumäärus"
    rows = [row] if fault != "ambiguous" else [row, dict(row, object_id="33")]
    (root / "rk2024.json").write_text(json.dumps(rows))
    for year in range(1993, 2024):
        (root / f"rk{year}.json").write_text("[]")
    monkeypatch.setitem(t.LISTS, "riigikohus", (lambda *_: None, builder.index_court))
    monkeypatch.setattr(rk, "fetch_year", lambda _: [] if fault == "year" else rows)
    monkeypatch.setattr(rk.time, "sleep", lambda _: None)
    calls = []

    def fetch(url):
        calls.append(url)
        oid = "22"
        if (fault == "old_link" and url.endswith("=11")) or (
            fault == "new_link" and url.endswith("=22")
        ):
            oid = "11"
        return f'<div id="custom-data-container" data-faili-objekt-id="{oid}"></div>'

    monkeypatch.setattr(rk, "_http_get_decision_page", fetch)
    monkeypatch.setattr(
        rk, "extract_decision_text", lambda _: "changed" if fault == "text" else TEXT
    )
    return krr, target, calls


def sweep(root, krr, live, prior, name, due=True):
    path = root / name
    with closing(sqlite3.connect(path.as_uri(), uri=True)) as db, db:
        db.executescript(builder.SCHEMA)
        t.attach(db, "live", live)
        t.attach(db, "prior", prior)
        result = t.collect(
            db, "riigikohus", root, "2024-01-04", root / "xml", root=krr, weekly_due=due
        )
        delta = t.differences(db, "riigikohus")
        oid, details = db.execute("SELECT identifier,details FROM records").fetchone()
        assert (
            db.execute("SELECT digest FROM inventory").fetchone()[0]
            == builder._record_digest(db, "riigikohus")[1].hexdigest()
        )
    return path, result, delta, oid, json.loads(details)


def test_same_document_moves_and_is_reverified_after_cache(tmp_path, monkeypatch):
    krr, live, calls = scenario(tmp_path, monkeypatch)
    prior = live
    for name, due in (("first", True), ("cached", False), ("next", True)):
        prior, status, delta, oid, row = sweep(tmp_path, krr, live, prior, name, due)
        assert status["status"] == ("fetched" if due else "weekly_cache")
        assert delta == {"replaced": {"11": "22"}, "added": [], "missing": [], "changed": []}
        assert oid == "22" and row["url"].endswith("=22")
        assert row["replacement"] == {
            "previous": "11",
            "graph_id": IRI,
            "text_sha256": hashlib.sha256(TEXT.encode()).hexdigest(),
        }
    assert calls == [rk.rikos_url_from_object_id(i, CASE) for i in ("11", "22")] * 2


@pytest.mark.parametrize(
    "fault",
    ["ambiguous", "year", "date", "kind", "text", "old_link", "new_link", "manifest", "collision"],
)
def test_unconfirmed_change_rolls_back_whole_listing(tmp_path, monkeypatch, fault):
    krr, live, _ = scenario(tmp_path, monkeypatch, fault)
    path, status, delta, oid, _ = sweep(tmp_path, krr, live, live, "first")
    assert status["status"] == "fallback" and status["rejected_missing"] == 1
    assert oid == "11" and not any(delta.values())
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT as_of FROM inventory").fetchone() == (DAY,)
