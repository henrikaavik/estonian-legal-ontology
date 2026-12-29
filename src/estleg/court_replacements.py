"""Evidence for a RIK file replacement, independent of the frozen decision IRI."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
import hashlib
import json
import time

from estleg import generate_court_decisions as rk

MAX_REPLACEMENTS = 5


def _listing(db, schema):
    return {
        oid: (case, json.loads(details))
        for oid, case, details in db.execute(
            f"SELECT identifier,label,details FROM {schema}.records WHERE source='riigikohus'"
        )
    }


def _year_nodes(root, year, current):
    # Repeat the entire year, not just the missing case's page. Include
    # multiplicity so that duplicate rows cannot displace another document.
    expected = sorted(
        (oid, case, row["date"], row["kind"])
        for oid, (case, row) in current.items()
        if row["date"].startswith(f"{year}-")
    )
    actual = sorted(
        (
            str(r["object_id"]),
            r["case_nr"],
            datetime.strptime(r["date"], "%d.%m.%Y").date().isoformat(),
            r["decision_type"],
        )
        for r in rk.fetch_year(year)
    )
    if expected != actual:
        raise ValueError("RIK year changed during reconciliation")
    # verify_baseline already authenticated the enclosing snapshot manifest.
    rel = f"krr_outputs/riigikohus/riigikohus_{year}_peep.json"
    manifest = (root.parent / "SHA256SUMS").read_text().splitlines()
    data = (root.parent / rel).read_bytes()
    if f"{hashlib.sha256(data).hexdigest()}  {rel}" not in manifest:
        raise ValueError("Unsealed decision graph")
    return json.loads(data)["@graph"]


def _proof(old, new, case, row, nodes):
    iri = rk.rk_short_iri(case)
    if (
        row.get("canonical_object_id") != old
        or row.get("graph_id") != iri
        or row.get("has_full_text") is not True
    ):
        raise ValueError("Only a unique canonical RIK document can move")
    (node,) = [n for n in nodes if n.get("@id") == iri]
    kind = rk.DECISION_TYPES[row["kind"]][0]
    body = node.get("estleg:legalText")
    if (
        rk.court_decision_content_key_from_node(node)
        != (case, row["date"], "estleg:DecisionType_" + kind)
        or node.get("estleg:rikObjectId") != old
        or not isinstance(body, str)
        or not body.strip()
    ):
        raise ValueError("Decision graph differs from its inventory")
    for oid in (old, new):
        time.sleep(rk.DETAIL_RATE_DELAY)
        html = rk._http_get_decision_page(rk.rikos_url_from_object_id(oid, case))
        if not rk._matches_document(html, new) or rk.extract_decision_text(html) != body:
            raise ValueError("Unconfirmed RIK file or changed text")
    return {
        "previous": old,
        "graph_id": iri,
        "text_sha256": hashlib.sha256(body.encode()).hexdigest(),
    }


def verify(db, root):
    """Match only one-to-one moves. Any doubt retains the prior observation."""
    live = _listing(db, "live")
    current = _listing(db, "main")
    missing = live.keys() - current.keys()
    if not missing:
        return {}
    if len(missing) > MAX_REPLACEMENTS:
        raise ValueError("Too many missing RIK documents")
    counts = Counter(case for case, _ in live.values())
    fresh = Counter(case for case, _ in current.values())
    additions = {current[key][0]: key for key in current.keys() - live.keys()}
    proofs = {}
    years = {}
    for old in sorted(missing):
        case, before = live[old]
        new = additions.get(case)
        if not new or counts[case] != 1 or fresh[case] != 1:
            raise ValueError("Ambiguous RIK replacement")
        _, after = current[new]
        if any(before[k] != after[k] for k in ("date", "kind")):
            raise ValueError("Different RIK decision")
        year = int(before["date"][:4])
        if year not in years:
            years[year] = _year_nodes(root, year, current)
        proofs[new] = _proof(old, new, case, before, years[year])
    return proofs
