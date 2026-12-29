"""Materialise an incremental EstLeg snapshot from a sealed corpus and a trial.

Runs as an unprivileged user without network access. The production corpus
and trial database are read-only. Only a new output directory is writable.
"""

from __future__ import annotations

from contextlib import closing
from datetime import date
import json
from pathlib import Path
import sqlite3

from estleg import build_source_index as builder
from estleg.check_rt_release import expected_revisions
from estleg.eurlex_common import graph_act_title
from ops.quality import SOURCES, digest, read

RICH = ("riigikohus", "eurlex", "curia")
RT = tuple(builder.RT_KINDS)
INDEX = "krr_outputs/.cache/sources.sqlite3"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def rows(db, schema, source):
    return db.execute(
        f"SELECT identifier,label,alias,lookup,details FROM {schema}.records "
        "WHERE source=? ORDER BY identifier",
        (source,),
    )


def compare(source, old, new):
    """Preserve enriched identities. A source listing is never a graph replacement."""
    require(old[0] == new[0], f"{source}: changed identity set needs graph generation")
    before, after = json.loads(old[4]), json.loads(new[4])
    if source in RICH:
        require(before.get("graph_id"), f"{source}: missing published graph ID")
        if source == "riigikohus":
            require(
                old[1] == new[1] and all(before.get(k) == after.get(k) for k in ("date", "kind")),
                "riigikohus: changed decision needs graph generation",
            )
            if "replacement" in after:
                # The trial holds the new file ID. Only the reviewed graph
                # can supply its permanent IRI and enriched metadata.
                proof = after["replacement"]
                require(
                    before["graph_id"] == proof["graph_id"]
                    and before["canonical_object_id"] == new[0]
                    and before["has_full_text"] is True
                    and before["url"] == after["url"]
                    and proof["previous"] != new[0],
                    "riigikohus: replacement differs from verified identity",
                )
        if source == "eurlex" and old[1] != new[1]:
            # The graph clips first. The rich index then trims whitespace,
            # including a non-breaking space at the display boundary.
            rendered = graph_act_title(new[1])
            if len(rendered) == 500 and old[1] in (rendered, rendered.rstrip()):
                return "clipped_titles"
            return "title_review"
        return None
    if source in RT:
        end = after.pop("valid_to", None)
        prior = before.pop("valid_to", None)
        require(
            old[1:4] == new[1:4] and before == after,
            f"{source}: changed act needs graph generation",
        )
        return "validity" if end != prior else None
    require(old == new, f"{source}: changed listing needs graph generation")
    return None


def verify_identity(db, source):
    counts = {}
    for previous, incoming in zip(rows(db, "base", source), rows(db, "trial", source), strict=True):
        result = compare(source, previous, incoming)
        if result:
            counts[result] = counts.get(result, 0) + 1
    return counts


def verify_inventory(db, report):
    for schema in ("base", "trial"):
        require(
            db.execute(f"PRAGMA {schema}.user_version").fetchone() == (1,),
            "Wrong source index version",
        )
        require(
            db.execute(f"PRAGMA {schema}.integrity_check").fetchall() == [("ok",)],
            "Damaged input database",
        )
        for table in ("records", "inventory"):
            sources = {r[0] for r in db.execute(f"SELECT DISTINCT source FROM {schema}.{table}")}
            require(sources == set(SOURCES), "Incomplete source inventory")
        for source, n in db.execute(f"SELECT source,records FROM {schema}.inventory"):
            (count,) = db.execute(
                f"SELECT count(*) FROM {schema}.records WHERE source=?", (source,)
            ).fetchone()
            require(n == count and n > 0, "Invalid source count")
    for source, day, n, sha in db.execute(
        "SELECT source,as_of,records,digest FROM trial.inventory"
    ):
        row = report["sources"][source]
        require(
            (day, n, sha) == (row["as_of"], row["records"], row["sha256"]) and n > 0,
            f"{source}: report mismatch",
        )
        if source in RT:
            expected_revisions(db, source, date.fromisoformat(day))


def build(base, trial, out, report):
    require(digest(trial) == report["index_sha256"], "Trial database checksum mismatch")
    require(not out.exists(), "Destination already exists")
    audit = {}
    with closing(sqlite3.connect(out, uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA temp_store=MEMORY")
        db.executescript(builder.SCHEMA)
        for key, path in (("base", base), ("trial", trial)):
            db.execute(f"ATTACH ? AS {key}", (path.resolve().as_uri() + "?mode=ro&immutable=1",))
        with db:
            db.execute("INSERT INTO main.inventory SELECT * FROM trial.inventory")
            db.execute("INSERT INTO main.records SELECT * FROM trial.records")
            db.execute("INSERT INTO main.sections SELECT * FROM trial.sections")
            verify_inventory(db, report)
            require(
                db.execute("SELECT COUNT(*) FROM records").fetchone() == (report["records"],),
                "Unexpected record count",
            )
            require(
                db.execute("SELECT COUNT(*) FROM sections").fetchone() == (report["sections"],),
                "Unexpected paragraph count",
            )
            # No section can be replaced under an unchanged RT identifier and XML digest.
            for left, right in (("base", "trial"), ("trial", "base")):
                missing = db.execute(f"""SELECT 1 FROM {left}.sections s LEFT JOIN {right}.sections t
                    ON s.gid=t.gid AND s.number=t.number WHERE t.gid IS NULL
                    OR s.display<>t.display OR s.heading<>t.heading OR s.body<>t.body
                    OR s.status<>t.status LIMIT 1""").fetchone()
                require(not missing, "RT texts differ from approved corpus")
            for source in SOURCES:
                if source not in (*RICH, *RT, "eis"):
                    continue
                audit[source] = verify_identity(db, source)
                if source in RICH:
                    db.execute("DELETE FROM records WHERE source=?", (source,))
                    db.execute("DELETE FROM inventory WHERE source=?", (source,))
                    db.execute(
                        "INSERT INTO records SELECT * FROM base.records WHERE source=?", (source,)
                    )
                    db.execute(
                        "INSERT INTO inventory SELECT * FROM base.inventory WHERE source=?",
                        (source,),
                    )
            for source in SOURCES:
                day, coverage, n, sha = db.execute(
                    "SELECT as_of,coverage,records,digest FROM inventory WHERE source=?", (source,)
                ).fetchone()
                if source in RICH:
                    require(coverage == "graph_metadata", f"{source}: sparse metadata")
                    audit[source]["graph_records"] = n
                db.execute("DELETE FROM inventory WHERE source=?", (source,))
                builder._mark(db, source, day, coverage)
                require(
                    db.execute(
                        "SELECT records,digest FROM inventory WHERE source=?", (source,)
                    ).fetchone()
                    == (n, sha),
                    f"{source}: inventory digest mismatch",
                )
        require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "Integrity failure")
    return audit


def project_reviewed_links(db, evidence):
    from estleg.reviewed_links import check_index
    from ops.curia_projection import index_interpretations

    check_index(db)
    with db:
        added = index_interpretations(db, evidence)
        if added:
            day, coverage = db.execute(
                "SELECT as_of,coverage FROM inventory WHERE source='curia'"
            ).fetchone()
            db.execute("DELETE FROM inventory WHERE source='curia'")
            builder._mark(db, "curia", day, coverage)
        check_index(db)
    return added


if __name__ == "__main__":
    from estleg.reviewed_links import check_index
    from ops.curia_projection import load_evidence

    job = Path("/job")
    info = read(Path("/trial/report.json"))
    # The rich records below replace the sparse trial rows. Check both
    # independently so a broken trial cannot be hidden by that replacement.
    with closing(sqlite3.connect("file:/trial/sources.sqlite3?mode=ro&immutable=1", uri=True)) as db:
        check_index(db, trial=True)
    result = build(
        Path("/work") / INDEX, Path("/trial/sources.sqlite3"), job / "sources.sqlite3", info
    )
    evidence, _, _ = load_evidence(Path("/work/krr_outputs"))
    with closing(sqlite3.connect("file:/job/sources.sqlite3?mode=rw", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        result["curia"]["interpretations_added"] = project_reviewed_links(db, evidence)
    (job / "derivation.json").write_text(json.dumps(result, sort_keys=True))
    print("Candidate source inventory verified", flush=True)
