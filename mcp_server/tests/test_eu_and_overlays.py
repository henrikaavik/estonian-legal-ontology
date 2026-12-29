"""#505 CURIA-for-directive and #540 overlay-layer tests.

Unit tests monkeypatch the CURIA loader so they never parse the ~22k-decision
peeps. Overlay tests either use fixtures or open a single small harm_*.json.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from estleg_mcp import data, server

try:
    data.corpus_root()
    _CORPUS_AVAILABLE = True
except FileNotFoundError:
    _CORPUS_AVAILABLE = False

_FIXTURE: list[dict] = [
    {
        "@type": ["estleg:EUCourtDecision"],
        "rdfs:label": "Judgment mentioning 32000L0060 (Water Framework).",
        "estleg:celexNumber": "62000CJ0001",
        "estleg:ecliIdentifier": "ECLI:EU:C:2001:1",
        "estleg:eurLexLink": {
            "@value": "https://eur-lex.europa.eu/legal-content/ET/TXT/?uri=CELEX:62000CJ0001"
        },
        "owl:sameAs": {"@id": "http://publications.europa.eu/resource/celex/62000CJ0001"},
    },
    {
        "@type": ["estleg:EUCourtDecision"],
        "rdfs:label": "Unrelated customs tariff case.",
        "estleg:celexNumber": "61996CJ0080",
        "estleg:ecliIdentifier": "ECLI:EU:C:1998:5",
        "owl:sameAs": {"@id": "http://publications.europa.eu/resource/celex/61996CJ0080"},
        "dcterms:source": {"@id": "http://publications.europa.eu/resource/celex/61996CJ0080"},
    },
    {
        "@type": ["estleg:EUCourtDecision"],
        "rdfs:label": "SameAs-only mention of a later directive.",
        "estleg:celexNumber": "62014CJ0099",
        "owl:sameAs": {"@id": "http://publications.europa.eu/resource/celex/32014L0092"},
        "dcterms:source": {"@id": "http://publications.europa.eu/resource/celex/32014L0092"},
    },
]


def _patch_curia(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(data, "_curia_evidence", lambda: {})
    monkeypatch.setattr(data, "_curia_full_text", lambda: {})
    monkeypatch.setattr(data, "_curia_decisions", lambda: tuple(_FIXTURE))


def test_normalize_celex_strips_spaces_and_wrapper() -> None:
    assert data.normalize_celex("32000 L0060") == "32000L0060"
    assert data.normalize_celex("celex:32000l0060") == "32000L0060"
    assert data.normalize_celex("  32000L0060  ") == "32000L0060"
    assert data.normalize_celex("") == ""
    assert data.normalize_celex("   ") == ""


def test_eu_case_law_label_hit_and_spaces(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_curia(monkeypatch)
    items = server.eu_case_law_for_directive("32000 L0060", limit=20)
    assert items == [
        {
            "ecli_or_celex": "ECLI:EU:C:2001:1",
            "decision_type": "",
            "case_number": "",
            "match_basis": "celex-mention",
            "evidence": ["celex-mention"],
            "title": "Judgment mentioning 32000L0060 (Water Framework).",
            "curia_or_eurlex_url": (
                "https://eur-lex.europa.eu/legal-content/ET/TXT/?uri=CELEX:62000CJ0001"
            ),
        }
    ]


def test_eu_case_law_sameas_and_celexnumber(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_curia(monkeypatch)
    sameas = server.eu_case_law_for_directive("32014L0092")
    assert len(sameas) == 1
    assert sameas[0]["ecli_or_celex"] == "62014CJ0099"
    assert sameas[0]["curia_or_eurlex_url"].endswith("CELEX:62014CJ0099")

    own = server.eu_case_law_for_directive("61996CJ0080")
    assert len(own) == 1
    assert own[0]["ecli_or_celex"] == "ECLI:EU:C:1998:5"
    assert own[0]["title"].startswith("Unrelated")


def test_eu_case_law_none_returns_note(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_curia(monkeypatch)
    miss = server.eu_case_law_for_directive("31990L0314")
    assert len(miss) == 1
    assert "note" in miss[0]
    assert "31990L0314" in miss[0]["note"]
    assert server.eu_case_law_for_directive("", limit=5) == [
        {"note": "Päringus '' pole CELEX-numbrit."}
    ]
    assert server.eu_case_law_for_directive("32000L0060", limit=0) == []


def test_eu_case_law_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(data, "_curia_evidence", lambda: {})
    monkeypatch.setattr(data, "_curia_full_text", lambda: {})
    extra = {
        "@type": ["estleg:EUCourtDecision"],
        "rdfs:label": "Second 32000L0060 hit.",
        "estleg:celexNumber": "62000CJ0002",
        "estleg:ecliIdentifier": "ECLI:EU:C:2001:2",
        "estleg:curiaLink": "https://curia.example/62000CJ0002",
    }
    monkeypatch.setattr(data, "_curia_decisions", lambda: (*_FIXTURE, extra))
    capped = server.eu_case_law_for_directive("32000L0060", limit=1)
    assert len(capped) == 1
    assert capped[0]["ecli_or_celex"] == "ECLI:EU:C:2001:1"


@pytest.mark.skipif(not _CORPUS_AVAILABLE, reason="corpus not found")
def test_eu_case_law_cheap_corpus_smoke(monkeypatch: pytest.MonkeyPatch) -> None:
    """Parse only the tiny court-opinions peep (not all 22k decisions)."""
    path = data.krr_dir() / "curia" / "curia_court_opinions_peep.json"
    if not path.is_file():
        pytest.skip("curia_court_opinions_peep.json not present")
    data._curia_decisions.cache_clear()
    monkeypatch.setattr(data, "_curia_peep_paths", lambda: [path])
    hits = data.eu_case_law_for_directive("61991CV0001")
    if not hits:
        pytest.skip("no CELEX hit in court-opinions peep")
    assert hits[0]["ecli_or_celex"]
    assert hits[0]["title"]
    assert hits[0]["curia_or_eurlex_url"]


@pytest.mark.skipif(not _CORPUS_AVAILABLE, reason="corpus not found")
def test_eu_case_law_directive_smoke_skips_if_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    """Directive CELEX in CURIA is #418-empty; skip rather than fail."""
    path = data.krr_dir() / "curia" / "curia_court_opinions_peep.json"
    if not path.is_file():
        pytest.skip("curia_court_opinions_peep.json not present")
    data._curia_decisions.cache_clear()
    monkeypatch.setattr(data, "_curia_peep_paths", lambda: [path])
    hits = data.eu_case_law_for_directive("32000L0060")
    if not hits:
        pytest.skip("no CURIA hit for 32000L0060 (expected under #418)")
    assert hits[0]["ecli_or_celex"]


def test_define_term_uses_concepts_overlay(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(data, "corpus_root", lambda: tmp_path)
    graph = (
        {
            "@id": "estleg:Concept_elatis",
            "@type": ["estleg:Concept"],
            "skos:prefLabel": "elatis",
            "skos:definition": "Maintenance obligation.",
        },
        {
            "@id": "estleg:LegalConcept_leping",
            "@type": ["estleg:LegalConcept"],
            "rdfs:label": "leping",
            "estleg:definition": "A contract.",
        },
    )
    monkeypatch.setattr(data, "overlay_graph", lambda layer, key="": graph)
    terms = server.define_term("elatis", limit=5)
    assert terms == [
        {
            "id": "estleg:Concept_elatis",
            "label": "elatis",
            "definition": "Maintenance obligation.",
            "match_basis": "concept",
            # #714: every row carries the defining act's citation; this
            # fixture concept records none, so the citation is honestly empty.
            "defined_in": "",
            "source_act": "",
            "rt_url": "",
        }
    ]
    assert server.define_term("", limit=5) == []


def test_overlay_path_and_harmonisation_loader(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(data, "corpus_root", lambda: tmp_path)
    graph = (
        {
            "@id": "estleg:Harmonisation_32000L0060",
            "@type": ["estleg:HarmonisationLink"],
            "rdfs:label": "Harmonisation: 32000L0060",
            "estleg:harmonises": [{"@id": "estleg:VEE_Map_2026"}],
        },
        {
            "@id": "estleg:Harm_32000L0060_FIN_1",
            "@type": ["estleg:HarmonisationLink"],
            "rdfs:label": "Finland: water measure",
            "estleg:memberStateCode": "FIN",
            "estleg:nationalCelex": "72000L0060FIN_1",
        },
    )
    monkeypatch.setattr(data, "overlay_graph", lambda layer, key="": graph)
    monkeypatch.setattr(data, "krr_dir", lambda: Path("/tmp/krr_outputs"))
    harm = data.overlay_path("harmonisation", "32000 L0060")
    assert harm is not None and harm.name == "harm_32000L0060.json"
    assert data.overlay_path("concepts") is not None
    assert data.overlay_path("nope") is None
    rows = server.harmonisation_for_directive("32000 L0060", limit=10)
    assert {r["id"] for r in rows} == {
        "estleg:Harmonisation_32000L0060",
        "estleg:Harm_32000L0060_FIN_1",
    }
    fin = next(r for r in rows if r["member_state"] == "FIN")
    assert fin["national_celex"] == "72000L0060FIN_1"
    assert server.harmonisation_for_directive("", limit=5) == [
        {"note": "Päringus '' pole CELEX-numbrit."}
    ]
    assert server.harmonisation_for_directive("32000L0060", limit=0) == []


@pytest.mark.skipif(not _CORPUS_AVAILABLE, reason="corpus not found")
def test_harmonisation_overlay_opens_real_harm_file() -> None:
    data.overlay_graph.cache_clear()
    path = data.overlay_path("harmonisation", "32000L0060")
    assert path is not None and path.is_file()
    rows = data.harmonisation_for_directive("32000L0060", limit=5)
    assert rows
    assert any("32000L0060" in r["label"] or r["id"] for r in rows)


def test_layers_available_documents_overlays(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        data,
        "layers_available",
        lambda: [
            {
                "layer": "concepts",
                "path": "krr_outputs/concepts/concepts_combined.jsonld",
                "status": "wired",
                "tools": "define_term",
                "present": "yes",
                "note": "",
            },
            {
                "layer": "harmonisation",
                "path": "krr_outputs/harmonisation/harmonisation_by_directive/harm_*.json",
                "status": "loadable",
                "tools": "harmonisation_for_directive",
                "present": "yes",
                "note": "",
            },
            {
                "layer": "similarity",
                "path": "krr_outputs/reports/similarity_index.json",
                "status": "excluded",
                "tools": "",
                "present": "no",
                "note": "Git LFS",
            },
        ],
    )
    rows = server.layers_available()
    by_layer = {r["layer"]: r for r in rows}
    assert by_layer["concepts"]["status"] == "wired"
    assert by_layer["harmonisation"]["status"] == "loadable"
    assert by_layer["similarity"]["status"] == "excluded"


@pytest.mark.skipif(not _CORPUS_AVAILABLE, reason="corpus not found")
def test_layers_available_corpus_shapes() -> None:
    rows = server.layers_available()
    by_layer = {r["layer"]: r for r in rows}
    for key in ("concepts", "harmonisation", "sanctions", "similarity", "combined_ontology"):
        assert key in by_layer, key
        assert {"layer", "path", "status", "tools", "present", "note"} <= set(by_layer[key])
    assert by_layer["concepts"]["status"] == "wired"
    assert "define_term" in by_layer["concepts"]["tools"]
    assert by_layer["harmonisation"]["status"] == "loadable"
    assert by_layer["similarity"]["status"] == "excluded"
    assert by_layer["combined_ontology"]["status"] == "excluded"
    assert by_layer["annotations"]["status"] == "excluded"


def test_body_evidence_and_unavailable_text(monkeypatch):
    _patch_curia(monkeypatch)
    monkeypatch.setattr(
        data,
        "_curia_full_text",
        lambda: {
            "scanned": {"62000CJ0001": ["ET", "fixture", "digest"]},
            "by_act": {"32000L0060": {"62000CJ0001": "2000/60"}},
        },
    )
    (hit,) = server.eu_case_law_for_directive("32000L0060", evidence="full-text")
    assert hit["full_text_checked"] and hit["full_text_match"]["reference"] == "2000/60"
    assert hit["full_text_match"]["language"] == "ET"
    (other,) = server.eu_case_law_for_directive("61996CJ0080")
    assert other["full_text_checked"] is False


@pytest.mark.parametrize(("code", "method", "target"), [
    ("62012CC0556", "full-text", "32002L0019"),
    ("62012CJ0475", "title-regex", "32002L0021"),
])
def test_review_changes_only_the_document_and_channel_in_error(tmp_path, monkeypatch, code, method, target):
    original, valid = "32002L0012", "62019CJ0235"
    monkeypatch.setattr(data, "krr_dir", lambda: tmp_path)
    (tmp_path / "curia").mkdir()
    correction = {"document": code, "method": method, "original": original, "corrected": target}
    report = {
        "reviewed_references": {code: [target], valid: [original]},
        "reference_corrections": [None, {"document": []}, {**correction, "extra": "omit"}],
    }
    (tmp_path / "curia/curia_eu_link_report.json").write_text(json.dumps(report))
    decisions = [
        {"estleg:celexNumber": doc, "dcterms:references": [{"@id": f"estleg:EU_{act}"}]}
        for doc, act in [(code, target), (valid, original)]
    ]
    monkeypatch.setattr(data, "_curia_decisions", lambda: decisions)
    indexed = {target: {code: ["cellar-cites"]}, original: {code: []}}
    body = {
        "scanned": {doc: ["EN", "fixture", "digest"] for doc in (code, valid)},
        "by_act": {original: {valid: "2002/12"}},
    }
    if method == "full-text":
        body["by_act"][original][code] = "2002/12"
    else:
        indexed[original][code].append("title-regex")
    monkeypatch.setattr(data, "_curia_evidence", lambda: indexed)
    monkeypatch.setattr(data, "_curia_full_text", lambda: body)
    (good,) = server.eu_case_law_for_directive(original)
    assert good["ecli_or_celex"] == valid
    assert good["full_text_match"]["reference"] == "2002/12"
    assert good["evidence"] == ["full-text", "reviewed-reference"]
    (fixed,) = server.eu_case_law_for_directive(target, evidence="reviewed-reference")
    assert fixed["reference_correction"] == correction
    assert fixed["evidence"] == ["cellar-cites", "reviewed-reference"]
    assert "full_text_match" not in fixed
    # Another language and official evidence are independent of this finding.
    indexed[original][code].append("cellar-interprets")
    (official,) = data.eu_case_law_for_directive(original, evidence="cellar-interprets")
    assert official["evidence"] == ["cellar-interprets"]
    if method == "full-text":
        body["scanned"][code][0] = "FR"
        assert len(data.eu_case_law_for_directive(original, evidence="full-text")) == 2
        body["scanned"][code][0] = "EN"
    # A report copied to an unlinked graph cannot suppress or create hits.
    decisions[0]["dcterms:references"] = []
    assert not data.eu_case_law_for_directive(target, evidence="reviewed-reference")
    assert len(data.eu_case_law_for_directive(original)) == 2
