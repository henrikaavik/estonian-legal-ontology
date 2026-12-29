"""Build a shadow source index and compare it with the deployed EstLeg data.

There is deliberately no command to publish, restart services or write to a
live corpus. Only the trial state directory may be writable in the container.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from contextlib import closing
from datetime import date, datetime, time, timedelta
import fcntl
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import sqlite3
import sys
import tempfile
import time as clock
import traceback
from zoneinfo import ZoneInfo

from estleg import build_source_index as builder
from estleg import check_rt_release as checks
from estleg import cellar_inventory, court_replacements, curia_notices, eis_listings
from estleg.estleg_common import save_json
from estleg.eurlex_common import graph_act_title

TALLINN = ZoneInfo("Europe/Tallinn")
DAILY = time(4, 15)
WEEKLY = {"riigikohus", "eurlex", "curia"}
LISTS = {
    "resolutions": (builder.fetch_resolutions, builder.index_resolutions),
    "riigikogu": (builder.fetch_parliament, builder.index_parliament),
    "eis": (None, builder.index_eis),
    "oiguskantsler": (builder.fetch_opinions, builder.index_opinions),
    "riigikohus": (builder.fetch_court, builder.index_court),
    "eurlex": (builder.fetch_eurlex, builder.index_eurlex),
    "curia": (builder.fetch_curia, builder.index_curia),
}
SOURCES = (*builder.RT_KINDS, *LISTS)


def sha(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def attach(db, name, path):
    uri = path.resolve().as_uri() + "?mode=ro&immutable=1"
    db.execute(f"ATTACH DATABASE ? AS {name}", (uri,))
    if db.execute(f"PRAGMA {name}.user_version").fetchone() != (1,):
        raise ValueError(f"Unknown {name} database format")


def reuse_sections(db, source, tid, gid):
    """Reuse only an exact revision from the previous verified index."""
    old = db.execute(
        "SELECT details FROM prior.records WHERE source=? AND identifier=?", (source, tid)
    ).fetchone()
    if not old:
        return None
    d = json.loads(old[0])
    if d["global_id"] != gid or d["text_status"] not in ("indexed", "no_sections"):
        return None
    if not re.fullmatch("[a-f0-9]{64}", d["xml_sha256"] or ""):
        raise ValueError(f"Unverified baseline XML for {source}/{tid}")
    copied = db.execute("INSERT INTO sections SELECT * FROM prior.sections WHERE gid=?", (gid,))
    if copied.rowcount != d["sections"]:
        raise ValueError(f"Incomplete baseline sections for {source}/{tid}")
    return d["xml_sha256"], d["text_status"], copied.rowcount, d["excluded_sections"]


def carry_forward(db, source):
    """Copy the last intact source without advancing its observation date."""
    day, coverage, count, digest = db.execute(
        "SELECT as_of,coverage,records,digest FROM prior.inventory WHERE source=?", (source,)
    ).fetchone()
    if source == "curia":
        # Validate before projecting away legacy titles. Never copy party
        # names into the trial file, even temporarily in SQLite free pages.
        actual, checksum = builder._record_digest(db, source, prior=True)
        if (actual, checksum.hexdigest()) != (count, digest):
            raise ValueError("Corrupt previous curia inventory")
        db.execute("""INSERT INTO records
            SELECT source,identifier,identifier,alias,lower(identifier),details
            FROM prior.records WHERE source='curia'""")
        builder._mark(db, source, day, coverage)
        return
    db.execute("INSERT INTO records SELECT * FROM prior.records WHERE source=?", (source,))
    if source in builder.RT_KINDS:
        db.execute(
            """INSERT INTO sections SELECT s.* FROM prior.records r
            JOIN prior.sections s ON s.gid=json_extract(r.details,'$.global_id')
            WHERE r.source=?""",
            (source,),
        )
    builder._mark(db, source, day, coverage)
    if db.execute("SELECT records,digest FROM inventory WHERE source=?", (source,)).fetchone() != (
        count,
        digest,
    ):
        raise ValueError(f"Corrupt previous {source} inventory")


class EisExportRequired(ValueError):
    """The portal has no usable complete machine feed for this deployment."""


def complete_curia(db, folder):
    """Require independent primary-source evidence before restoring gaps."""
    previous = {
        i for (i,) in db.execute("SELECT identifier FROM prior.records WHERE source='curia'")
    }
    by_class = set(builder._read(folder / "curia.json"))
    by_type = curia_notices.discover_by_type()
    current = by_class | by_type
    missing = previous - current
    save_json(folder / "curia-by-class.json", sorted(by_class))
    save_json(folder / "curia-by-type.json", sorted(by_type))
    # Do not let either recovery path turn a truncated bulk response
    # into a fresh observation. The normal loss check records every gap.
    too_large = cellar_inventory.excessive_gap(previous, missing)
    confirmed = {} if too_large else cellar_inventory.confirm_gaps(missing)
    current.update(confirmed)
    missing = previous - current
    verified = curia_notices.reconcile(folder, missing) if missing and not too_large else {}
    save_json(folder / "curia.json", sorted(current | (missing & verified.keys())))
    return {
        "class_records": len(by_class),
        "additional_by_type": len(by_type - by_class),
        "confirmed_celex": len(confirmed),
        "sparql_missing": len(missing),
        "confirmed_by_notice": len(verified),
    }


def confirm_opinion_rotation(db, folder, total):
    """Prove that the displaced tail of the live sample is now on page two."""
    first = builder._read(folder / "opinions.json")
    old = {
        key: (label, json.loads(details))
        for key, label, details in db.execute(
            "SELECT identifier,label,details FROM live.records WHERE source='oiguskantsler'"
        )
    }
    missing = old.keys() - {row["opinion_id"] for row in first}
    if not missing:
        return []
    if len(first) != 20 or len(old) != 20 or len(missing) >= 20 or total <= 20:
        raise ValueError("Unconfirmed opinion loss")
    next_total, second = builder.fetch_opinion_page(1)
    # A changing listing or a duplicate across the boundary cannot prove rotation.
    if next_total != total or builder.fetch_opinion_page(0) != (total, first):
        raise ValueError("Chancellor listing changed between requests")
    rows = first + second
    dates = [row["date_iso"] for row in rows]
    if (
        len({row["opinion_id"] for row in rows}) != len(rows)
        or dates != sorted(dates, reverse=True)
        or {row["opinion_id"] for row in second[: len(missing)]} != missing
    ):
        raise ValueError("Inconsistent Chancellor listing boundary")
    for row in second[: len(missing)]:
        if old[row["opinion_id"]] != (row["title"], {"date": row["date_iso"], "url": row["url"]}):
            raise ValueError("Displaced opinion metadata changed")
    save_json(folder / "opinions-next.json", {"total": total, "rows": second})
    return sorted(missing)


def fetch_one(db, source, folder, day, cache, staged):
    if source in builder.RT_KINDS:
        path = folder / f"{source}.json"
        if not staged:
            save_json(path, builder.fetch_rt(source, day))
        return builder.index_rt(
            db, source, builder._read(path), day, cache, {}, fetch=True, reuse=reuse_sections
        )
    fetch, index = LISTS[source]
    extra = {}
    if source == "eis":
        # Never crawl the portal from the scheduled worker. A local
        # operator can supply a dated full inventory via the inbox.
        path = cache.parent.parent / "inbox" / "eis" / f"{day}.json"
        if not path.is_file():
            raise EisExportRequired()
        payload = eis_listings.import_snapshot(path, day)
        save_json(folder / "eis.json", payload)
        extra["input_sha256"] = sha(folder / "eis.json")
        extra["method"] = "verified_export"
    elif not staged:
        if source == "riigikohus":
            fetch(folder, day)
        elif source == "oiguskantsler":
            total = fetch(folder)
            extra["rotation"] = confirm_opinion_rotation(db, folder, total)
        else:
            fetch(folder)
        if source == "eurlex":
            prior = db.execute("SELECT identifier FROM prior.records WHERE source=?", (source,))
            extra["confirmed_celex"] = builder.supplement_cellar(folder, source, {r[0] for r in prior})
            extra["reference_only"] = len(builder._reference_titles(folder))
            notices = folder / "eurlex-notices.json"
            if notices.exists():
                extra["confirmed_by_notice"] = len(builder._read(notices)["verified"])
        if source == "curia":
            extra.update(complete_curia(db, folder))
    index(db, folder, day)
    return extra


def collect(db, source, folder, day, cache, *, staged=False, weekly_due=True, root=None):
    if source in WEEKLY and not weekly_due:
        carry_forward(db, source)
        return {"status": "weekly_cache"}
    rejected = []
    db.execute("SAVEPOINT one_source")
    try:
        extra = fetch_one(db, source, folder, day, cache, staged)
        if source in WEEKLY or source == "eis":
            # Search backends sometimes return truncated lists with HTTP 200.
            rejected = builder.missing_identifiers(db, source)
            if source == "riigikohus" and root is not None and not staged:
                # Reconfirm against the sealed graph on every fresh sweep,
                # including when the preceding trial already saw the move.
                proofs = court_replacements.verify(db, root)
                if proofs:
                    accepted = {p["previous"] for p in proofs.values()}
                    rejected = sorted(set(rejected) - accepted)
                    for oid, proof in proofs.items():
                        db.execute(
                            """UPDATE records SET details=json_set(details,'$.replacement',json(?))
                            WHERE source='riigikohus' AND identifier=?""",
                            (json.dumps(proof, sort_keys=True), oid),
                        )
                    db.execute("DELETE FROM inventory WHERE source='riigikohus'")
                    builder._mark(db, source, day, "metadata")
            if rejected:
                raise ValueError("Identifier loss requires review")
    except (OSError, sqlite3.OperationalError) as exc:
        # Requests exceptions may subclass OSError. Let disk errors abort the run.
        if isinstance(exc, sqlite3.OperationalError) or exc.errno is not None:
            raise
        failure = exc
    except Exception as exc:
        failure = exc
    else:
        db.execute("RELEASE one_source")
        return {"status": "staged" if staged else "fetched", **extra}
    db.execute("ROLLBACK TO one_source")
    db.execute("RELEASE one_source")
    carry_forward(db, source)
    # No response bodies or server-generated URLs in public logs.
    code = getattr(getattr(failure, "response", None), "status_code", None)
    reason = f"HTTP {code}" if code else type(failure).__name__
    if isinstance(failure, EisExportRequired):
        reason = "awaiting_authorized_export"
    print(f"{source}: {reason}, retaining the last verified observation", flush=True)
    if rejected:
        save_json(cache.parent / f"{source}-missing.json", rejected)
        return {"status": "fallback", "error": "identifier_loss", "rejected_missing": len(rejected)}
    return {"status": "fallback", "error": reason}


def differences(db, source):
    """Compare by source identity, preserving removals as review candidates."""

    def rows(schema):
        # Compare fields that the upstream listing actually reports. The
        # published source index also includes graph links and full-text flags.
        projection = {
            "riigikohus": "json_array(label,json_extract(details,'$.date'),json_extract(details,'$.kind'))",
            "eurlex": "label",
            "curia": "identifier",
        }.get(source, "json_array(label,alias,details)")
        return dict(
            db.execute(
                f"SELECT identifier,{projection} FROM {schema}.records WHERE source=?",
                (source,),
            )
        )

    old, new = rows("live"), rows("main")
    if source == "eurlex":
        # Only the graph representation has a length limit. A comparison
        # between two complete title lists must still detect suffix edits.
        coverage = db.execute(
            "SELECT coverage FROM live.inventory WHERE source='eurlex'"
        ).fetchone()
        if coverage and coverage[0] == "graph_metadata":
            old = {key: title.strip() for key, title in old.items()}
            new = {key: graph_act_title(title).strip() for key, title in new.items()}
    added, missing = new.keys() - old.keys(), old.keys() - new.keys()
    extra = {}
    if source == "riigikohus":
        moves = dict(db.execute("""SELECT json_extract(details,'$.replacement.previous'),identifier
            FROM main.records WHERE source='riigikohus'
            AND json_type(details,'$.replacement') IS NOT NULL ORDER BY identifier"""))
        if moves:
            if not moves.keys() <= missing or not set(moves.values()) <= added:
                raise ValueError("RIK replacement no longer matches the baseline")
            extra["replaced"] = moves
            missing -= moves.keys()
            added -= set(moves.values())
    return {
        **extra,
        "added": sorted(added),
        "missing": sorted(missing),
        "changed": sorted(i for i in new.keys() & old.keys() if new[i] != old[i]),
    }


def build_index(root, prior, work, day, staged, previous, cache):
    target = work / "sources.sqlite3"
    inputs = work / "inputs"
    inputs.mkdir()
    report, changes = {}, {}
    with closing(sqlite3.connect(target.as_uri(), uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.executescript(builder.SCHEMA)
        attach(db, "live", root / ".cache/sources.sqlite3")
        attach(db, "prior", prior)
        with db:
            for source in SOURCES:
                print(f"Checking {source}", flush=True)
                old = previous.get("sources", {}).get(source)
                due = (
                    not old
                    or old["status"] == "fallback"
                    or (day - date.fromisoformat(old["as_of"])).days >= 7
                )
                if shutil.disk_usage(work).free < 12 * 1024**3:
                    raise OSError("Trial paused: less than 12 GiB free during build")
                folder = staged.get(source, inputs)
                item = collect(
                    db,
                    source,
                    folder,
                    day.isoformat(),
                    cache,
                    root=root,
                    staged=source in staged,
                    weekly_due=due,
                )
                if source == "curia":
                    # Apply the same guard to fresh, cached, and fallback observations.
                    # Retain the actual observation date and recompute its digest.
                    from estleg.reviewed_links import preserve_trial

                    item["reviewed_links"] = preserve_trial(db)
                    observed, coverage = db.execute(
                        "SELECT as_of,coverage FROM inventory WHERE source='curia'"
                    ).fetchone()
                    db.execute("DELETE FROM inventory WHERE source='curia'")
                    builder._mark(db, source, observed, coverage)
                stamp, count, digest = db.execute(
                    "SELECT as_of,records,digest FROM inventory WHERE source=?", (source,)
                ).fetchone()
                if not count or date.fromisoformat(stamp) > day:
                    raise ValueError(f"Unexpected {source} date or count")
                changes[source] = differences(db, source)
                rotated = item.pop("rotation", [])
                if rotated:
                    if source != "oiguskantsler" or changes[source]["missing"] != rotated:
                        raise ValueError("Unbound opinion rotation")
                    changes[source]["rotated"] = rotated
                    changes[source]["missing"] = []
                    item["page_two_sha256"] = sha(folder / "opinions-next.json")
                totals = {k: len(v) for k, v in changes[source].items()}
                report[source] = {
                    **item,
                    "as_of": stamp,
                    "records": count,
                    "sha256": digest,
                    **totals,
                }
                print(source, item["status"], count, totals, flush=True)
        if db.execute("PRAGMA main.integrity_check").fetchall() != [("ok",)]:
            raise ValueError("Invalid trial index")
        sections = db.execute("SELECT count(*) FROM sections").fetchone()[0]
    save_json(work / "changes.json", changes)
    return report, sections


def nq_revisions(path, graph):
    """Read only the three revision predicates of our canonical N-Quads export."""
    props = defaultdict(lambda: defaultdict(set))
    suffix = f" <https://w3id.org/estleg/graph/{graph}> .".encode()
    pattern = re.compile(
        rb'^<([^>]+)> <https://w3id.org/estleg/(globalId|terviktekstId|contentHash)> "([^"]+)"$'
    )
    with gzip.open(path, "rb") as stream:
        for line in stream:
            if (
                b"/globalId>" not in line
                and b"/terviktekstId>" not in line
                and b"/contentHash>" not in line
            ):
                continue
            text = line.rstrip()
            match = pattern.fullmatch(text.removesuffix(suffix))
            if match and text.endswith(suffix):
                subject, key, value = match.groups()
                props[subject][key].add(value.decode())
    found = defaultdict(set)
    for data in props.values():
        for tid in data[b"terviktekstId"]:
            for gid in data[b"globalId"] or {None}:
                for digest in (data[b"contentHash"] or {None}) if graph == "laws" else {None}:
                    found[tid].add((gid, digest))
    return found


def compare_graphs(root, graphs, work, sources):
    """Separate baseline drift from the changes a new release would need."""
    print("Comparing the candidate with JSON-LD and the Fuseki load files", flush=True)
    gaps = {}
    with (
        closing(sqlite3.connect((work / "sources.sqlite3").as_uri() + "?mode=ro", uri=True)) as db,
        closing(
            sqlite3.connect((root / ".cache/sources.sqlite3").as_uri() + "?mode=ro", uri=True)
        ) as live,
    ):
        for graph, names in (("laws", ("laws",)), ("regulations", ("riik", "kov"))):
            rdf = nq_revisions(graphs / f"{graph}.nq.gz", graph)
            for src in names:
                stamp = live.execute(
                    "SELECT as_of FROM inventory WHERE source=?", (src,)
                ).fetchone()[0]
                old = checks.expected_revisions(live, src, date.fromisoformat(stamp))
                expected = checks.expected_revisions(
                    db, src, date.fromisoformat(sources[src]["as_of"])
                )
                files = checks.file_revisions(root, src)
                for layer, actual in (("jsonld", files), ("nquads", rdf)):
                    bad = [i for i, rev in old.items() if actual.get(i) != {rev}]
                    if bad:
                        raise ValueError(
                            f"Baseline drift {src}/{layer}: {len(bad)} IDs, first {bad[:3]}"
                        )
                    gaps[f"{src}/{layer}"] = sorted(
                        i for i, rev in expected.items() if actual.get(i) != {rev}
                    )
    save_json(work / "graph-diff.json", gaps)
    return {k: len(v) for k, v in gaps.items()}


def verify_baseline(root, graphs):
    """Verify the manifests bound to this installation before reusing data."""
    expected = builder._read(Path("/app/baseline.json"))
    for folder, key in ((root.parent, "snapshot"), (graphs, "graphs")):
        manifest = folder / "SHA256SUMS"
        if sha(manifest) != expected[key]:
            raise ValueError(f"{key} manifest changed")
        files = {
            path: digest
            for digest, path in (line.split("  ", 1) for line in manifest.read_text().splitlines())
        }
        selected = (
            ["krr_outputs/.cache/sources.sqlite3"]
            if key == "snapshot"
            else [
                f"{graph}.nq.gz"
                for graph in (
                    "laws",
                    "regulations",
                    "drafts",
                    "riigikohus",
                    "eurlex",
                    "curia",
                    "enrichment-layers",
                )
            ]
        )
        for path in selected:
            if sha(folder / path) != files[path]:
                raise ValueError(f"Bad baseline digest for {path}")
    return expected


def first_inputs(state, day):
    """Use only the explicitly completed batches collected on installation day."""
    folder = state / "bootstrap"
    marker = folder / "ready.json"
    if not marker.exists():
        return {}
    meta = builder._read(marker)
    if meta["as_of"] != day.isoformat():
        return {}
    for name, digest in meta["sha256"].items():
        if Path(name).name != name or sha(folder / name) != digest:
            raise ValueError("Invalid bootstrap input")
    return {key: folder for key in meta["sources"] if key != "eis"}


def previous_run(state):
    latest = state / "latest.json"
    if latest.is_symlink():
        raise ValueError("Invalid trial pointer")
    if not latest.is_file():
        return {}
    result = builder._read(latest)
    if not re.fullmatch(r"trial-[0-9]{8}T[0-9]{12}", result["run_id"]):
        raise ValueError("Invalid trial ID")
    return result


def previous_index(state, previous, release):
    """A checksum alone cannot tell whether the observation belongs to this release."""
    folder = state / previous["run_id"]
    report, index = folder / "report.json", folder / "sources.sqlite3"
    if (
        previous.get("baseline") != release
        or previous.get("mode") != "trial"
        or previous.get("published") is not False
        or previous.get("status") not in ("complete", "partial")
        or folder.is_symlink()
        or report.is_symlink()
        or index.is_symlink()
        or builder._read(report) != previous
    ):
        raise ValueError("Previous trial does not match the active baseline")
    if sha(index) != previous["index_sha256"]:
        raise ValueError("Previous trial checksum mismatch")
    return index


def perform(state, root, graphs, start):
    day = start.date()
    run_id = start.strftime("trial-%Y%m%dT%H%M%S%f")
    if shutil.disk_usage(state).free < 15 * 1024**3:
        raise OSError("Trial paused: less than 15 GiB free")
    release = verify_baseline(root, graphs)
    previous = previous_run(state)
    prior = root / ".cache/sources.sqlite3"
    staged = {}
    if previous:
        prior = previous_index(state, previous, release)
    else:
        staged = first_inputs(state, day)

    with tempfile.TemporaryDirectory(dir=state, prefix=".building-") as tmp:
        work = Path(tmp)
        cache = work / "xml"
        cache.mkdir()
        sources, sections = build_index(root, prior, work, day, staged, previous, cache)
        gaps = compare_graphs(root, graphs, work, sources)
        fallback = [key for key, v in sources.items() if v["status"] == "fallback"]
        report = {
            "mode": "trial",
            "published": False,
            "run_id": run_id,
            "started": start.isoformat(),
            "completed": datetime.now(TALLINN).isoformat(),
            "code": Path("/app/REVISION").read_text().strip(),
            "baseline": release,
            "index_sha256": sha(work / "sources.sqlite3"),
            "status": "partial" if fallback else "complete",
            "fallback": fallback,
            "sources": sources,
            "sections": sections,
            "records": sum(item["records"] for item in sources.values()),
            "baseline_rt_parity": True,
            "candidate_graph_gaps": gaps,
        }
        if previous:
            # previous_index verified the same baseline, report and index.
            # Keep one small comparison even after retention drops its files.
            report["previous_summary"] = {
                "completed": previous["completed"],
                "fallback": len(previous["fallback"]),
                "records": previous["records"],
            }
        save_json(work / "report.json", report)
        # All files, including the SQLite journal, are closed before promotion
        # of this report inside /state. No serving path is modified.
        work.rename(state / run_id)
        save_json(state / "latest.json", report)
    # Only ops.retention has the candidate lock, deployment bindings and
    # mount inventory required to remove completed observations safely.
    return report


def due(now, last):
    if last is None:
        return True
    return now.time() >= DAILY and last < datetime.combine(now.date(), DAILY, TALLINN)


def execute(state):
    with (state / "trial.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        start = datetime.now(TALLINN)
        attempt = {"started": start.isoformat(), "status": "running"}
        save_json(state / "attempt.json", attempt)
        # Bound failed jobs even if a remote endpoint stops making progress.
        signal.alarm(3 * 3600)
        try:
            print(f"EstLeg trial {start.isoformat()} — publication disabled", flush=True)
            result = perform(state, Path("/baseline/krr_outputs"), Path("/graphs"), start)
            attempt.update(status=result["status"], run_id=result["run_id"])
            print(
                json.dumps(
                    {
                        key: result[key]
                        for key in (
                            "run_id",
                            "status",
                            "records",
                            "sections",
                            "fallback",
                            "baseline_rt_parity",
                            "candidate_graph_gaps",
                            "published",
                        )
                    }
                ),
                flush=True,
            )
            return True
        except Exception as exc:
            attempt.update(status="failed", error=type(exc).__name__)
            traceback.print_exc()
            return False
        finally:
            signal.alarm(0)
            save_json(state / "attempt.json", attempt)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("run", "serve", "health"))
    command = parser.parse_args().command
    state = Path("/state")
    # SQLite may spill a statement journal or a sort even with a writable
    # target DB. The container has no writable /tmp or working directory.
    os.environ["SQLITE_TMPDIR"] = os.environ["TMPDIR"] = str(state)
    os.umask(0o077)
    if command == "run":
        return 0 if execute(state) else 1
    if command == "health":
        attempt = builder._read(state / "attempt.json")
        age = datetime.now(TALLINN) - datetime.fromisoformat(attempt["started"])
        limit = timedelta(hours=3 if attempt["status"] == "running" else 28)
        return int(attempt["status"] == "failed" or not timedelta(0) <= age < limit)
    print("EstLeg trial scheduler active — 04:15 Europe/Tallinn, no publication", flush=True)
    previous = previous_run(state)
    if previous:
        print(
            "Last trial",
            previous["run_id"],
            previous["status"],
            "retained sources",
            previous["fallback"],
            "published",
            previous["published"],
            flush=True,
        )
    while True:
        marker = state / "attempt.json"
        last = (
            datetime.fromisoformat(builder._read(marker)["started"]) if marker.is_file() else None
        )
        if due(datetime.now(TALLINN), last):
            execute(state)
        clock.sleep(30)


if __name__ == "__main__":
    sys.exit(main())
