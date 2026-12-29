"""Preflight an operator-supplied, authorized EIS export inside the trial worker.

Reads a bounded JSON document on stdin. The default is read-only validation.
Only --stage places a file in the inbox. There is no network or publication step.
"""

from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile

from estleg import build_source_index as builder
from estleg import eis_listings as eis
from estleg import trial_updater as trial


def preflight(folder, prior, day):
    path = folder / "eis.json"
    payload = eis.import_snapshot(path, day)
    with closing(sqlite3.connect(":memory:", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA temp_store=MEMORY")
        db.executescript(builder.SCHEMA)
        trial.attach(db, "prior", prior)
        observation = db.execute(
            "SELECT as_of,records,digest FROM prior.inventory WHERE source='eis'"
        ).fetchone()
        n, checksum = builder._record_digest(db, "eis", prior=True)
        if not observation or observation[0] > day or observation[1:] != (n, checksum.hexdigest()):
            raise ValueError("Invalid previous EIS inventory")
        builder.index_eis(db, folder, day)
        missing = builder.missing_identifiers(db, "eis")
        if missing:
            raise ValueError(f"Unconfirmed loss of {len(missing)} EIS entries")
        changed = db.execute(
            """SELECT COUNT(*) FROM main.records r JOIN prior.records p
            USING(source,identifier) WHERE r.source='eis'
            AND (r.label,r.alias,r.details)<>(p.label,p.alias,p.details)"""
        ).fetchone()[0]
    return dict(
        as_of=day,
        totals=payload["totals"],
        previous=observation[0],
        added=len(payload["rows"]) - n,
        changed=changed,
        sha256=trial.sha(path),
    )


def receive(stream, state, *, stage=False):
    """Keep the original bytes and never replace an existing observation."""
    with tempfile.TemporaryDirectory(dir=state, prefix=".eis-") as work:
        path = Path(work) / "eis.json"
        raw = stream.read(eis.MAX_BYTES + 1)
        if len(raw) > eis.MAX_BYTES:
            raise ValueError("EIS export exceeds the size limit")
        with path.open("xb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        path.chmod(0o600)
        # Read stdin before taking the scheduler lock. A blocked pipe cannot
        # delay the scheduled run. The same lock protects prior trial rotation.
        with (state / "trial.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            day = datetime.now(trial.TALLINN).date().isoformat()
            previous = trial.previous_run(state)
            if not previous:
                raise ValueError("Run the first trial before staging an export")
            folder = state / previous["run_id"]
            prior = folder / "sources.sqlite3"
            if (
                folder.is_symlink()
                or prior.is_symlink()
                or previous != builder._read(folder / "report.json")
                or trial.sha(prior) != previous["index_sha256"]
            ):
                raise ValueError("Invalid previous trial")
            report = preflight(path.parent, prior, day)
            if stage:
                dest = state / "inbox" / "eis"
                if dest.resolve() != dest or datetime.now(trial.TALLINN).date().isoformat() != day:
                    raise ValueError("Invalid EIS destination or date")
                dest.mkdir(parents=True, mode=0o700, exist_ok=True)
                target = dest / f"{day}.json"
                try:
                    os.link(path, target)
                except FileExistsError:
                    if (
                        target.is_symlink()
                        or not target.is_file()
                        or trial.sha(target) != report["sha256"]
                    ):
                        raise ValueError("Different or unsafe export already present") from None
            return dict(report, staged=stage)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", action="store_true", help="Atomically stage a validated export")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        result = receive(sys.stdin.buffer, Path("/state"), stage=args.stage)
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, AttributeError) as exc:
        # Never echo identifiers, document titles or malformed input to logs.
        parser.exit(1, f"Could not validate or stage EIS export ({type(exc).__name__})\n")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
