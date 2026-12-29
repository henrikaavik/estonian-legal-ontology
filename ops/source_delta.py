"""Prepare review inputs for RIK file moves and new primary EU acts.

Both commands require the sealed release at /parent and the matching completed
trial at /trial (read-only). Only /job is writable. 'capture' queries the
official services. 'build' is offline, reading /evidence/capture.json.
This tool never creates ready.json, changes a running database or publishes.
"""

from __future__ import annotations

import argparse
from contextlib import closing
from datetime import date
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3

from estleg import build_source_index as builder
from estleg import court_replacements, curia_notices as notices
from estleg import generate_court_decisions as rk
from estleg import generate_eu_legislation as eu
from estleg import index_court_eu as rich
from estleg import trial_updater as t
from estleg.estleg_common import save_json
from ops.candidate import manifest
from ops.candidate_data import INDEX, require

MAX_NEW = 50
SOURCES = ("riigikohus", "eurlex")


def fetch_rows(keys):
    values = " ".join(f'"{key}"^^xsd:string' for key in sorted(keys))
    return eu.sparql_query_with_retry(f"""
PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
SELECT DISTINCT ?work ?kind ?celex ?title ?title_en ?date ?inforce ?eli ?author ?deadline WHERE {{
  VALUES ?celex {{ {values} }}
  ?work cdm:resource_legal_id_celex ?celex ; cdm:work_has_resource-type ?kind ;
        cdm:work_date_document ?date .
  ?exp cdm:expression_belongs_to_work ?work ;
       cdm:expression_uses_language <http://publications.europa.eu/resource/authority/language/EST> ;
       cdm:expression_title ?title .
  OPTIONAL {{
    ?en cdm:expression_belongs_to_work ?work ;
        cdm:expression_uses_language <http://publications.europa.eu/resource/authority/language/ENG> ;
        cdm:expression_title ?title_en .
  }}
  OPTIONAL {{ ?work cdm:resource_legal_in-force ?inforce }}
  OPTIONAL {{ ?work cdm:resource_legal_eli ?eli }}
  OPTIONAL {{ ?work cdm:work_created_by_agent ?author }}
  OPTIONAL {{ ?work cdm:directive_date_transposition ?deadline }}
}} ORDER BY ?celex ?title ?title_en ?author ?deadline LIMIT 5000""")


def new_acts(titles, rows):
    """Require the same Estonian title and an unambiguous work, type and date."""
    require(0 < len(titles) <= MAX_NEW and len(rows) < 5000, "Excessive EU delta")
    identity = {}
    for row in rows:
        key = row["celex"]["value"]
        match = notices.ACT.fullmatch(key)
        work = row["work"]["value"]
        kind = row["kind"]["value"]
        issued = row["date"]["value"]
        item = work, kind, issued, row.get("eli", {}).get("value")
        require(
            match
            and key in titles
            and eu.CELLAR_WORK.fullmatch(work)
            and kind
            in {notices.AUTHORITY + "resource-type/" + k for k in notices.ACT_TYPES[match[1]]}
            and date.fromisoformat(issued).isoformat() == issued
            and identity.setdefault(key, item) == item,
            "Ambiguous CELLAR act",
        )
    items = {}
    eu._merge_legislation_rows(items, rows)
    require(items.keys() == titles.keys(), "Incomplete act lookup")
    for key, item in items.items():
        require(item["title"] and item["title"] == titles[key], "Different Estonian title")
    return [items[key] for key in sorted(items)]


def inventory(db, report):
    """Only these two small classes of changes are eligible for this builder."""
    for source in SOURCES:
        record = report["sources"][source]
        observed, count, checksum = db.execute(
            "SELECT as_of,records,digest FROM inventory WHERE source=?", (source,)
        ).fetchone()
        require(
            record["status"] in ("fetched", "weekly_cache")
            and (observed, count, checksum)
            == (record["as_of"], record["records"], record["sha256"]),
            "Unverified observation",
        )
        delta = t.differences(db, source)
        require(not delta["missing"] and not delta["changed"], "Removal or edit needs review")
        if source == "riigikohus":
            require(not delta["added"], "New court document needs ingestion")
        else:
            keys = delta["added"]
            require(
                len(keys) <= MAX_NEW and all(notices.ACT.fullmatch(k) for k in keys),
                "Unsupported EU additions",
            )
    return {
        k: db.execute(
            "SELECT label FROM records WHERE source='eurlex' AND identifier=?", (k,)
        ).fetchone()[0]
        for k in keys
    }


def capture(db, root, titles, trial_hash):
    proofs = court_replacements.verify(db, root)
    require(proofs == moves(db), "RIK confirmation disagrees with trial")
    rows = fetch_rows(titles) if titles else []
    subjects = {}
    if titles:
        items = new_acts(titles, rows)
        stats = eu.attach_official_eurovoc(items, subjects)
        require(
            not stats["failed_batches"]
            and not stats["invalid_concepts"]
            and subjects.keys() == titles.keys(),
            "Incomplete EuroVoc request",
        )
    return dict(trial=trial_hash, rows=rows, subjects=subjects, replacements=proofs)


def moves(db):
    return {
        key: json.loads(proof)
        for key, proof in db.execute(
            """SELECT identifier,json_extract(details,'$.replacement') FROM records
           WHERE source='riigikohus' AND json_type(details,'$.replacement')='object'"""
        )
    }


def replace_file(node, case, details, oid, proof):
    old = proof["previous"]
    require(
        old != oid
        and oid.isdecimal()
        and old.isdecimal()
        and node["@id"] == proof["graph_id"] == rk.rk_short_iri(case)
        and node["estleg:caseNumber"] == case
        and node["estleg:rikObjectId"] == old
        and node["estleg:rikosUrl"]["@value"] == rk.rikos_url_from_object_id(old, case)
        and details["url"] == rk.rikos_url_from_object_id(oid, case)
        and hashlib.sha256(node["estleg:legalText"].encode()).hexdigest() == proof["text_sha256"],
        "Decision identity mismatch",
    )
    node["estleg:rikObjectId"] = oid
    node["estleg:rikosUrl"]["@value"] = details["url"]


def refresh_courts(db, root, evidence, day):
    proofs = moves(db)
    require(proofs == evidence["replacements"], "Stale court evidence")
    folder = root / "riigikohus"
    for oid, proof in proofs.items():
        case, raw = db.execute(
            "SELECT label,details FROM main.records WHERE source='riigikohus' AND identifier=?",
            (oid,),
        ).fetchone()
        row = json.loads(raw)
        year = date.fromisoformat(row["date"]).year
        path = folder / f"riigikohus_{year}_peep.json"
        doc = builder._read(path)
        (node,) = [n for n in doc["@graph"] if n.get("@id") == proof["graph_id"]]
        replace_file(node, case, row, oid, proof)
        save_json(path, doc)
        previous = proof["previous"]
        label, raw = db.execute(
            "SELECT label,details FROM out.records WHERE source='riigikohus' AND identifier=?",
            (previous,),
        ).fetchone()
        old = json.loads(raw)
        require(
            label == case
            and old["canonical_object_id"] == previous
            and old["graph_id"] == node["@id"]
            and old["has_full_text"]
            and all(row[k] == old[k] for k in ("kind", "date")),
            "Wrong RIK graph holder",
        )
        old.update(canonical_object_id=oid, url=row["url"])
        db.execute(
            """UPDATE out.records SET identifier=?,details=?
            WHERE source='riigikohus' AND identifier=?""",
            (oid, json.dumps(old, sort_keys=True, ensure_ascii=False), previous),
        )
    if proofs:
        stamp(folder / "RIIGIKOHUS_INDEX.json", day)


def stamp(path, day, extra=0):
    info = builder._read(path)
    require(
        not info.get("partial") and not info.get("partial_years") and info["generated"] <= day,
        "Incomplete or newer graph",
    )
    info["generated"] = day
    if extra:
        info["total_acts"] += extra
    save_json(path, info)


def refresh_eu(db, root, titles, evidence, day):
    if not titles:
        return
    items = new_acts(titles, evidence["rows"])
    folder = root / "eurlex"
    links = root / "curia/curia_eu_evidence.json"
    if links.exists():
        require(
            not titles.keys() & builder._read(links)["by_act"].keys(),
            "New act has unresolved court links",
        )
    for kind, info in eu.EU_DOC_TYPES.items():
        additions = [i for i in items if builder._supplement_category(i["celex"]) == kind]
        if not additions:
            continue
        path = folder / f"eurlex_{kind}s_peep.json"
        doc = builder._read(path)
        graph = doc["@graph"]
        require(graph[0]["@id"] == eu.type_peep_header(info, 0)["@id"], "Unknown act header")
        for item in additions:
            key = item["celex"]
            item["eurovoc_ids"] = evidence["subjects"][key]
            node = eu.legislation_to_node(item, info["type_id"])
            require(node and node["@id"] == "estleg:EU_" + key, "Invalid act node")
            graph.append(node)
        graph[0] = eu.type_peep_header(info, len(graph) - 1)
        save_json(path, doc)
    stamp(folder / "EURLEX_INDEX.json", day, len(items))
    stats = eu.apply_estonia_relevance_lens(krr_dir=root)
    require(not stats["nodes_changed"], "Review transposition changes before staging")
    eu.rebuild_eurlex_combined_from_peeps(folder)
    # Index the newly generated graph, never the incoming sparse listing.
    with closing(sqlite3.connect(":memory:")) as fresh:
        fresh.executescript(builder.SCHEMA)
        for node in rich._nodes(root, "eurlex", day):
            if node.get("estleg:celexNumber") in titles:
                rich._add_eu(fresh, "eurlex", node)
        rows = fresh.execute("SELECT * FROM records").fetchall()
        require(len(rows) == len(titles), "Act graph count mismatch")
        db.executemany("INSERT INTO out.records VALUES (?,?,?,?,?,?)", rows)


def materialize(db, parent, target, report, titles, evidence):
    """Create new files in a private working copy. Never follow a live output path."""
    require(evidence["trial"] == report["index_sha256"], "Wrong trial evidence")
    require(not target.exists() and not target.is_symlink(), "Output exists")
    base = parent / "snapshot"
    shutil.copytree(
        base,
        target,
        ignore=lambda directory, names: ["SHA256SUMS"] if Path(directory) == base else [],
    )
    root = target / "krr_outputs"
    path = target / INDEX
    db.execute("ATTACH ? AS out", (str(path),))
    days = {s: report["sources"][s]["as_of"] for s in SOURCES}
    with db:
        refresh_courts(db, root, evidence, days["riigikohus"])
        refresh_eu(db, root, titles, evidence, days["eurlex"])
    db.execute("DETACH DATABASE out")
    with closing(sqlite3.connect(path)) as result, result:
        for name, changed in (("riigikohus", evidence["replacements"]), ("eurlex", titles)):
            if changed:
                result.execute("DELETE FROM inventory WHERE source=?", (name,))
                builder._mark(result, name, days[name], "graph_metadata")
        require(result.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "Corrupt output")
    catalogue = builder._read(target / "metadata.jsonld")
    from estleg.validate_all import DISTRIBUTION_COUNT_KEYS, jsonld_file_count

    counts = {
        "estleg:totalFiles": jsonld_file_count(root),
        "estleg:euLegislationCount": builder._read(root / "eurlex/EURLEX_INDEX.json")["total_acts"],
    }
    catalogue["estleg:statistics"].update(counts)
    for entry in catalogue["dcat:distribution"]:
        for attr, key in DISTRIBUTION_COUNT_KEYS.get(entry.get("dcterms:title"), {}).items():
            if key in counts:
                entry[attr] = counts[key]
    save_json(target / "metadata.jsonld", catalogue)


def run(mode, parent, trial, job):
    report = builder._read(trial / "report.json")
    config = builder._read(parent / "baseline.json")
    require(
        report["mode"] == "trial"
        and report["published"] is False
        and report["baseline"] == config
        and report["run_id"] == trial.name,
        "Unmatched baseline",
    )
    path = trial / "sources.sqlite3"
    require(t.sha(path) == report["index_sha256"], "Invalid trial digest")
    root = parent / "snapshot/krr_outputs"
    for name, sha in manifest(root.parent, config["snapshot"]).items():
        require(t.sha(root.parent / name) == sha, "Bad parent digest")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        t.attach(db, "live", parent / "snapshot" / INDEX)
        titles = inventory(db, report)
        if mode == "capture":
            require(not (job / "capture.json").exists(), "Evidence already captured")
            evidence = capture(db, root, titles, report["index_sha256"])
            save_json(job / "capture.json", evidence)
        else:
            evidence = builder._read(Path("/evidence/capture.json"))
            materialize(db, parent, job / "snapshot", report, titles, evidence)
        print(
            f"Verified {len(titles)} new EU acts and {len(evidence['replacements'])} court file moves"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["capture", "build"])
    parser.add_argument("trial", type=Path)
    args = parser.parse_args()
    run(args.mode, Path("/parent"), args.trial, Path("/job"))
