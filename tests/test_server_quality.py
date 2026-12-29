"""Exercise host-side reporting with synthetic metrics and no Docker access."""

import json
from pathlib import Path
import sqlite3

import pytest

from ops import quality as q


def test_metrics_are_bounded_and_do_not_contain_private_lines(tmp_path):
    log = tmp_path / "synthetic.log"
    log.write_text(
        "  ERROR: 8 internal estleg: object references do not resolve\n"
        "  ERROR: combined_ontology.jsonld: 9 stale extra IDs\n"
        "  ERROR: metadata.jsonld: estleg:totalFiles=11, expected 10\n"
        "ignored path /private/other\nFiles validated: 10\nErrors: 3\nWarnings: 1\n"
    )
    assert q.validation_metrics(log) == dict(
        unresolved=8, extra=9, catalogue=11, expected=10, files=10, errors=3, warnings=1
    )
    late = q.overdue(
        "  laws (budget 45d, estleg:kehtiv sample):\n"
        "    X: kehtiv=2020-01-01, 45d (private.json)\n"
        "    Y: kehtiv=2020-01-01, 46d (private.json)\n"
        "  kohtud (budget 120d): generated=2020-01-01, 130d\n"
    )
    assert late == [
        dict(name="Y", day="2020-01-01", age=46, limit=45),
        dict(name="kohtud", day="2020-01-01", age=130, limit=120),
    ]


def test_trial_is_not_a_published_release(tmp_path):
    assert q.trial_info(tmp_path, {})["status"] == "unavailable"
    start = "2026-01-01T04:15:00+02:00"
    attempt = {"started": start, "status": "failed", "error": "private"}
    (tmp_path / "attempt.json").write_text(json.dumps(attempt))
    row = dict(
        status="fallback",
        as_of="2025-12-30",
        records=2,
        error="awaiting_authorized_export",
        extraneous="private",
    )
    trial = dict(
        mode="trial",
        status="partial",
        published=False,
        baseline={"release": "A"},
        started=start,
        completed=start,
        records=20,
        sections=12,
        candidate_graph_gaps={},
        sources={k: row for k in q.SOURCES},
    )
    latest = tmp_path / "latest.json"
    latest.write_text(json.dumps(trial))
    assert q.trial_info(tmp_path, {"release": "B"})["status"] == "unmatched"
    out = q.trial_info(tmp_path, trial["baseline"])
    assert out["status"] == "partial" and out["attempt"]["status"] == "failed"
    assert out["sources"]["eis"]["waiting"] and "private" not in json.dumps(out)
    trial["sources"]["riigikohus"] = dict(row, changed=0, replaced=1, missing=0)
    latest.write_text(json.dumps(trial))
    court = q.trial_info(tmp_path, trial["baseline"])["sources"]["riigikohus"]
    assert court["changed"] == 1 and court["missing"] == 0
    for status, value, expected in (
        ("fetched", 1, 1),
        ("fetched", 20, None),
        ("fetched", "private", None),
        ("fallback", 1, None),
    ):
        trial["sources"]["oiguskantsler"] = dict(row, status=status, rotated=value)
        latest.write_text(json.dumps(trial))
        item = q.trial_info(tmp_path, trial["baseline"])["sources"]["oiguskantsler"]
        assert item.get("rotated") == expected
        assert "private" not in json.dumps(item)
    latest.write_text(json.dumps({**trial, "published": True}))
    assert not q.trial_info(tmp_path, trial["baseline"])["sources"]


def test_active_uses_sqlite_and_separate_graph_dates(tmp_path):
    krr = tmp_path / "snapshot/krr_outputs"
    (krr / ".cache").mkdir(parents=True)
    (krr / "INDEX.json").write_text('{"generated": "2026-01-01"}')
    db = sqlite3.connect(krr / ".cache/sources.sqlite3")
    db.executescript(
        "create table inventory(source,as_of,records); create table sections(id);"
        "insert into inventory values('laws','2026-01-02',10);"
    )
    db.close()
    (tmp_path / "graphs").mkdir()
    (tmp_path / "graphs/counts.json").write_text('{"A": 5, "B": 6}')
    status = q.active(tmp_path)
    assert status["sources"]["laws"] == dict(records=10, as_of="2026-01-02", graph="2026-01-01")
    assert status["records"] == 10 and status["quads"] == 11


def test_isolated_checks_and_mount_validation(monkeypatch, tmp_path):
    monkeypatch.setattr(q, "WORK", tmp_path)
    (tmp_path / "python-image").write_text("python:3.13-slim@sha256:" + "a" * 64)
    cmd = q.command(tmp_path, "json", ["scripts/validate_all.py"])
    assert cmd[cmd.index("--network") + 1] == "none"
    assert "--read-only" in cmd and "--cap-drop=ALL" in cmd
    assert all(value.endswith(",readonly") for value in cmd if value.startswith("type=bind"))
    assert not any(term in " ".join(cmd) for term in ("/grants", "/accounts", "docker.sock"))
    monkeypatch.setattr(
        q, "docker", lambda *args: json.dumps([{"Destination": "/app", "Source": str(tmp_path)}])
    )
    monkeypatch.setattr(q, "ROOT", Path(tmp_path))
    with pytest.raises(ValueError):
        q.mount("web", "/app", "admin/builds")


def test_sealed_sample_date_only_controls_the_offline_corpus_job(monkeypatch, tmp_path):
    monkeypatch.setattr(q, "WORK", tmp_path)
    (tmp_path / "python-image").write_text("python:3.13-slim@sha256:" + "a" * 64)
    inputs = tmp_path / "inputs"
    benchmark = inputs / "eval/benchmark/sample/manifest.json"
    similarity = inputs / "krr_outputs/similarity/kov_state_similarity_index.json"
    for path in (benchmark, similarity):
        path.parent.mkdir(parents=True)
    benchmark.write_text('{"evaluation_date":"2020-03-04"}')
    similarity.write_text('{"generated":"2020-03-04"}')
    monkeypatch.setattr(q, "check_inputs", lambda release: inputs)
    test_cmd = q.command(tmp_path, "invariants", ["-m", "pytest"])
    assert "ESTLEG_BUILD_EVALUATION_DATE=2020-03-04" in test_cmd
    assert "ESTLEG_CHECK_INPUTS=/inputs" in test_cmd
    assert test_cmd[test_cmd.index("--network") + 1] == "none"
    for task in ("freshness", "fidelity", "json", "build", "export"):
        assert "ESTLEG_BUILD_EVALUATION_DATE" not in " ".join(q.command(tmp_path, task, []))
    similarity.write_text('{"generated":"2020-03-05"}')
    with pytest.raises(ValueError, match="conflicting"):
        q.command(tmp_path, "invariants", [])


@pytest.mark.parametrize("value", ["not-a-day", "2020-02-31", "2020-02-02T00:00", "2999-12-31", None])
def test_bad_frozen_dates_fail_closed(monkeypatch, value):
    monkeypatch.setattr(q, "read", lambda path: {"evaluation_date": value, "generated": value})
    with pytest.raises(ValueError):
        q.reference_date(Path("/test"))
