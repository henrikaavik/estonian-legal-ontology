"""Check current RT revisions in the MCP corpus and a read-only Fuseki dataset.

Run inside the EstLeg network against an immutable candidate, for example
python -m estleg.check_rt_release --krr-dir /corpus/krr_outputs --as-of 2026-12-27

SQLite defines the expected active set. Extra historical IDs are allowed.
Compare the stored XML SHA-256 for laws only. This does not re-fetch sources,
prove full-text equivalence or check the freshness of non-RT graphs.
Keep this module stdlib-only so it also runs in the data checker container.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from contextlib import closing
from datetime import date
from http.client import HTTPConnection, HTTPException
import json
from pathlib import Path
import re
import sqlite3
import sys
from urllib.parse import urlencode

PEEPS = {
    "laws": "*_peep.json",
    "riik": "regulations/riik/*_peep.json",
    "kov": "regulations/kov/*/*_peep.json",
}
Revision = tuple[str, str | None]  # globalId, optional XML hash
Observed = dict[str, set[Revision]]


def expected_revisions(db: sqlite3.Connection, source: str, day: date) -> dict[str, Revision]:
    meta = db.execute(
        "SELECT as_of, records FROM inventory WHERE source=? AND coverage='redactions'",
        (source,),
    ).fetchone()
    if not meta or meta[0] != day.isoformat() or not meta[1]:
        raise ValueError(f"{source}: missing, empty or wrong inventory for {day}")
    expected = {}
    for tid, details in db.execute(
        "SELECT identifier, details FROM records WHERE source=?", (source,)
    ):
        row = json.loads(details)
        gid, digest = row["global_id"], row.get("xml_sha256")
        if (
            not tid.isdecimal()
            or not gid.isdecimal()
            or not re.fullmatch("[0-9a-f]{64}", digest or "")
        ):
            raise ValueError(f"{source}/{tid}: invalid identity or missing verified XML")
        expected[tid] = (gid, digest if source == "laws" else None)
    if len(expected) != meta[1]:
        raise ValueError(f"{source}: records differ from inventory count {meta[1]}")
    return expected


def file_revisions(root: Path, source: str) -> Observed:
    found = defaultdict(set)
    for path in root.glob(PEEPS[source]):
        for node in json.loads(path.read_bytes())["@graph"]:
            if "estleg:terviktekstId" in node:
                digest = node.get("estleg:contentHash") if source == "laws" else None
                found[node["estleg:terviktekstId"]].add((node.get("estleg:globalId"), digest))
    return found


def graph_revisions(host: str, graph: str) -> Observed:
    # Keep missing values visible so conflicting duplicate acts cannot pass.
    digest = "OPTIONAL { ?act e:contentHash ?sha }" if graph == "laws" else ""
    query = f"""PREFIX e: <https://w3id.org/estleg/>
        SELECT DISTINCT ?tid ?gid ?sha WHERE {{
          GRAPH <https://w3id.org/estleg/graph/{graph}> {{
            ?act e:terviktekstId ?tid .
            OPTIONAL {{ ?act e:globalId ?gid }}
            {digest}
          }}
        }}"""
    with closing(HTTPConnection(host, port=3030, timeout=60)) as conn:
        conn.request(
            "GET",
            "/estleg/sparql?" + urlencode({"query": query}),
            headers={"Accept": "application/sparql-results+json"},
        )
        with conn.getresponse() as response:
            if response.status != 200:
                raise ValueError(f"Fuseki {graph}: HTTP {response.status}")
            rows = json.load(response)["results"]["bindings"]
    found = defaultdict(set)
    for row in rows:
        gid = row.get("gid", {}).get("value")
        sha = row.get("sha", {}).get("value") if graph == "laws" else None
        found[row["tid"]["value"]].add((gid, sha))
    return found


def check(root: Path, day: date, host: str) -> dict:
    uri = (root / ".cache/sources.sqlite3").resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        if db.execute("PRAGMA user_version").fetchone() != (1,):
            raise ValueError("Unsupported source index")
        inventories = {key: expected_revisions(db, key, day) for key in PEEPS}

    report = {"as_of": day.isoformat(), "ok": True, "sources": {}}
    for graph, sources in (("laws", ("laws",)), ("regulations", ("riik", "kov"))):
        rdf = graph_revisions(host, graph)
        for source in sources:
            expected = inventories[source]
            files = file_revisions(root, source)
            result = {"expected": len(expected)}
            for layer, actual in (("jsonld", files), ("fuseki", rdf)):
                bad = sorted(t for t, rev in expected.items() if actual.get(t) != {rev})
                result[layer] = {"mismatches": len(bad), "sample_tids": bad[:10]}
                if bad:
                    report["ok"] = False
            report["sources"][source] = result
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    parser.add_argument("--krr-dir", type=Path, required=True)
    parser.add_argument("--fuseki-host", default="estleg-fuseki")
    args = parser.parse_args()
    try:
        report = check(args.krr_dir, args.as_of, args.fuseki_host)
    except (OSError, sqlite3.Error, HTTPException, ValueError, KeyError, TypeError) as exc:
        print(f"RT release check failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
