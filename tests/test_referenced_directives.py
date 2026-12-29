"""Official directive targets missing from the Estonian title inventory."""

from contextlib import closing
import json
import sqlite3

import pytest

from estleg import build_source_index as builder
from estleg import generate_eu_legislation as eu
from estleg import index_court_eu as publish

WORK = "http://publications.europa.eu/resource/cellar/00000000-1111-2222-3333-444444444444"
CELEX = "31992L0106"


def _binding(**fields):
    return {name: {"value": value} for name, value in fields.items()}


def _query(query):
    if "measure_national_implementing" in query:
        return [_binding(celex="32001L0001")]
    if "case-law_interpretes_resource_legal" in query or "work_cites_work" in query:
        assert "language/EST" in query and "cdm:judgement" in query
        return [_binding(celex=CELEX)]
    assert "a cdm:directive" in query and "language/ENG" in query
    assert "FILTER NOT EXISTS" in query and "language/EST" in query
    assert CELEX in query and "32001L0001" not in query
    return [
        _binding(celex=CELEX, work=WORK, title_en="English title", **fields)
        for fields in ({"deadline": "1994-01-01"}, {"deadline": "1993-06-30", "inforce": "1"})
    ]


def test_referenced_directive_has_same_identity_in_graph_and_weekly_index(tmp_path, monkeypatch):
    monkeypatch.setattr(eu, "BODY_REFERENCES", {})
    monkeypatch.setattr(eu, "sparql_query_with_retry", _query)
    (item,) = eu.fetch_referenced_directives({"32001L0001"}, tmp_path)
    node = eu.legislation_to_node(item, "Directive")
    assert node["@id"] == "estleg:EU_31992L0106"
    assert (
        node["rdfs:label"]
        == node["dcterms:title"]
        == {"@value": "English title", "@language": "en"}
    )
    assert node["estleg:inForce"]["@value"] == "true"
    assert node["estleg:transpositionDeadline"]["@value"] == "1993-06-30"

    monkeypatch.setattr(builder, "KRR_DIR", tmp_path)
    monkeypatch.setattr(builder.time, "sleep", lambda _: None)
    monkeypatch.setattr(
        builder,
        "_cellar",
        lambda legislation: {
            f"32001{builder._EU_TYPES[legislation]}0001": "Pealkiri",
        },
    )
    builder.fetch_eurlex(tmp_path)
    monkeypatch.setattr(
        builder.cellar_inventory,
        "confirm_gaps",
        lambda ids: {} if not ids else pytest.fail(str(ids)),
    )
    builder.supplement_cellar(tmp_path, "eurlex", {CELEX, "32001L0001"}, report=True)
    assert not (tmp_path / "eurlex-missing.json").exists()

    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(builder.SCHEMA)
        builder.index_eurlex(db, tmp_path, "2026-12-28")
        sql = "SELECT label, details FROM records WHERE source='eurlex' AND identifier=?"
        title, details = db.execute(sql, (CELEX,)).fetchone()
        assert title == "English title"
        record = json.loads(details)
        assert record == {
            "category": "directive",
            "title_language": "en",
            "reference_only": True,
            "cellar_uri": WORK,
            "url": eu.reference_url(CELEX),
        }
        db.execute("DELETE FROM records")
        publish._add_eu(db, "eurlex", node)
        graph_title, graph_details = db.execute(sql, (CELEX,)).fetchone()
        assert graph_title == title
        assert record.items() <= json.loads(graph_details).items()
        node.pop("owl:sameAs")
        with pytest.raises(ValueError, match="Estonian title"):
            publish._add_eu(db, "eurlex", node)


def test_estonian_titles_win_and_unverified_rt_numbers_are_never_minted(tmp_path, monkeypatch):
    (tmp_path / "reports").mkdir()
    builder.save_json(
        tmp_path / "reports/ntm_directives.json",
        {
            "last_run": {"directives_not_in_eurlex": ["31990L0002", 'stray"']},
            "acts": [{"asserted": ["estleg:EU_31995L0003"]}],
        },
    )

    def query(text):
        if "VALUES" not in text:
            return [_binding(celex=CELEX)]
        assert "31990L0002" in text and "31995L0003" in text
        assert CELEX not in text and "stray" not in text
        return [_binding(celex="31995L0003", work=WORK, title_en="Confirmed")]

    monkeypatch.setattr(eu, "BODY_REFERENCES", {})
    monkeypatch.setattr(eu, "sparql_query_with_retry", query)
    (item,) = eu.fetch_referenced_directives({CELEX}, tmp_path)
    assert item["celex"] == "31995L0003"
    assert "estleg:inForce" not in eu.legislation_to_node(item, "Directive")


@pytest.mark.parametrize(
    "invalid",
    [
        [],
        [_binding(celex=CELEX, work=WORK, title_en=" ")],
        [_binding(celex="31992L0107", work=WORK, title_en="Other")],
        [_binding(celex=CELEX, work="https://invalid.example", title_en="Wrong work")],
    ],
)
def test_unconfirmed_official_targets_fail_closed(tmp_path, monkeypatch, invalid):
    monkeypatch.setattr(
        eu, "sparql_query_with_retry", lambda q: invalid if "VALUES" in q else _query(q)
    )
    with pytest.raises(ValueError, match="directive"):
        eu.fetch_referenced_directives({"32001L0001"}, tmp_path)


def test_reference_inventory_cannot_mask_estonian_bulk_loss(tmp_path, monkeypatch):
    bulk = {f"32001L{n:04d}": "Pealkiri" for n in range(100)}
    references = {f"31990L{n:04d}": {"title": "Title", "work": WORK} for n in range(100)}
    previous = set(bulk) | set(references)
    for _ in range(3):
        bulk.popitem()
    for kind in builder._EU_TYPES:
        builder.save_json(tmp_path / f"{kind}-titles.json", bulk if kind == "directive" else {})
    builder.save_json(tmp_path / "directive-references.json", references)
    monkeypatch.setattr(
        builder.cellar_inventory, "confirm_gaps", lambda _: pytest.fail("truncated bulk")
    )
    builder.supplement_cellar(tmp_path, "eurlex", previous, report=True)
    assert len(builder._read(tmp_path / "eurlex-missing.json")) == 3


def test_reference_discovery_fails_on_empty_or_invalid_listings(tmp_path, monkeypatch):
    for rows in ([], [_binding(celex="32001R0001")], [_binding(celex=CELEX)] * 10000):
        monkeypatch.setattr(eu, "sparql_query_with_retry", lambda _: rows)
        with pytest.raises(ValueError, match="directive reference"):
            eu.fetch_referenced_directives(set(), tmp_path)


def test_reference_enrichment_uses_bounded_eurovoc_queries(monkeypatch):
    from estleg import fetch_eurovoc_official as eurovoc

    queries = []
    monkeypatch.setattr(eurovoc, "sparql_query", lambda text: queries.append(text) or [])
    monkeypatch.setattr(eurovoc.time, "sleep", lambda _: None)
    stats = eu.attach_official_eurovoc([{"celex": f"31992L{i:04d}"} for i in range(96)], {})
    assert len(queries) == 2 and stats["queried"] == 96
