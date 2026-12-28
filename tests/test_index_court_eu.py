"""The MCP source index must resolve actual graph documents and keep other dates."""

from datetime import date
import json
import sqlite3

import pytest

from estleg import build_source_index as builder
from estleg import generate_court_decisions as rk
from estleg import generate_eu_court_decisions as court
from estleg import generate_eu_legislation as eu
from estleg import index_court_eu as publish


def _fixture(root):
    cache = root / ".cache"
    cache.mkdir()
    target = cache / "sources.sqlite3"
    db = sqlite3.connect(target)
    db.executescript(builder.SCHEMA)
    builder._record(db, "laws", "9", "Proov", "test")
    builder._mark(db, "laws", "1993-01-01", "full")
    db.commit()
    db.close()
    case = dict(case_nr="3-1-1-1-93", object_id="7", date="01.02.1993", decision_type="Kohtuotsus")
    day = date(1993, 2, 2).isoformat()
    (root / "rk1993.json").write_text(json.dumps([case, {**case, "object_id": "8"}]))
    decision = rk.decision_to_node(case, 1993, set())
    decision["estleg:legalText"] = "Excluded from the search index"
    for src, node in (
        ("riigikohus", decision),
        (
            "curia",
            court.decision_to_node(
                dict(celex="61991CV0001", title="Arvamus", ecli="ECLI:EU:C:1991:490")
            ),
        ),
        (
            "eurlex",
            eu.legislation_to_node(dict(celex="31992L0001", title="Direktiiv"), "Directive"),
        ),
    ):
        folder = root / src
        folder.mkdir()
        (folder / f"{src.upper()}_INDEX.json").write_text(
            json.dumps(
                {
                    "generated": day,
                    "total_acts" if src == "eurlex" else "total_decisions": 1,
                }
            )
        )
        (folder / "test_peep.json").write_text(json.dumps({"@graph": [node]}))
    return day, target


def test_atomic_index_preserves_unrelated_snapshots_and_resolves_duplicate_rows(tmp_path):
    day, target = _fixture(tmp_path)
    publish.refresh(tmp_path, tmp_path, day)
    db = sqlite3.connect(target)
    try:
        assert (
            db.execute("SELECT as_of FROM inventory WHERE source='laws'").fetchone()[0]
            == "1993-01-01"
        )
        records = {
            key: json.loads(info)
            for key, info in db.execute("SELECT identifier,details FROM records")
        }
        assert records["7"]["graph_id"] == records["8"]["graph_id"]
        assert records["8"]["canonical_object_id"] == "7"
        assert records["8"]["url"].endswith("failObjektId=8")
        assert records["8"]["has_full_text"] and "legalText" not in repr(records)
        assert records["31992L0001"]["in_force"] is None
        assert records["61991CV0001"]["ecli"] == "ECLI:EU:C:1991:490"
    finally:
        db.close()


def test_partial_or_mismatched_refresh_never_replaces_database(tmp_path):
    day, target = _fixture(tmp_path)
    before = target.read_bytes()
    with pytest.raises(ValueError, match="dated differently"):
        publish.refresh(tmp_path, tmp_path, "1993-02-03")
    (tmp_path / "rk1993.json").write_text("[]")
    with pytest.raises(ValueError, match="matching RIK"):
        publish.refresh(tmp_path, tmp_path, day)
    assert before == target.read_bytes()
