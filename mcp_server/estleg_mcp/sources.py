"""Read-only queries on the independent source snapshot. No live network calls."""

from __future__ import annotations

from contextlib import closing, contextmanager
from datetime import date
from functools import lru_cache
import json
from pathlib import Path
import re
import sqlite3
from typing import Any, Iterator

from . import data, i18n, provenance

_GRAPH_STAMPS = {
    "laws": ("INDEX.json", "generated"),
    "riik": ("regulations/riik/REGULATIONS_RIIK_INDEX.json", "kehtiv"),
    "kov": ("regulations/kov/REGULATIONS_KOV_INDEX.json", "kehtiv"),
    "eelnoud": ("eelnoud/EELNOUD_INDEX.json", "generated"),
    "riigikohus": ("riigikohus/RIIGIKOHUS_INDEX.json", "fetched"),
    "kohtud": ("kohtud/KOHTUD_INDEX.json", "generated"),
    "eurlex": ("eurlex/EURLEX_INDEX.json", "fetched"),
    "curia": ("curia/CURIA_INDEX.json", "fetched"),
}


def index_path() -> Path:
    return data.krr_dir() / ".cache" / "sources.sqlite3"


@contextmanager
def _open() -> Iterator[sqlite3.Connection]:
    # One connection per query. A build may replace the file atomically
    # between calls; never mix a row from one edition with another's date.
    with closing(sqlite3.connect(index_path().resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        if db.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise sqlite3.DatabaseError("Unsupported source index")
        db.row_factory = sqlite3.Row
        yield db


def _unavailable() -> dict[str, Any]:
    return {"available": False, "note": i18n.msg("source_index_unavailable")}


def _stamp(row: sqlite3.Row) -> dict[str, Any]:
    info = dict(row)
    day = date.fromisoformat(info["as_of"])
    info["age_days"] = (date.fromisoformat(provenance.evaluation_date()) - day).days
    return info


@lru_cache(maxsize=32)
def _graph_date(path: Path, field: str, mtime_ns: int) -> tuple[str, str | None]:
    doc = data._load_json(path)
    if isinstance(doc, dict):
        if field == "fetched" and "fetched" not in doc:
            field = "generated"
        if doc.get(field):
            return field, str(doc[field])[:10]
    return field, None


def status() -> dict[str, Any]:
    graph = {}
    for key, (name, field) in _GRAPH_STAMPS.items():
        path = data.krr_dir() / name
        try:
            field, stamp = _graph_date(path, field, path.stat().st_mtime_ns)
        except OSError:
            stamp = None
        graph[key] = {"field": field, "date": stamp}
    try:
        with _open() as db:
            rows = [_stamp(row) for row in db.execute("SELECT * FROM inventory ORDER BY source")]
            if not rows:
                return {**_unavailable(), "graph_indexes": graph}
            coverage = {}
            for source, state, count, sections, excluded in db.execute("""
                SELECT source, json_extract(details, '$.text_status'), count(*),
                       sum(json_extract(details, '$.sections')),
                       sum(json_extract(details, '$.excluded_sections'))
                FROM records WHERE source IN ('laws','riik','kov')
                GROUP BY 1, 2 ORDER BY 1, 2
            """):
                item = coverage.setdefault(
                    source, {"acts": {}, "sections": 0, "excluded_sections": 0}
                )
                item["acts"][state] = count
                item["sections"] += sections or 0
                item["excluded_sections"] += excluded or 0
            return {
                "available": True,
                "source_index": rows,
                "graph_indexes": graph,
                "rt_coverage": coverage,
                "note": i18n.msg("source_scope"),
            }
    except (sqlite3.Error, OSError, ValueError):
        return {**_unavailable(), "graph_indexes": graph}


def _result(row: sqlite3.Row) -> dict[str, Any]:
    details = json.loads(row["details"])
    for key in ("legal_text", "legalText", "estleg:legalText"):
        details.pop(key, None)
    return {**details, "identifier": row["identifier"], "label": row["label"]}


def law_abbreviations() -> dict[str, str]:
    """Official spelling by stable RT act ID, independent of the edition ID."""
    try:
        with _open() as db:
            rows = db.execute("SELECT identifier, details FROM records WHERE source='laws'")
            out = {}
            for tid, raw in rows:
                details = json.loads(raw)
                abbreviation = details.get("abbreviation") if isinstance(details, dict) else None
                if isinstance(abbreviation, str) and abbreviation.strip():
                    out[tid] = abbreviation.strip()
            return out
    except (sqlite3.Error, OSError, ValueError, TypeError):
        return {}


def compare_law(act: data.Node | None) -> dict[str, Any] | None:
    """Compare only stable group IDs. Titles and abbreviations can collide."""
    if not act:
        return None
    tid = data._text(act.get("estleg:terviktekstId"))
    gid = data._text(act.get("estleg:globalId"))
    if not tid or not gid:
        return None
    try:
        with _open() as db:
            row = db.execute(
                """
                SELECT as_of, details FROM records JOIN inventory USING(source)
                WHERE source='laws' AND identifier=?
            """,
                (tid,),
            ).fetchone()
            if not row:
                return None
            info = json.loads(row["details"])
            return {
                "tid": tid,
                "as_of": row["as_of"],
                "graph_global_id": gid,
                "source_global_id": info["global_id"],
                "same_redaction": gid == info["global_id"],
                "text_status": info["text_status"],
                "rt_url": info["rt_url"],
            }
    except (sqlite3.Error, OSError, ValueError, KeyError, TypeError):
        return None


@lru_cache(maxsize=2)
def _verified_laws(path: Path, mtime_ns: int) -> dict[tuple[str, str, str], dict]:
    records = data._load_json(path)
    if not isinstance(records, dict):
        return {}
    return {
        (r["terviktekstId"], r["globalId"], r["sha256"]): r
        for r in records.values()
        if isinstance(r, dict)
        and all(isinstance(r.get(k), str) for k in ("terviktekstId", "globalId", "sha256"))
    }


def current_section(
    act: dict[str, Any], paragraph: str, iso: str, graph_text: str
) -> dict[str, Any] | None:
    """Prefer a verified current edition over an open-ended history entry.

    Both IDs must match. Never extend the interval past the observation day.
    Graph-only installs can use the fetch manifest when the XML digest matches.
    """
    tid = data._text(act.get("estleg:terviktekstId"))
    gid = data._text(act.get("estleg:globalId"))
    if not tid or not gid:
        return None
    result = provision(tid, paragraph)
    stamp = result.get("inventory", {})
    record = result.get("act", {})
    if result.get("available"):
        if (
            stamp.get("source") != "laws"
            or record.get("global_id") != gid
            or record.get("text_status") != "indexed"
        ):
            return None
        observed = data.normalize_iso_date(stamp.get("as_of"))
        start = data.normalize_iso_date(record.get("valid_from"))
        end = record.get("valid_to")
        if end and not data.normalize_iso_date(end):
            return None
        text = result.get("legal_text")
        status = result.get("text_status", "missing")
    else:
        path = data.krr_dir() / "fetch_content_hashes.json"
        digest = data._text(act.get("estleg:contentHash"))
        if not digest:
            return None
        try:
            row = _verified_laws(path, path.stat().st_mtime_ns).get((tid, gid, digest))
        except (OSError, ValueError):
            return None
        if not row:
            return None
        observed = data.normalize_iso_date(row.get("kehtiv"))
        start = data.normalize_iso_date(row.get("kehtivuseAlgus"))
        end = None
        text = graph_text
        status = "text" if text else "no_text"
    if not start or not observed or not start <= iso <= observed or (end and iso > end):
        return None
    metadata = {
        "source_as_of": observed,
        "redaction_id": gid,
        "valid_from": start,
        "valid_to": end or None,
        "as_of": iso,
        "text_status": status,
        "redaction_rt_url": f"https://www.riigiteataja.ee/akt/{gid}",
    }
    if not text or status not in {"text", "html"}:
        return {**metadata, "note": i18n.msg("source_no_text")}
    return {**metadata, "legal_text": text, "currently_in_force": not end or observed <= end}


def search(source: str, query: str, limit: int) -> dict[str, Any]:
    key = data._nfc(query).strip().casefold()
    if not key or len(key) > 250 or not 1 <= limit <= 50:
        return {"note": i18n.msg("source_query")}
    try:
        with _open() as db:
            stamp = db.execute("SELECT * FROM inventory WHERE source=?", (source,)).fetchone()
            if not stamp:
                return _unavailable()
            # A complete CELEX reference has priority over mentions of the
            # same act in other titles. Use the composite primary key.
            # Suffixes such as (01)_EXT and sector 8 identifiers need
            # the same exact lookup when the alias holds an ECLI.
            if source in {"eurlex", "curia"}:
                exact = db.execute(
                    """SELECT identifier, CASE WHEN source='curia' THEN identifier ELSE label END AS label,
                              details FROM records WHERE source=? AND identifier=?""",
                    (source, data.normalize_celex(key) if source == "eurlex" else key.upper()),
                ).fetchone()
                if exact:
                    return {
                        "available": True,
                        "inventory": _stamp(stamp),
                        "results": [_result(exact)],
                        "truncated": False,
                    }
            # Older indexes used party names as the CURIA label and lookup.
            # Exclude both columns from search and output even before a rebuild.
            if source == "curia":
                query_sql = """
                    SELECT identifier, identifier AS label, details FROM records
                    WHERE source='curia' AND (alias=:key OR instr(identifier, :celex))
                    ORDER BY alias=:key DESC, length(identifier), identifier LIMIT :n
                """
            else:
                # instr treats SQL wildcard characters in a legal title literally.
                query_sql = """
                    SELECT identifier, label, details FROM records
                    WHERE source=:source AND (identifier=:id OR alias=:key OR instr(lookup,:key))
                    ORDER BY identifier=:id DESC, alias=:key DESC, lookup=:key DESC,
                             length(label), label, identifier LIMIT :n
                """
            rows = db.execute(
                query_sql,
                {
                    "source": source,
                    "id": query.strip(),
                    "key": key,
                    "celex": key.upper(),
                    "n": limit + 1,
                },
            ).fetchall()
            return {
                "available": True,
                "inventory": _stamp(stamp),
                "results": [_result(r) for r in rows[:limit]],
                "truncated": len(rows) > limit,
            }
    except (sqlite3.Error, OSError, ValueError):
        return _unavailable()


def provision(tid: str, paragraph: str) -> dict[str, Any]:
    # A query for § 1 lg 2 must never resolve to § 12.
    if (
        len(paragraph) > 64
        or not re.fullmatch(r"[0-9]{1,16}", tid)
        or not re.fullmatch(r"\s*§?\s*[0-9]+(?:[¹²³⁴⁵⁶⁷⁸⁹⁰]+|[-_^][0-9]+)?\.?\s*", paragraph)
    ):
        return {"note": i18n.msg("source_paragraph")}
    number = data._normalise_paragraph(paragraph)
    try:
        with _open() as db:
            rows = db.execute(
                """
                SELECT * FROM records WHERE source IN ('laws','riik','kov') AND identifier=?
            """,
                (tid,),
            ).fetchall()
            if len(rows) != 1:
                return {"note": i18n.msg("source_tid")}
            act = _result(rows[0])
            source = rows[0]["source"]
            stamp = db.execute("SELECT * FROM inventory WHERE source=?", (source,)).fetchone()
            if not stamp:
                return _unavailable()
            result = {"available": True, "inventory": _stamp(stamp), "act": act}
            section = db.execute(
                "SELECT * FROM sections WHERE gid=? AND number=?", (act["global_id"], number)
            ).fetchone()
            citation = act["rt_url"] + "#para" + number.replace("_", "b")
            # RT sometimes publishes one repeal marker for a whole range.
            # Never infer the contents of an individual provision from a range.
            if not section and number.isdecimal() and not act.get("excluded_sections"):
                matches = []
                for candidate in db.execute(
                    """SELECT * FROM sections WHERE gid=? AND instr(number, '_to_')
                       AND status IN ('repealed', 'omitted') AND body=''""",
                    (act["global_id"],),
                ):
                    limits = re.fullmatch(r"([0-9]+)_to_([0-9]+)", candidate["number"])
                    if limits and int(limits[1]) <= int(number) <= int(limits[2]):
                        matches.append(candidate)
                if len(matches) == 1:
                    section = matches[0]
                    citation = act["rt_url"]
            if not section:
                return {**result, "found": False, "note": i18n.msg("source_missing_section")}
            return {
                **result,
                "found": True,
                "paragraph": section["display"],
                "heading": section["heading"],
                "text_status": section["status"],
                "legal_text": section["body"],
                "rt_url": citation,
            }
    except (sqlite3.Error, OSError, ValueError):
        return _unavailable()
