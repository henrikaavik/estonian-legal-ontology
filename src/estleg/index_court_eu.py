"""Publish validated court and EU graphs into an existing MCP source index.

Run with --inventory DIR (RIK rkYYYY.json files), --as-of YYYY-MM-DD and
optionally --krr-dir DIR. All other source inventories retain their own dates.
"""

from __future__ import annotations

import argparse
from contextlib import closing
from datetime import date, datetime
import json
from pathlib import Path
import sqlite3
import tempfile

from estleg import build_source_index as index
from estleg import generate_court_decisions as rk
from estleg.estleg_common import KRR_DIR
from estleg.generate_eu_legislation import _node_in_force


def _value(node, name):
    value = node.get("estleg:" + name)
    return value.get("@value") if isinstance(value, dict) else value


def _refs(node, name):
    value = node.get("estleg:" + name, [])
    return [ref["@id"] for ref in (value if isinstance(value, list) else [value])]


def _nodes(root, source, day):
    folder = root / source
    info = json.loads((folder / f"{source.upper()}_INDEX.json").read_bytes())
    if info["generated"] != day or info.get("partial"):
        raise ValueError(f"{source} graph is partial or dated differently")
    count = 0
    kind = {"eurlex": "EULegislation", "curia": "EUCourtDecision", "riigikohus": "CourtDecision"}
    for path in sorted(folder.glob("*_peep.json")):
        for node in json.loads(path.read_bytes())["@graph"]:
            if "estleg:" + kind[source] in node.get("@type", []):
                count += 1
                yield node
    if not count or count != info.get("total_acts", info.get("total_decisions")):
        raise ValueError(f"Incorrect {source} graph count")


def _add_eu(db, source, node):
    celex = _value(node, "celexNumber")
    label = node["dcterms:title"]
    if isinstance(label, list):
        label = next(t["@value"] for t in label if t.get("@language") == "et")
    elif isinstance(label, dict):
        label = label["@value"]
    details = dict(
        graph_id=node["@id"], date=_value(node, "documentDate"), url=_value(node, "eurLexLink")
    )
    if source == "curia":
        alias = _value(node, "ecliIdentifier") or celex
        cases = _value(node, "euCaseNumber") or []
        details.update(
            category="curia",
            court=_refs(node, "euCourt")[0],
            kind=_refs(node, "euCourtDecisionType")[0],
            ecli=_value(node, "ecliIdentifier"),
            case_numbers=cases if isinstance(cases, list) else [cases],
            interprets_eu_law=_refs(node, "interpretsEULaw"),
        )
    else:
        alias = celex
        details.update(
            category=_refs(node, "euDocumentType")[0].split("_")[-1].lower(),
            in_force=_node_in_force(node),
            eli=_value(node, "eliIdentifier"),
            transposition_deadline=_value(node, "transpositionDeadline"),
        )
    index._record(db, source, celex, label, alias, **details)


def _add_rk(db, nodes, folder, day):
    # Duplicate search rows should resolve to the canonical graph document.
    by_key = {}
    for node in nodes:
        key = rk.court_decision_content_key_from_node(node)
        if key is None or key in by_key:
            raise ValueError("Missing or repeated Riigikohus document key")
        by_key[key] = node
    matched = set()
    for year in range(1993, date.fromisoformat(day).year + 1):
        for row in json.loads((folder / f"rk{year}.json").read_bytes()):
            oid = str(row["object_id"])
            issued = datetime.strptime(row["date"], "%d.%m.%Y").date()
            if issued.year != year or not oid.isdecimal():
                raise ValueError("Invalid RIK record")
            kind = rk.DECISION_TYPES.get(row["decision_type"])
            key = (
                row["case_nr"],
                issued.isoformat(),
                f"estleg:DecisionType_{kind[0]}" if kind else "",
            )
            node = by_key[key]
            if _value(node, "rikObjectId") == oid:
                matched.add(key)
            index._record(
                db,
                "riigikohus",
                oid,
                row["case_nr"],
                row["case_nr"],
                date=issued.isoformat(),
                kind=row["decision_type"],
                url=rk.rikos_url_from_object_id(oid, row["case_nr"]),
                graph_id=node["@id"],
                canonical_object_id=_value(node, "rikObjectId"),
                has_full_text=bool(_value(node, "legalText")),
                ecli=_value(node, "ecliIdentifier"),
                interprets_law=_refs(node, "interpretsLaw"),
            )
    if matched != by_key.keys():
        raise ValueError("Some graph documents lack a matching RIK source row")


def refresh(root: Path, folder: Path, day: str) -> None:
    target = root / ".cache" / "sources.sqlite3"
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        pending = Path(tmp) / "pending.db"
        with closing(sqlite3.connect(pending)) as db:
            with closing(sqlite3.connect(target.resolve().as_uri() + "?mode=ro", uri=True)) as src:
                src.backup(db)
            if db.execute("PRAGMA user_version").fetchone()[0] != 1:
                raise ValueError("Unsupported source index")
            with db:
                for source in ("riigikohus", "curia", "eurlex"):
                    db.execute("DELETE FROM records WHERE source=?", (source,))
                    db.execute("DELETE FROM inventory WHERE source=?", (source,))
                    nodes = _nodes(root, source, day)
                    if source == "riigikohus":
                        _add_rk(db, nodes, folder, day)
                    else:
                        for node in nodes:
                            _add_eu(db, source, node)
                    index._mark(db, source, day, "graph_metadata")
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("SQLite integrity check failed")
        pending.replace(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", required=True, type=Path)
    parser.add_argument("--as-of", required=True)
    parser.add_argument("--krr-dir", default=KRR_DIR, type=Path)
    args = parser.parse_args()
    refresh(args.krr_dir, args.inventory, args.as_of)
