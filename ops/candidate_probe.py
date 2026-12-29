"""Run in the offline test namespace shared with a disposable Fuseki instance."""

import asyncio
from contextlib import closing
from datetime import date
import json
import os
from pathlib import Path
import sqlite3
import sys
from urllib.parse import urlencode
from urllib.request import urlopen


def require(ok, label):
    if not ok:
        raise ValueError(label)


def query(text):
    url = "http://127.0.0.1:3030/estleg/sparql?" + urlencode({"query": text, "output": "json"})
    with urlopen(url, timeout=150) as response:
        return json.load(response)["results"]["bindings"]


def graph_checks(db, counts):
    rows = query("SELECT DISTINCT ?g WHERE { GRAPH ?g { ?s ?p ?o } }")
    require(
        len(counts) == 7 and {r["g"]["value"] for r in rows} == counts.keys(), "wrong graph set"
    )
    result = {}
    for graph in sorted(counts):
        name = graph.rsplit("/", 1)[1]
        rows = query(f"SELECT (count(*) AS ?n) WHERE {{ GRAPH <{graph}> {{ ?s ?p ?o }} }}")
        n = int(rows[0]["n"]["value"])
        # Duplicate N-Quads may be deduplicated by Jena.
        require(0 < n <= counts[graph], "graph cardinality")
        result[name] = n
        if name not in ("riigikohus", "curia", "eurlex"):
            continue
        required = set()
        for (detail,) in db.execute("SELECT details FROM records WHERE source=?", (name,)):
            iri = json.loads(detail)["graph_id"]
            require(iri and iri.startswith("estleg:"), "missing graph link")
            required.add("https://w3id.org/estleg/" + iri[7:])
        rows = query(f"SELECT DISTINCT ?s WHERE {{ GRAPH <{graph}> {{ ?s a ?type }} }}")
        require(
            required and required.issubset({r["s"]["value"] for r in rows}), "unresolved " + name
        )
    return result


async def check_mcp(db):
    import reviewed_links
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    child = StdioServerParameters(
        command=sys.executable,
        args=["-B", "-m", "estleg_mcp.server"],
        env=dict(os.environ, ESTLEG_TRANSPORT="stdio"),
    )
    async with stdio_client(child) as channels, ClientSession(*channels) as client:
        await client.initialize()

        async def call(name, args):
            result = await client.call_tool(name, args)
            require(not result.isError, "MCP tool failure")
            obj = getattr(result, "structuredContent", None) or json.loads(result.content[0].text)
            require(
                obj["snapshot"]["corpus_ref"] == os.environ["ESTLEG_CORPUS_REF"],
                "wrong MCP release",
            )
            return obj

        status = await call("source_status", {})
        actual = {
            r["source"]: (r["as_of"], r["records"], r["digest"]) for r in status["source_index"]
        }
        expected = {
            s: (d, n, h)
            for s, d, n, h in db.execute("SELECT source,as_of,records,digest FROM inventory")
        }
        require(
            status["available"] and len(actual) == 10 and actual == expected, "wrong MCP inventory"
        )
        for source in ("laws", "riik", "kov"):
            tid, gid, body = db.execute(
                """
                SELECT r.identifier, s.gid, s.body FROM records r JOIN sections s
                ON json_extract(r.details,'$.global_id')=s.gid
                WHERE r.source=? AND s.number='1' AND length(s.body) BETWEEN 15 AND 1500
                ORDER BY r.identifier LIMIT 1""",
                (source,),
            ).fetchone()
            reply = await call(
                "get_rt_provision", {"tid": tid, "paragraph": "1", "full_text": True}
            )
            require(
                reply["found"] and reply["act"]["global_id"] == gid and reply["legal_text"] == body,
                "MCP provision mismatch",
            )
        reviewed_links.check_index(db)
        n = await reviewed_links.check_mcp(call, db)
        print(f"MCP reviewed links {n}", file=sys.stderr, flush=True)
        return len(actual)


def main():
    import check_rt_release as rt
    import reviewed_links

    root = Path("/corpus/krr_outputs")
    loc = (root / ".cache/sources.sqlite3").as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(loc, uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        sources = asyncio.run(check_mcp(db))
        print("MCP snapshot and provisions OK", file=sys.stderr, flush=True)
        counts = graph_checks(db, json.loads(Path("/graphs/counts.json").read_bytes()))
        n = reviewed_links.check_graph(query)
        print(f"Fuseki reviewed links {n}", file=sys.stderr, flush=True)
        print("Named graphs and identities OK", file=sys.stderr, flush=True)
        day = db.execute("SELECT as_of FROM inventory WHERE source='laws'").fetchone()[0]
        matched = rt.check(root, date.fromisoformat(day), "127.0.0.1")
        require(matched["ok"], "RT parity failed")
        print(
            json.dumps(
                {
                    "graphs": counts,
                    "sources": sources,
                    "reviewed_links": n,
                    "rt": matched,
                    "ref": os.environ["ESTLEG_CORPUS_REF"],
                }
            ),
            flush=True,
        )


if __name__ == "__main__":
    main()
