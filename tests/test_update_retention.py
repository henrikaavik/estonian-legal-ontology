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
    extra = []
    missing = False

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
                    "evidence": [
                        "reviewed-reference",
                        *(links.METHODS[m] for m in flags if not missing),
                    ]
                    + extra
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
    extra = ["cellar-cites", "title-regex", "full-text"]
    assert asyncio.run(links.check_mcp(call)) == 84
    extra = []
    missing = True
    with pytest.raises(ValueError, match="MCP"):
        asyncio.run(links.check_mcp(call))
    missing = False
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
    citation = triple[0], ns.citesEULaw, triple[2]
    court.add(citation)
    assert links.check_graph(query) == 84
    required = next(court.triples((None, ns.mentionsEULawInTitle, None)))
    court.remove(required)
    with pytest.raises(ValueError, match="mentionsEULawInTitle"):
        links.check_graph(query)
    court.add(required)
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


def make_state(base, status="complete", count=2):
    state = retention.release_paths(base["release"])[3]
    state.mkdir(parents=True)
    (state / "trial.lock").touch()
    for i in range(1, count + 1):
        run = f"trial-202612{i + 20}T041500000000"
        folder = state / run
        folder.mkdir()
        (folder / "sources.sqlite3").write_bytes(b"fixture")
        report = dict(
            mode="trial",
            published=False,
            baseline=base,
            run_id=run,
            status="complete",
            started=f"2026-12-{i + 20}T04:15:00+02:00",
            completed=f"2026-12-{i + 20}T04:19:00+02:00",
            fallback=[],
            records=i,
            sections=2,
            candidate_graph_gaps={},
            sources={k: dict(status="fetched", as_of="2026-12-20") for k in q.SOURCES},
            index_sha256=q.digest(folder / "sources.sqlite3"),
        )
        q.save(folder / "report.json", report)
        q.save(state / "latest.json", report)
    q.save(
        state / "attempt.json",
        dict(status=status, run_id=run) if status == "complete" else dict(status=status),
    )
    return state


@pytest.mark.parametrize("role,status", [(0, "failed"), (1, "failed"), (1, "running")])
def test_abandoned_attempt_does_not_pin_old_trials(rollout, role, status):
    old, _ = rollout
    state = make_state(retention.bindings()[role], status)
    keep = q.read(state / "latest.json")
    retention.cleanup(apply=True)
    assert not (old / "graphs").exists()
    assert [p.name for p in state.glob("trial-*")] == [keep["run_id"]]
    assert q.read(state / "attempt.json")["status"] == status
    assert q.read(state / "latest.json") == keep


def test_cleanup_still_excludes_busy_updater(rollout):
    import fcntl

    old, _ = rollout
    state = make_state(retention.bindings()[1], "running")
    with (state / "trial.lock").open() as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        with pytest.raises(BlockingIOError):
            retention.cleanup(apply=True)
    assert (old / "graphs").exists()


def test_updater_unhealthy_after_failure_only(tmp_path, monkeypatch):
    base = dict(release="20261229", snapshot="abc")
    monkeypatch.setattr(q, "ROOT", tmp_path)
    live = tmp_path / "releases" / base["release"]
    app = tmp_path / "updater/builds/app"
    app.mkdir(parents=True)
    q.save(app / "baseline.json", base)
    state = make_state(base, "failed")
    mounts = {
        "/db": tmp_path / "tdb2" / live.name,
        "/state": state,
        "/app": app,
        "/graphs": live / "graphs",
        "/baseline": live / "snapshot",
    }
    monkeypatch.setattr(q, "mount", lambda container, target, parent: mounts[target])
    monkeypatch.setattr(q, "layout", lambda: live)
    monkeypatch.setattr(q, "instance", lambda role: role)
    monkeypatch.setattr(
        retention.switch, "mcp_binding", lambda: dict(name=live.name, snapshot="abc")
    )
    health = {"updater": "unhealthy"}

    def inspect(*args):
        return "true" if "Running" in args[-2] else health.get(args[-1], "healthy")

    monkeypatch.setattr(q, "docker", inspect)
    retention.live_check([base])
    health["fuseki"] = "unhealthy"
    with pytest.raises(ValueError, match="unhealthy"):
        retention.live_check([base])
    health.pop("fuseki")
    q.save(state / "attempt.json", dict(status="complete"))
    with pytest.raises(ValueError, match="unhealthy"):
        retention.live_check([base])


def ticket(child, parent):
    path = candidate.HOME / "tickets" / (child["release"] + ".json")
    path.parent.mkdir(exist_ok=True)
    q.save(
        path,
        dict(
            child=child["release"],
            parent={"name": parent["release"]},
            base=parent,
            child_baseline=child,
            split=False,
            detached=False,
        ),
    )
    return path


def test_verified_ticket_paths_across_rollbacks_and_skipped_cleanups(rollout):
    a, b, c, d, e = [dict(release=f"202612{day}") for day in range(25, 30)]
    ticket(c, b)
    ticket(d, c)
    assert retention.superseded([b, a], [c, b]) == [c]
    assert retention.superseded([d, b], [c, b]) == [c]
    assert retention.superseded([d, c], [b, a]) == [a, b]
    assert retention.superseded([e, d], [b, a]) == [a, b, c]
    ticket(c, dict(b, snapshot="changed"))
    with pytest.raises(ValueError):
        retention.superseded([d, c], [b, a])
    ticket(c, d)
    with pytest.raises(ValueError):
        retention.superseded([e, d], [b, a])


def test_resume_after_another_forward_deployment(rollout, monkeypatch):
    old, journal = rollout
    live, parent = retention.bindings()
    record = q.read(journal)
    stale = old / "graphs"
    record["pending"] = dict(
        pair=[live, parent],
        legacy=False,
        targets={str(stale.relative_to(q.ROOT)): retention.identity(stale)},
    )
    q.save(journal, record)
    (old / "snapshot/data").unlink()
    (old / "snapshot").rmdir()
    next_live = {"release": "20261231"}
    monkeypatch.setattr(retention, "bindings", lambda: [next_live, live])

    def verify(path, base):
        assert base == parent and (path / "snapshot/data").exists()

    monkeypatch.setattr(candidate, "verify", verify)
    retention.cleanup()
    assert stale.exists()
    retention.cleanup(apply=True)
    assert not stale.exists()
    assert not (old.parent / parent["release"] / "snapshot").exists()
    assert q.read(journal)["protected"] == [next_live, live] and "pending" not in q.read(journal)
    assert (old.parent / live["release"] / "snapshot/data").is_file()


def test_rollback_protects_the_pair_even_after_grandparent_was_pruned(rollout, monkeypatch):
    old, journal = rollout
    child, base = retention.bindings()
    live = old.parent / base["release"]
    last = old.parent / child["release"]
    q.save(last / "baseline.json", child)
    (q.ROOT / "tdb2" / last.name / "Data-0001").mkdir(parents=True)
    (q.ROOT / "updater" / ("state-" + last.name)).mkdir(parents=True)
    ticket(child, base)
    ancestor = dict(release=old.name, snapshot="missing")
    ticket(base, ancestor)
    snapshot = old / "snapshot"
    (snapshot / "data").unlink()
    q.save(
        journal,
        dict(
            protected=[base, ancestor],
            pending=dict(
                pair=[child, base],
                targets={str(snapshot.relative_to(q.ROOT)): retention.identity(snapshot)},
            ),
        ),
    )
    monkeypatch.setattr(retention.switch, "parent_ticket", lambda *a: dict(base=base))
    monkeypatch.setattr(retention.switch, "verify_parent", lambda tk: live)
    monkeypatch.setattr(candidate, "verify", lambda folder, baseline: None)
    monkeypatch.setattr(q, "check_inputs", lambda p: True)
    assert retention.rolled_back(live) == [base, child]
    snapshot.rmdir()
    for prior in ([child, base], [base, child]):
        q.save(journal, dict(protected=prior))
        assert retention.rolled_back(live) == [base, child]
        assert retention.superseded([base, child], prior) == []
    assert retention.superseded([child, base], [base, child]) == []
    monkeypatch.setattr(retention.switch, "parent_ticket", lambda *a: dict(base=child))
    with pytest.raises(ValueError, match="binding"):
        retention.rolled_back(live)


def test_pending_never_removes_reactivated_release(rollout):
    old, journal = rollout
    previous = q.read(journal)["protected"]
    pair = retention.bindings()
    ticket(*pair)
    path = old / "graphs"
    pending = dict(pair=pair, targets={str(path.relative_to(q.ROOT)): retention.identity(path)})
    assert retention.remaining(pending, previous, previous) == []
    assert path.is_dir()
    pending["targets"]["releases/20261230/venv"] = [0, 0]
    with pytest.raises(ValueError, match="unexpected cleanup target"):
        retention.remaining(pending, previous, previous)


def test_skipped_ticket_must_be_verified(rollout):
    a, b, c, d = [dict(release=f"202612{day}") for day in range(25, 29)]
    with pytest.raises(ValueError, match="missing transition ticket"):
        retention.superseded([d, c], [b, a])
    for key in ("split", "detached"):
        path = ticket(c, b)
        q.save(path, {**q.read(path), key: True})
        with pytest.raises(ValueError, match="verified rollback"):
            retention.superseded([d, c], [b, a])
    with pytest.raises(ValueError, match="changed rollback target"):
        retention.superseded([b, d], [b, a])


def test_failure_cannot_mask_bad_index(rollout):
    state = make_state(retention.bindings()[0], "failed")
    (state / q.read(state / "latest.json")["run_id"] / "sources.sqlite3").write_bytes(b"changed")
    with pytest.raises(ValueError, match="integrity"):
        retention.cleanup(apply=True)


def test_trial_history_survives_pruning_with_no_second_index(rollout, monkeypatch):
    from datetime import datetime
    from pathlib import Path

    base = retention.bindings()[0]
    state = make_state(base, count=1)
    original = Path.read_text

    def read(path, *args, **kwargs):
        return "fixture" if str(path) == "/app/REVISION" else original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read)
    monkeypatch.setattr(
        trial_updater.shutil, "disk_usage", lambda _: type("Space", (), {"free": 16 * 1024**3})()
    )
    monkeypatch.setattr(trial_updater, "verify_baseline", lambda *a: base)

    def build(root, prior, work, *args):
        (work / "sources.sqlite3").write_bytes(b"fresh")
        return {k: dict(status="fetched", records=3, as_of="2026-12-24") for k in q.SOURCES}, 2

    monkeypatch.setattr(trial_updater, "build_index", build)
    monkeypatch.setattr(trial_updater, "compare_graphs", lambda *a: {})
    now = datetime(2026, 12, 24, 4, 15, tzinfo=q.TALLINN)
    trial_updater.perform(state, state, state, now)
    latest = q.read(state / "latest.json")
    assert set(latest["previous_summary"]) == {"completed", "fallback", "records"}
    q.save(
        state / "attempt.json",
        dict(status="complete", run_id=latest["run_id"], started=latest["started"]),
    )
    before = q.trial_info(state, base)["history"]
    assert len(before) == 2
    retention.cleanup(apply=True)
    assert len(list(state.glob("trial-*"))) == 1
    assert q.trial_info(state, base)["history"] == before


def test_rollback_cancels_pending_retirement_of_intact_parent(rollout, monkeypatch):
    old, journal = rollout
    child, live = retention.bindings()
    protected = q.read(journal)["protected"]
    parent = protected[1]
    snapshot = old / "snapshot"
    manifest = snapshot / "SHA256SUMS"
    manifest.write_text(q.digest(snapshot / "data") + "  data\n")
    parent["snapshot"] = q.digest(manifest)
    ticket(child, live)
    ticket(live, parent)
    monkeypatch.setattr(retention.switch, "parent_ticket", lambda *a: pytest.fail("intact parent"))
    for remaining in (True, False):
        record = dict(protected=protected)
        if remaining:
            record["pending"] = dict(
                pair=[child, live],
                targets={str(snapshot.relative_to(q.ROOT)): retention.identity(snapshot)},
            )
        else:
            # The interrupted batch has been closed but the replan has not yet run.
            record["protected"] = [child, live]
        q.save(journal, record)
        assert retention.rolled_back(old.parent / live["release"]) is None


def test_recover_after_real_low_disk_attempt(rollout, monkeypatch):
    old, _ = rollout
    state = make_state(retention.bindings()[0])
    keep = q.read(state / "latest.json")
    usage = trial_updater.shutil.disk_usage(state)._replace(free=14 * 1024**3)
    with monkeypatch.context() as patch:
        patch.setattr(trial_updater.shutil, "disk_usage", lambda path: usage)
        assert trial_updater.execute(state) is False
    assert q.read(state / "attempt.json")["error"] == "OSError"
    retention.cleanup(apply=True)
    assert not (old / "snapshot").exists()
    assert [p.name for p in state.glob("trial-*")] == [keep["run_id"]]


@pytest.mark.parametrize("first_run", [True, False])
def test_interrupted_between_trial_rename_and_pointer_update(rollout, first_run):
    # The scheduler can be stopped after promoting the report directory but
    # before saving latest.json. The only recognised extra run is that attempt.
    old, _ = rollout
    base = retention.bindings()[1]
    state = make_state(base, "running", count=1 if first_run else 3)
    runs = sorted(state.glob("trial-*"))
    report = q.read(runs[-1] / "report.json")
    q.save(state / "attempt.json", dict(started=report["started"], status="running"))
    if first_run:
        (state / "latest.json").unlink()
    else:
        q.save(state / "latest.json", q.read(runs[-2] / "report.json"))
    retention.cleanup(apply=True)
    assert not (old / "snapshot").exists()
    assert sorted(state.glob("trial-*")) == runs[-2:]
    assert set(retention.trial_paths(state, base, retired=True)) >= set(runs[-2:])
    q.save(state / "attempt.json", dict(status="running", started="2026-12-25T04:15:00+02:00"))
    with pytest.raises(ValueError):
        retention.trial_paths(state, base, retired=True)
