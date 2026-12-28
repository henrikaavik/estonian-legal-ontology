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


@pytest.mark.parametrize("source", ["riigikohus", "eurlex", "curia"])
def test_same_count_with_wrong_graph_identity_cannot_replace_index(source, tmp_path):
    day, target = _fixture(tmp_path)
    before = target.read_bytes()
    path = tmp_path / source / "test_peep.json"
    doc = json.loads(path.read_bytes())
    doc["@graph"][0]["@id"] += "_wrong"
    path.write_text(json.dumps(doc))
    with pytest.raises(ValueError, match="identity"):
        publish.refresh(tmp_path, tmp_path, day)
    assert target.read_bytes() == before


@pytest.mark.parametrize(
    "extra",
    [
        {"partial": True},
        {"by_type": {"Directive": {"partial": True}}},
        {"total_acts": 2},
    ],
)
def test_incomplete_eu_index_rolls_back_all_three_sources(extra, tmp_path):
    day, target = _fixture(tmp_path)
    before = target.read_bytes()
    path = tmp_path / "eurlex" / "EURLEX_INDEX.json"
    path.write_text(json.dumps({**json.loads(path.read_bytes()), **extra}))
    with pytest.raises(ValueError):
        publish.refresh(tmp_path, tmp_path, day)
    assert target.read_bytes() == before


def test_reject_stale_graph_without_regressing_any_source(tmp_path):
    day, target = _fixture(tmp_path)
    with sqlite3.connect(target) as db:
        builder._record(db, "curia", "61991CV0001", "Arvamus", "x")
        builder._mark(db, "curia", "1993-02-03", "graph_metadata")
    db.close()
    before = target.read_bytes()
    with pytest.raises(ValueError, match="newer"):
        publish.refresh(tmp_path, tmp_path, day)
    assert target.read_bytes() == before


def test_wrong_inventory_day_cannot_be_relabelled(tmp_path):
    day, target = _fixture(tmp_path)
    before = target.read_bytes()
    (tmp_path / "date").write_text("1993-02-01")
    with pytest.raises(ValueError, match="inventory date"):
        publish.refresh(tmp_path, tmp_path, day)
    assert target.read_bytes() == before


@pytest.mark.parametrize("title", [" ", {"@value": "Only English", "@language": "en"}])
def test_unconfirmed_estonian_title_leaves_the_index_intact(tmp_path, title):
    day, target = _fixture(tmp_path)
    before = target.read_bytes()
    path = tmp_path / "eurlex" / "test_peep.json"
    doc = json.loads(path.read_bytes())
    doc["@graph"][0]["dcterms:title"] = title
    path.write_text(json.dumps(doc))
    with pytest.raises(ValueError, match="Estonian title"):
        publish.refresh(tmp_path, tmp_path, day)
    assert target.read_bytes() == before


@pytest.mark.parametrize(
    ("source", "previous"),
    [("curia", "61991CV0002"), ("eurlex", "31992L0002"), ("riigikohus", "9")],
)
def test_graph_refresh_rejects_lost_identifiers_even_if_totals_match(tmp_path, source, previous):
    day, target = _fixture(tmp_path)
    with sqlite3.connect(target) as db:
        builder._record(db, source, previous, "Previous", previous)
        if source == "riigikohus":
            builder._record(db, source, "7", "Other", "7")
        builder._mark(db, source, "1993-02-01", "metadata")
    db.close()
    before = target.read_bytes()
    with pytest.raises(ValueError, match=f"{source} identifier loss"):
        publish.refresh(tmp_path, tmp_path, day)
    assert target.read_bytes() == before


def test_curia_party_names_never_enter_the_search_index(tmp_path):
    day, target = _fixture(tmp_path)
    path = tmp_path / "curia/test_peep.json"
    doc = json.loads(path.read_bytes())
    doc["@graph"][0]["dcterms:title"] = "Example Party versus Example Authority"
    path.write_text(json.dumps(doc))
    publish.refresh(tmp_path, tmp_path, day)
    with sqlite3.connect(target) as db:
        row = db.execute("SELECT * FROM records WHERE source='curia'").fetchone()
    db.close()
    assert "example party" not in repr(row).lower()
    assert row[2:5] == ("61991CV0001", "ecli:eu:c:1991:490", "61991cv0001")


def test_graph_observation_controls_year_range_even_when_build_pin_is_older(tmp_path):
    day, target = _fixture(tmp_path)
    observed = "1994-01-15"
    for src in ("riigikohus", "eurlex", "curia"):
        path = tmp_path / src / f"{src.upper()}_INDEX.json"
        info = json.loads(path.read_bytes())
        assert info["generated"] == day
        info["fetched"] = observed
        path.write_text(json.dumps(info))
    (tmp_path / "date").write_text(day)
    with pytest.raises(ValueError, match="dated differently"):
        publish.refresh(tmp_path, tmp_path, day)
    (tmp_path / "date").write_text(observed)
    (tmp_path / "rk1994.json").write_bytes(
        (tmp_path / "rk1993.json").read_bytes().replace(b"01.02.1993", b"01.01.1994")
    )
    (tmp_path / "rk1993.json").write_text("[]")
    peep = tmp_path / "riigikohus/test_peep.json"
    peep.write_bytes(peep.read_bytes().replace(b"1993-02-01", b"1994-01-01"))
    publish.refresh(tmp_path, tmp_path, observed)
    with sqlite3.connect(target) as db:
        assert db.execute("SELECT as_of FROM inventory WHERE source='riigikohus'").fetchone() == (
            observed,
        )
    db.close()


def test_unverified_shared_text_cannot_replace_the_index(tmp_path):
    day, target = _fixture(tmp_path)
    before = target.read_bytes()
    path = tmp_path / "riigikohus/RIIGIKOHUS_INDEX.json"
    info = json.loads(path.read_bytes())
    info["full_text"] = {"unverified_documents": 1}
    path.write_text(json.dumps(info))
    with pytest.raises(ValueError, match="unverified"):
        publish.refresh(tmp_path, tmp_path, day)
    assert target.read_bytes() == before


def test_import_does_not_create_output_directories():
    import subprocess
    import sys

    subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            """
import sys
def audit(event, args):
    if event == "os.mkdir" and "krr_outputs" in str(args[0]):
        raise AssertionError(args[0])
sys.addaudithook(audit)
import estleg.index_court_eu
""",
        ],
        check=True,
    )
