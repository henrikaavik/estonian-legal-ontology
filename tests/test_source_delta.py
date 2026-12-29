"""Source delta tests use synthetic identifiers, isolated copies and no network."""

from contextlib import closing
import hashlib
import json
import sqlite3

import pytest

from ops import source_delta as delta
from ops import candidate_data

KEY = "32000R0011"
WORK = "http://publications.europa.eu/resource/cellar/00000000-0000-0000-0000-000000000011"


def binding(**values):
    fields = dict(
        celex=KEY,
        title="Näide",
        date="2000-01-02",
        work=WORK,
        kind=delta.notices.AUTHORITY + "resource-type/REG_IMPL",
    )
    fields.update(values)
    return {k: {"value": v} for k, v in fields.items()}


def test_only_confirmed_primary_acts_and_no_inferred_legal_force():
    (item,) = delta.new_acts({KEY: "Näide"}, [binding()])
    assert item["celex"] == KEY and item["title"] == "Näide"
    assert "estleg:inForce" not in delta.eu.legislation_to_node(item, "Regulation")


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [binding(celex="32000R0022")],
        [binding(title="Other")],
        [binding(kind="REG")],
        [binding(work="https://example.test/work")],
        [binding(date="2000-02-31")],
        [binding(), binding(work=WORK[:-1] + "2")],
        [binding(), binding(date="2000-02-03")],
        [binding(inforce="true"), binding(inforce="false")],
    ],
)
def test_act_ambiguity_is_never_an_addition(rows):
    with pytest.raises(ValueError):
        delta.new_acts({KEY: "Näide"}, rows)


def test_move_preserves_iri_text_and_interpretation():
    case = "1-22-0000/1"
    iri = delta.rk.rk_short_iri(case)
    node = {
        "@id": iri,
        "estleg:caseNumber": case,
        "estleg:legalText": "Text",
        "estleg:rikObjectId": "11",
        "estleg:rikosUrl": {
            "@value": delta.rk.rikos_url_from_object_id("11", case),
            "@type": "xsd:anyURI",
        },
        "estleg:interpretsLaw": {"@id": "estleg:Example"},
    }
    proof = dict(graph_id=iri, previous="11", text_sha256=hashlib.sha256(b"Text").hexdigest())
    details = dict(url=delta.rk.rikos_url_from_object_id("22", case))
    before = json.loads(json.dumps(node))
    with pytest.raises(ValueError, match="identity"):
        delta.replace_file(node, case, details, "22", dict(proof, text_sha256="b" * 64))
    assert node == before
    delta.replace_file(node, case, details, "22", proof)
    assert node["estleg:rikosUrl"]["@value"] == details["url"]
    assert node["estleg:rikObjectId"] == "22"
    assert {k for k in node if node[k] != before[k]} == {"estleg:rikosUrl", "estleg:rikObjectId"}


@pytest.mark.parametrize(
    "change",
    [
        dict(graph_id="estleg:Wrong"),
        dict(canonical_object_id="11"),
        dict(has_full_text=False),
        dict(url="previous"),
    ],
)
def test_trial_move_needs_a_matching_rich_graph(change):
    def row(details):
        return "22", "case", "case", "case", json.dumps(details)

    before = dict(
        graph_id="estleg:RK_case", canonical_object_id="22", has_full_text=True, url="new"
    )
    after = dict(url="new", replacement=dict(previous="11", graph_id="estleg:RK_case"))
    assert candidate_data.compare("riigikohus", row(before), row(after)) is None
    with pytest.raises(ValueError, match="replacement"):
        candidate_data.compare("riigikohus", row(before | change), row(after))


def test_reuse_or_mismatched_evidence_is_blocked(tmp_path):
    with closing(sqlite3.connect(":memory:")) as db:
        with pytest.raises(ValueError, match="Wrong trial"):
            delta.materialize(
                db, tmp_path, tmp_path / "copy", {"index_sha256": "a"}, {}, {"trial": "b"}
            )
        with pytest.raises(ValueError, match="Output exists"):
            delta.materialize(db, tmp_path, tmp_path, {"index_sha256": "a"}, {}, {"trial": "a"})
    assert not (tmp_path / "copy").exists()


def test_addition_creates_graph_and_rich_index_from_one_node(tmp_path, monkeypatch):
    folder = tmp_path / "eurlex"
    folder.mkdir()
    info = delta.eu.EU_DOC_TYPES["regulation"]
    delta.save_json(folder / "eurlex_regulations_peep.json", delta.eu.build_type_doc(info, []))
    delta.save_json(
        folder / "EURLEX_INDEX.json", dict(generated="2000-01-01", total_acts=0, by_type={})
    )
    built = []
    monkeypatch.setattr(delta.eu, "rebuild_eurlex_combined_from_peeps", built.append)
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("ATTACH ':memory:' AS out")
        db.executescript(delta.builder.SCHEMA)
        db.execute("CREATE TABLE out.records AS SELECT * FROM main.records")
        evidence = dict(rows=[binding()], subjects={KEY: []})
        delta.refresh_eu(db, tmp_path, {KEY: "Näide"}, evidence, "2000-01-02")
        label, body = db.execute(
            "select label,details from out.records where identifier=?", (KEY,)
        ).fetchone()
        assert label == "Näide"
        assert json.loads(body)["graph_id"] == "estleg:EU_" + KEY
        assert json.loads(body)["in_force"] is None
        assert built == [folder]
        stats = json.loads((folder / "EURLEX_INDEX.json").read_bytes())
        assert stats["total_acts"] == 1 and stats["by_type"]["Regulation"]["unknown"] == 1
