"""Regression cases for evidence carry-forward and bounded deployment history."""

import asyncio
from contextlib import closing
import json
import sqlite3

import pytest

from estleg import build_source_index as builder, curia_reference_review as review
from estleg import reviewed_links as links, trial_updater
from ops import candidate, candidate_data, curia_projection as export, quality as q, retention


def test_frozen_inventory():
    assert len(links.LINKS) == len(links.EXPECTED) == 84
    assert len(links.DOCS) == 66 and len(links.ACTS) == 51
    assert len(links.EXCLUDED) == 19 and not links.EXCLUDED & links.EXPECTED
    assert [sum(m in r[4] for r in links.LINKS) for m in "CITF"] == [18, 4, 5, 80]
    assert links.CORRECTIONS == {(d, o, a): m for d, m, o, a in review.CORRECTIONS}


def document(d):
    return {
        "graph_id": "estleg:EUCJ_" + d,
        "ecli": links.DOCS[d],
        "references_eu_law": ["estleg:EU_" + a for doc, a in links.EXPECTED if doc == d],
    }


@pytest.fixture
def trial_db():
    db = sqlite3.connect(":memory:")
    db.execute("ATTACH ':memory:' AS live")
    for schema in ("main", "live"):
        db.execute(
            f"CREATE TABLE {schema}.records(source,identifier,details,PRIMARY KEY(source,identifier))"
        )
        for d in links.DOCS:
            row = (
                {**document(d), "extra": "do not copy"}
                if schema == "live"
                else {"category": "case"}
            )
            db.execute(f"INSERT INTO {schema}.records VALUES('curia',?,?)", (d, json.dumps(row)))
        for a in links.ACTS:
            db.execute(
                f"INSERT INTO {schema}.records VALUES('eurlex',?,?)",
                (a, json.dumps({"graph_id": "estleg:EU_" + a})),
            )
    with closing(db):
        yield db


def test_sparse_trial_uses_only_identifiers(trial_db):
    db = trial_db
    assert links.preserve_trial(db) == 84
    links.check_index(db)
    d, a = next(iter(links.EXCLUDED))
    row = links.details(db, "curia", d)
    assert "extra" not in row and row["category"] == "case"
    row["references_eu_law"].append("estleg:EU_" + a)
    with pytest.raises(ValueError, match="retired"):
        links.check_document(row, d)
    db.execute("DELETE FROM main.records WHERE identifier=?", (d,))
    with pytest.raises(ValueError, match="missing"):
        links.preserve_trial(db)


def test_raw_listing_and_enriched_candidate_are_checked_independently(trial_db):
    db = trial_db
    db.execute("UPDATE records SET details='{}' WHERE source='eurlex'")
    with pytest.raises(ValueError):
        links.check_index(db, trial=True)
    links.preserve_trial(db)
    links.check_index(db, trial=True)
    with pytest.raises(ValueError):
        links.check_index(db)
    db.execute("""UPDATE records SET details='{"graph_id":"wrong"}' WHERE source='eurlex'""")
    with pytest.raises(ValueError):
        links.preserve_trial(db)


def test_sparse_trial_rejects_conflicts_and_keeps_new_references(trial_db):
    db = trial_db
    doc, old = next(iter(links.EXCLUDED))

    def replace(**values):
        db.execute("UPDATE records SET details=? WHERE identifier=?", (json.dumps(values), doc))
        links.preserve_trial(db)

    replace(references_eu_law=["estleg:EU_39999L9999"])
    assert "estleg:EU_39999L9999" in links.details(db, "curia", doc)["references_eu_law"]
    with pytest.raises(ValueError, match="retired"):
        replace(references_eu_law=["estleg:EU_" + old])
    with pytest.raises(ValueError, match="conflicting"):
        replace(ecli="ECLI:wrong")


def test_count_alone_does_not_verify_targets():
    d, a = next(iter(links.EXPECTED))
    row = document(d)
    row["references_eu_law"].remove("estleg:EU_" + a)
    row["references_eu_law"].append("estleg:EU_39999L9999")
    with pytest.raises(ValueError, match="missing"):
        links.check_document(row, d)


def test_candidate_projects_only_verified_interpretations(trial_db):
    db = trial_db
    links.preserve_trial(db)
    db.executescript("""
        ALTER TABLE records ADD COLUMN label TEXT DEFAULT '';
        ALTER TABLE records ADD COLUMN alias TEXT DEFAULT '';
        CREATE TABLE inventory(source PRIMARY KEY, as_of, coverage, records, digest);
    """)
    day = "2026-12-28"
    builder._mark(db, "curia", day, "graph_metadata")
    evidence = {"by_act": {}}
    for d, a in links.INTERPRETATIONS:
        evidence["by_act"].setdefault(a, {})[d] = ["cellar-interprets"]
    doc = "62002CJ0157"
    row = links.details(db, "curia", doc)
    row["interprets_eu_law"] = ["estleg:EU_31999L0062"]
    db.execute("UPDATE records SET details=? WHERE identifier=?", (json.dumps(row), doc))
    db.commit()
    last_doc, act = sorted(links.INTERPRETATIONS)[-1]
    evidence["by_act"][act][last_doc] = ["cellar-cites"]
    with pytest.raises(ValueError, match="unproven"):
        candidate_data.project_reviewed_links(db, evidence)
    assert links.details(db, "curia", doc) == row
    evidence["by_act"][act][last_doc] = ["cellar-interprets"]
    assert candidate_data.project_reviewed_links(db, evidence) == 4
    assert candidate_data.project_reviewed_links(db, evidence) == 0
    assert links.details(db, "curia", doc)["interprets_eu_law"] == [
        "estleg:EU_31993L0089",
        "estleg:EU_31999L0062",
    ]
    n, checksum = builder._record_digest(db, "curia")
    assert db.execute("SELECT * FROM inventory").fetchone() == (
        "curia",
        day,
        "graph_metadata",
        n,
        checksum.hexdigest(),
    )
    d, a = next(iter(links.EXPECTED - links.INTERPRETATIONS))
    row = links.details(db, "curia", d)
    row["interprets_eu_law"] = ["estleg:EU_" + a]
    with pytest.raises(ValueError, match="unexpected interpretation"):
        links.check_document(row, d)


def test_separate_provenance_no_title_promotion():
    ns = export.NS
    d, a = "62000CJ0001", "31995L0001"
    s = f"<{ns}EUCJ_{d}>"
    raw = [f'{s} <{ns}celexNumber> "{d}" {export.CURIA} .']
    ev = {"documents": 1, "by_act": {a: {d: ["title-regex", "full-text"]}}}
    got = list(export.project(raw, ev, {a}, set()))
    assert len(got) == 3 and any("mentionsEULawInTitle" in line for line in got)
    assert all("interpretsEULaw" not in line for line in got)
    assert got == list(export.project(got, ev, {a}, set()))
    assert raw == list(export.project(raw, ev, {a}, {(d, a, "title-regex")}))


def test_real_mcp_empty_response_and_negative_control():
    retired = False
    wrong_method = False
    invented_interpretation = False

    async def call(tool, args):
        if tool == "search_source_records":
            key = args["query"]
            row = document(key) if args["source"] == "curia" else {"graph_id": "estleg:EU_" + key}
            return {"results": [dict(row, identifier=key)]}
        a = args["celex"]
        if args["offset"] == 0:
            return {"result": [{"ecli_or_celex": str(i)} for i in range(500)]}
        assert args["offset"] == 500
        if not args.get("evidence"):
            bad = [{"ecli_or_celex": links.DOCS[d]} for d, target in links.EXCLUDED if a == target]
            return {"result": bad if retired else [{"note": "No matches"}]}
        return {
            "result": [
                {
                    "ecli_or_celex": e,
                    "evidence": ["reviewed-reference", *(links.METHODS[m] for m in flags)]
                    + (["cellar-interprets"] if invented_interpretation else []),
                    "reference_correction": {
                        "document": d,
                        "original": o,
                        "corrected": a,
                        "method": "wrong" if wrong_method else links.CORRECTIONS.get((d, o, a)),
                    },
                }
                for d, target, e, o, flags in links.LINKS
                if target == a
            ]
        }

    assert asyncio.run(links.check_mcp(call)) == 84
    wrong_method = True
    with pytest.raises(ValueError, match="lost correction"):
        asyncio.run(links.check_mcp(call))
    wrong_method = False
    invented_interpretation = True
    with pytest.raises(ValueError, match="MCP"):
        asyncio.run(links.check_mcp(call))
    invented_interpretation = False
    retired = True
    with pytest.raises(ValueError, match="retired"):
        asyncio.run(links.check_mcp(call))


def test_retain_immediate_parent_not_newest_directory():
    a, b, c = [dict(release=f"202612{day}") for day in (27, 28, 29)]
    assert retention.superseded([c, b], [b, a]) == [a]
    assert retention.superseded([c, b], [c, b]) == []
    with pytest.raises(ValueError):
        retention.superseded([c, a], [b, a])
    with pytest.raises(ValueError):
        retention.superseded([a, b], [b, a])


def test_mount_and_symlink_protection(tmp_path, monkeypatch):
    monkeypatch.setattr(q, "ROOT", tmp_path)
    x = tmp_path / "releases/20261227"
    y = x / "snapshot"
    y.mkdir(parents=True)
    retention.protect(y, {x / "venv"})
    for point in (x, y, y / "db"):
        with pytest.raises(ValueError, match="mounted"):
            retention.protect(y, {point})
    (y / "alias").symlink_to(tmp_path)
    with pytest.raises(ValueError, match="link"):
        retention.protect(y, set())


def test_trial_cleanup_skips_unfinished_and_protects_latest(tmp_path):
    base = {"release": "20261228"}

    def make(n):
        name = f"trial-20261228T04150000000{n}"
        path = tmp_path / name
        path.mkdir()
        (path / "sources.sqlite3").write_bytes(b"fixture")
        info = dict(
            mode="trial",
            published=False,
            baseline=base,
            run_id=name,
            status="partial",
            index_sha256=q.digest(path / "sources.sqlite3"),
        )
        (path / "report.json").write_text(json.dumps(info))
        return path, info

    old, _ = make(1)
    keep, last = make(2)
    for name in ("latest", "attempt"):
        (tmp_path / (name + ".json")).write_text(json.dumps(last))
    assert retention.trial_paths(tmp_path, base) == [old]
    (old / "sources.sqlite3").write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="unverified"):
        retention.trial_paths(tmp_path, base)
    (old / "sources.sqlite3").write_bytes(b"fixture")
    (tmp_path / "attempt.json").write_text('{"status":"running"}')
    with pytest.raises(ValueError, match="unfinished"):
        retention.trial_paths(tmp_path, base)
    assert keep.exists() and old.exists()


def test_previous_trial_needs_matching_baseline_and_report(tmp_path):
    previous = dict(
        mode="trial",
        status="complete",
        published=False,
        run_id="trial-20261229T041500000000",
        baseline={"release": "20261229", "snapshot": "published", "graphs": "verified"},
    )
    folder = tmp_path / previous["run_id"]
    folder.mkdir()
    index = folder / "sources.sqlite3"
    index.write_bytes(b"fixture")
    previous["index_sha256"] = q.digest(index)
    q.save(folder / "report.json", previous)
    base = previous["baseline"]
    assert trial_updater.previous_index(tmp_path, previous, base) == index
    for field in base:
        with pytest.raises(ValueError, match="baseline"):
            trial_updater.previous_index(tmp_path, previous, dict(base, **{field: "different"}))
    q.save(folder / "report.json", dict(previous, status="partial"))
    with pytest.raises(ValueError, match="baseline"):
        trial_updater.previous_index(tmp_path, previous, base)


def test_graph_rejects_spurious_interpretation_and_conflicting_identity():
    from rdflib import Dataset, Literal, Namespace
    from rdflib.namespace import DCTERMS, RDF

    ns = Namespace(export.NS)
    dataset = Dataset()
    court = dataset.graph(ns["graph/curia"])
    eu = dataset.graph(ns["graph/eurlex"])
    for d, a, ecli, _, methods in links.LINKS:
        case, act = ns["EUCJ_" + d], ns["EU_" + a]
        court.add((case, RDF.type, ns.EUCourtDecision))
        court.add((case, ns.ecliIdentifier, Literal(ecli)))
        court.add((case, ns.celexNumber, Literal(d)))
        court.add((case, DCTERMS.references, act))
        eu.add((act, RDF.type, ns.EULegislation))
        eu.add((act, ns.celexNumber, Literal(a)))
        for key in links.PREDICATES.keys() & set(methods):
            court.add((case, ns[links.PREDICATES[key]], act))

    def query(text):
        return json.loads(dataset.query(text).serialize(format="json"))["results"]["bindings"]

    assert links.check_graph(query) == 84
    d, a, *_ = next(item for item in links.LINKS if item[4] == "F")
    triple = ns["EUCJ_" + d], ns.interpretsEULaw, ns["EU_" + a]
    court.add(triple)
    with pytest.raises(ValueError, match="interpretsEULaw"):
        links.check_graph(query)
    court.remove(triple)
    eu.add((triple[2], ns.celexNumber, Literal("39999L9999")))
    with pytest.raises(ValueError, match="wrong RDF identity"):
        links.check_graph(query)


@pytest.fixture
def rollout(tmp_path, monkeypatch):
    """Three real directories, isolated locks and no Docker or network."""
    home = tmp_path / "candidates"
    home.mkdir()
    (tmp_path / "quality").mkdir()
    for name in ("gates.lock", "daily.lock"):
        (tmp_path / "quality" / name).touch()
    monkeypatch.setattr(candidate, "HOME", home)
    monkeypatch.setattr(q, "ROOT", tmp_path)
    old, parent, live = [dict(release=f"202612{day}") for day in (28, 29, 30)]
    for item in (old, parent, live):
        release = tmp_path / "releases" / item["release"]
        for folder in ("snapshot", "graphs", "venv"):
            (release / folder).mkdir(parents=True)
            (release / folder / "data").write_bytes(b"fixture")
    q.save(home / "retention.json", {"protected": [parent, old]})
    monkeypatch.setattr(retention, "bindings", lambda: [live, parent])
    monkeypatch.setattr(retention, "live_check", lambda pair: None)
    monkeypatch.setattr(retention, "mounted", set)

    def verify(path, base):
        assert base == old and (path / "snapshot/data").is_file()
        assert (path / "graphs/data").is_file()

    monkeypatch.setattr(candidate, "verify", verify)
    return tmp_path / "releases" / old["release"], home / "retention.json"


def test_cleanup_resumes_only_verified_objects_after_interruption(rollout, monkeypatch):
    old, journal = rollout
    original = retention.shutil.rmtree

    def interrupt(path):
        if path.name == "graphs":
            (path / "data").unlink()
            raise OSError("interrupted")
        original(path)

    interrupt.avoids_symlink_attacks = True
    retention.cleanup()
    assert "pending" not in q.read(journal)
    with monkeypatch.context() as scoped:
        scoped.setattr(retention.shutil, "rmtree", interrupt)
        with pytest.raises(OSError, match="interrupted"):
            retention.cleanup(apply=True)
    assert not (old / "snapshot").exists() and (old / "graphs").exists()
    assert "pending" in q.read(journal)
    (old / "graphs").rename(old / "original")
    (old / "graphs").mkdir()
    with pytest.raises(ValueError, match="replaced"):
        retention.cleanup(apply=True)
    (old / "graphs").rmdir()
    (old / "original").rename(old / "graphs")
    retention.cleanup(apply=True)
    assert not (old / "graphs").exists() and (old / "venv/data").is_file()
    assert "pending" not in q.read(journal)
    assert [x["release"] for x in q.read(journal)["protected"]] == ["20261230", "20261229"]
    retention.cleanup(apply=True)
    assert q.read(journal)["retired"] == 0
    for name in ("20261229", "20261230"):
        assert (old.parent / name / "snapshot/data").is_file()


def test_cleanup_detects_new_mount_before_any_delete(rollout, monkeypatch):
    old, journal = rollout
    inventory = iter((set(), {old / "graphs"}))
    monkeypatch.setattr(retention, "mounted", lambda: next(inventory))
    with pytest.raises(ValueError, match="mounted"):
        retention.cleanup(apply=True)
    assert (old / "snapshot/data").is_file() and (old / "graphs/data").is_file()
    assert "pending" not in q.read(journal)


def test_cleanup_rejects_incomplete_archive_and_unlocked_state(rollout):
    old, journal = rollout
    archive = q.ROOT / "archive/active-20261228.tar.zst"
    archive.parent.mkdir()
    archive.write_bytes(b"missing receipt")
    with pytest.raises(ValueError, match="archive"):
        retention.cleanup(apply=True)
    archive.unlink()
    state = q.ROOT / "updater/state-20261230"
    state.mkdir(parents=True)
    q.save(state / "attempt.json", {"status": "running"})
    with pytest.raises(ValueError, match="lock"):
        retention.cleanup(apply=True)
    (state / "trial.lock").touch()
    with pytest.raises(ValueError, match="unknown latest"):
        retention.cleanup(apply=True)
    assert (old / "snapshot/data").is_file() and "pending" not in q.read(journal)
