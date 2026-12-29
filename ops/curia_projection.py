"""Preserve typed directive evidence when rebuilding CURIA from the release JSON-LD."""

from contextlib import closing
import hashlib
import json
import re
import sqlite3

from estleg.reviewed_links import (
    ACTS,
    CORRECTIONS,
    EXCLUDED,
    EXPECTED,
    INTERPRETATIONS,
    METHODS,
    PREDICATES,
    details,
    require,
)

NS = "https://w3id.org/estleg/"
CURIA = f"<{NS}graph/curia>"
PRED = {METHODS[c]: p for c, p in PREDICATES.items()}


def load_evidence(root):
    folder = root / "curia"
    ev = json.loads((folder / "curia_eu_evidence.json").read_bytes())
    inputs = {p.name: p for p in folder.glob("*_peep.json")}
    require(
        ev["schema"] == 1 and inputs and inputs.keys() == ev["sources"].keys(), "evidence inputs"
    )
    for name, file in inputs.items():
        with file.open("rb") as stream:
            require(
                hashlib.file_digest(stream, "sha256").hexdigest() == ev["sources"][name],
                "stale evidence " + name,
            )
    report = json.loads((folder / "curia_eu_link_report.json").read_bytes())
    approved = {(d, a) for d, targets in report["reviewed_references"].items() for a in targets}
    corrections = {
        (r["document"], r["original"], r["corrected"], r["method"])
        for r in report["reference_corrections"]
    }
    known = {(d, old, target, method) for (d, old, target), method in CORRECTIONS.items()}
    require(
        EXPECTED <= approved
        and not EXCLUDED & approved
        and {(d, a, t, m) for d, a, t, m in corrections if (d, a) in EXCLUDED} == known,
        "review report",
    )
    retired = {(d, a, m) for d, a, _, m in corrections}
    uri = (root / ".cache/sources.sqlite3").as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        targets = {
            a
            for a, iri in db.execute(
                "SELECT identifier,json_extract(details,'$.graph_id') FROM records WHERE source='eurlex'"
            )
            if re.fullmatch(r"3[0-9]{4}L[0-9]{4}", a) and iri == "estleg:EU_" + a
        }
    require(ACTS <= targets, "missing directives")
    return ev, targets, retired


def index_interpretations(db, evidence):
    """Keep the candidate search index consistent with the typed graph projection."""
    changed = 0
    for doc, act in sorted(INTERPRETATIONS):
        methods = evidence["by_act"].get(act, {}).get(doc, [])
        require("cellar-interprets" in methods, f"unproven interpretation {doc} -> {act}")
        row = details(db, "curia", doc)
        key = "estleg:EU_" + act
        require(key in row["references_eu_law"], "unreviewed interpretation")
        targets = set(row.get("interprets_eu_law", []))
        if key not in targets:
            row["interprets_eu_law"] = sorted(targets | {key})
            db.execute(
                "UPDATE main.records SET details=? WHERE source='curia' AND identifier=?",
                (json.dumps(row, ensure_ascii=False, sort_keys=True), doc),
            )
            changed += 1
    return changed


def project(rows, evidence, targets, retired):
    """Emit the existing graph once, then add only missing typed links and source stamps."""
    subjects = {}
    seen = set()
    for row in rows:
        if f"<{NS}celexNumber>" in row:
            subject, _, literal, _ = row.split(" ", 3)
            key = json.loads(literal)
            require(key not in subjects and subject.startswith(f"<{NS}EUCJ_"), "court identity")
            subjects[key] = subject
        elif any(f"<{NS}{term}>" in row for term in (*PRED.values(), "derivationMethod")):
            seen.add(row.rstrip())
        yield row
    require(len(subjects) == evidence["documents"], "court count")
    extra = set()
    for a in targets & evidence["by_act"].keys():
        for d, methods in evidence["by_act"][a].items():
            for method in PRED.keys() & set(methods):
                if (d, a, method) in retired:
                    continue
                require((d, a) not in EXCLUDED, "conflicting correction")
                s = subjects[d]
                extra.add(f"{s} <{NS}{PRED[method]}> <{NS}EU_{a}> {CURIA} .")
                extra.add(f'{s} <{NS}derivationMethod> "{method}" {CURIA} .')
    yield from sorted(extra - seen)
