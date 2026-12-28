"""No-network, temporary database tests for the shadow updater."""

from contextlib import closing
from datetime import datetime
import gzip
import json
import sqlite3

import pytest

from estleg import trial_updater as trial
from estleg import build_source_index as builder


@pytest.fixture(autouse=True)
def synthetic_evidence(monkeypatch):
    # These synthetic rows have no external XML proof registry.
    monkeypatch.setattr(builder.proof, "load_evidence", lambda: {})


@pytest.fixture
def db(tmp_path):
    p = tmp_path / "deployed.db"
    with closing(sqlite3.connect(p)) as live, live:
        live.executescript(builder.SCHEMA)
        builder._record(
            live,
            "laws",
            "4",
            "Act",
            "A",
            global_id="5",
            xml_sha256="b" * 64,
            text_status="indexed",
            sections=1,
            excluded_sections=0,
        )
        live.execute("INSERT INTO sections VALUES ('5','1','§ 1','title','body','text')")
        builder._mark(live, "laws", "2026-10-10", "redactions")
        builder._record(live, "curia", "62026", "62026", "62026")
        builder._mark(live, "curia", "2026-10-10", "identifiers")
    with closing(sqlite3.connect(":memory:", uri=True)) as db:
        db.executescript(builder.SCHEMA)
        trial.attach(db, "live", p)
        trial.attach(db, "prior", p)
        yield db


def test_reuse_keeps_new_label_and_only_exact_revision(db, tmp_path):
    assert not trial.reuse_sections(db, "laws", "4", "6")
    assert not trial.reuse_sections(db, "riik", "4", "5")
    rows = [{"terviktekstID": 4, "globaalID": 5, "pealkiri": "Renamed"}]
    builder.save_json(tmp_path / "laws.json", rows)
    summary = trial.collect(db, "laws", tmp_path, "2026-12-27", tmp_path, staged=True)
    assert summary["reused"] == summary["sections"] == 1
    assert db.execute("SELECT label FROM records").fetchone() == ("Renamed",)
    assert db.execute("SELECT body FROM sections").fetchone() == ("body",)
    assert trial.differences(db, "laws")["changed"] == ["4"]
    with pytest.raises(sqlite3.OperationalError):
        db.execute("DELETE FROM live.records")


def test_failed_source_is_rolled_back_without_redating(db, tmp_path, monkeypatch):
    def fail(db, *args):
        builder._record(db, "laws", "4", "partial", "")
        raise ValueError("unavailable")

    monkeypatch.setattr(trial, "fetch_one", fail)
    result = trial.collect(db, "laws", tmp_path, "2026-12-27", tmp_path)
    assert result["status"] == "fallback"
    assert db.execute("SELECT label FROM records").fetchall() == [("Act",)]
    assert db.execute("SELECT as_of FROM inventory").fetchone() == ("2026-10-10",)
    assert db.execute("SELECT body FROM sections").fetchall() == [("body",)]
    assert not any(trial.differences(db, "laws").values())


def test_weekly_source_carries_its_own_date(db, tmp_path):
    assert trial.collect(db, "curia", tmp_path, "2026-10-12", tmp_path, weekly_due=False) == {
        "status": "weekly_cache"
    }
    assert db.execute("SELECT as_of FROM inventory").fetchone() == ("2026-10-10",)


def test_rt_input_replays_a_new_verified_xml(db, tmp_path, monkeypatch):
    builder.save_json(
        tmp_path / "laws.json", [{"terviktekstID": 4, "globaalID": 6, "pealkiri": "New"}]
    )

    def new(row, source, laws, cache, fetch, proofs):
        assert fetch and row["globaalID"] == 6
        return builder.ET.fromstring("<oigusakt/>"), "c" * 64

    monkeypatch.setattr(builder, "_xml", new)
    result = trial.collect(db, "laws", tmp_path, "2026-12-27", tmp_path, staged=True)
    assert result["status"] == "staged"
    assert result["no_sections"] == 1
    assert db.execute("SELECT count(*) FROM sections").fetchone() == (0,)
    assert db.execute("SELECT count(*) FROM live.sections").fetchone() == (1,)
    assert json.loads(db.execute("SELECT details FROM records").fetchone()[0])["global_id"] == "6"


@pytest.mark.parametrize("day", ["2026-03-29", "2026-10-25", "2026-12-28"])
def test_schedule_once_per_tallinn_day(day):
    def at(value):
        return datetime.fromisoformat(day + "T" + value).replace(tzinfo=trial.TALLINN)

    assert trial.due(at("10:00"), None)
    assert not trial.due(at("04:14"), at("01:00"))
    assert trial.due(at("04:15"), at("01:00"))
    assert not trial.due(at("23:00"), at("04:15"))


def test_manifest_and_space_guard(tmp_path, monkeypatch):
    monkeypatch.setattr(
        trial.shutil, "disk_usage", lambda _: type("Low", (), {"free": 14 * 1024**3})()
    )
    with pytest.raises(OSError, match="15 GiB"):
        trial.perform(tmp_path, None, None, datetime.now(trial.TALLINN))
    assert not list(tmp_path.iterdir())


def test_nquads_detects_conflicting_revisions_and_scopes_graph(tmp_path):
    path = tmp_path / "laws.nq.gz"
    with gzip.open(path, "wt") as stream:
        for predicate, value in (
            ("terviktekstId", "42"),
            ("globalId", "3"),
            ("globalId", "4"),
            ("contentHash", "aa"),
        ):
            stream.write(
                f'<x> <https://w3id.org/estleg/{predicate}> "{value}" <https://w3id.org/estleg/graph/laws> .\n'
            )
    assert trial.nq_revisions(path, "laws") == {"42": {("3", "aa"), ("4", "aa")}}
    assert not trial.nq_revisions(path, "regulations")


def test_weekly_truncation_retains_last_verified_ids(db, tmp_path):
    builder.save_json(tmp_path / "curia.json", ["62027"])
    result = trial.collect(db, "curia", tmp_path, "2026-12-27", tmp_path / "xml", staged=True)
    assert result["status"] == "fallback" and result["rejected_missing"] == 1
    assert builder._read(tmp_path / "curia-missing.json") == ["62026"]
    assert db.execute("SELECT identifier FROM records").fetchall() == [("62026",)]


def test_bootstrap_limited_to_first_day(tmp_path):
    folder = tmp_path / "bootstrap"
    folder.mkdir()
    raw = folder / "laws.json"
    raw.write_text("[]")
    builder.save_json(
        folder / "ready.json",
        {"as_of": "2026-12-27", "sources": ["laws"], "sha256": {"laws.json": trial.sha(raw)}},
    )
    today = trial.date(2026, 12, 27)
    assert trial.first_inputs(tmp_path, today) == {"laws": folder}
    assert trial.first_inputs(tmp_path, trial.date(2026, 12, 28)) == {}
    raw.write_text("[{}]")
    with pytest.raises(ValueError, match="bootstrap"):
        trial.first_inputs(tmp_path, today)


def test_failed_build_preserves_completed_report(tmp_path, monkeypatch):
    prior = {"run_id": "trial-20261227T110000000001"}
    builder.save_json(tmp_path / "latest.json", prior)

    def failed(*args):
        raise ValueError("bad baseline")

    monkeypatch.setattr(trial, "perform", failed)
    assert not trial.execute(tmp_path)
    assert trial.previous_run(tmp_path) == prior
    assert builder._read(tmp_path / "attempt.json")["status"] == "failed"


def test_read_only_container_uses_its_state_directory_for_sqlite(monkeypatch):
    import os
    import sys

    monkeypatch.setattr(sys, "argv", ["trial_updater", "run"])
    monkeypatch.setattr(os, "umask", lambda mask: None)
    monkeypatch.setenv("TMPDIR", "/tmp")
    monkeypatch.delenv("SQLITE_TMPDIR", raising=False)

    def run(state):
        assert str(state) == os.environ["SQLITE_TMPDIR"] == os.environ["TMPDIR"] == "/state"
        return True

    monkeypatch.setattr(trial, "execute", run)
    assert trial.main() == 0


def test_eurlex_graph_title_limit_does_not_create_spurious_changes(tmp_path):
    before = tmp_path / "graph.db"
    label = "A" * 500
    with closing(sqlite3.connect(before)) as live, live:
        live.executescript(builder.SCHEMA)
        for key in ("no_change", "edit", "short"):
            builder._record(live, "eurlex", key, "Short" if key == "short" else label, key)
        builder._mark(live, "eurlex", "2026-12-28", "graph_metadata")
    with closing(sqlite3.connect(":memory:", uri=True)) as db:
        db.executescript(builder.SCHEMA)
        trial.attach(db, "live", before)
        builder._record(db, "eurlex", "no_change", "\t\n" + label + " more", "x")
        builder._record(db, "eurlex", "edit", "B" + label, "y")
        builder._record(db, "eurlex", "short", "Short with addition", "z")
        assert trial.differences(db, "eurlex")["changed"] == ["edit", "short"]
