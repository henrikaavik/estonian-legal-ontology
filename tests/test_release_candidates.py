"""Exercise release qualification, isolation and operator-only recovery without live data."""

from contextlib import closing
from datetime import date
import json
from pathlib import Path
import sqlite3

import pytest

from estleg import build_source_index as builder
from ops import candidate as c, candidate_data as data, candidate_services as services
from ops import quality as q, release_switch as switch

DAY = "2024-01-02"
RUN = "trial-20240102T041500000000"
ID = "20240102-123456abcdef"
TIME = DAY + "T04:15:00+02:00"


def inventory(path, *, published=False, fail=None):
    with closing(sqlite3.connect(path)) as db:
        db.executescript(builder.SCHEMA)
        for i, name in enumerate(q.SOURCES, start=1):
            coverage = "listing"
            key = str(i)
            label = name
            details = {}
            if name in c.RT:
                coverage = "redactions"
                details = {"global_id": key, "xml_sha256": "a" * 64}
                if not published:
                    details["valid_to"] = "2024-12-31"
                db.execute(
                    "INSERT INTO sections VALUES (?,?,?,?,?,?)",
                    (key, "1", "1", "Title", "different" if fail == "text" else "Body", "in_force"),
                )
            elif name in data.RICH:
                if published:
                    coverage = "graph_metadata"
                    details = {"graph_id": "estleg:Doc_" + key}
                if name == "eurlex":
                    label = "A" * 500 if published else "  " + "A" * 501
                    if fail == "identity":
                        key = "other"
            elif name == "riigikogu" and not published:
                label = "Revised"
            db.execute(
                "INSERT INTO records VALUES (?,?,?,?,?,?)",
                (name, key, label, "", "", json.dumps(details)),
            )
            builder._mark(db, name, DAY, coverage)
        db.commit()
        return {
            s: dict(as_of=day, records=n, sha256=sha, status="fetched")
            for s, day, n, sha in db.execute("SELECT source,as_of,records,digest FROM inventory")
        }


def trial_at(root, fail=None):
    directory = root / RUN
    directory.mkdir()
    src = directory / "sources.sqlite3"
    rows = inventory(src, fail=fail)
    return dict(
        mode="trial",
        status="complete",
        published=False,
        run_id=RUN,
        started=TIME,
        completed=TIME,
        sources=rows,
        baseline={"release": "20240101"},
        records=10,
        sections=3,
        index_sha256=q.digest(src),
        baseline_rt_parity=True,
        fallback=[],
        candidate_graph_gaps={f"{s}/{layer}": 0 for s in c.RT for layer in ("jsonld", "nquads")},
    )


def persist(root, report):
    for p in ("attempt.json", "latest.json", RUN + "/report.json"):
        q.save(root / p, report)


def test_full_snapshot_has_real_metadata_and_reproducible_index(tmp_path):
    base = tmp_path / "live"
    inventory(base, published=True)
    before = q.digest(base)
    report = trial_at(tmp_path)
    src = tmp_path / RUN / "sources.sqlite3"
    dest = tmp_path / "output"
    audit = data.build(base, src, dest, report)
    assert audit["eurlex"] == {"graph_records": 1, "clipped_titles": 1}
    assert audit["riik"] == {"validity": 1}
    with closing(sqlite3.connect(dest)) as db:
        assert db.execute("select count(*) from inventory").fetchone()[0] == 10
        assert db.execute("select count(*) from sections").fetchone()[0] == 3
        assert (
            db.execute("select count(*) from records where details LIKE '%graph_id%'").fetchone()[0]
            == 3
        )
        assert (
            db.execute("select label from records where source='riigikogu'").fetchone()[0]
            == "Revised"
        )
    data.build(base, src, tmp_path / "repeat", report)
    assert q.digest(tmp_path / "repeat") == q.digest(dest)
    assert q.digest(base) == before and q.digest(src) == report["index_sha256"]
    with pytest.raises(ValueError, match="already exists"):
        data.build(base, src, base, report)


@pytest.mark.parametrize("fail", ["text", "identity", "hash", "sections", "inventory"])
def test_index_rejects_mixed_inputs(tmp_path, fail):
    base = tmp_path / "live"
    inventory(base, published=True)
    report = trial_at(tmp_path, fail=fail)
    if fail == "hash":
        report["index_sha256"] = "0" * 64
    elif fail == "sections":
        report["sections"] = 4
    elif fail == "inventory":
        report["sources"]["eis"]["records"] = 0
    with pytest.raises(ValueError):
        data.build(base, tmp_path / RUN / "sources.sqlite3", tmp_path / "out", report)


@pytest.mark.parametrize("separator", [" ", "\u00a0", "  "])
def test_title_review_uses_the_graph_then_the_index_display_rule(separator):
    prefix = "A" * (500 - len(separator))
    old = ("a", prefix, "", "", '{"graph_id":"estleg:Doc"}')
    new = ("a", prefix + separator + "more", "", "", "{}")
    assert data.compare("eurlex", old, new) == "clipped_titles"
    edited = ("a", "Z" + new[1][1:], "", "", "{}")
    assert data.compare("eurlex", old, edited) == "title_review"


def test_title_review_and_missing_graph_id():
    old = ("a", "title", "", "", '{"graph_id":"estleg:Doc"}')
    new = ("a", "title extended", "", "", "{}")
    assert data.compare("eurlex", old, new) == "title_review"
    with pytest.raises(ValueError, match="graph ID"):
        data.compare("curia", new, old)


def test_fallback_is_preserved_and_flagged(tmp_path):
    report = trial_at(tmp_path)
    report.update(fallback=["eis"], status="partial")
    report["sources"]["eis"].update(status="fallback", as_of="2024-01-01")
    persist(tmp_path, report)
    folder, actual, flags = c.check_trial(tmp_path, report["baseline"], date.fromisoformat(DAY))
    assert (
        folder.name == RUN and actual == report and set(flags) == {"partial_trial", "eis_fallback"}
    )


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "gaps",
        "expired",
        "future",
        "wrong_sha",
        "stale",
        "newer",
        "published",
        "fallback",
    ],
)
def test_only_current_bound_trial_can_build(tmp_path, case):
    report = trial_at(tmp_path)
    if case == "missing":
        del report["sources"]["curia"]
    elif case == "gaps":
        report["candidate_graph_gaps"]["laws/nquads"] = 1
    elif case == "expired":
        report["sources"]["curia"].update(status="weekly_cache", as_of="2023-12-26")
    elif case == "future":
        report["completed"] = "2100-01-01T04:15:00+02:00"
    elif case == "wrong_sha":
        report["index_sha256"] = "a" * 64
    elif case == "published":
        report["published"] = True
    elif case == "fallback":
        report["fallback"] = ["eis"]
    persist(tmp_path, report)
    if case == "newer":
        q.save(tmp_path / "attempt.json", dict(report, status="running"))
    today = date.fromisoformat("2024-01-03" if case == "stale" else DAY)
    with pytest.raises(ValueError):
        c.check_trial(tmp_path, report["baseline"], today)


def evidence():
    results = {k: dict(status="pass", started=TIME, completed=TIME) for k in c.jobs()}
    results["invariants"].update(passed=95)
    results["json"].update(files=3, errors=0, warnings=0, release_catalogue=4, embedded_catalogue=4)
    results["parity"].update(
        ref="new", rollback_ref="old", reviewed_links=84, rollback_reviewed_links=84
    )
    return results


def test_all_pass_means_review_only_and_does_not_override_blockers():
    report = dict(status="complete", fallback=[], completed=TIME)
    assert len(c.jobs()) == 18
    results = evidence()
    assert c.assess(report, results, [], {}) == []
    for field in ("reviewed_links", "rollback_reviewed_links"):
        del results["parity"][field]
        assert c.assess(report, results, [], {}) == ["checks_incomplete"]
        results["parity"][field] = 84
    report.update(status="partial", fallback=["eis"])
    results["freshness"]["changed_xml"] = ["PS"]
    results["invariants"]["skipped"] = 1
    results["json"].update(warnings=1, embedded_catalogue=5)
    results["parity"]["rollback_ref"] = "new"
    del results["combined"]
    assert set(c.assess(report, results, ["mcp_split"], {"eurlex": {"title_review": 1}})) == {
        "partial_trial",
        "mcp_split",
        "xml_review",
        "tests_incomplete",
        "json_review",
        "catalogue",
        "checks_incomplete",
        "eurlex_titles",
        "rollback_unverified",
    }


@pytest.mark.parametrize("value", ["2024-01-02T03:59:59+02:00", "2024-01-02", "invalid"])
def test_stale_check_does_not_count(value):
    results = evidence()
    results["fidelity"]["started"] = value
    assert "checks_incomplete" in c.assess(
        dict(status="complete", fallback=[], completed=TIME), results, [], {}
    )


def test_summary_redacts_and_detects_replaced_trial(tmp_path, monkeypatch):
    monkeypatch.setattr(q, "ROOT", tmp_path)
    (tmp_path / "candidates").mkdir()
    q.save(
        tmp_path / "candidates/status.json",
        dict(
            stage="held",
            updated=TIME,
            candidate=ID,
            base="20240101",
            trial=RUN,
            reasons=["eis_fallback", "mcp_split", "private log text"],
            secret="private",
        ),
    )
    release = Path("20240101")
    trial = dict(run_id=RUN, started=TIME, attempt=dict(started=TIME))
    info = q.candidate_info(release, trial)
    assert info["stage"] == "held" and info["reasons"] == ["eis_fallback", "mcp_split"]
    assert "private" not in json.dumps(info)
    trial["attempt"]["started"] = "other"
    assert q.candidate_info(release, trial)["stage"] == "stale"
    old = q.candidate_info(Path("20231231"), trial)
    assert old["stage"] == "stale" and "baseline_changed" in old["reasons"]


def test_manifest_and_container_isolation(tmp_path):
    entry = tmp_path / "source"
    entry.write_text("test")
    sums = tmp_path / "SHA256SUMS"
    sums.write_text(q.digest(entry) + "  source\n")
    sha = q.digest(sums)
    assert c.manifest(tmp_path, sha) == {"source": q.digest(entry)}
    (tmp_path / "foreign").symlink_to(entry)
    with pytest.raises(ValueError, match="unsafe_artifact"):
        c.manifest(tmp_path, sha)
    cmd = services.container("estleg-qualification-test-012345abcdef", "1g")
    assert "--read-only" in cmd and cmd[cmd.index("--network") + 1] == "none"
    assert "-p" not in cmd and "docker.sock" not in " ".join(cmd)
    with pytest.raises(ValueError):
        services.stop("estleg-fuseki-production")


def test_archive_tamper_and_traversal(tmp_path, monkeypatch):
    monkeypatch.setattr(c, "HOME", tmp_path)
    folder = tmp_path / "archives" / ID
    folder.mkdir(parents=True)
    blob = folder / "candidate.tar.zst"
    blob.write_bytes(b"synthetic")
    q.save(folder / "receipt.json", dict(version=1, name=ID, sha256=q.digest(blob), size=9))
    assert c.verified_archive(ID)[0] == blob
    with pytest.raises(ValueError, match="unsafe_restore_target"):
        c.restore(ID, tmp_path / "active" / ID)
    blob.write_bytes(b"corrupted")
    for name in (ID, "../" + ID):
        with pytest.raises(ValueError):
            c.verified_archive(name)


def compose(item):
    path = f"/srv/estleg/releases/{item['name']}"
    return {
        "platform": "\n".join(
            [
                path + "/snapshot:/corpus:ro",
                path + "/graphs:/graphs:ro",
                path + "/check-data.py:/check-data.py:ro",
                f"/srv/estleg/tdb2/{item['name']}:/db",
                path + "/snapshot:/corpus:ro",
                "ESTLEG_CORPUS_REF: " + item["ref"],
                "other: keep",
            ]
        ),
        "worker": "\n".join(
            [
                path + "/snapshot:/baseline:ro",
                path + "/graphs:/graphs:ro",
                f"/srv/estleg/updater/builds/{item['app']}:/app:ro",
                f"/srv/estleg/updater/state-{item['name']}:/state:rw",
            ]
        ),
    }


@pytest.mark.parametrize(
    "event", ["normal", "health_failure", "redacted", "extra_bind", "patch_timeout"]
)
def test_operator_rollback_rehearsal_and_recovery(event):
    old = dict(name="20240101", ref="snapshot-20240101-old", app="old")
    new = dict(name=ID, ref="snapshot-" + ID + "-new", app="new")
    ticket = dict(parent=old, stack="platform", updater="worker")
    docs = compose(new)
    changes = []
    verified = []
    if event == "redacted":
        docs["worker"] += "***"
    if event == "extra_bind":
        docs["platform"] += docs["platform"].splitlines()[0]

    def api(stack, action="", compose=None):
        if compose is not None:
            changes.append((stack, "update"))
            docs[stack] = compose
            if event == "patch_timeout" and changes.count(("worker", "update")) == 1:
                raise TimeoutError
        elif action:
            changes.append((stack, action))
        else:
            return docs[stack]

    def check(role):
        if event == "health_failure":
            raise ValueError("wrong database")
        verified.append(role)

    def perform():
        switch.transaction(ticket, new, api, lambda *a, **kw: None, check)

    if event == "normal":
        perform()
        assert docs == compose(old) and verified == ["stack", "updater"]
        assert changes == [
            ("worker", "/stop"),
            ("platform", "/stop"),
            ("worker", "update"),
            ("platform", "update"),
            ("platform", "/start"),
            ("worker", "/start"),
        ]
    else:
        with pytest.raises((ValueError, TimeoutError)):
            perform()
        if event in ("redacted", "extra_bind"):
            assert changes == []
        else:
            assert docs == compose(new)
            assert changes[-2:] == [("platform", "/start"), ("worker", "/start")]


def test_rollback_preflight_is_local_and_split_is_never_activated(tmp_path, monkeypatch):
    monkeypatch.setattr(switch, "HOME", tmp_path)
    (tmp_path / "tickets").mkdir()
    q.save(tmp_path / "tickets" / (ID + ".json"), dict(child=ID, split=True))
    monkeypatch.setattr(switch, "verify_parent", lambda _: Path("20240101"))
    monkeypatch.setattr(switch, "request", lambda *a, **kw: pytest.fail("unexpected request"))
    switch.rollback(ID, None)
    with pytest.raises(ValueError, match="mixed readers"):
        switch.rollback(ID, ID + ":20240101")


def test_all_graphs_are_rebuilt_from_reviewed_jsonld(tmp_path):
    import gzip
    from ops import candidate_graphs as graphs

    root = tmp_path / "corpus"
    out = tmp_path / "graphs"
    out.mkdir()
    locations = {
        "laws": "combined_ontology.jsonld",
        "riigikohus": "riigikohus/synthetic_peep.json",
        "regulations": "regulations/riik/synthetic_peep.json",
    }
    for slot in graphs.exporter.SLOTS:
        path = root / locations.get(slot.name, slot.sources[0])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "@context": {"ex": "https://example.test/"},
                    "@graph": [{"@id": "ex:" + slot.name, "ex:label": "Synthetic"}],
                }
            )
        )
    (root / "combined_ontology.nq").write_text("stale content")
    assert graphs.export(root, out) == {slot.graph_iri: 1 for slot in graphs.exporter.SLOTS}
    for slot in graphs.exporter.SLOTS:
        with gzip.open(out / (slot.name + ".nq.gz"), "rt") as stream:
            assert f"<{slot.graph_iri}>" in stream.read()
    (root / "curia/curia_combined.jsonld").unlink()
    second = tmp_path / "retry"
    second.mkdir()
    with pytest.raises(ValueError, match="curia"):
        graphs.export(root, second)


@pytest.mark.parametrize("source,key", [("riigikohus", "replaced"), ("eurlex", "added")])
def test_source_delta_requires_fresh_graphs(tmp_path, monkeypatch, source, key):
    monkeypatch.setattr(c, "HOME", tmp_path)
    report = trial_at(tmp_path)
    report["sources"][source][key] = 1
    with pytest.raises(ValueError, match="new_graphs_required"):
        c.reviewed_source(report)


def test_changes_need_reviewed_input_bound_to_trial(tmp_path, monkeypatch):
    monkeypatch.setattr(c, "HOME", tmp_path)
    report = trial_at(tmp_path)
    assert c.reviewed_source(report) is None
    report["candidate_graph_gaps"]["kov/nquads"] = 1
    with pytest.raises(ValueError, match="new_graphs_required"):
        c.reviewed_source(report)
    stage = tmp_path / "inbox" / report["index_sha256"]
    stage.mkdir(parents=True)
    q.save(stage / "ready.json", dict(baseline={"release": "wrong"}))
    with pytest.raises(ValueError, match="unbound_evidence"):
        c.reviewed_source(report)


@pytest.mark.parametrize("same", [True, False])
def test_loads_previous_graphs_separately_only_if_needed(tmp_path, monkeypatch, same):
    from contextlib import contextmanager

    monkeypatch.setattr(q, "WORK", tmp_path)
    from types import SimpleNamespace

    monkeypatch.setattr(services.shutil, "disk_usage", lambda _: SimpleNamespace(free=20 * c.GIB))
    old = tmp_path / "old"
    new = tmp_path / "new"
    imports = []
    probes = []
    for p in (old, new):
        (p / "graphs").mkdir(parents=True)
        (p / "graphs/SHA256SUMS").write_text("same" if same else p.name)

    def load(src, dest, log):
        imports.append(src.parent.name)
        assert not dest.exists()
        dest.mkdir()

    @contextmanager
    def server(db):
        assert db.is_dir()
        yield "isolated"

    def probe(path, ns, log):
        probes.append(path.name)
        return {"graphs": {"laws": 1}, "ref": path.name, "reviewed_links": 84}

    monkeypatch.setattr(services, "load", load)
    monkeypatch.setattr(services, "isolated_fuseki", server)
    monkeypatch.setattr(services, "probe", probe)
    result = services.qualify(new, old)
    assert probes == ["new", "old"] and imports == (["new"] if same else probes)
    assert result["rollback_ref"] == "old" and result["status"] == "pass"
    assert result["reviewed_links"] == result["rollback_reviewed_links"] == 84
    assert not list(tmp_path.glob("probe-*"))


def test_full_scan_timeout_is_private_and_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(q, "ROOT", tmp_path)
    source = tmp_path / "config/estleg.ttl"
    source.parent.mkdir()
    original = 'ja:context [ ja:cxtName "arq:queryTimeout" ; ja:cxtValue "20000" ] .'
    source.write_text(original)
    db = tmp_path / "scratch/db"
    db.mkdir(parents=True)
    probe = services.scan_config(db)
    assert probe.parent == db.parent
    assert probe.read_text() == original.replace("20000", "120000")
    assert source.read_text() == original
    source.write_text(original + original)
    with pytest.raises(ValueError, match="timeout"):
        services.scan_config(db)


def test_failed_build_preserves_diagnostics_and_live_tree(tmp_path, monkeypatch):
    monkeypatch.setattr(c, "HOME", tmp_path)
    monkeypatch.setattr(q, "docker", lambda *a: "")
    work = tmp_path / "runtime" / ID
    work.mkdir(parents=True)
    report = work / "reports"
    report.mkdir()
    (report / "log").write_text("private")
    active = tmp_path / "active"
    active.mkdir()
    (work / "source").symlink_to(active)
    monkeypatch.setattr(q, "WORK", work)
    c.failed_scratch()
    assert active.is_dir() and not work.exists()
    assert next((tmp_path / "failures").glob("*/reports/log")).read_text() == "private"
    monkeypatch.setattr(q, "WORK", active)
    c.failed_scratch()
    assert active.is_dir()


def test_daily_retry_verifies_existing_receipt_instead_of_rebuilding(tmp_path, monkeypatch):
    from datetime import datetime

    attempt = "trial-" + datetime.now(q.TALLINN).strftime("%Y%m%dT041500000000")
    monkeypatch.setattr(c, "HOME", tmp_path)
    monkeypatch.setattr(q, "instance", lambda _: "updater")
    monkeypatch.setattr(q, "mount", lambda *a: tmp_path)
    monkeypatch.setattr(q, "layout", lambda: Path("20240101"))
    monkeypatch.setattr(c, "start", lambda _: pytest.fail("unexpected rebuild"))
    q.save(
        tmp_path / "status.json", dict(stage="held", base="20240101", trial=attempt, candidate=ID)
    )
    q.save(tmp_path / "attempt.json", dict(run_id=attempt))
    (tmp_path / "tickets").mkdir()
    q.save(tmp_path / "tickets" / (ID + ".json"), dict(child_baseline="release"))
    monkeypatch.setattr(
        c, "verified_archive", lambda _: (None, {"decision": {"release": "release"}})
    )
    c.run_daily()
    q.save(tmp_path / "tickets" / (ID + ".json"), dict(child_baseline="different"))
    with pytest.raises(ValueError, match="incorrect_decision"):
        c.run_daily()


def test_previous_updater_bindings_are_left_intact():
    parent = dict(name="20240101", ref="snapshot-20240101-old", app="worker-old")
    child = dict(name=ID, ref="snapshot-" + ID + "-new", app="worker-old", updater_binding=parent)
    docs = dict(stack=compose(child)["platform"], updater=compose(parent)["worker"])
    updated = switch.mapping(dict(parent=parent), child, docs)
    assert updated["updater"] == docs["updater"]
    assert updated["stack"] == compose(parent)["platform"]
    with pytest.raises(ValueError):
        switch.mapping(
            dict(parent=parent), child, dict(docs, updater=docs["updater"] + "\n" + docs["updater"])
        )


def test_inference_cannot_fall_back_to_unexpanded_triples(tmp_path, monkeypatch):
    (tmp_path / "java-image").write_text("eclipse-temurin:21-jre@sha256:" + "a" * 64)
    monkeypatch.setattr(q, "WORK", tmp_path)
    cmd = q.jena_command("shacl-laws", tmp_path, inference=True)
    assert "riot --rdfs" in cmd[-1] and "test -s inferred.nt" in cmd[-1]
    command = q.jena_command("shacl-laws", tmp_path)
    assert "test -s inferred.nt" in command[-1] and "shacl validate" in command[-1]
    assert "--memory=5g" in cmd and "--memory=5g" in command
