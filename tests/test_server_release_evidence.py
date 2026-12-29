"""Regression coverage for offline release evidence and the host SHACL runner."""

from contextlib import closing
from datetime import date, timedelta
import json
import sqlite3

import pytest

from estleg import build_source_index as builder
from estleg import check_rt_staleness as fresh
from estleg import generate_lower_court_decisions as lower
from ops import build_check_inputs, quality, shacl_stream, verify_court_holders as courts

DAY = date(2026, 8, 24)
SHA = "a" * 64


def test_accuracy_limit_is_visible_without_free_text():
    line = ("- `eurovoc`: precision ≥ 0.6, recall not gated; gated from 30 adjudicated items "
            "— insufficient (not enough adjudicated items (4 < 30))")
    log = line + "\n" + line.replace("eurovoc", "private") + "\n/private/details"
    assert quality.accuracy_gaps(log) == [dict(layer="eurovoc", count=4, needed=30)]


@pytest.mark.parametrize("line,ok", [
    ("2 passed, 1 deselected in 1.0s", True),
    ("1 passed, 1 skipped, 1 deselected in 1.0s", False),
    ("no tests ran in 0.1s", False),
])
def test_corpus_cannot_pass_with_skips_or_no_summary(tmp_path, monkeypatch, line, ok):
    monkeypatch.setattr(quality, "WORK", tmp_path)

    def run_job(release, name, args, out):
        out.write(("private log\n" + line + "\n").encode())
        return 0

    monkeypatch.setattr(quality, "run_job", run_job)
    assert quality.validate(tmp_path / "demo", "invariants", []) is ok
    result = quality.read(tmp_path / "reports" / "demo" / "invariants.json")
    assert result["status"] == ("pass" if ok else "unverified")
    assert "private" not in json.dumps(result)


def test_release_freshness_requires_the_same_revision_and_hash(tmp_path, monkeypatch):
    monkeypatch.setattr(fresh, "STALE_SAMPLE", (("T", "t.json"),))
    db_file = tmp_path / ".cache/sources.sqlite3"
    db_file.parent.mkdir()
    with closing(sqlite3.connect(db_file)) as db, db:
        db.executescript(builder.SCHEMA)
        builder._record(db, "laws", "9", "t", "", global_id="11", xml_sha256=SHA)
        builder._mark(db, "laws", DAY.isoformat(), "redactions")
    (tmp_path / "INDEX.json").write_text(json.dumps({"generated": DAY.isoformat()}))
    node = {
        "estleg:kehtiv": "2025-01-01",
        "estleg:terviktekstId": "9",
        "estleg:globalId": "11",
        "estleg:contentHash": SHA,
        "dcterms:source": {"@id": "https://www.riigiteataja.ee/akt/11"},
    }
    path = tmp_path / "t.json"
    path.write_text(json.dumps({"@graph": [node]}))
    samples = fresh.release_samples(tmp_path, DAY)
    assert samples[0].kehtiv == date(2025, 1, 1)
    assert samples[0].xml_digest == SHA
    assert not fresh.check_samples(samples, as_of=DAY)
    assert fresh.check_samples(samples, as_of=DAY + timedelta(days=46))
    with pytest.raises(ValueError):
        fresh.release_samples(tmp_path, DAY - timedelta(days=1))
    for key, new in (
        ("estleg:contentHash", "b" * 64),
        ("estleg:globalId", "20"),
        ("estleg:terviktekstId", "12"),
        ("estleg:kehtiv", None),
    ):
        path.write_text(json.dumps({"@graph": [{**node, key: new}]}))
        with pytest.raises(ValueError):
            fresh.release_samples(tmp_path, DAY)


def test_changed_xml_bytes_and_changed_text_are_distinguished(tmp_path, monkeypatch, capsys):
    db_file = tmp_path / ".cache/sources.sqlite3"
    db_file.parent.mkdir()
    with closing(sqlite3.connect(db_file)) as db, db:
        db.executescript(builder.SCHEMA)
        db.execute(
            "INSERT INTO sections VALUES (?,?,?,?,?,?)", ("11", "1", "§ 1", "", "foo", "text")
        )
    sample = fresh.SampleKehtiv(
        "T", tmp_path / "t.json", DAY, "https://www.riigiteataja.ee/akt/11", DAY, SHA
    )
    monkeypatch.setattr(fresh, "parse_act_metadata", lambda tree: {"globalId": "11"})
    monkeypatch.setattr(builder, "_paragraphs", lambda tree: [("1", "§ 1", "", tree.text, "text")])
    assert not fresh.compare_live_sections(sample, b"<act>foo</act>")
    assert "xml_bytes_changed" in capsys.readouterr().out
    assert fresh.compare_live_sections(sample, b"<act>different</act>")
    assert "xml_bytes_changed" not in capsys.readouterr().out


def test_lag_exception_is_for_exact_reproducible_fixture_only(tmp_path, monkeypatch):
    budget = tuple(b for b in fresh.CORPUS_BUDGETS if b.key == "kohtud")
    fixture = tmp_path / "offline.json"
    fixture.write_text("{}")
    monkeypatch.setattr(lower, "collect_hits", lambda *a, **k: (1, [{"court_kind": "county"}]))
    monkeypatch.setattr(lower, "decision_node", lambda row: {"@id": "estleg:Sample"})
    folder = tmp_path / "kohtud"
    doc = lower.write_corpus([{"court_kind": "county"}], out_dir=folder, year=None, source_total=1)
    doc["generated"] = "2021-01-01"
    (folder / "KOHTUD_INDEX.json").write_text(json.dumps(doc))
    args = dict(as_of=DAY, krr_dir=tmp_path, budgets=budget)
    assert fresh.check_corpora(**args)[1]
    stamps, failures = fresh.check_corpora(**args, court_fixture=fixture)
    assert not failures and stamps[0].fixture
    (folder / lower.SAMPLE_PEEP).write_text("{}")
    assert fresh.check_corpora(**args, court_fixture=fixture)[1]


def test_short_form_must_remain_reserved_for_the_original_holder(tmp_path, monkeypatch):
    rows = {"8": {"graph_id": "long"}}
    monkeypatch.setattr(courts, "year_inventory", lambda k, y: (DAY.isoformat(), rows, rows))
    args = (tmp_path, tmp_path, 2002, "7", "8", "long")
    assert not courts.reserved_holder(*args)
    proof = dict(courts.evidence(DAY.isoformat(), rows), checked=DAY.isoformat())
    (tmp_path / "court-year-2002.json").write_text(json.dumps(proof))
    assert courts.reserved_holder(*args)
    assert not courts.reserved_holder(*args[:-1], "reassigned")
    rows["9"] = {"graph_id": "other"}
    assert not courts.reserved_holder(*args)
    monkeypatch.setattr(courts.courts, "fetch_year", lambda year: [{"object_id": "8"}])
    with pytest.raises(ValueError):
        courts.verify(tmp_path, 2002, tmp_path)


def test_catalogue_and_checked_inputs_are_bound_to_one_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(quality, "WORK", tmp_path)
    src = tmp_path / "day/snapshot"
    pack = tmp_path / "inputs/day"
    for base in (src, pack):
        (base / "data").mkdir(parents=True)
        (base / "data/r.json").write_text("{}")
    (src / "SHA256SUMS").write_text("one")
    original = {
        "dcat:distribution": [
            {"dcterms:title": "JSON-LD ontology files (complete dataset)", "estleg:fileCount": 3}
        ],
        "estleg:statistics": {"estleg:totalFiles": 3},
    }
    (src / "metadata.jsonld").write_text(json.dumps(original))
    current = build_check_inputs.catalogue(original, 2)
    assert current["dcat:distribution"][0]["estleg:fileCount"] == 2
    assert current["estleg:statistics"]["estleg:totalFiles"] == 2
    (pack / "metadata.jsonld").write_text(json.dumps(current))
    files = {
        f.relative_to(pack).as_posix(): quality.digest(f) for f in pack.rglob("*") if f.is_file()
    }
    (pack / "checks.json").write_text(
        json.dumps(
            dict(
                snapshot=quality.digest(src / "SHA256SUMS"),
                original_catalogue=quality.digest(src / "metadata.jsonld"),
                files=files,
            )
        )
    )
    assert quality.check_inputs(src.parent) == pack
    for f in [
        src / "SHA256SUMS",
        src / "metadata.jsonld",
        src / "data/r.json",
        pack / "data/r.json",
    ]:
        prior = f.read_bytes()
        f.write_bytes(b"changed")
        with pytest.raises(ValueError):
            quality.check_inputs(src.parent)
        f.write_bytes(prior)


def test_host_jena_guard_requires_complete_report(tmp_path, monkeypatch):
    monkeypatch.setattr(quality, "WORK", tmp_path)
    (tmp_path / "java-image").write_text("eclipse-temurin:21@sha256:" + SHA)
    cmd = quality.jena_command("combined", tmp_path)
    assert "--network" in cmd and cmd[cmd.index("--network") + 1] == "none"
    assert "--memory=5g" in cmd and "--read-only" in cmd
    infer = quality.jena_command("shacl-laws", tmp_path, inference=True)
    assert "--rdfs=schema.nt" in infer[-1] and "test -s inferred.nt" in infer[-1]
    assert infer[infer.index("--network") + 1] == "none"
    assert "--memory=5g" in infer and "--read-only" in infer
    assert "test -s inferred.nt" in cmd[-1] and "f=inferred.nt" in cmd[-1]
    assert "/shapes/estonian_legal_shapes.ttl" in cmd[-1]
    report = tmp_path / "results.ttl"
    prefix = "@prefix sh: <http://www.w3.org/ns/shacl#> .\n"
    report.write_text(prefix + "[] a sh:ValidationReport ; sh:conforms false .")
    with pytest.raises(ValueError):
        shacl_stream.check("laws", tmp_path)
    report.write_text(prefix + "[] a sh:ValidationReport ; sh:conforms true .")
    shacl_stream.check("laws", tmp_path, jena_exit=0)
    with pytest.raises(ValueError, match="Jena exit"):
        shacl_stream.check("laws", tmp_path, jena_exit=1)
    (tmp_path / "data.nt").touch()
    with pytest.raises(ValueError, match="floor"):
        shacl_stream.check("combined", tmp_path)


def test_standalone_exception_is_only_missing_classifier_on_stub(tmp_path, monkeypatch):
    monkeypatch.setattr(shacl_stream, "EXPECTED_CLASS_FLOORS", {"estleg:AmendmentEvent": 1})
    path = tmp_path / "data.nt"
    path.write_text(
        '<urn:x> <https://w3id.org/estleg/isStubNode> "true" .\n'
        "<urn:y> <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> "
        "<https://w3id.org/estleg/AmendmentEvent> .\n"
    )
    ttl = """@prefix sh: <http://www.w3.org/ns/shacl#> .
    [] a sh:ValidationReport ; sh:conforms false ;
    sh:result [ a sh:ValidationResult ; sh:focusNode <urn:x> ;
        sh:resultPath <https://w3id.org/estleg/caseType> ;
        sh:sourceConstraintComponent sh:MinCountConstraintComponent ] ."""
    report = tmp_path / "results.ttl"
    report.write_text(ttl)
    shacl_stream.check("combined", tmp_path, jena_exit=1)
    for old, new in (("urn:x", "urn:y"), ("MinCount", "NodeKind"), ("caseType", "unknown")):
        report.write_text(ttl.replace(old, new))
        with pytest.raises(ValueError, match="SHACL results"):
            shacl_stream.check("combined", tmp_path)


def test_stream_keeps_schema_and_cross_file_statements(tmp_path, monkeypatch):
    monkeypatch.setattr(shacl_stream, "KRR", tmp_path)
    files = [tmp_path / f"{n}.json" for n in range(2)]
    files[0].write_text(
        json.dumps(
            {"@id": "urn:p", "http://www.w3.org/2000/01/rdf-schema#domain": {"@id": "urn:T"}}
        )
    )
    files[1].write_text(json.dumps({"@id": "urn:s", "urn:p": {"@id": "urn:o"}}))
    monkeypatch.setattr(shacl_stream, "collect_files", lambda *a, **k: files)
    shacl_stream.export("laws", tmp_path)
    assert len((tmp_path / "data.nt").read_text().splitlines()) == 2
    assert b"#domain>" in (tmp_path / "schema.nt").read_bytes()
    files[1].write_text("{")
    with pytest.raises(ValueError, match="convert"):
        shacl_stream.export("laws", tmp_path)
