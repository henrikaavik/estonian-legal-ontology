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
from estleg.estleg_common import KRR_DIR, jsonld_id_values, jsonld_text, jsonld_texts
from estleg.eurlex_common import sanitize_celex
from estleg.generate_eu_legislation import CELLAR_WORK, _node_in_force, reference_url


def _value(node, name):
    return jsonld_text(node.get("estleg:" + name)) or None


def _refs(node, name):
    return jsonld_id_values(node.get("estleg:" + name))


def _nodes(root, source, day):
    folder = root / source
    info = json.loads((folder / f"{source.upper()}_INDEX.json").read_bytes())
    partial_type = any(
        entry.get("partial")
        for entry in info.get("by_type", {}).values()
        if isinstance(entry, dict)
    )
    observed = info.get("fetched", info.get("generated"))
    if (info.get("full_text") or {}).get("unverified_documents"):
        raise ValueError(f"{source} graph contains unverified document text")
    if observed != day or info.get("partial") or info.get("partial_years") or partial_type:
        raise ValueError(f"{source} graph is partial or dated differently")
    seen = set()
    kind = {"eurlex": "EULegislation", "curia": "EUCourtDecision", "riigikohus": "CourtDecision"}
    for path in sorted(folder.glob("*_peep.json")):
        for node in json.loads(path.read_bytes())["@graph"]:
            types = node.get("@type", [])
            if "estleg:" + kind[source] not in ([types] if isinstance(types, str) else types):
                continue
            graph_id = node.get("@id")
            if not graph_id or graph_id in seen:
                raise ValueError(f"Missing or duplicate {source} graph identity")
            seen.add(graph_id)
            yield node
    total_key = "total_acts" if source == "eurlex" else "total_decisions"
    if not seen or len(seen) != info[total_key]:
        raise ValueError(f"Incorrect {source} graph count")


def _add_eu(db, source, node):
    celex = _value(node, "celexNumber")
    prefix = "estleg:EUCJ_" if source == "curia" else "estleg:EU_"
    if not celex or node["@id"] != prefix + sanitize_celex(celex):
        raise ValueError(f"{source} graph identity does not match CELEX")
    titles = jsonld_texts(node.get("dcterms:title"), prefer_language="et")
    label = min((title.strip() for title in titles if title.strip()), default="")
    details = dict(
        graph_id=node["@id"], date=_value(node, "documentDate"), url=_value(node, "eurLexLink")
    )
    if not label:
        # Only the explicit, CELLAR-linked English directive shape may lack
        # an Estonian title. Never accept arbitrary foreign-language nodes.
        title = node.get("dcterms:title")
        works = [
            iri for iri in jsonld_id_values(node.get("owl:sameAs")) if CELLAR_WORK.fullmatch(iri)
        ]
        if (
            source != "eurlex"
            or _refs(node, "euDocumentType") != ["estleg:EUDocType_Directive"]
            or len(works) != 1
            or not isinstance(title, dict)
            or title.get("@language") != "en"
            or title != node.get("rdfs:label")
            or not jsonld_text(title).strip()
            or details["url"] != reference_url(celex)
        ):
            raise ValueError(f"Missing Estonian title for {celex}")
        label = jsonld_text(title).strip()
        details.update(reference_only=True, title_language="en", cellar_uri=works[0])
    if source == "curia":
        alias = _value(node, "ecliIdentifier") or celex
        # Court titles can contain party names. Do not copy them into
        # either the label or the case-insensitive lookup column.
        label = celex
        details.update(
            category="curia",
            court=_refs(node, "euCourt")[0],
            kind=_refs(node, "euCourtDecisionType")[0],
            ecli=_value(node, "ecliIdentifier"),
            case_numbers=jsonld_texts(node.get("estleg:euCaseNumber")),
            interprets_eu_law=_refs(node, "interpretsEULaw"),
        )
        references = [
            iri for iri in jsonld_id_values(node.get("dcterms:references"))
            if iri.startswith("estleg:EU_")
        ]
        if references:
            details["references_eu_law"] = references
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
        oid = _value(node, "rikObjectId")
        if not oid or node["@id"] not in (
            rk.rk_short_iri(key[0]),
            rk.rk_collision_iri(key[0], oid),
        ):
            raise ValueError("Riigikohus graph identity does not match the document")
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
            if key not in by_key:
                raise ValueError(f"Unmatched RIK source row in {year}")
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
    snapshot_date = date.fromisoformat(day)
    if snapshot_date.isoformat() != day:
        raise ValueError("Expected an ISO date (YYYY-MM-DD)")
    marker = folder / "date"
    if marker.is_file() and marker.read_text().strip() != day:
        raise ValueError("RIK inventory date differs from the graph date")
    target = root / ".cache" / "sources.sqlite3"
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        pending = Path(tmp) / "pending.db"
        with closing(sqlite3.connect(pending, uri=True)) as db:
            with closing(sqlite3.connect(target.resolve().as_uri() + "?mode=ro", uri=True)) as src:
                src.backup(db)
            if db.execute("PRAGMA user_version").fetchone()[0] != 1:
                raise ValueError("Unsupported source index")
            # The prior database may have indexed CURIA party names.
            db.execute("PRAGMA secure_delete=ON")
            with db:
                for source in ("riigikohus", "curia", "eurlex"):
                    old = db.execute(
                        "SELECT as_of FROM inventory WHERE source=?", (source,)
                    ).fetchone()
                    if old and date.fromisoformat(old[0]) > snapshot_date:
                        raise ValueError(f"Existing {source} inventory is newer than {day}")
                    db.execute("DELETE FROM records WHERE source=?", (source,))
                    db.execute("DELETE FROM inventory WHERE source=?", (source,))
                    nodes = _nodes(root, source, day)
                    if source == "riigikohus":
                        _add_rk(db, nodes, folder, day)
                    else:
                        for node in nodes:
                            _add_eu(db, source, node)
                    index._mark(db, source, day, "graph_metadata")
                index.require_court_eu_identifiers(db, target)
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
