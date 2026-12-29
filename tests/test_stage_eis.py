"""Private inbox checks use a synthetic previous trial, with no network access."""

from contextlib import closing
from datetime import datetime
import fcntl
import io
import json
import sqlite3

import pytest

from estleg import build_source_index as builder
from estleg import eis_listings as eis
from estleg import stage_eis as stage
from estleg import trial_updater as trial


def stream(payload):
    return io.BytesIO(json.dumps(payload, ensure_ascii=False).encode())


@pytest.fixture
def inbox(tmp_path):
    day = datetime.now(trial.TALLINN).date().isoformat()
    rows = [
        dict(
            code="EX/00-0001",
            title="Näidis",
            phase=p,
            stage="Esitatud",
            kind="",
            date="2000-01-01",
            deadline=None,
        )
        for p in eis.PHASES
    ]
    rows.append(rows[1].copy())
    payload = dict(
        as_of=day,
        source=eis.EIS_HOME,
        totals=dict(publicConsult=1, review=2, submission=1),
        rows=rows,
    )
    folder = tmp_path / "trial-20000101T041500000000"
    folder.mkdir()
    path = folder / "sources.sqlite3"
    builder.save_json(folder / "eis.json", payload)
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript(builder.SCHEMA)
        builder.index_eis(db, folder, "2000-01-01")
    report = dict(run_id=folder.name, index_sha256=trial.sha(path))
    builder.save_json(folder / "report.json", report)
    builder.save_json(tmp_path / "latest.json", report)
    return payload, tmp_path / "inbox" / "eis" / f"{day}.json"


def test_stage_verifies_identifiers_and_counts_before_atomic_delivery(tmp_path, inbox):
    payload, target = inbox
    payload["rows"][0]["stage"] = "Lõpetatud"
    payload["rows"].append(dict(payload["rows"][0], code="EX/00-0002"))
    payload["totals"]["publicConsult"] += 1
    check = stage.receive(stream(payload), tmp_path)
    assert not check["staged"] and not target.exists()
    assert (check["added"], check["changed"], check["previous"]) == (1, 1, "2000-01-01")
    for _ in range(2):
        report = stage.receive(stream(payload), tmp_path, stage=True)
        assert report == dict(check, staged=True)
        assert trial.sha(target) == report["sha256"]
    assert target.stat().st_mode & 0o777 == 0o600
    payload["rows"][0]["title"] = "Changed"
    with pytest.raises(ValueError, match="already present"):
        stage.receive(stream(payload), tmp_path, stage=True)
    assert trial.sha(target) == report["sha256"]
    assert not list(tmp_path.glob(".eis-*"))


@pytest.mark.parametrize("reason", ["missing", "stale", "link", "checksum", "size", "lock"])
def test_failed_stage_never_creates_observation(tmp_path, inbox, monkeypatch, reason):
    payload, target = inbox
    with (tmp_path / "trial.lock").open("a") as lock:
        if reason == "missing":
            payload["rows"][1]["code"] = "EX/00-0002"
        if reason == "stale":
            payload["as_of"] = "2000-01-01"
        if reason == "link":
            (tmp_path / "other").mkdir()
            (tmp_path / "inbox").symlink_to(tmp_path / "other")
        if reason == "checksum":
            next(tmp_path.glob("trial-*/sources.sqlite3")).write_bytes(b"damaged")
        if reason == "size":
            monkeypatch.setattr(eis, "MAX_BYTES", 8)
        if reason == "lock":
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(BlockingIOError if reason == "lock" else ValueError):
            stage.receive(stream(payload), tmp_path, stage=True)
    assert not target.exists()
    assert not list(tmp_path.glob(".eis-*"))
