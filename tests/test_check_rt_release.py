"""Offline tests for the three-way RT release check."""

from contextlib import closing
from datetime import date
import json
import sqlite3
from unittest.mock import MagicMock
from urllib.parse import unquote_plus

import pytest

from estleg import build_source_index as builder
from estleg import check_rt_release as release

DAY = date(2026, 12, 27)
SHA = "a" * 64


@pytest.fixture
def candidate(tmp_path, monkeypatch):
    root = tmp_path / "krr_outputs"
    index = root / ".cache/sources.sqlite3"
    index.parent.mkdir(parents=True)
    with closing(sqlite3.connect(index)) as db, db:
        db.executescript(builder.SCHEMA)
        paths = ("law", "regulations/riik/reg", "regulations/kov/city/reg")
        for i, (source, stem) in enumerate(zip(("laws", "riik", "kov"), paths), 1):
            tid, gid = str(i), str(i + 10)
            builder._record(db, source, tid, stem, "", global_id=gid, xml_sha256=SHA)
            builder._mark(db, source, DAY.isoformat(), "redactions")
            act = {"estleg:terviktekstId": tid, "estleg:globalId": gid}
            if source == "laws":
                act["estleg:contentHash"] = SHA
            path = root / f"{stem}_peep.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"@graph": [act]}))
    graphs = {
        "laws": {"1": {("11", SHA)}},
        "regulations": {"2": {("12", None)}, "3": {("13", None)}, "99": {("109", None)}},
    }
    monkeypatch.setattr(release, "graph_revisions", lambda host, graph: graphs[graph])
    return root, graphs


def test_older_extra_ids_do_not_replace_or_invalidate_current_records(candidate):
    root, _ = candidate
    result = release.check(root, DAY, "test")
    assert result["ok"]
    assert set(result["sources"]) == {"laws", "riik", "kov"}


def test_mixed_versions_are_reported_by_layer(candidate):
    root, graphs = candidate
    (root / "regulations/kov/city/reg_peep.json").unlink()
    graphs["regulations"]["2"].add(("999", None))
    graphs["laws"]["1"] = {("11", "b" * 64)}
    result = release.check(root, DAY, "test")
    assert not result["ok"]
    sources = result["sources"]
    assert sources["kov"]["jsonld"]["sample_tids"] == ["3"]
    assert sources["kov"]["fuseki"]["mismatches"] == 0
    assert sources["riik"]["fuseki"]["sample_tids"] == ["2"]
    assert sources["laws"]["fuseki"]["sample_tids"] == ["1"]


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE inventory SET as_of='2026-12-26' WHERE source='riik'",
        "DELETE FROM inventory WHERE source='kov'",
        "DELETE FROM records WHERE source='laws'",
        "UPDATE records SET details=json_remove(details, '$.xml_sha256') WHERE source='kov'",
    ],
)
def test_bad_baseline_is_an_error(candidate, change):
    root, _ = candidate
    with closing(sqlite3.connect(root / ".cache/sources.sqlite3")) as db, db:
        db.execute(change)
    with pytest.raises(ValueError):
        release.check(root, DAY, "test")


def test_read_only_graph_query_keeps_incomplete_bindings(monkeypatch):
    connection = MagicMock()
    monkeypatch.setattr(release, "HTTPConnection", lambda *a, **kw: connection)
    response = connection.getresponse.return_value.__enter__.return_value
    response.status = 200
    rows = [
        {"tid": {"value": "1"}, "gid": {"value": "11"}, "sha": {"value": SHA}},
        {"tid": {"value": "1"}},
    ]
    response.read.return_value = json.dumps({"results": {"bindings": rows}})
    assert release.graph_revisions("test", "laws") == {"1": {("11", SHA), (None, None)}}
    method, path = connection.request.call_args.args
    assert method == "GET"
    assert "GRAPH <https://w3id.org/estleg/graph/laws>" in unquote_plus(path)
    response.status = 503
    with pytest.raises(ValueError, match="503"):
        release.graph_revisions("test", "regulations")
