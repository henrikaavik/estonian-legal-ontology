"""Reviewed public identifiers with synthetic graph and evidence fixtures."""

from contextlib import closing
import json
import sqlite3

import pytest

from estleg import build_source_index as builder
from estleg import curia_reference_review as review
from estleg import generate_eu_legislation as eu
from estleg import index_court_eu
from estleg import shacl_validate_all
from estleg import link_curia_eu_legislation as linker

WRONG = "32002L0012"
RIGHT = "32002L0021"


def _node(code):
    return {
        "@id": f"estleg:EUCJ_{code}",
        "@type": ["estleg:EUCourtDecision"],
        "estleg:celexNumber": code,
        "dcterms:title": "Direktiiv 2002/12/EÜ",
        "estleg:euCourt": {"@id": "estleg:EUCourt_CourtOfJustice"},
        "estleg:euCourtDecisionType": {"@id": "estleg:EUDecType_Judgment"},
    }


def test_only_verified_targets_extend_directive_inventory(monkeypatch):
    def query(text):
        assert "FILTER EXISTS" in text
        return [{"celex": {"value": "31992L0106"}}]

    monkeypatch.setattr(eu, "sparql_query_with_retry", query)
    approved = set(review.BODY_REFERENCES)
    assert eu._referenced_directives() == approved | {"31992L0106"}
    assert WRONG in approved  # life assurance
    assert "31991L0620" not in approved  # title typo about calves
    assert len(approved) == 37 and sum(map(len, review.BODY_REFERENCES.values())) == 65
    assert len(review.CORRECTIONS) == len(set(review.CORRECTIONS)) == 19
    assert len(review.BY_DOCUMENT) == 66
    assert sum(map(len, review.BY_DOCUMENT.values())) == 84


@pytest.mark.parametrize(("code", "target"), [
    ("61998CC0314", "31983L0189"), ("62002CJ0157", "31993L0089"),
    ("62012CC0314", "31996L0009"), ("62019CJ0235", WRONG),
])
def test_review_does_not_invent_cellar_interpretations_or_dangling_targets(code, target):
    node = _node(code)
    node["dcterms:references"] = {"@id": "estleg:Other"}
    iri = linker.celex_to_iri(target)
    assert not linker.link_reviewed_references(node, set())
    assert linker.link_reviewed_references(node, {iri})
    assert node["dcterms:references"] == [{"@id": "estleg:Other"}, {"@id": iri}]
    assert "estleg:interpretsEULaw" not in node
    assert not linker.link_reviewed_references(node, {iri})
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(builder.SCHEMA)
        index_court_eu._add_eu(db, "curia", node)
        details = json.loads(db.execute("SELECT details FROM records").fetchone()[0])
        assert details["references_eu_law"] == [iri]
        assert details["interprets_eu_law"] == []


def test_title_misprint_removed_in_both_graph_formats_without_overriding_cellar():
    old, new = map(linker.celex_to_iri, (WRONG, RIGHT))
    node = _node("62012CC0475")
    node.update({"estleg:interpretsEULaw": {"@id": old}, "estleg:derivationMethod": "title-regex"})
    assert linker.link_decision_node(node, {old, new})
    assert "estleg:interpretsEULaw" not in node
    assert not linker.link_decision_node(node, {old, new})
    node.update({
        "estleg:mentionsEULawInTitle": {"@id": old},
        "estleg:interpretsEULaw": {"@id": new},
        "estleg:derivationMethod": ["title-regex", "cellar-interprets"],
    })
    assert linker.link_decision_node(node, {old, new})
    assert "estleg:mentionsEULawInTitle" not in node
    assert node["estleg:interpretsEULaw"] == {"@id": new}
    assert node["estleg:derivationMethod"] == "cellar-interprets"
    assert node["dcterms:title"] == "Direktiiv 2002/12/EÜ"


def test_relink_keeps_evidence_bound_to_verified_sources(tmp_path):
    curia = tmp_path / "curia"
    curia.mkdir()
    peep = curia / "curia_judgments_peep.json"
    peep.write_text(json.dumps({"@graph": [_node("62012CJ0475")]}))
    evidence = curia / "curia_eu_evidence.json"
    entries = {WRONG: {"62012CJ0475": ["title-regex"]}}
    before = linker._source_hashes(curia)
    evidence.write_text(json.dumps({"schema": 1, "sources": before, "by_act": entries}))
    eu_dir = tmp_path / "eurlex"
    eu_dir.mkdir()
    (eu_dir / "eurlex_directives_peep.json").write_text(json.dumps({"@graph": [
        {"@id": linker.celex_to_iri(RIGHT), "@type": ["estleg:EULegislation"]},
    ]}))
    args = ["--krr-dir", str(tmp_path), "--review-only"]
    linker.main([*args, "--dry-run"])
    assert before == linker._source_hashes(curia)
    linker.main(args)
    after = linker._source_hashes(curia)
    assert after != before
    assert json.loads(evidence.read_bytes()) == {"schema": 1, "sources": after, "by_act": entries}
    report = json.loads((curia / "curia_eu_link_report.json").read_bytes())
    assert report["reviewed_references"] == {"62012CJ0475": [RIGHT]}
    assert report["reference_corrections"][0]["original"] == WRONG
    peep.write_text('{"@graph": []}')
    with pytest.raises(ValueError, match="Stale CURIA"):
        linker.main(args)
    assert json.loads(evidence.read_bytes())["sources"] == after


def test_separate_citation_channels_do_not_create_an_interpretation():
    code = "62019CJ0235"
    node = _node(code)
    title = {"@id": linker.celex_to_iri(WRONG)}
    node.update({
        "estleg:mentionsEULawInTitle": title,
        "estleg:citesEULaw": title,
        "estleg:derivationMethod": ["cellar-cites", "title-regex"],
    })
    known = {title["@id"], linker.celex_to_iri(RIGHT)}
    assert linker.link_decision_node(node, known)
    assert "estleg:interpretsEULaw" not in node
    assert linker.link_decision_node(node, known, {code: [RIGHT]})
    assert node["estleg:interpretsEULaw"] == {"@id": linker.celex_to_iri(RIGHT)}
    assert node["estleg:mentionsEULawInTitle"] == node["estleg:citesEULaw"] == title
    assert not linker.link_decision_node(node, known, {code: [RIGHT]})
    assert linker.link_decision_node(node, known, {code: []})
    assert node["estleg:derivationMethod"] == ["cellar-cites", "title-regex"]
    assert "estleg:interpretsEULaw" not in node


def test_curia_shape_accepts_citations_but_rejects_unknown_methods_and_literal_targets():
    import pyshacl
    from rdflib import DCTERMS, RDF, RDFS, Graph, Literal, Namespace

    from estleg.estleg_common import DERIVATION_METHODS

    ns = Namespace("https://w3id.org/estleg/")
    graph = Graph()
    doc = ns.EUCJ_62012CJ0475
    assert "cellar-cites" in DERIVATION_METHODS
    for predicate, value in [
        (RDF.type, ns.EUCourtDecision), (RDFS.label, Literal("Test")),
        (ns.celexNumber, Literal("62012CJ0475")), (ns.euCourt, ns.EUCourt_CourtOfJustice),
        (ns.euCourtDecisionType, ns.EUDecType_Judgment), (ns.derivationMethod, Literal("cellar-cites")),
        (ns.citesEULaw, ns.EU_32002L0021), (DCTERMS.references, ns.EU_32002L0021),
    ]:
        graph.add((doc, predicate, value))
    shapes = Graph().parse(shacl_validate_all.SHAPES, format="turtle")
    assert pyshacl.validate(graph, shacl_graph=shapes)[0]
    for predicate, value in [
        (ns.derivationMethod, Literal("unknown")), (DCTERMS.references, Literal(RIGHT)),
        (ns.citesEULaw, Literal(RIGHT)), (ns.mentionsEULawInTitle, Literal(RIGHT)),
    ]:
        graph.add((doc, predicate, value))
        assert not pyshacl.validate(graph, shacl_graph=shapes)[0]
        graph.remove((doc, predicate, value))
