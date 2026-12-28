"""Verify retained court IDs against a complete public year and release inventory."""

import argparse
from contextlib import closing
from datetime import date
import hashlib
import json
from pathlib import Path
import sqlite3

from estleg import generate_court_decisions as courts


def year_inventory(krr: Path, year: int):
    uri = (krr / ".cache/sources.sqlite3").resolve().as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        day, count = db.execute(
            "SELECT as_of,records FROM inventory WHERE source='riigikohus'"
        ).fetchone()
        rows = {
            oid: json.loads(details)
            for oid, details in db.execute(
                "SELECT identifier,details FROM records WHERE source='riigikohus'"
            )
        }
    if count != len(rows) or not count:
        raise ValueError("Incomplete court inventory")
    year_rows = {oid: r for oid, r in rows.items() if r["date"].startswith(f"{year}-")}
    return day, rows, year_rows


def evidence(day, year_rows):
    payload = json.dumps(sorted(year_rows), separators=(",", ":")).encode()
    return dict(as_of=day, count=len(year_rows), identifiers=hashlib.sha256(payload).hexdigest())


def verify(krr, year, out):
    day, _, year_rows = year_inventory(krr, year)
    fetched = courts.fetch_year(year)
    ids = {row["object_id"] for row in fetched}
    if not ids or not all(ids) or len(ids) != len(fetched) or ids != set(year_rows):
        raise ValueError("Public year and release inventory differ")
    record = evidence(day, year_rows)
    record["checked"] = date.today().isoformat()
    (out / f"court-year-{year}.json").write_text(json.dumps(record), encoding="utf-8")
    print(f"Verified {len(ids)} unique court document IDs in {year}")


def reserved_holder(krr, reference, year, holder, twin, iri):
    """Missing short form is allowed only with separate, matching year evidence."""
    if not holder or holder == twin:
        return False
    proof = reference / f"court-year-{year}.json"
    if not proof.is_file():
        return False
    doc = json.loads(proof.read_bytes())
    day, rows, year_rows = year_inventory(krr, year)
    return (
        holder not in rows
        and year_rows.get(twin, {}).get("graph_id") == iri
        and date.fromisoformat(doc["checked"]) >= date.fromisoformat(day)
        and all(doc.get(k) == v for k, v in evidence(day, year_rows).items())
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("year", type=int)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    verify(Path("krr_outputs"), args.year, args.out)
