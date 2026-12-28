"""Tests for scripts/fix_all_issues.py builders.

Focus: the canonical combined-ontology builder must NEVER re-ingest the
previous `combined_ontology.jsonld` output, must respect the explicit
JSON-LD allowlist, and must be idempotent across consecutive runs.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from estleg import fix_all_issues


@pytest.fixture
def seed_registry(tmp_path, monkeypatch):
    seed = tmp_path / "synthetic-seed.json"
    seed.write_text(json.dumps({"registry_exceptions": {
        "kriminaalmenetluse_peep.json": {"category": "procedure_map"},
        "deprecated_duplicates": {"reason": "#426"},
    }}))
    monkeypatch.setattr(fix_all_issues, "REGISTRY_EXCEPTIONS_PATH", seed)


def write_json(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def graph_ids(doc: dict) -> set[str]:
    return {n["@id"] for n in doc.get("@graph", []) if isinstance(n, dict) and "@id" in n}


def make_source_doc(ids: list[str]) -> dict:
    return {
        "@graph": [
            {
                "@id": nid,
                "@type": ["estleg:LegalProvision"],
                "estleg:paragrahv": "§ 1.",
                "estleg:summary": "Summary",
                "estleg:requestedCluster": {"@id": f"{nid}_cluster"},
            }
            for nid in ids
        ]
    }


def test_canonical_combined_inputs_excludes_output_and_unallowed_jsonld(tmp_path):
    write_json(tmp_path / "law_a_peep.json", make_source_doc(["estleg:A_1"]))
    write_json(tmp_path / "controlled_vocabulary.jsonld", {"@graph": [{"@id": "estleg:Act"}]})
    # combined output file from a previous build — must be excluded
    write_json(tmp_path / "combined_ontology.jsonld", {"@graph": [{"@id": "estleg:Stale_1"}]})
    # arbitrary aggregate/report — must be excluded
    write_json(tmp_path / "draft_impact_report.json", {"@graph": [{"@id": "estleg:Report"}]})
    # arbitrary jsonld outside the allowlist — must be excluded
    write_json(tmp_path / "random_aggregate.jsonld", {"@graph": [{"@id": "estleg:Random"}]})

    inputs = fix_all_issues.canonical_combined_inputs(tmp_path)
    names = [p.name for p in inputs]

    assert "law_a_peep.json" in names
    assert "controlled_vocabulary.jsonld" in names
    assert "combined_ontology.jsonld" not in names
    assert "draft_impact_report.json" not in names
    assert "random_aggregate.jsonld" not in names


def test_combined_builder_does_not_carry_forward_stale_nodes(tmp_path):
    # Canonical source: one node from the current corpus.
    write_json(tmp_path / "law_a_peep.json", make_source_doc(["estleg:A_1"]))
    # Allowlisted vocabulary: contributes a stable node.
    write_json(
        tmp_path / "controlled_vocabulary.jsonld",
        {"@graph": [{"@id": "estleg:Vocab_X", "@type": ["owl:Class"]}]},
    )
    # Stale previous combined: contains a node that no longer exists in
    # any source. The new builder must not pick this up.
    write_json(
        tmp_path / "combined_ontology.jsonld",
        {
            "@graph": [
                {
                    "@id": "estleg:Stale_Old_1",
                    "@type": ["estleg:LegalProvision"],
                    "estleg:requestedCluster": "estleg:Stale_Cluster",  # the bad string-literal shape
                }
            ]
        },
    )

    fix_all_issues.generate_combined_jsonld(tmp_path)

    rebuilt = read_json(tmp_path / "combined_ontology.jsonld")
    ids = graph_ids(rebuilt)
    assert "estleg:A_1" in ids
    assert "estleg:Vocab_X" in ids
    assert "estleg:Stale_Old_1" not in ids


def test_combined_builder_is_idempotent(tmp_path):
    write_json(tmp_path / "law_a_peep.json", make_source_doc(["estleg:A_1", "estleg:A_2"]))
    write_json(
        tmp_path / "controlled_vocabulary.jsonld",
        {"@graph": [{"@id": "estleg:Vocab_X", "@type": ["owl:Class"]}]},
    )

    fix_all_issues.generate_combined_jsonld(tmp_path)
    first = read_json(tmp_path / "combined_ontology.jsonld")
    fix_all_issues.generate_combined_jsonld(tmp_path)
    second = read_json(tmp_path / "combined_ontology.jsonld")

    assert first == second
    # #616: the build stamps a dataset-level owl:Ontology version header at
    # @graph[0] in addition to the corpus nodes.
    assert graph_ids(second) == {
        "estleg:A_1",
        "estleg:A_2",
        "estleg:Vocab_X",
        estleg_common.ONTOLOGY_IRI,
    }
    # #720: plus the in-band personal-data flag from COMBINED_JSONLD_TARGETS.
    expected_head = estleg_common.combined_ontology_header()
    estleg_common.stamp_personal_data_flag(
        expected_head,
        estleg_common.combined_target_contains_personal_data("combined_ontology.jsonld"),
    )
    assert second["@graph"][0] == expected_head


def test_combined_builder_skips_unallowed_root_jsonld(tmp_path):
    write_json(tmp_path / "law_a_peep.json", make_source_doc(["estleg:A_1"]))
    write_json(
        tmp_path / "some_other_aggregate.jsonld",
        {"@graph": [{"@id": "estleg:NotASource", "@type": ["owl:Thing"]}]},
    )

    fix_all_issues.generate_combined_jsonld(tmp_path)

    rebuilt = read_json(tmp_path / "combined_ontology.jsonld")
    assert "estleg:NotASource" not in graph_ids(rebuilt)
    assert "estleg:A_1" in graph_ids(rebuilt)


def test_combined_builder_merges_nodes_sharing_an_id(tmp_path):
    """Two input nodes sharing an @id are MERGED, not first-write-wins (#281).

    The old builder dropped the second file's node wholesale once its @id had
    been seen. Now complementary properties from both files are retained:
    list-valued props are unioned, scalars present in only one file are kept,
    and the node survives exactly once in the combined graph.
    """
    # File A: node with one reference + a scalar only it carries.
    write_json(
        tmp_path / "law_a_peep.json",
        {
            "@graph": [
                {
                    "@id": "estleg:Shared_1",
                    "@type": ["estleg:LegalProvision"],
                    "estleg:paragrahv": "§ 1.",
                    "estleg:references": [{"@id": "estleg:Target_A"}],
                    "estleg:onlyInA": "alpha",
                }
            ]
        },
    )
    # File B: same @id with a DIFFERENT reference + a scalar only it carries.
    write_json(
        tmp_path / "law_b_peep.json",
        {
            "@graph": [
                {
                    "@id": "estleg:Shared_1",
                    "@type": ["estleg:LegalProvision"],
                    "estleg:references": [{"@id": "estleg:Target_B"}],
                    "estleg:onlyInB": "beta",
                }
            ]
        },
    )

    fix_all_issues.generate_combined_jsonld(tmp_path)
    combined = read_json(tmp_path / "combined_ontology.jsonld")
    graph = combined["@graph"]

    # The shared id appears exactly once.
    shared_nodes = [n for n in graph if n.get("@id") == "estleg:Shared_1"]
    assert len(shared_nodes) == 1
    node = shared_nodes[0]

    # Both files' complementary scalars are retained.
    assert node["estleg:onlyInA"] == "alpha"
    assert node["estleg:onlyInB"] == "beta"
    assert node["estleg:paragrahv"] == "§ 1."

    # List-valued `estleg:references` is the UNION of both files' references.
    ref_ids = {r["@id"] for r in node["estleg:references"]}
    assert ref_ids == {"estleg:Target_A", "estleg:Target_B"}


def test_combined_builder_unions_without_duplicating_shared_values(tmp_path):
    """Union de-duplicates list values shared by both files (#281)."""
    common_ref = {"@id": "estleg:Common"}
    write_json(
        tmp_path / "law_a_peep.json",
        {"@graph": [{"@id": "estleg:N", "estleg:references": [common_ref, {"@id": "estleg:A"}]}]},
    )
    write_json(
        tmp_path / "law_b_peep.json",
        {"@graph": [{"@id": "estleg:N", "estleg:references": [common_ref, {"@id": "estleg:B"}]}]},
    )

    fix_all_issues.generate_combined_jsonld(tmp_path)
    node = next(
        n for n in read_json(tmp_path / "combined_ontology.jsonld")["@graph"]
        if n["@id"] == "estleg:N"
    )
    ref_ids = [r["@id"] for r in node["estleg:references"]]
    # Common appears once; A and B both present.
    assert ref_ids.count("estleg:Common") == 1
    assert set(ref_ids) == {"estleg:Common", "estleg:A", "estleg:B"}


def test_combined_builder_keeps_first_on_divergent_scalar(tmp_path, capsys):
    """Divergent scalar values keep the first file's value and warn (#281)."""
    write_json(
        tmp_path / "law_a_peep.json",
        {"@graph": [{"@id": "estleg:N", "estleg:paragrahv": "§ 1."}]},
    )
    write_json(
        tmp_path / "law_b_peep.json",
        {"@graph": [{"@id": "estleg:N", "estleg:paragrahv": "§ 999."}]},
    )

    fix_all_issues.generate_combined_jsonld(tmp_path)
    node = next(
        n for n in read_json(tmp_path / "combined_ontology.jsonld")["@graph"]
        if n["@id"] == "estleg:N"
    )
    # First file wins; a warning is surfaced on stdout.
    assert node["estleg:paragrahv"] == "§ 1."
    out = capsys.readouterr().out
    assert "WARNING" in out and "estleg:paragrahv" in out


def test_combined_builder_does_not_mutate_source_node(tmp_path):
    """Merging must not mutate the source document's node object (#281).

    The builder keeps a copy of the first node, so a later merge can't bleed
    back into the on-disk source file's in-memory representation. We assert
    the source file on disk is byte-unchanged after the build.
    """
    src_a = tmp_path / "law_a_peep.json"
    write_json(src_a, {"@graph": [{"@id": "estleg:N", "estleg:references": [{"@id": "estleg:A"}]}]})
    before = src_a.read_text(encoding="utf-8")
    write_json(
        tmp_path / "law_b_peep.json",
        {"@graph": [{"@id": "estleg:N", "estleg:references": [{"@id": "estleg:B"}]}]},
    )

    fix_all_issues.generate_combined_jsonld(tmp_path)
    assert src_a.read_text(encoding="utf-8") == before


def test_save_json_is_atomic(tmp_path):
    """`fix_all_issues.save_json` writes atomically and leaves no tempfile (#280)."""
    target = tmp_path / "out.json"
    fix_all_issues.save_json(target, {"@graph": [{"@id": "estleg:X"}]})
    text = target.read_text(encoding="utf-8")
    assert text.endswith("\n")
    assert read_json(target) == {"@graph": [{"@id": "estleg:X"}]}
    assert list(tmp_path.glob(".*tmp")) == []


def test_atomic_write_text_leaves_original_on_failure(tmp_path, monkeypatch):
    """`_atomic_write_text` preserves the original file if the write fails (#280)."""
    import pytest

    target = tmp_path / "doc.md"
    target.write_text("original\n", encoding="utf-8")

    # Force os.replace to fail AFTER the tempfile is written.
    def boom(*_args, **_kwargs):
        raise OSError("simulated rename failure")

    monkeypatch.setattr(fix_all_issues.os, "replace", boom)
    with pytest.raises(OSError):
        fix_all_issues._atomic_write_text(target, "new content")

    # Original intact, no tempfile dropping survives.
    assert target.read_text(encoding="utf-8") == "original\n"
    assert list(tmp_path.glob(".*tmp")) == []


def test_combined_context_binds_dcterms(tmp_path):
    """Regression for issue #139/#138.

    Source peep files use ``dcterms:subject`` / ``dcterms:source``; if the
    combined context drops the dcterms binding, rdflib parses those as
    raw curies instead of ``http://purl.org/dc/terms/*`` IRIs and
    downstream consumers (Seadusloome) lose every Dublin Core Terms
    triple.
    """
    import rdflib

    write_json(
        tmp_path / "law_a_peep.json",
        {
            "@graph": [
                {
                    "@id": "estleg:A_1",
                    "@type": ["estleg:LegalProvision"],
                    "estleg:paragrahv": "§ 1.",
                    "estleg:summary": "Summary",
                    "estleg:requestedCluster": {"@id": "estleg:A_1_cluster"},
                    "dcterms:subject": "Topic",
                    "dcterms:source": "https://example.org/A_1",
                }
            ]
        },
    )

    fix_all_issues.generate_combined_jsonld(tmp_path)

    combined = read_json(tmp_path / "combined_ontology.jsonld")
    ctx = combined["@context"]
    assert ctx.get("dcterms") == "http://purl.org/dc/terms/"

    g = rdflib.Graph()
    g.parse(str(tmp_path / "combined_ontology.jsonld"), format="json-ld")
    predicates = {str(p) for _, p, _ in g}
    assert "http://purl.org/dc/terms/subject" in predicates
    assert "http://purl.org/dc/terms/source" in predicates
    assert not any(p.startswith("dcterms:") for p in predicates)


# ---------------------------------------------------------------------------
# #607(a): the combined artifact must keep ``eli:id_local`` on EU closure stubs
# (it was dropped — STUB_KEEP_PROPS omitted it) and declare the ``eli`` prefix.
# ---------------------------------------------------------------------------


def test_eli_id_local_kept_on_closure_stub():
    """A graph-closure stub built from a full EU node must carry ``eli:id_local``
    (the natural id) — its sibling identifiers celexNumber/eliIdentifier are
    already kept, so dropping it loses the only real eli: triple."""
    source = {
        "@id": "estleg:EU_32008R0015",
        "@type": ["owl:NamedIndividual", "estleg:EULegislation"],
        "rdfs:label": "Reg 15/2008",
        "estleg:celexNumber": "32008R0015",
        "estleg:eliIdentifier": {
            "@value": "http://data.europa.eu/eli/reg/2008/15/oj",
            "@type": "xsd:anyURI",
        },
        "eli:id_local": "reg/2008/15",
        "owl:sameAs": [
            {"@id": "http://publications.europa.eu/resource/celex/32008R0015"},
            {"@id": "http://data.europa.eu/eli/reg/2008/15/oj"},
        ],
        # An internal estleg: object ref — must be stripped from the leaf stub.
        "estleg:euDocumentType": {"@id": "estleg:EUDocType_Regulation"},
    }
    stub = fix_all_issues._make_closure_stub(source)
    assert stub["eli:id_local"] == "reg/2008/15"
    assert stub["estleg:celexNumber"] == "32008R0015"
    # External owl:sameAs links survive; internal euDocumentType ref does not.
    assert "owl:sameAs" in stub
    assert "estleg:euDocumentType" not in stub
    assert stub["estleg:isStubNode"] is True


def test_eli_id_local_in_stub_keep_props():
    assert "eli:id_local" in fix_all_issues.STUB_KEEP_PROPS


def test_combined_context_binds_eli(tmp_path):
    """The combined @context must declare the ``eli`` prefix so ``eli:id_local``
    on EU stubs is a resolvable CURIE, not an undeclared term (#607a)."""
    write_json(
        tmp_path / "law_a_peep.json",
        {
            "@graph": [
                {
                    "@id": "estleg:A_1",
                    "@type": ["estleg:LegalProvision"],
                    "estleg:paragrahv": "§ 1.",
                    "estleg:summary": "Summary",
                    "estleg:requestedCluster": {"@id": "estleg:A_1_cluster"},
                }
            ]
        },
    )
    fix_all_issues.generate_combined_jsonld(tmp_path)
    combined = read_json(tmp_path / "combined_ontology.jsonld")
    assert combined["@context"].get("eli") == "http://data.europa.eu/eli/ontology#"


# ---------------------------------------------------------------------------
# Regression tests for #159 (lossless dc:source, stable intra-file dedup,
# date.today INDEX, recursive audit, and import paths).
# ---------------------------------------------------------------------------


def test_normalize_dc_source_preserves_multi_value_array():
    """`normalize_dc_source` no longer joins lists with `'; '` (#159).

    Multi-element source arrays must round-trip unchanged (modulo
    str() coercion) so that a source string that itself contains
    `'; '` cannot be silently merged into a sibling source.
    """
    fix_all_issues.stats["dc_source_fixes"] = 0  # local reset
    node = {
        "dc:source": [
            "Riigi Teataja 2023; supplement",  # contains the legacy join token!
            "Decree 42/2024",
        ]
    }
    fix_all_issues.normalize_dc_source(node)

    assert node["dc:source"] == [
        "Riigi Teataja 2023; supplement",
        "Decree 42/2024",
    ]
    assert fix_all_issues.stats["dc_source_fixes"] == 1


def test_normalize_dc_source_collapses_singleton_array():
    """A single-element list collapses to a scalar, preserving consumer ergonomics."""
    fix_all_issues.stats["dc_source_fixes"] = 0
    node = {"dc:source": ["solo"]}
    fix_all_issues.normalize_dc_source(node)
    assert node["dc:source"] == "solo"


def test_normalize_dc_source_leaves_scalar_untouched():
    """A pre-existing scalar value is unchanged — the function is idempotent."""
    fix_all_issues.stats["dc_source_fixes"] = 0
    node = {"dc:source": "single"}
    fix_all_issues.normalize_dc_source(node)
    assert node["dc:source"] == "single"
    assert fix_all_issues.stats["dc_source_fixes"] == 0


def test_fix_intra_file_duplicates_is_stable_across_runs(tmp_path):
    """Stable hash-based suffixes converge on a fixed point (#159).

    Earlier the suffix was `_dup{count}` derived from enumeration
    order, which flipped if the upstream extractor reordered nodes.
    The new content-hash suffix gives every duplicate node a fixed
    rename regardless of position, and a second run is a no-op.
    """
    doc_first = {
        "@graph": [
            {"@id": "estleg:N_1", "@type": ["estleg:LegalProvision"], "v": "alpha"},
            {"@id": "estleg:N_1", "@type": ["estleg:LegalProvision"], "v": "beta"},
            {"@id": "estleg:N_1", "@type": ["estleg:LegalProvision"], "v": "gamma"},
        ]
    }
    # Same nodes, different order.
    doc_reordered = {
        "@graph": [
            {"@id": "estleg:N_1", "@type": ["estleg:LegalProvision"], "v": "gamma"},
            {"@id": "estleg:N_1", "@type": ["estleg:LegalProvision"], "v": "alpha"},
            {"@id": "estleg:N_1", "@type": ["estleg:LegalProvision"], "v": "beta"},
        ]
    }
    import copy

    d1 = copy.deepcopy(doc_first)
    d2 = copy.deepcopy(doc_reordered)
    assert fix_all_issues._fix_intra_file_duplicates_in_doc(d1)
    assert fix_all_issues._fix_intra_file_duplicates_in_doc(d2)

    # Each renamed node carries a deterministic hash suffix that is the
    # same in both documents (modulo which node was kept as the head).
    ids_in_first = sorted(n["@id"] for n in d1["@graph"])
    ids_in_second = sorted(n["@id"] for n in d2["@graph"])
    # The dedup keeps the first occurrence; reordering shifts which
    # node carries the original `estleg:N_1` and which carry the
    # hash suffixes — but the SET of suffixes must be identical.
    suffixes_first = {nid for nid in ids_in_first if nid != "estleg:N_1"}
    suffixes_second = {nid for nid in ids_in_second if nid != "estleg:N_1"}
    # Each rewritten id has the form `estleg:N_1_dup_<8hex>`.
    assert all(nid.startswith("estleg:N_1_dup_") for nid in suffixes_first)
    assert all(nid.startswith("estleg:N_1_dup_") for nid in suffixes_second)

    # Convergence: a second pass on the already-fixed doc must be a
    # no-op (returns False, no further mutations).
    assert fix_all_issues._fix_intra_file_duplicates_in_doc(d1) is False
    snapshot = json.dumps(d1, sort_keys=True)
    assert fix_all_issues._fix_intra_file_duplicates_in_doc(d1) is False
    assert json.dumps(d1, sort_keys=True) == snapshot


def test_fix_intra_file_duplicates_preserves_head_references(tmp_path):
    """References to the duplicated @id keep targeting the kept head (#159).

    When a node id appears N times, the deduplicator keeps the FIRST
    occurrence under the original id and renames the rest with content-
    hash suffixes. Any reference to the original id is ambiguous (it
    could have meant any of the N copies); the safest choice is to
    preserve the reference so it lands on the head — anything else
    would change consumer-visible meaning.
    """
    doc = {
        "@graph": [
            {"@id": "estleg:N_1", "@type": ["estleg:LegalProvision"], "v": 1},
            {"@id": "estleg:N_1", "@type": ["estleg:LegalProvision"], "v": 2},
            # Other node references the duplicate id directly.
            {"@id": "estleg:Other", "estleg:references": [{"@id": "estleg:N_1"}]},
        ]
    }
    fix_all_issues._fix_intra_file_duplicates_in_doc(doc)

    new_ids = [n["@id"] for n in doc["@graph"]]
    # The first occurrence keeps the original id, the second is renamed.
    assert new_ids[0] == "estleg:N_1"
    assert new_ids[1].startswith("estleg:N_1_dup_")
    other = next(n for n in doc["@graph"] if n["@id"] == "estleg:Other")
    # Reference unchanged — points at the kept head.
    assert other["estleg:references"][0]["@id"] == "estleg:N_1"


@pytest.mark.usefixtures("seed_registry")
def test_generate_index_stamps_build_evaluation_date(tmp_path, monkeypatch):
    """`INDEX.json.generated` is the declared build date, never the wall clock (#704).

    INDEX.json is hashed into the release manifest, so a `date.today()` stamp
    put the run day into the content hash and churned the file on every
    rebuild. #159's complaint (a hand-typed literal) stays fixed: the value
    follows `BUILD_EVALUATION_DATE`, which the release pins.
    """
    from estleg import estleg_common

    monkeypatch.setattr(fix_all_issues, "KRR_DIR", tmp_path)
    monkeypatch.setattr(estleg_common, "BUILD_EVALUATION_DATE", "2031-02-03")
    write_json(tmp_path / "law_a_peep.json", make_source_doc(["estleg:A_1"]))

    fix_all_issues.generate_index()
    first = (tmp_path / "INDEX.json").read_bytes()
    fix_all_issues.generate_index()

    index = read_json(tmp_path / "INDEX.json")
    assert index["generated"] == "2031-02-03"
    assert (tmp_path / "INDEX.json").read_bytes() == first


def test_registry_exception_seed_comes_from_the_data_file(tmp_path, monkeypatch):
    """The seed lives in data/registry_exceptions.json (#704), not in code."""
    seed = tmp_path / "registry_exceptions.json"
    write_json(seed, {"registry_exceptions": {"x_peep.json": {"category": "c", "reason": "r"}}})
    monkeypatch.setattr(fix_all_issues, "REGISTRY_EXCEPTIONS_PATH", seed)
    krr = tmp_path / "krr"
    krr.mkdir()
    monkeypatch.setattr(fix_all_issues, "KRR_DIR", krr)
    write_json(krr / "law_a_peep.json", make_source_doc(["estleg:A_1"]))

    fix_all_issues.generate_index()

    assert read_json(krr / "INDEX.json")["registry_exceptions"] == {
        "x_peep.json": {"category": "c", "reason": "r"}
    }


def test_committed_registry_exception_seed_keeps_the_known_entries():
    seed = fix_all_issues.load_registry_exceptions()
    assert seed == fix_all_issues.DEFAULT_REGISTRY_EXCEPTIONS
    assert {
        "kriminaalmenetluse_peep.json",
        "deprecated_duplicates",
    } <= set(seed)


def test_missing_registry_exception_seed_fails_loudly(tmp_path):
    with pytest.raises(FileNotFoundError):
        fix_all_issues.load_registry_exceptions(tmp_path / "absent.json")


@pytest.mark.usefixtures("seed_registry")
def test_generate_index_excludes_derived_jsonld_and_preserves_exceptions(tmp_path, monkeypatch):
    monkeypatch.setattr(fix_all_issues, "KRR_DIR", tmp_path)
    write_json(
        tmp_path / "INDEX.json",
        {
            "registry_exceptions": {
                "legacy_map_peep.json": {
                    "category": "concept_map",
                    "reason": "legacy concept map",
                }
            }
        },
    )
    write_json(tmp_path / "law_a_peep.json", make_source_doc(["estleg:A_1"]))
    write_json(tmp_path / "municipalities_peep.json", make_source_doc(["estleg:Municipalities"]))
    write_json(tmp_path / "issuers_kov_peep.json", make_source_doc(["estleg:Issuers"]))
    write_json(tmp_path / "controlled_vocabulary.jsonld", {"@graph": [{"@id": "estleg:Vocab"}]})
    write_json(tmp_path / "combined_ontology.jsonld", {"@graph": [{"@id": "estleg:Combined"}]})
    write_json(tmp_path / "karistusseadustik_eriosa_owl.jsonld", {"@graph": [{"@id": "estleg:KarS_Owl"}]})

    fix_all_issues.generate_index()

    index = read_json(tmp_path / "INDEX.json")
    indexed_files = {
        file_name
        for law in index["laws"]
        for file_name in law.get("files", [])
    }
    assert "law_a_peep.json" in indexed_files
    assert "karistusseadustik_eriosa_owl.jsonld" in indexed_files
    assert "municipalities_peep.json" not in indexed_files
    assert "issuers_kov_peep.json" not in indexed_files
    assert "controlled_vocabulary.jsonld" not in indexed_files
    assert "combined_ontology.jsonld" not in indexed_files
    assert index["registry_exceptions"]["legacy_map_peep.json"]["category"] == "concept_map"
    assert (
        index["registry_exceptions"]["kriminaalmenetluse_peep.json"]["category"]
        == "procedure_map"
    )


@pytest.mark.usefixtures("seed_registry")
def test_active_exception_peeps_excluded_dead_ones_indexed(tmp_path, monkeypatch):
    """Only the active non-law registry peeps are excluded from the law index.

    After PR #232 the maksejõuetus/KOV concept-map peeps were renamed; their
    successors are now real laws and must be indexed (#243). The two dead
    `INDEX_EXCLUDED_PEEPS` entries were removed, so a renamed successor like
    `fuusilise_isiku_maksejouetuse_seadus_peep.json` is no longer filtered,
    while the still-active `municipalities_peep.json` and
    `issuers_kov_peep.json` registries stay excluded.
    """
    monkeypatch.setattr(fix_all_issues, "KRR_DIR", tmp_path)
    write_json(tmp_path / "municipalities_peep.json", make_source_doc(["estleg:Municipalities"]))
    write_json(tmp_path / "issuers_kov_peep.json", make_source_doc(["estleg:Issuers"]))
    write_json(
        tmp_path / "fuusilise_isiku_maksejouetuse_seadus_peep.json",
        make_source_doc(["estleg:FIMS_1"]),
    )

    fix_all_issues.generate_index()

    index = read_json(tmp_path / "INDEX.json")
    indexed_files = {
        file_name
        for law in index["laws"]
        for file_name in law.get("files", [])
    }
    # Active non-law registry peeps stay excluded.
    assert "municipalities_peep.json" not in indexed_files
    assert "issuers_kov_peep.json" not in indexed_files
    # The renamed successor is a real law and IS indexed.
    assert "fuusilise_isiku_maksejouetuse_seadus_peep.json" in indexed_files


def _write_decisions(path: Path, deprecations: list[dict]) -> None:
    """Write a minimal `legacy_statute_decisions.json`-shaped file (#426)."""
    write_json(
        path,
        {
            "issue": "#426",
            "policy": {"deprecate": "...", "keep": "..."},
            "deprecations": deprecations,
            "keeps": [],
        },
    )


def test_load_deprecated_statutes_absent_file_returns_empty(tmp_path, monkeypatch):
    """A missing decisions file yields an empty mapping (#426 standalone-safe)."""
    monkeypatch.setattr(
        fix_all_issues,
        "LEGACY_STATUTE_DECISIONS_PATH",
        tmp_path / "does_not_exist.json",
    )
    assert fix_all_issues.load_deprecated_statutes() == {}


def test_load_deprecated_statutes_filters_by_verdict(tmp_path, monkeypatch):
    """Only `verdict == "deprecate"` entries are returned, keyed by file (#426)."""
    decisions = tmp_path / "decisions.json"
    _write_decisions(
        decisions,
        [
            {
                "file": "legacy_a_peep.json",
                "rootIri": "estleg:A_Map",
                "verdict": "deprecate",
                "replacedByFile": "canonical_a_peep.json",
                "replacedByIri": "estleg:CanonA_Map",
            },
            {
                # A "keep" entry must be ignored even if it appears in the
                # deprecations array shape.
                "file": "kept_peep.json",
                "rootIri": "estleg:Kept_Map",
                "verdict": "keep",
                "replacedByFile": None,
            },
        ],
    )
    monkeypatch.setattr(fix_all_issues, "LEGACY_STATUTE_DECISIONS_PATH", decisions)

    mapping = fix_all_issues.load_deprecated_statutes()
    assert mapping == {"legacy_a_peep.json": "canonical_a_peep.json"}


@pytest.mark.usefixtures("seed_registry")
def test_generate_index_excludes_deprecated_and_emits_section(tmp_path, monkeypatch):
    """Deprecated duplicates (#426) leave the law count and get their own section.

    Corpus: 3 active peeps + 1 single-file deprecated peep + a 2-file multipart
    deprecated pair. `total_laws`/`total_files` count only the active peeps; the
    `deprecated_laws` section carries the right count/grouping/replaced_by, and
    `registry_exceptions` documents the mechanism.
    """
    monkeypatch.setattr(fix_all_issues, "KRR_DIR", tmp_path)
    decisions = tmp_path / "decisions.json"
    monkeypatch.setattr(fix_all_issues, "LEGACY_STATUTE_DECISIONS_PATH", decisions)

    # Active (kept) laws.
    write_json(tmp_path / "law_a_peep.json", make_source_doc(["estleg:A_1"]))
    write_json(tmp_path / "law_b_peep.json", make_source_doc(["estleg:B_1"]))
    write_json(tmp_path / "law_c_peep.json", make_source_doc(["estleg:C_1"]))
    # A single-file deprecated duplicate.
    write_json(tmp_path / "legacy_x_peep.json", make_source_doc(["estleg:X_1"]))
    # A multipart deprecated statute (two parts, same canonical target).
    write_json(tmp_path / "legacy_multi_osa1_peep.json", make_source_doc(["estleg:M_1"]))
    write_json(tmp_path / "legacy_multi_osa2_peep.json", make_source_doc(["estleg:M_2"]))

    _write_decisions(
        decisions,
        [
            {
                "file": "legacy_x_peep.json",
                "rootIri": "estleg:X_Map",
                "verdict": "deprecate",
                "replacedByFile": "law_a_peep.json",
                "replacedByIri": "estleg:A_Map",
            },
            {
                "file": "legacy_multi_osa1_peep.json",
                "rootIri": "estleg:M_Osa1",
                "verdict": "deprecate",
                "replacedByFile": "canonical_multi_osa1_peep.json",
                "replacedByIri": "estleg:CanonM_Osa1",
            },
            {
                "file": "legacy_multi_osa2_peep.json",
                "rootIri": "estleg:M_Osa2",
                "verdict": "deprecate",
                "replacedByFile": "canonical_multi_osa1_peep.json",
                "replacedByIri": "estleg:CanonM_Osa1",
            },
        ],
    )

    fix_all_issues.generate_index()
    index = read_json(tmp_path / "INDEX.json")

    indexed_files = {
        file_name for law in index["laws"] for file_name in law.get("files", [])
    }
    # Active laws only in the law count.
    assert indexed_files == {
        "law_a_peep.json",
        "law_b_peep.json",
        "law_c_peep.json",
    }
    assert index["total_laws"] == 3
    assert index["total_files"] == 3
    # No deprecated file leaks into the law list.
    assert "legacy_x_peep.json" not in indexed_files
    assert "legacy_multi_osa1_peep.json" not in indexed_files
    assert "legacy_multi_osa2_peep.json" not in indexed_files

    # Deprecated section: single-file + collapsed multipart = 2 entries.
    dep = index["deprecated_laws"]
    assert dep["count"] == 2
    assert "#426" in dep["note"]
    assert "dcterms:isReplacedBy" in dep["note"]

    by_name = {e["name"]: e for e in dep["entries"]}
    assert set(by_name) == {"legacy_x", "legacy_multi"}

    x_entry = by_name["legacy_x"]
    assert x_entry["files"] == ["legacy_x_peep.json"]
    assert x_entry["replaced_by"] == "law_a_peep.json"
    # Non-divergent single target → no replaced_by_files list.
    assert "replaced_by_files" not in x_entry

    multi_entry = by_name["legacy_multi"]
    # Both parts collapse into ONE deprecated entry, files sorted.
    assert multi_entry["files"] == [
        "legacy_multi_osa1_peep.json",
        "legacy_multi_osa2_peep.json",
    ]
    assert multi_entry["replaced_by"] == "canonical_multi_osa1_peep.json"
    # Same canonical target for both parts → no divergence list.
    assert "replaced_by_files" not in multi_entry

    # registry_exceptions documents the mechanism.
    assert "deprecated_duplicates" in index["registry_exceptions"]
    assert "#426" in index["registry_exceptions"]["deprecated_duplicates"]["reason"]


@pytest.mark.usefixtures("seed_registry")
def test_generate_index_deprecated_multipart_divergent_targets(tmp_path, monkeypatch):
    """Diverging part→canonical maps surface a sorted `replaced_by_files` list (#426).

    Mirrors the real `volaigusseadus`/`tsiviilseadustik` case where different
    legacy parts map to different canonical successor files. The collapsed entry
    keeps a single `replaced_by` (first file in sorted order) plus the full
    sorted/unique `replaced_by_files`.
    """
    monkeypatch.setattr(fix_all_issues, "KRR_DIR", tmp_path)
    decisions = tmp_path / "decisions.json"
    monkeypatch.setattr(fix_all_issues, "LEGACY_STATUTE_DECISIONS_PATH", decisions)

    write_json(tmp_path / "law_a_peep.json", make_source_doc(["estleg:A_1"]))
    write_json(tmp_path / "legacy_div_osa1_peep.json", make_source_doc(["estleg:D_1"]))
    write_json(tmp_path / "legacy_div_osa2_peep.json", make_source_doc(["estleg:D_2"]))

    _write_decisions(
        decisions,
        [
            {
                "file": "legacy_div_osa1_peep.json",
                "rootIri": "estleg:D_Osa1",
                "verdict": "deprecate",
                "replacedByFile": "canon_osa1_peep.json",
                "replacedByIri": "estleg:Canon_Osa1",
            },
            {
                "file": "legacy_div_osa2_peep.json",
                "rootIri": "estleg:D_Osa2",
                "verdict": "deprecate",
                "replacedByFile": "canon_osa2_peep.json",
                "replacedByIri": "estleg:Canon_Osa2",
            },
        ],
    )

    fix_all_issues.generate_index()
    index = read_json(tmp_path / "INDEX.json")

    assert index["total_laws"] == 1
    dep = index["deprecated_laws"]
    assert dep["count"] == 1
    entry = dep["entries"][0]
    assert entry["name"] == "legacy_div"
    assert entry["files"] == [
        "legacy_div_osa1_peep.json",
        "legacy_div_osa2_peep.json",
    ]
    # replaced_by = target of first file in sorted order (osa1).
    assert entry["replaced_by"] == "canon_osa1_peep.json"
    # Divergent parts → full sorted/unique replaced_by_files list.
    assert entry["replaced_by_files"] == [
        "canon_osa1_peep.json",
        "canon_osa2_peep.json",
    ]


@pytest.mark.usefixtures("seed_registry")
def test_generate_index_no_decisions_file_has_no_deprecated_section(tmp_path, monkeypatch):
    """Absent decisions file → no `deprecated_laws` section, no crash (#426)."""
    monkeypatch.setattr(fix_all_issues, "KRR_DIR", tmp_path)
    monkeypatch.setattr(
        fix_all_issues,
        "LEGACY_STATUTE_DECISIONS_PATH",
        tmp_path / "missing_decisions.json",
    )
    write_json(tmp_path / "law_a_peep.json", make_source_doc(["estleg:A_1"]))
    write_json(tmp_path / "law_b_peep.json", make_source_doc(["estleg:B_1"]))

    fix_all_issues.generate_index()
    index = read_json(tmp_path / "INDEX.json")

    # Behaves exactly as before #426: both peeps counted, no section.
    assert index["total_laws"] == 2
    assert index["total_files"] == 2
    assert "deprecated_laws" not in index
    indexed_files = {
        file_name for law in index["laws"] for file_name in law.get("files", [])
    }
    assert indexed_files == {"law_a_peep.json", "law_b_peep.json"}


def test_audit_duplicate_ids_walks_subdirectories(tmp_path, monkeypatch):
    """Audit covers JSON-LD + subdirs (#159).

    Previously the audit only globbed `*.json` at the root, so duplicate
    @ids living in `eurlex/`, `curia/`, `riigikohus/`, etc. were
    invisible to the report.
    """
    monkeypatch.setattr(fix_all_issues, "KRR_DIR", tmp_path)
    write_json(tmp_path / "root_a_peep.json", {"@graph": [{"@id": "estleg:Shared"}]})
    write_json(tmp_path / "eurlex" / "eurlex_decisions_peep.json", {"@graph": [{"@id": "estleg:Shared"}]})
    write_json(tmp_path / "curia" / "curia_judgments_peep.json", {"@graph": [{"@id": "estleg:Shared"}]})
    # Also a .jsonld file with the same id — the old code never saw
    # these because it globbed only `*.json`.
    write_json(tmp_path / "controlled_vocabulary.jsonld", {"@graph": [{"@id": "estleg:Shared"}]})
    # Provide a docs dir so the report writer doesn't fail.
    (tmp_path.parent / "docs").mkdir(exist_ok=True)

    duplicates = fix_all_issues.audit_duplicate_ids(tmp_path)

    flat = {nid: files for nid, files in duplicates}
    assert "estleg:Shared" in flat
    files = flat["estleg:Shared"]
    assert any("eurlex" in f for f in files)
    assert any("curia" in f for f in files)
    assert any("controlled_vocabulary.jsonld" in f for f in files)


def test_normalize_dc_source_handles_bare_source_key():
    """Bare `source` key (no namespace prefix) gets the same treatment as `dc:source`."""
    fix_all_issues.stats["dc_source_fixes"] = 0
    node = {"source": ["a", "b"]}
    fix_all_issues.normalize_dc_source(node)
    assert node["source"] == ["a", "b"]


def test_module_imports_validate_all_for_audit():
    """The audit can import `validate_all` to reuse `discover_validation_files`."""
    files = fix_all_issues._audit_files(Path("/tmp/nonexistent"))
    # Empty path returns empty list, but the function must not raise.
    assert isinstance(files, list)


# ---------------------------------------------------------------------------
# Regression tests for fix_duplicate_ids.py (#159).
#
# These live in `test_fix_all_issues.py` because the project's strict file
# scope for the issue does not include a separate `test_fix_duplicate_ids.py`.
# ---------------------------------------------------------------------------


from tests._script_loader import load_script  # noqa: E402

fix_duplicate_ids = load_script("scripts/archive/fix_duplicate_ids.py")


def test_fix_duplicate_ids_get_file_prefix_no_dead_pass(tmp_path):
    """`get_file_prefix` returns None when no recognised id is present.

    Verifies the dead-code `pass` block in the previous implementation
    has been removed (#159).
    """
    write_json(
        tmp_path / "law_a_peep.json",
        {"@graph": [{"@id": "estleg:NotMatched", "@type": ["owl:Thing"]}]},
    )
    assert fix_duplicate_ids.get_file_prefix(str(tmp_path / "law_a_peep.json")) is None


def test_fix_duplicate_ids_get_file_prefix_extracts_par_prefix(tmp_path):
    """Recognises `_Par_` ids (positive case)."""
    write_json(
        tmp_path / "law_a_peep.json",
        {"@graph": [{"@id": "estleg:LawA_Par_1"}]},
    )
    assert fix_duplicate_ids.get_file_prefix(str(tmp_path / "law_a_peep.json")) == "LawA"


def test_fix_duplicate_ids_transitive_closure_chained_renames():
    """Chained renames collapse to the terminal target (#159).

    Without the closure step, references to the intermediate id `B`
    would be stale after the rename `A -> B -> C` was applied.
    """
    closed = fix_duplicate_ids._transitive_closure({"A": "B", "B": "C"})
    assert closed == {"A": "C", "B": "C"}


def test_fix_duplicate_ids_transitive_closure_rejects_cycles():
    """A cycle in the rename map is a corpus authoring bug — fail fast."""
    import pytest

    with pytest.raises(RuntimeError):
        fix_duplicate_ids._transitive_closure({"A": "B", "B": "A"})


def test_update_cross_references_iterates_lists_by_index(tmp_path, monkeypatch):
    """List rewrites use enumerate() so duplicate strings rename correctly (#159).

    The previous implementation called `val.index(item)`, which always
    returned the FIRST match's index regardless of which occurrence
    the iterator was currently at. With duplicates that meant a
    rewrite was applied to the wrong slot. We verify the new
    enumerate-based rewrite correctly handles a list with the same
    old id appearing twice.
    """
    monkeypatch.setattr(fix_duplicate_ids, "KRR_DIR", tmp_path)
    # After #332, detect_duplicates/update_cross_references enumerate via
    # estleg_common.iter_peep_files(), which reads estleg_common.KRR_DIR.
    monkeypatch.setattr(estleg_common, "KRR_DIR", tmp_path)

    # File "owner_peep.json" defines the @id we'll rename.
    write_json(
        tmp_path / "owner_peep.json",
        {"@graph": [{"@id": "estleg:Old"}]},
    )
    # File "consumer_peep.json" references the old id TWICE in a list
    # — exactly the scenario that broke `val.index(item)`.
    write_json(
        tmp_path / "consumer_peep.json",
        {
            "@graph": [
                {
                    "@id": "estleg:Consumer",
                    "estleg:references": ["estleg:Old", "estleg:Old"],
                }
            ]
        },
    )

    remap = {"owner_peep.json": {"estleg:Old": "estleg:New"}}
    updated = fix_duplicate_ids.update_cross_references(remap)
    assert updated == 2

    consumer = read_json(tmp_path / "consumer_peep.json")
    refs = consumer["@graph"][0]["estleg:references"]
    assert refs == ["estleg:New", "estleg:New"]


def test_update_cross_references_applies_transitive_closure(tmp_path, monkeypatch):
    """Chained renames `A -> B -> C` are applied as `A -> C` (#159)."""
    monkeypatch.setattr(fix_duplicate_ids, "KRR_DIR", tmp_path)
    # After #332, detect_duplicates/update_cross_references enumerate via
    # estleg_common.iter_peep_files(), which reads estleg_common.KRR_DIR.
    monkeypatch.setattr(estleg_common, "KRR_DIR", tmp_path)

    write_json(tmp_path / "owner_a_peep.json", {"@graph": [{"@id": "estleg:A"}]})
    write_json(tmp_path / "owner_b_peep.json", {"@graph": [{"@id": "estleg:B"}]})
    write_json(
        tmp_path / "consumer_peep.json",
        {"@graph": [{"@id": "estleg:Consumer", "estleg:references": ["estleg:A"]}]},
    )

    # owner_a renames A -> B, owner_b renames B -> C.
    remap = {
        "owner_a_peep.json": {"estleg:A": "estleg:B"},
        "owner_b_peep.json": {"estleg:B": "estleg:C"},
    }
    fix_duplicate_ids.update_cross_references(remap)

    consumer = read_json(tmp_path / "consumer_peep.json")
    # Without transitive closure this would land on `estleg:B`,
    # which is itself stale.
    assert consumer["@graph"][0]["estleg:references"] == ["estleg:C"]


def test_detect_duplicates_returns_only_multi_file_ids(tmp_path, monkeypatch):
    """`detect_duplicates` reports only @ids appearing in 2+ files."""
    monkeypatch.setattr(fix_duplicate_ids, "KRR_DIR", tmp_path)
    # After #332, detect_duplicates/update_cross_references enumerate via
    # estleg_common.iter_peep_files(), which reads estleg_common.KRR_DIR.
    monkeypatch.setattr(estleg_common, "KRR_DIR", tmp_path)
    write_json(tmp_path / "a_peep.json", {"@graph": [{"@id": "estleg:Shared"}, {"@id": "estleg:Unique_A"}]})
    write_json(tmp_path / "b_peep.json", {"@graph": [{"@id": "estleg:Shared"}, {"@id": "estleg:Unique_B"}]})
    dupes = fix_duplicate_ids.detect_duplicates()
    assert "estleg:Shared" in dupes
    assert "estleg:Unique_A" not in dupes
    assert "estleg:Unique_B" not in dupes


# ---------------------------------------------------------------------------
# #116 — "generators produce validator-clean output" guarantee.
#
# These fixtures build tiny law / regulation / draft documents the way the
# generators do, then run them through the EXISTING `validate_all` per-node
# validators *without* first passing through any `fix_all_issues.normalize_*`
# pass. This pins the contract: fresh generator output is validator-clean on
# @type / sectionNumber / dc:source / dcterms:source / namespace, so
# `fix_all_issues` repair passes are a safety net, not a build requirement.
# ---------------------------------------------------------------------------

import importlib  # noqa: E402

from estleg import estleg_common  # noqa: E402

validate_all = importlib.import_module("estleg.validate_all")
generate_draft_legislation = importlib.import_module("estleg.generate_draft_legislation")


# Per-node `validate_all` validators that take (filepath, doc). These are the
# repair-equivalent checks `fix_all_issues.normalize_*` exists to satisfy.
_PER_NODE_VALIDATORS = (
    validate_all.validate_context,
    validate_all.validate_types,
    validate_all.validate_multi_valued,
    validate_all.validate_section_numbers,
    validate_all.validate_dc_source,
    validate_all.validate_source_provenance,
    validate_all.validate_xsd_dates,
    validate_all.validate_affected_law_names,
)


def _run_per_node_validators(doc: dict) -> list[str]:
    """Run every per-node validator over ``doc`` and return collected errors."""
    validate_all.reset()
    fake_path = Path("fixture_generator_output.json")
    for fn in _PER_NODE_VALIDATORS:
        fn(fake_path, doc)
    return list(validate_all.errors)


def _law_act_doc() -> dict:
    """A law act node + provision class + provision, shaped the way
    ``generate_all_laws.py`` emits them (see its act-node construction):
    ``@type`` arrays, scalar ``dc:source`` string, IRI-object
    ``dcterms:source``, language-tagged ``dcterms:title``."""
    title = "Karistusseadustik"
    rt_url = "https://www.riigiteataja.ee/akt/610920.xml"
    act_node = {
        "@id": "estleg:KarS_Map",
        "@type": ["owl:Ontology", "estleg:Act", "estleg:Law"],
        "rdfs:label": {"@value": f"{title} teemakaardistus", "@language": "et"},
        "estleg:contentStatus": "structuredBody",
        "estleg:lastAmendmentDate": {"@value": "2026-01-15", "@type": "xsd:date"},
    }
    # Use the shared provenance helper — it produces exactly the inline shape
    # generators write (dc:source scalar, dcterms:source IRI object, ...).
    act_node.update(estleg_common.source_provenance(rt_url=rt_url, label=title))
    act_node["owl:sameAs"] = {"@id": rt_url}
    return {
        "@context": estleg_common.CONTEXT,
        "@graph": [
            act_node,
            {
                "@id": "estleg:LegalProvision_karistusseadustik",
                "@type": ["owl:Class"],
                "rdfs:label": {"@value": "Õigusnorm (paragrahv)", "@language": "et"},
                "rdfs:subClassOf": {"@id": "estleg:LegalProvision"},
            },
            {
                "@id": "estleg:KarS_Par_121",
                "@type": ["owl:NamedIndividual", "estleg:LegalProvision_karistusseadustik"],
                "estleg:paragrahv": "§ 121",
                "rdfs:label": {"@value": "§ 121 Kehaline väärkohtlemine", "@language": "et"},
                "estleg:sourceAct": {"@value": title, "@language": "et"},
                "estleg:summary": {"@value": "Teise inimese tervise kahjustamise eest ...", "@language": "et"},
                "estleg:references": [{"@id": "estleg:KarS_Par_122"}],
            },
        ],
    }


def _regulation_doc() -> dict:
    """A domestic-regulation act node + per-regulation provision class +
    provision, shaped the way ``generate_regulations.py`` emits them
    (see SCHEMA_REFERENCE "Domestic Regulation Example")."""
    title = "Volitatud asutuste määramine"
    rt_url = "https://www.riigiteataja.ee/akt/610920.xml"
    act_node = {
        "@id": "estleg:Reg_160748_Map",
        "@type": ["owl:Ontology", "estleg:Act", "estleg:NationalRegulation", "estleg:GovernmentRegulation"],
        "rdfs:label": f"{title} (määrus)",
        "estleg:documentType": "määrus",
        "estleg:isKov": {"@value": "false", "@type": "xsd:boolean"},
        "estleg:parseMode": "structured",
        "estleg:globalId": "610920",
        "estleg:terviktekstId": "160748",
        "estleg:entryIntoForce": {"@value": "2003-07-19", "@type": "xsd:date"},
        "estleg:issuer": {"@value": "Vabariigi Valitsus", "@language": "et"},
        "estleg:actNumber": "199",
    }
    act_node.update(estleg_common.source_provenance(rt_url=rt_url, label=title, language=None))
    act_node["owl:sameAs"] = {"@id": rt_url}
    return {
        "@context": estleg_common.CONTEXT,
        "@graph": [
            act_node,
            {
                "@id": "estleg:Regulation_160748",
                "@type": ["owl:Class"],
                "rdfs:label": {"@value": "Õigusnorm (paragrahv)", "@language": "et"},
                "rdfs:subClassOf": {"@id": "estleg:LegalProvision"},
            },
            {
                "@id": "estleg:Reg_160748_Par_1",
                "@type": ["owl:NamedIndividual", "estleg:Regulation_160748"],
                "estleg:paragrahv": "§ 1.",
                "rdfs:label": {"@value": "§ 1. [Käesoleva määrusega kehtestatakse ...]", "@language": "et"},
                "estleg:sourceAct": {"@value": title, "@language": "et"},
                "estleg:summary": {"@value": "Käesoleva määrusega kehtestatakse ...", "@language": "et"},
            },
        ],
    }


def _draft_doc() -> dict:
    """A draft-legislation document built via the actual generator helper
    ``generate_draft_legislation.generate_draft_node`` — i.e. exactly the
    way ``generate_draft_legislation.py`` builds it (IRI-object
    ``dcterms:source``, ``@type`` arrays, list-of-strings
    ``estleg:affectedLawName``, ``xsd:date`` literals)."""
    draft_node = generate_draft_legislation.generate_draft_node(
        {
            "title": "Kohtute seaduse ja teiste seaduste muutmise seadus",
            "raw_title": "Kohtute seaduse ja teiste seaduste muutmise seadus (JM/26-0268)",
            "link": "https://eelnoud.valitsus.ee/main/mount/docList/abc-def",
        },
        phase_id="Submission",
        eis_number="JM/26-0268",
        ministry_code="JM",
        date_str="27.02.2026",
    )
    return {
        "@context": estleg_common.CONTEXT,
        "@graph": [
            {
                "@id": "estleg:Eelnoud_Submission_Map",
                "@type": ["owl:Ontology"],
                "rdfs:label": {"@value": "EIS eelnõud – esitatud", "@language": "et"},
                "dc:source": "Eelnõude infosüsteem (EIS) – eelnoud.valitsus.ee",
            },
            draft_node,
        ],
    }


def test_generated_law_document_is_validator_clean_without_repair():
    """Fresh law-generator output passes the per-node validators with zero
    errors WITHOUT going through any `fix_all_issues.normalize_*` pass."""
    assert _run_per_node_validators(_law_act_doc()) == []


def test_generated_regulation_document_is_validator_clean_without_repair():
    """Fresh regulation-generator output is validator-clean without repair."""
    assert _run_per_node_validators(_regulation_doc()) == []


def test_generated_draft_document_is_validator_clean_without_repair():
    """Fresh draft-generator output (built via the real
    `generate_draft_node` helper) is validator-clean without repair."""
    assert _run_per_node_validators(_draft_doc()) == []


def test_namespace_is_already_correct_in_generator_output():
    """Generator output uses the canonical `w3id.org/estleg` namespace, so
    `migrate_namespace_in_value` has nothing to migrate (the repair pass is
    a no-op on fresh output)."""
    for doc in (_law_act_doc(), _regulation_doc(), _draft_doc()):
        raw = json.dumps(doc, ensure_ascii=False)
        assert fix_all_issues.OLD_NS not in raw
        assert estleg_common.NS == fix_all_issues.NEW_NS
        # And the migration helper returns an equal structure.
        assert fix_all_issues.migrate_namespace_in_value(doc) == doc


# ---------------------------------------------------------------------------
# #116 — `fix_all_issues.normalize_*` repair passes are idempotent no-ops on
# already-clean input. Running them on fresh generator output changes nothing.
# ---------------------------------------------------------------------------


def _apply_all_normalizers(doc: dict) -> dict:
    """Run every `fix_all_issues.normalize_*` pass over a copy of ``doc``."""
    import copy

    out = copy.deepcopy(doc)
    out = fix_all_issues.migrate_namespace_in_value(out)
    if isinstance(out.get("@graph"), list):
        out["@graph"] = [
            fix_all_issues.normalize_section_number(
                fix_all_issues.normalize_dc_source(
                    fix_all_issues.normalize_multi_valued(
                        fix_all_issues.normalize_type(node)
                    )
                )
            )
            for node in out["@graph"]
        ]
    return out


def test_normalizers_are_noop_on_clean_law_document():
    """`normalize_*` passes leave a clean law document byte-for-byte unchanged."""
    doc = _law_act_doc()
    assert _apply_all_normalizers(doc) == doc


def test_normalizers_are_noop_on_clean_regulation_document():
    """`normalize_*` passes leave a clean regulation document unchanged."""
    doc = _regulation_doc()
    assert _apply_all_normalizers(doc) == doc


def test_normalizers_are_noop_on_clean_draft_document():
    """`normalize_*` passes leave a clean draft document unchanged."""
    doc = _draft_doc()
    assert _apply_all_normalizers(doc) == doc


def test_intra_file_dedup_is_noop_on_clean_generator_output():
    """`_fix_intra_file_duplicates_in_doc` makes no changes when every @id in
    the document is already unique (the dedup pass is a no-op on fresh
    generator output, which produces file-disjoint id spaces)."""
    for builder in (_law_act_doc, _regulation_doc, _draft_doc):
        doc = builder()
        assert fix_all_issues._fix_intra_file_duplicates_in_doc(doc) is False


# ---------------------------------------------------------------------------
# #426: generate_combined_jsonld refuses to build over unmarked deprecations
# ---------------------------------------------------------------------------
def _deprecation_fixture(tmp_path, monkeypatch):
    from estleg import deprecate_legacy_statutes as dls

    krr = tmp_path / "krr_outputs"
    krr.mkdir()
    (krr / "alkoholi_seadus_peep.json").write_text(
        json.dumps(
            {
                "@context": {
                    "estleg": "https://w3id.org/estleg/",
                    "owl": "http://www.w3.org/2002/07/owl#",
                    "dcterms": "http://purl.org/dc/terms/",
                },
                "@graph": [
                    {
                        "@id": "estleg:ALKS_Map",
                        "@type": ["owl:Ontology", "estleg:Act"],
                        "rdfs:label": "Legacy stub",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    decisions = tmp_path / "decisions.json"
    decisions.write_text(
        json.dumps(
            {
                "deprecations": [
                    {
                        "file": "alkoholi_seadus_peep.json",
                        "rootIri": "estleg:ALKS_Map",
                        "replacedByFile": "alkoholiseadus_peep.json",
                        "replacedByIri": "estleg:AS_Map",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(fix_all_issues, "LEGACY_STATUTE_DECISIONS_PATH", decisions)
    return dls, decisions, krr


def test_generate_combined_raises_on_unmarked_deprecated_peep(tmp_path, monkeypatch):
    import pytest

    _dls, _decisions, krr = _deprecation_fixture(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="deprecation decision"):
        fix_all_issues.generate_combined_jsonld(krr)
    assert not (krr / "combined_ontology.jsonld").exists()


def test_generate_combined_passes_when_deprecations_applied(tmp_path, monkeypatch, capsys):
    dls, decisions, krr = _deprecation_fixture(tmp_path, monkeypatch)
    dls.run(decisions, krr, dry_run=False)
    fix_all_issues.generate_combined_jsonld(krr)
    out = capsys.readouterr().out
    assert "Verified 1 deprecated legacy roots carry #426 marks" in out
    assert (krr / "combined_ontology.jsonld").exists()


# ---------------------------------------------------------------------------
# #416: overlay merge + cross-corpus closure stubs in generate_combined_jsonld
# ---------------------------------------------------------------------------


def test_combined_builder_merges_overlays_and_stubs_cross_corpus_refs(tmp_path):
    """Overlays are merged in full; cross-corpus refs become leaf stubs (#416)."""
    write_json(
        tmp_path / "law_a_peep.json",
        {
            "@graph": [
                {
                    "@id": "estleg:A_1",
                    "@type": ["estleg:LegalProvision"],
                    "estleg:hasSanction": {"@id": "estleg:Sanction_A_1_fine"},
                    "estleg:interpretedBy": {"@id": "estleg:RK_1_2_3_4"},
                    # #561: stripped from combined — the version layer
                    # (provision_versions/) is a separate load surface.
                    "estleg:hasVersion": {"@id": "estleg:A_1_v1"},
                }
            ]
        },
    )
    # overlay source: fully merged into combined
    write_json(
        tmp_path / "sanctions" / "sanctions_a.json",
        {
            "@graph": [
                {
                    "@id": "estleg:Sanction_A_1_fine",
                    "@type": ["owl:NamedIndividual", "estleg:Sanction"],
                    "rdfs:label": "Fine",
                    "estleg:applicableProvision": {"@id": "estleg:A_1"},
                }
            ]
        },
    )
    # overlay source (#561 amendments): merged in full, but its forward edge
    # into the version layer is stripped like estleg:hasVersion (#681).
    write_json(
        tmp_path / "amendments" / "amendments_a.json",
        {
            "@graph": [
                {
                    "@id": "estleg:Amendment_A_vf_20240101",
                    "@type": ["owl:NamedIndividual", "estleg:AmendmentEvent"],
                    "rdfs:label": "Amendment 2024-01-01",
                    "estleg:amends": {"@id": "estleg:A_1"},
                    "estleg:resultedInVersion": {"@id": "estleg:A_1_v1"},
                }
            ]
        },
    )
    # sibling source: only a lightweight stub of this is carried into combined
    write_json(
        tmp_path / "riigikohus" / "rk_2020.jsonld",
        {
            "@graph": [
                {
                    "@id": "estleg:RK_1_2_3_4",
                    "@type": ["owl:NamedIndividual", "estleg:CourtDecision"],
                    "rdfs:label": "RK 1-2-3/4",
                    "estleg:caseNumber": "1-2-3/4",
                    "estleg:decisionLink": {"@value": "https://x", "@type": "xsd:anyURI"},
                    "estleg:summary": "a very long judgment body",
                    "estleg:interpretsLaw": {"@id": "estleg:A_1"},
                }
            ]
        },
    )

    fix_all_issues.generate_combined_jsonld(tmp_path)
    nodes = {n["@id"]: n for n in read_json(tmp_path / "combined_ontology.jsonld")["@graph"]}

    # overlay merged in full
    assert nodes["estleg:Sanction_A_1_fine"]["rdfs:label"] == "Fine"
    assert nodes["estleg:Sanction_A_1_fine"]["estleg:applicableProvision"] == {"@id": "estleg:A_1"}

    # court decision present only as a graph-closure stub: marked, carries
    # label + identifier + link, drops the big text body. #520 re-asserts
    # the dropped-forward interpretsLaw from the provision's interpretedBy.
    stub = nodes["estleg:RK_1_2_3_4"]
    assert stub["estleg:isStubNode"] is True
    assert stub["estleg:caseNumber"] == "1-2-3/4"
    assert stub["estleg:decisionLink"] == {"@value": "https://x", "@type": "xsd:anyURI"}
    assert "estleg:summary" not in stub
    assert stub["estleg:interpretsLaw"] == [{"@id": "estleg:A_1"}]

    # #561: the hasVersion forward edge is STRIPPED from combined (the version
    # layer is a separate load surface), so neither the edge nor its target
    # appears — combined stays genuinely closed, not dangling-but-exempt.
    assert "estleg:hasVersion" not in nodes["estleg:A_1"]
    assert "estleg:A_1_v1" not in nodes
    # #681: the same policy covers the amendment layer's forward edge into
    # the version layer — the AmendmentEvent is merged, the edge is not.
    event = nodes["estleg:Amendment_A_vf_20240101"]
    assert event["estleg:amends"] == {"@id": "estleg:A_1"}
    assert "estleg:resultedInVersion" not in event


def test_combined_builder_stub_keeps_external_link_drops_internal_ref(tmp_path):
    """A stub keeps owl:sameAs to an external IRI but drops estleg: refs (#416)."""
    write_json(
        tmp_path / "law_a_peep.json",
        {
            "@graph": [
                {
                    "@id": "estleg:A_1",
                    "@type": ["estleg:LegalProvision"],
                    "estleg:implementedBy": {"@id": "estleg:Reg_9_Map"},
                }
            ]
        },
    )
    write_json(
        tmp_path / "regulations" / "kov" / "reg_9_peep.json",
        {
            "@graph": [
                {
                    "@id": "estleg:Reg_9_Map",
                    "@type": ["estleg:Act", "estleg:MunicipalRegulation", "owl:Ontology"],
                    "rdfs:label": "Some municipal regulation",
                    "owl:sameAs": {"@id": "https://www.riigiteataja.ee/akt/9.xml"},
                    "estleg:hasProvision": {"@id": "estleg:Reg_9_Par_1"},
                }
            ]
        },
    )

    fix_all_issues.generate_combined_jsonld(tmp_path)
    nodes = {n["@id"]: n for n in read_json(tmp_path / "combined_ontology.jsonld")["@graph"]}
    stub = nodes["estleg:Reg_9_Map"]
    assert stub["estleg:isStubNode"] is True
    assert stub["owl:sameAs"] == {"@id": "https://www.riigiteataja.ee/akt/9.xml"}
    assert "estleg:hasProvision" not in stub  # internal ref stripped


def test_combined_builder_leaves_unresolvable_ref_unstubbed(tmp_path, capsys):
    """An estleg ref with no overlay/sibling source is left for the closure gate."""
    write_json(
        tmp_path / "law_a_peep.json",
        {
            "@graph": [
                {
                    "@id": "estleg:A_1",
                    "@type": ["estleg:LegalProvision"],
                    "estleg:references": {"@id": "estleg:Ghost_99"},
                }
            ]
        },
    )
    fix_all_issues.generate_combined_jsonld(tmp_path)
    ids = graph_ids(read_json(tmp_path / "combined_ontology.jsonld"))
    assert "estleg:A_1" in ids
    assert "estleg:Ghost_99" not in ids  # left dangling, not invented
    assert "left unstubbed" in capsys.readouterr().out


def test_combined_builder_stub_strips_expanded_internal_ref(tmp_path):
    """A stub must drop an internal ref written in EXPANDED IRI form too (#416)."""
    write_json(
        tmp_path / "law_a_peep.json",
        {
            "@graph": [
                {
                    "@id": "estleg:A_1",
                    "@type": ["estleg:LegalProvision"],
                    "estleg:interpretedBy": {"@id": "estleg:RK_9_9_9_9"},
                }
            ]
        },
    )
    write_json(
        tmp_path / "riigikohus" / "rk.jsonld",
        {
            "@graph": [
                {
                    "@id": "estleg:RK_9_9_9_9",
                    "@type": ["owl:NamedIndividual", "estleg:CourtDecision"],
                    "rdfs:label": "RK 9-9-9/9",
                    # internal ref in EXPANDED form — must be stripped so the stub is a leaf
                    "dcterms:source": {"@id": "https://w3id.org/estleg/A_1"},
                    "estleg:decisionLink": {"@value": "https://x", "@type": "xsd:anyURI"},
                }
            ]
        },
    )
    fix_all_issues.generate_combined_jsonld(tmp_path)
    nodes = {n["@id"]: n for n in read_json(tmp_path / "combined_ontology.jsonld")["@graph"]}
    stub = nodes["estleg:RK_9_9_9_9"]
    assert stub["estleg:isStubNode"] is True
    assert "dcterms:source" not in stub  # expanded internal ref dropped
    assert stub["estleg:decisionLink"] == {"@value": "https://x", "@type": "xsd:anyURI"}


# ---------------------------------------------------------------------------
# #488: shaped closure stubs must carry their SHACL-required semantic edges so
# the STANDALONE combined artifact conforms to the project's own shapes.
# ---------------------------------------------------------------------------


def _write_kov_registry(krr: Path) -> None:
    """Issuer + Municipality registry peeps (the enactedBy / municipality targets).

    These are root ``*_peep.json`` files, so the canonical builder ingests them
    as full nodes — exactly how issuers_kov_peep.json / municipalities_peep.json
    enter the real combined artifact, letting a stub's sh:class targets resolve.
    """
    write_json(
        krr / "issuers_kov_peep.json",
        {
            "@graph": [
                {
                    "@id": "estleg:Issuer_saku_vallavolikogu",
                    "@type": ["owl:NamedIndividual", "estleg:Issuer"],
                    "rdfs:label": "Saku Vallavolikogu",
                    "estleg:bodyType": "volikogu",
                    "estleg:currentMunicipality": {"@id": "estleg:Municipality_EHAK_0681"},
                    "estleg:mappingSource": "haldusreform-2017",
                }
            ]
        },
    )
    write_json(
        krr / "municipalities_peep.json",
        {
            "@graph": [
                {
                    "@id": "estleg:Municipality_EHAK_0681",
                    "@type": ["owl:NamedIndividual", "estleg:Municipality"],
                    "rdfs:label": "Saku vald",
                    "estleg:ehakCode": "0681",
                    "estleg:county": "Harju maakond",
                }
            ]
        },
    )


def test_closure_stub_state_regulation_carries_required_metadata(tmp_path):
    """#488: a NationalRegulation closure stub carries documentType + terviktekstId."""
    write_json(
        tmp_path / "law_a_peep.json",
        {
            "@graph": [
                {
                    "@id": "estleg:A_1",
                    "@type": ["estleg:LegalProvision"],
                    "estleg:references": {"@id": "estleg:Reg_1000010_Map"},
                }
            ]
        },
    )
    write_json(
        tmp_path / "regulations" / "riik" / "reg_s_peep.json",
        {
            "@graph": [
                {
                    "@id": "estleg:Reg_1000010_Map",
                    "@type": [
                        "estleg:Act",
                        "estleg:MinisterialRegulation",
                        "estleg:NationalRegulation",
                        "owl:Ontology",
                    ],
                    "rdfs:label": "Ekspordi arendamise toetamise tingimused ja kord (määrus)",
                    "estleg:documentType": "määrus",
                    "estleg:terviktekstId": "1000010",
                    "estleg:actNumber": "86",
                    "estleg:hasProvision": {"@id": "estleg:Reg_1000010_Par_1"},
                }
            ]
        },
    )

    fix_all_issues.generate_combined_jsonld(tmp_path)
    nodes = {n["@id"]: n for n in read_json(tmp_path / "combined_ontology.jsonld")["@graph"]}
    stub = nodes["estleg:Reg_1000010_Map"]
    assert stub["estleg:isStubNode"] is True
    assert stub["estleg:documentType"] == "määrus"
    assert stub["estleg:terviktekstId"] == "1000010"
    assert stub["rdfs:label"].startswith("Ekspordi")
    # a non-required internal ref is still stripped → no Par_1 stub introduced
    assert "estleg:hasProvision" not in stub
    assert "estleg:Reg_1000010_Par_1" not in nodes


def test_closure_stub_municipal_regulation_carries_required_edges(tmp_path):
    """#488: a MunicipalRegulation act stub carries regulation metadata + the KOV
    issuer/municipality edges, and those edges resolve in combined."""
    _write_kov_registry(tmp_path)
    write_json(
        tmp_path / "law_a_peep.json",
        {
            "@graph": [
                {
                    "@id": "estleg:A_1",
                    "@type": ["estleg:LegalProvision"],
                    "estleg:references": {"@id": "estleg:Reg_1001517_Map"},
                }
            ]
        },
    )
    write_json(
        tmp_path / "regulations" / "kov" / "reg_k_peep.json",
        {
            "@graph": [
                {
                    "@id": "estleg:Reg_1001517_Map",
                    "@type": ["estleg:Act", "estleg:MunicipalRegulation", "owl:Ontology"],
                    "rdfs:label": "Kaugküttepiirkonna määramine Saku vallas (määrus)",
                    "estleg:documentType": "määrus",
                    "estleg:terviktekstId": "1001517",
                    "estleg:titleNormalized": "kaugkuttepiirkonna maaramine saku vallas",
                    "estleg:enactedBy": {"@id": "estleg:Issuer_saku_vallavolikogu"},
                    "estleg:enactedByMunicipality": {"@id": "estleg:Municipality_EHAK_0681"},
                    "estleg:hasProvision": {"@id": "estleg:Reg_1001517_Par_1"},
                }
            ]
        },
    )

    fix_all_issues.generate_combined_jsonld(tmp_path)
    nodes = {n["@id"]: n for n in read_json(tmp_path / "combined_ontology.jsonld")["@graph"]}
    stub = nodes["estleg:Reg_1001517_Map"]
    assert stub["estleg:isStubNode"] is True
    assert stub["estleg:documentType"] == "määrus"
    assert stub["estleg:terviktekstId"] == "1001517"
    assert stub["estleg:titleNormalized"] == "kaugkuttepiirkonna maaramine saku vallas"
    assert stub["estleg:enactedBy"] == {"@id": "estleg:Issuer_saku_vallavolikogu"}
    assert stub["estleg:enactedByMunicipality"] == {"@id": "estleg:Municipality_EHAK_0681"}
    # the carried sh:class targets resolve in-graph (registry peeps)
    assert "estleg:Issuer_saku_vallavolikogu" in nodes
    assert "estleg:Municipality_EHAK_0681" in nodes
    # a non-required internal ref is still stripped → stub stays minimal
    assert "estleg:hasProvision" not in stub


def test_closure_stub_kov_provision_transitively_closes_parent_act(tmp_path):
    """#488: a KovProvision stub carries enactedBy/municipality/partOfAct, and the
    partOfAct parent act it introduces is itself materialised as a complete
    MunicipalRegulation stub — exercising the transitive closure fixpoint."""
    _write_kov_registry(tmp_path)
    # The law references ONLY the provision, never its parent act, so the parent
    # is reachable solely through the provision's estleg:partOfAct edge.
    write_json(
        tmp_path / "law_a_peep.json",
        {
            "@graph": [
                {
                    "@id": "estleg:A_1",
                    "@type": ["estleg:LegalProvision"],
                    "estleg:references": {"@id": "estleg:Reg_1001519_Par_16"},
                }
            ]
        },
    )
    write_json(
        tmp_path / "regulations" / "kov" / "reg_p_peep.json",
        {
            "@graph": [
                {
                    "@id": "estleg:Reg_1001519_Par_16",
                    "@type": [
                        "owl:NamedIndividual",
                        "estleg:Regulation_1001519",
                        "estleg:KovProvision",
                    ],
                    "rdfs:label": "§ 16. Rakendamine",
                    "estleg:paragrahv": "§ 16",
                    "estleg:summary": "Rakendussäte.",
                    "estleg:enactedBy": {"@id": "estleg:Issuer_saku_vallavolikogu"},
                    "estleg:enactedByMunicipality": {"@id": "estleg:Municipality_EHAK_0681"},
                    "estleg:partOfAct": {"@id": "estleg:Reg_1001519_Map"},
                },
                {
                    "@id": "estleg:Reg_1001519_Map",
                    "@type": ["estleg:Act", "estleg:MunicipalRegulation", "owl:Ontology"],
                    "rdfs:label": "Mingi Saku valla määrus",
                    "estleg:documentType": "määrus",
                    "estleg:terviktekstId": "1001519",
                    "estleg:titleNormalized": "mingi saku valla maarus",
                    "estleg:enactedBy": {"@id": "estleg:Issuer_saku_vallavolikogu"},
                    "estleg:enactedByMunicipality": {"@id": "estleg:Municipality_EHAK_0681"},
                },
            ]
        },
    )

    fix_all_issues.generate_combined_jsonld(tmp_path)
    nodes = {n["@id"]: n for n in read_json(tmp_path / "combined_ontology.jsonld")["@graph"]}

    prov = nodes["estleg:Reg_1001519_Par_16"]
    assert prov["estleg:isStubNode"] is True
    assert prov["estleg:enactedBy"] == {"@id": "estleg:Issuer_saku_vallavolikogu"}
    assert prov["estleg:enactedByMunicipality"] == {"@id": "estleg:Municipality_EHAK_0681"}
    assert prov["estleg:partOfAct"] == {"@id": "estleg:Reg_1001519_Map"}
    # #741: the build-time rollup (#519) types this KovProvision stub
    # estleg:LegalProvision, so the ProvisionRequires{Paragrahv,Summary,PartOfAct}
    # shapes target it — the stub must carry paragrahv + summary too, even though
    # the source asserts only Regulation_<id> + KovProvision.
    assert "estleg:LegalProvision" in prov["@type"]
    assert prov["estleg:paragrahv"] == "§ 16"
    assert prov["estleg:summary"] == "Rakendussäte."

    # the parent act, reachable only via partOfAct, is transitively stubbed AND
    # complete (so partOfAct's sh:class estleg:Act target resolves with metadata).
    parent = nodes["estleg:Reg_1001519_Map"]
    assert parent["estleg:isStubNode"] is True
    assert "estleg:Act" in parent["@type"]
    assert parent["estleg:documentType"] == "määrus"
    assert parent["estleg:terviktekstId"] == "1001519"
    assert parent["estleg:enactedBy"] == {"@id": "estleg:Issuer_saku_vallavolikogu"}


def test_proposed_amendment_merges_as_full_node_with_resolved_draft(tmp_path):
    """#561: the amendment layer is merged into combined, so a ProposedAmendment
    is a FULL node (not a closure stub); its estleg:amendingDraft target resolves
    (stubbed from eelnoud/), and its carried proposesToAmend must itself resolve."""
    write_json(
        tmp_path / "law_a_peep.json",
        {
            "@graph": [
                {
                    "@id": "estleg:A_1",
                    "@type": ["estleg:LegalProvision"],
                    "estleg:hasProposedAmendment": {
                        "@id": "estleg:AmendmentLink_Draft_HTM13_1561_VKT"
                    },
                }
            ]
        },
    )
    write_json(
        tmp_path / "amendments" / "amd.json",
        {
            "@graph": [
                {
                    "@id": "estleg:AmendmentLink_Draft_HTM13_1561_VKT",
                    "@type": ["owl:NamedIndividual", "estleg:ProposedAmendment"],
                    "rdfs:label": "Eelnõu muudatus: Välisriigi kutsekvalifikatsiooni …",
                    "estleg:amendingDraft": {"@id": "estleg:Draft_HTM13_1561"},
                    "estleg:proposesToAmend": {"@id": "estleg:A_1"},
                }
            ]
        },
    )
    write_json(
        tmp_path / "eelnoud" / "draft.json",
        {
            "@graph": [
                {
                    "@id": "estleg:Draft_HTM13_1561",
                    "@type": ["owl:NamedIndividual", "estleg:DraftLegislation"],
                    "rdfs:label": "Välisriigi kutsekvalifikatsiooni tunnustamise seaduse muutmise seadus",
                    "estleg:eisNumber": "HTM/13-1561",
                }
            ]
        },
    )

    fix_all_issues.generate_combined_jsonld(tmp_path)
    nodes = {n["@id"]: n for n in read_json(tmp_path / "combined_ontology.jsonld")["@graph"]}
    amd = nodes["estleg:AmendmentLink_Draft_HTM13_1561_VKT"]
    # #561: merged as a FULL node, not a closure stub
    assert estleg_common.STUB_NODE_MARKER not in amd
    assert amd["estleg:amendingDraft"] == {"@id": "estleg:Draft_HTM13_1561"}
    assert "estleg:Draft_HTM13_1561" in nodes  # draft resolves (stubbed from eelnoud/)
    # the full node's proposesToAmend is carried, and its target resolves in-graph
    assert amd["estleg:proposesToAmend"] == {"@id": "estleg:A_1"}
    assert "estleg:A_1" in nodes


def test_closure_stubs_are_shacl_complete_for_shaped_types(tmp_path):
    """#488 DoD: the standalone combined artifact contains NO estleg:isStubNode
    node with a shaped @type that is missing a required field, and every carried
    semantic edge resolves in-graph."""
    _write_kov_registry(tmp_path)
    write_json(
        tmp_path / "law_a_peep.json",
        {
            "@graph": [
                {
                    "@id": "estleg:A_1",
                    "@type": ["estleg:LegalProvision"],
                    "estleg:references": [
                        {"@id": "estleg:Reg_M_Map"},
                        {"@id": "estleg:Reg_M_Par_1"},
                        {"@id": "estleg:Reg_N_Map"},
                        {"@id": "estleg:AmendmentLink_Draft_Z_1"},
                    ],
                }
            ]
        },
    )
    write_json(
        tmp_path / "regulations" / "kov" / "m_peep.json",
        {
            "@graph": [
                {
                    "@id": "estleg:Reg_M_Map",
                    "@type": ["estleg:Act", "estleg:MunicipalRegulation", "owl:Ontology"],
                    "rdfs:label": "M",
                    "estleg:documentType": "määrus",
                    "estleg:terviktekstId": "2000001",
                    "estleg:titleNormalized": "m",
                    "estleg:enactedBy": {"@id": "estleg:Issuer_saku_vallavolikogu"},
                    "estleg:enactedByMunicipality": {"@id": "estleg:Municipality_EHAK_0681"},
                },
                {
                    "@id": "estleg:Reg_M_Par_1",
                    "@type": ["owl:NamedIndividual", "estleg:KovProvision"],
                    "rdfs:label": "§ 1",
                    "estleg:paragrahv": "§ 1",
                    "estleg:summary": "Esimene paragrahv.",
                    "estleg:legalText": "Pikk tekst, mida stub ei kanna.",
                    "estleg:enactedBy": {"@id": "estleg:Issuer_saku_vallavolikogu"},
                    "estleg:enactedByMunicipality": {"@id": "estleg:Municipality_EHAK_0681"},
                    "estleg:partOfAct": {"@id": "estleg:Reg_M_Map"},
                },
            ]
        },
    )
    write_json(
        tmp_path / "regulations" / "riik" / "n_peep.json",
        {
            "@graph": [
                {
                    "@id": "estleg:Reg_N_Map",
                    "@type": ["estleg:Act", "estleg:NationalRegulation", "owl:Ontology"],
                    "rdfs:label": "N",
                    "estleg:documentType": "määrus",
                    "estleg:terviktekstId": "2000002",
                }
            ]
        },
    )
    write_json(
        tmp_path / "amendments" / "z.json",
        {
            "@graph": [
                {
                    "@id": "estleg:AmendmentLink_Draft_Z_1",
                    "@type": ["owl:NamedIndividual", "estleg:ProposedAmendment"],
                    "rdfs:label": "Z",
                    "estleg:amendingDraft": {"@id": "estleg:Draft_Z_1"},
                }
            ]
        },
    )
    write_json(
        tmp_path / "eelnoud" / "z_draft.json",
        {
            "@graph": [
                {
                    "@id": "estleg:Draft_Z_1",
                    "@type": ["owl:NamedIndividual", "estleg:DraftLegislation"],
                    "rdfs:label": "Z draft",
                }
            ]
        },
    )

    fix_all_issues.generate_combined_jsonld(tmp_path)
    nodes = {n["@id"]: n for n in read_json(tmp_path / "combined_ontology.jsonld")["@graph"]}

    required = {
        "estleg:NationalRegulation": ["estleg:documentType", "estleg:terviktekstId"],
        "estleg:MunicipalRegulation": [
            "estleg:documentType",
            "estleg:terviktekstId",
            "estleg:enactedBy",
            "estleg:enactedByMunicipality",
            "estleg:titleNormalized",
        ],
        "estleg:KovProvision": [
            "estleg:enactedBy",
            "estleg:enactedByMunicipality",
            "estleg:partOfAct",
        ],
        "estleg:ProposedAmendment": ["estleg:amendingDraft"],
        # #741 ProvisionRequires*Shape trio (lõige excused via sh:or).
        "estleg:LegalProvision": [
            "estleg:paragrahv",
            "estleg:summary",
            "estleg:partOfAct",
        ],
    }
    edge_props = (
        "estleg:enactedBy",
        "estleg:enactedByMunicipality",
        "estleg:partOfAct",
        "estleg:amendingDraft",
    )

    incomplete: list[tuple[str, str]] = []
    dangling: list[str] = []
    for nid, node in nodes.items():
        if not node.get("estleg:isStubNode"):
            continue
        ntypes = node.get("@type", [])
        ntypes = ntypes if isinstance(ntypes, list) else [ntypes]
        need: set[str] = set()
        for t in ntypes:
            if t == "estleg:LegalProvision" and "estleg:Subsection" in ntypes:
                continue
            need |= set(required.get(t, []))
        if need:
            need.add("rdfs:label")  # every shaped stub also needs a label
        for prop in need:
            if prop not in node:
                incomplete.append((nid, prop))
        for edge in edge_props:
            value = node.get(edge)
            if isinstance(value, dict) and isinstance(value.get("@id"), str):
                if value["@id"] not in nodes:
                    dangling.append(f"{nid}.{edge} -> {value['@id']}")

    assert incomplete == [], incomplete
    assert dangling == [], dangling


# --- #741 provision-shape closure props + #520 stub edge allowlist ----------


def _stub_estleg_predicates(stub: dict) -> set[str]:
    return {pred for pred, _ in estleg_common.iter_node_estleg_refs(stub)}


def test_closure_stub_state_provision_carries_provision_shape_props():
    """#741: a state-regulation provision stub (typed estleg:LegalProvision)
    carries paragrahv/summary/partOfAct and NO estleg: edge outside the allowlist;
    the full legalText body and every other estleg: ref are still dropped."""
    source = {
        "@id": "estleg:Reg_154075_Par_10",
        "@type": ["owl:NamedIndividual", "estleg:LegalProvision"],
        "rdfs:label": "§ 10 [Õhusõiduki sundmaandamises …]",
        "estleg:paragrahv": "§ 10",
        "estleg:summary": "Lennuliiklusteenistused esitavad aruande.",
        "estleg:legalText": "Täielik tekst.",
        "estleg:sourceAct": "Õhusõiduki sundmaandamise kord",
        "estleg:partOfAct": {"@id": "estleg:Reg_154075_Map"},
        "estleg:competentAuthority": [{"@id": "estleg:Institution_peaminister"}],
        "estleg:references": [{"@id": "estleg:haldusmenetluse_seadus_Par_8"}],
    }
    stub = fix_all_issues._make_closure_stub(source)
    assert stub["estleg:paragrahv"] == "§ 10"
    assert stub["estleg:summary"] == "Lennuliiklusteenistused esitavad aruande."
    assert stub["estleg:partOfAct"] == {"@id": "estleg:Reg_154075_Map"}
    assert "estleg:legalText" not in stub
    assert "estleg:sourceAct" not in stub
    # exactly the shaped edge survives — competentAuthority / references stripped
    assert _stub_estleg_predicates(stub) == {"estleg:partOfAct"}
    assert _stub_estleg_predicates(stub) <= estleg_common.STUB_SEMANTIC_EDGE_PREDICATES


def test_closure_stub_kov_provision_without_asserted_legalprovision_gets_trio():
    """The #519 rollup types a Regulation_<id> + KovProvision stub LegalProvision
    AFTER stub emission, so _make_closure_stub must resolve shape requirements over
    the entailed types — otherwise the published stub fails the #741 trio."""
    source = {
        "@id": "estleg:Reg_1048944_Par_1",
        "@type": ["owl:NamedIndividual", "estleg:Regulation_1048944", "estleg:KovProvision"],
        "rdfs:label": "§ 1. Ülesannete delegeerimine",
        "estleg:paragrahv": "§ 1.",
        "estleg:summary": "Ülesanded delegeeritakse vallavalitsusele.",
        "estleg:legalText": "Täielik tekst.",
        "estleg:enactedBy": {"@id": "estleg:Issuer_viimsi_vallavolikogu"},
        "estleg:enactedByMunicipality": {"@id": "estleg:Municipality_EHAK_0890"},
        "estleg:partOfAct": {"@id": "estleg:Reg_1048944_Map"},
        "estleg:targetGroup": [{"@id": "estleg:TargetGroup_PublicBody"}],
        "estleg:references": [{"@id": "estleg:haldusmenetluse_seadus_Par_8"}],
    }
    stub = fix_all_issues._make_closure_stub(source)
    # the stub keeps its ASSERTED types; the rollup adds LegalProvision later
    assert stub["@type"] == source["@type"]
    for prop in ("estleg:paragrahv", "estleg:summary", "estleg:partOfAct"):
        assert prop in stub, prop
    assert "estleg:legalText" not in stub
    assert _stub_estleg_predicates(stub) == {
        "estleg:enactedBy",
        "estleg:enactedByMunicipality",
        "estleg:partOfAct",
    }


def test_closure_stub_subsection_is_waived_from_provision_trio():
    """The #741 shapes excuse a lõige via sh:or ([sh:class estleg:Subsection] …),
    so a Subsection stub (rolled up to LegalProvision) never copies the
    paragrahv/summary/partOfAct trio. It does carry what SubsectionShape itself
    requires — legalText and parentProvision — since regulation lõiged became
    stub targets in the 2026-10-09 refresh (the standalone combined gate)."""
    assert estleg_common.required_closure_props(
        ["estleg:Subsection", "estleg:LegalProvision"]
    ) == ("estleg:legalText", "estleg:parentProvision")
    assert estleg_common.required_closure_props(["estleg:LegalProvision"]) == (
        "estleg:paragrahv",
        "estleg:summary",
        "estleg:partOfAct",
    )
    source = {
        "@id": "estleg:X_Par_1_Lg_1",
        "@type": ["owl:NamedIndividual", "estleg:Subsection"],
        "rdfs:label": "lg 1",
        "estleg:paragrahv": "§ 1",
        "estleg:summary": "Lõike tekst.",
        "estleg:partOfAct": {"@id": "estleg:X_Map"},
        "estleg:parentProvision": {"@id": "estleg:X_Par_1"},
        "estleg:legalText": "(1) Lõike tekst.",
    }
    stub = fix_all_issues._make_closure_stub(source)
    assert set(stub) == {
        "@id", "@type", "rdfs:label", "estleg:isStubNode",
        "estleg:legalText", "estleg:parentProvision",
    }
    assert stub["estleg:parentProvision"] == {"@id": "estleg:X_Par_1"}


def test_combined_stubs_carry_only_allowlisted_edges_after_inverse_pass(tmp_path):
    """End to end through generate_combined_jsonld: a law provision carrying
    estleg:referencedBy -> a regulation provision makes that provision a closure
    stub, and the #520 inverse pass re-asserts the forward estleg:references onto
    it. That edge is allowlisted (STUB_SEMANTIC_EDGE_PREDICATES), resolves
    in-graph, and every stub's estleg: edges stay inside the allowlist — the exact
    rule validate_all's leaky-stub check enforces."""
    write_json(
        tmp_path / "haldusmenetluse_seadus_peep.json",
        {
            "@graph": [
                {
                    "@id": "estleg:haldusmenetluse_seadus_Par_8",
                    "@type": ["estleg:LegalProvision"],
                    "rdfs:label": "HMS § 8",
                    "estleg:referencedBy": [{"@id": "estleg:Reg_154075_Par_10"}],
                }
            ]
        },
    )
    write_json(
        tmp_path / "regulations" / "riik" / "ohusoiduki_t154075_peep.json",
        {
            "@graph": [
                {
                    "@id": "estleg:Reg_154075_Map",
                    "@type": ["estleg:Act", "estleg:GovernmentRegulation", "owl:Ontology"],
                    "rdfs:label": "Õhusõiduki sundmaandamise kord",
                    "estleg:documentType": "määrus",
                    "estleg:terviktekstId": "154075",
                    "estleg:hasProvision": {"@id": "estleg:Reg_154075_Par_10"},
                },
                {
                    "@id": "estleg:Reg_154075_Par_10",
                    "@type": ["owl:NamedIndividual", "estleg:LegalProvision"],
                    "rdfs:label": "§ 10",
                    "estleg:paragrahv": "§ 10",
                    "estleg:summary": "Aruanne Lennuametile.",
                    "estleg:legalText": "Täielik tekst.",
                    "estleg:partOfAct": {"@id": "estleg:Reg_154075_Map"},
                    "estleg:references": [{"@id": "estleg:haldusmenetluse_seadus_Par_8"}],
                    "estleg:competentAuthority": [{"@id": "estleg:Institution_x"}],
                },
            ]
        },
    )

    fix_all_issues.generate_combined_jsonld(tmp_path)
    nodes = {n["@id"]: n for n in read_json(tmp_path / "combined_ontology.jsonld")["@graph"]}

    prov = nodes["estleg:Reg_154075_Par_10"]
    assert prov["estleg:isStubNode"] is True
    assert prov["estleg:paragrahv"] == "§ 10"
    assert prov["estleg:summary"] == "Aruanne Lennuametile."
    assert prov["estleg:partOfAct"] == {"@id": "estleg:Reg_154075_Map"}
    assert "estleg:legalText" not in prov
    # #520 re-asserts the forward citation from the present law node's referencedBy
    assert prov["estleg:references"] == [{"@id": "estleg:haldusmenetluse_seadus_Par_8"}]
    # partOfAct's target was closed transitively as a complete regulation stub
    act = nodes["estleg:Reg_154075_Map"]
    assert act["estleg:isStubNode"] is True
    assert act["estleg:terviktekstId"] == "154075"

    present = {estleg_common.canonical_estleg_ref(k) or k for k in nodes}
    for nid, node in nodes.items():
        if node.get(estleg_common.STUB_NODE_MARKER) is not True:
            continue
        refs = list(estleg_common.iter_node_estleg_refs(node))
        leaked = {p for p, _ in refs} - estleg_common.STUB_SEMANTIC_EDGE_PREDICATES
        assert leaked == set(), (nid, leaked)
        dangling = [t for _, t in refs if t not in present]
        assert dangling == [], (nid, dangling)


def test_combined_folds_in_historical_municipalities_registry(tmp_path):
    """#712: the EHAK historical-municipality registry lives outside krr_outputs/,
    but issuer / KOV-act edges point at its nodes, so combined must carry them
    in full (not as stubs) for a combined-only graph to stay closed."""
    krr = tmp_path / "krr_outputs"
    write_json(
        krr / "law_a_peep.json",
        {
            "@graph": [
                {
                    "@id": "estleg:Issuer_X",
                    "@type": ["owl:NamedIndividual"],
                    "estleg:historicalMunicipality": {"@id": "estleg:HistoricalMunicipality_0105"},
                }
            ]
        },
    )
    write_json(
        tmp_path / "data" / "ehak" / "historical_municipalities.jsonld",
        {
            "@graph": [
                {
                    "@id": "estleg:HistoricalMunicipality_0105",
                    "@type": ["owl:NamedIndividual", "estleg:HistoricalMunicipality"],
                    "rdfs:label": "Abja vald",
                    "estleg:formerEhakCode": "0105",
                }
            ]
        },
    )
    from estleg import estleg_common

    assert estleg_common.iter_combined_registry_files(krr) == [
        tmp_path / "data" / "ehak" / "historical_municipalities.jsonld"
    ]
    fix_all_issues.generate_combined_jsonld(krr)
    nodes = {n["@id"]: n for n in read_json(krr / "combined_ontology.jsonld")["@graph"]}
    hm = nodes["estleg:HistoricalMunicipality_0105"]
    assert hm["estleg:formerEhakCode"] == "0105"
    assert estleg_common.STUB_NODE_MARKER not in hm


def test_combined_registry_files_absent_is_empty(tmp_path):
    from estleg import estleg_common

    assert estleg_common.iter_combined_registry_files(tmp_path / "krr_outputs") == []


def test_closure_stub_is_folded_into_an_untyped_overlay_join_node(tmp_path):
    """#699 overlay join nodes must not suppress the typed act stub (#488).

    The EuroVoc overlay asserts ``dcterms:subject`` on regulation roots that
    are not in the law corpus. Before the fix, that untyped join node counted
    as "present", no ``estleg:Act`` stub was minted, and every KOV provision
    stub whose ``partOfAct`` pointed at it failed ``sh:class estleg:Act`` in
    the standalone gate (5,039 violations on the 2026-10 tree).
    """
    write_json(
        tmp_path / "law_a_peep.json",
        {
            "@graph": [
                {
                    "@id": "estleg:A_1",
                    "@type": ["estleg:LegalProvision"],
                    "estleg:paragrahv": "§ 1.",
                    "estleg:summary": "Summary",
                    "estleg:references": {"@id": "estleg:Reg_9_Par_1"},
                }
            ]
        },
    )
    write_json(
        tmp_path / "regulations" / "kov" / "x_vallavolikogu" / "reg_9_peep.json",
        {
            "@graph": [
                {
                    "@id": "estleg:Reg_9_Map",
                    "@type": ["estleg:Act", "estleg:MunicipalRegulation"],
                    "rdfs:label": "Reg 9",
                    "estleg:enactedBy": {"@id": "estleg:Issuer_x_vallavolikogu"},
                },
                {
                    "@id": "estleg:Reg_9_Par_1",
                    "@type": ["estleg:LegalProvision", "estleg:KovProvision"],
                    "estleg:paragrahv": "§ 1.",
                    "estleg:summary": "KOV summary",
                    "estleg:partOfAct": {"@id": "estleg:Reg_9_Map"},
                },
            ]
        },
    )
    write_json(
        tmp_path / "eurovoc" / "eurovoc_overlay.jsonld",
        {
            "@graph": [
                {"@id": "estleg:EuroVocOverlay", "@type": ["owl:Ontology"]},
                {
                    "@id": "estleg:Reg_9_Map",
                    "dcterms:subject": [{"@id": "http://eurovoc.europa.eu/68"}],
                },
            ]
        },
    )
    write_json(tmp_path / "controlled_vocabulary.jsonld", {"@graph": [{"@id": "estleg:Act"}]})

    fix_all_issues.generate_combined_jsonld(tmp_path)
    combined = read_json(tmp_path / "combined_ontology.jsonld")

    roots = [n for n in combined["@graph"] if n.get("@id") == "estleg:Reg_9_Map"]
    assert len(roots) == 1, "the overlay join node and the stub must be ONE node"
    root = roots[0]
    assert "estleg:Act" in root["@type"]
    assert root["estleg:isStubNode"] is True
    assert root["dcterms:subject"] == [{"@id": "http://eurovoc.europa.eu/68"}]
    provision = next(n for n in combined["@graph"] if n.get("@id") == "estleg:Reg_9_Par_1")
    assert provision["estleg:partOfAct"] == {"@id": "estleg:Reg_9_Map"}


# ---------------------------------------------------------------------------
# #711: regulation act stubs keep their estleg:harmonisedWith forward edge
# ---------------------------------------------------------------------------


def test_stub_edge_allowlist_adds_harmonised_with_to_shaped_edges():
    assert "estleg:harmonisedWith" in fix_all_issues.STUB_EDGE_ALLOWLIST
    assert estleg_common.STUB_SEMANTIC_EDGE_PREDICATES <= fix_all_issues.STUB_EDGE_ALLOWLIST
    # the validator's leaky-stub rule mirrors the builder's allowlist
    from estleg import validate_all

    assert validate_all.STUB_EDGE_ALLOWLIST == fix_all_issues.STUB_EDGE_ALLOWLIST


def test_closure_stub_copies_harmonised_with_from_regulation_root():
    source = {
        "@id": "estleg:Reg_1000061_Map",
        "@type": ["estleg:Act", "estleg:MinisterialRegulation", "estleg:NationalRegulation"],
        "rdfs:label": "Kaevandamisjäätmete käitlemise kord",
        "estleg:harmonisedWith": [{"@id": "estleg:Harmonisation_32006L0021"}],
        "estleg:competentAuthority": [{"@id": "estleg:Institution_x"}],
    }
    stub = fix_all_issues._make_closure_stub(source)
    assert stub["estleg:harmonisedWith"] == [{"@id": "estleg:Harmonisation_32006L0021"}]
    assert stub["estleg:harmonisedWith"] is not source["estleg:harmonisedWith"]
    assert "estleg:competentAuthority" not in stub
    assert _stub_estleg_predicates(stub) <= fix_all_issues.STUB_EDGE_ALLOWLIST


def test_combined_regulation_stub_carries_harmonised_with_and_stays_closed(tmp_path):
    """End to end: a law anchors directive A; A's link also harmonises a riik
    regulation, whose root additionally anchors directive B (regulation only).
    The regulation stub carries both forward edges, B's link is closed as a stub,
    and the combined graph passes validate_all's closure + leaky-stub rules."""
    from estleg import validate_all

    write_json(
        tmp_path / "law_a_peep.json",
        {
            "@graph": [
                {
                    "@id": "estleg:law_a_Map",
                    "@type": ["owl:Ontology", "estleg:Act", "estleg:Law"],
                    "rdfs:label": "Law A",
                    "estleg:harmonisedWith": [{"@id": "estleg:Harmonisation_32000L0001"}],
                }
            ]
        },
    )
    by_dir = tmp_path / "harmonisation" / "harmonisation_by_directive"
    for celex, targets in (
        ("32000L0001", ["estleg:law_a_Map", "estleg:Reg_1001_Map"]),
        ("32000L0002", ["estleg:Reg_1001_Map"]),
    ):
        write_json(
            by_dir / f"harm_{celex}.json",
            {
                "@graph": [
                    {
                        "@id": f"estleg:Harmonisation_{celex}",
                        "@type": ["owl:NamedIndividual", "estleg:HarmonisationLink"],
                        "rdfs:label": celex,
                        "estleg:sharedDirective": {"@id": f"estleg:EU_{celex}"},
                        "estleg:harmonises": [{"@id": t} for t in targets],
                    }
                ]
            },
        )
    write_json(
        tmp_path / "eurlex" / "eu.json",
        {
            "@graph": [
                {"@id": f"estleg:EU_{c}", "@type": ["estleg:EULegislation"], "rdfs:label": c}
                for c in ("32000L0001", "32000L0002")
            ]
        },
    )
    write_json(
        tmp_path / "regulations" / "riik" / "riik_reg_t1001_peep.json",
        {
            "@graph": [
                {
                    "@id": "estleg:Reg_1001_Map",
                    "@type": ["estleg:Act", "estleg:MinisterialRegulation", "estleg:NationalRegulation"],
                    "rdfs:label": "Riik reg",
                    "estleg:harmonisedWith": [
                        {"@id": "estleg:Harmonisation_32000L0001"},
                        {"@id": "estleg:Harmonisation_32000L0002"},
                    ],
                    "estleg:competentAuthority": [{"@id": "estleg:Institution_x"}],
                }
            ]
        },
    )

    fix_all_issues.generate_combined_jsonld(tmp_path)
    nodes = {n["@id"]: n for n in read_json(tmp_path / "combined_ontology.jsonld")["@graph"]}

    reg = nodes["estleg:Reg_1001_Map"]
    assert reg["estleg:isStubNode"] is True
    assert {r["@id"] for r in reg["estleg:harmonisedWith"]} == {
        "estleg:Harmonisation_32000L0001",
        "estleg:Harmonisation_32000L0002",
    }
    assert "estleg:competentAuthority" not in reg
    # the regulation-only link is reached through the copied edge and stubbed
    assert nodes["estleg:Harmonisation_32000L0002"]["estleg:isStubNode"] is True

    present = {estleg_common.canonical_estleg_ref(k) or k for k in nodes}
    for nid, node in nodes.items():
        if node.get(estleg_common.STUB_NODE_MARKER) is not True:
            continue
        refs = list(estleg_common.iter_node_estleg_refs(node))
        assert {p for p, _ in refs} <= fix_all_issues.STUB_EDGE_ALLOWLIST, nid
        assert [t for _, t in refs if t not in present] == [], nid

    validate_all.reset()
    try:
        validate_all.validate_combined_graph_closure(tmp_path)
        assert validate_all.errors == [], validate_all.errors
    finally:
        validate_all.reset()



def test_subsection_closure_stub_carries_text_and_parent():
    """A regulation lõige stub must satisfy SubsectionShape (legalText +
    parentProvision), and its parent § must be reachable via an allowed edge."""
    required = estleg_common.required_closure_props(
        ["estleg:Subsection", "owl:NamedIndividual", "estleg:LegalProvision"]
    )
    assert "estleg:legalText" in required
    assert "estleg:parentProvision" in required
    # The #741 provision trio stays waived for a lõige.
    assert "estleg:paragrahv" not in required
    assert "estleg:parentProvision" in estleg_common.STUB_SEMANTIC_EDGE_PREDICATES
    assert "estleg:parentProvision" in fix_all_issues.STUB_EDGE_ALLOWLIST
