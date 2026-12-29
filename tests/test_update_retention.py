"""Regression cases for evidence carry-forward and bounded deployment history."""

import asyncio
import json
import sqlite3

import pytest

from estleg import reviewed_links as links
from ops import curia_projection as export, quality as q, retention


def test_frozen_inventory():
    assert len(links.LINKS) == len(links.EXPECTED) == 84
    assert len(links.DOCS) == 66 and len(links.ACTS) == 51
    assert len(links.EXCLUDED) == 19 and not links.EXCLUDED & links.EXPECTED
    assert [sum(m in r[4] for r in links.LINKS) for m in "CITF"] == [18, 4, 5, 80]


def document(d):
    return {
        "graph_id": "estleg:EUCJ_" + d,
        "ecli": links.DOCS[d],
        "references_eu_law": ["estleg:EU_" + a for doc, a in links.EXPECTED if doc == d],
    }


def test_sparse_trial_uses_only_identifiers():
    db = sqlite3.connect(":memory:")
    db.execute("ATTACH ':memory:' AS live")
    for schema in ("main", "live"):
        db.execute(
            f"CREATE TABLE {schema}.records(source,identifier,details,PRIMARY KEY(source,identifier))"
        )
        for d in links.DOCS:
            row = (
                {**document(d), "extra": "do not copy"}
                if schema == "live"
                else {"category": "case"}
            )
            db.execute(f"INSERT INTO {schema}.records VALUES('curia',?,?)", (d, json.dumps(row)))
        for a in links.ACTS:
            db.execute(
                f"INSERT INTO {schema}.records VALUES('eurlex',?,?)",
                (a, json.dumps({"graph_id": "estleg:EU_" + a})),
            )
    assert links.preserve_trial(db) == 84
    links.check_index(db)
    d, a = next(iter(links.EXCLUDED))
    row = links.details(db, "curia", d)
    assert "extra" not in row and row["category"] == "case"
    row["references_eu_law"].append("estleg:EU_" + a)
    with pytest.raises(ValueError, match="retired"):
        links.check_document(row, d)
    db.execute("DELETE FROM main.records WHERE identifier=?", (d,))
    with pytest.raises(ValueError, match="missing"):
        links.preserve_trial(db)
    db.close()


def test_count_alone_does_not_verify_targets():
    d, a = next(iter(links.EXPECTED))
    row = document(d)
    row["references_eu_law"].remove("estleg:EU_" + a)
    row["references_eu_law"].append("estleg:EU_39999L9999")
    with pytest.raises(ValueError, match="missing"):
        links.check_document(row, d)


def test_separate_provenance_no_title_promotion():
    ns = export.NS
    d, a = "62000CJ0001", "31995L0001"
    s = f"<{ns}EUCJ_{d}>"
    raw = [f'{s} <{ns}celexNumber> "{d}" {export.CURIA} .']
    ev = {"documents": 1, "by_act": {a: {d: ["title-regex", "full-text"]}}}
    got = list(export.project(raw, ev, {a}, set()))
    assert len(got) == 3 and any("mentionsEULawInTitle" in line for line in got)
    assert all("interpretsEULaw" not in line for line in got)
    assert got == list(export.project(got, ev, {a}, set()))
    assert raw == list(export.project(raw, ev, {a}, {(d, a, "title-regex")}))


def test_real_mcp_empty_response_and_negative_control():
    retired = False

    async def call(tool, args):
        if tool == "search_source_records":
            key = args["query"]
            row = document(key) if args["source"] == "curia" else {"graph_id": "estleg:EU_" + key}
            return {"results": [dict(row, identifier=key)]}
        a = args["celex"]
        if not args.get("evidence"):
            bad = [{"ecli_or_celex": links.DOCS[d]} for d, target in links.EXCLUDED if a == target]
            return {"result": bad if retired else [{"note": "No matches"}]}
        return {
            "result": [
                {
                    "ecli_or_celex": e,
                    "evidence": ["reviewed-reference", *(links.METHODS[m] for m in flags)],
                    "reference_correction": {"document": d, "original": o, "corrected": a},
                }
                for d, target, e, o, flags in links.LINKS
                if target == a
            ]
        }

    assert asyncio.run(links.check_mcp(call)) == 84
    retired = True
    with pytest.raises(ValueError, match="retired"):
        asyncio.run(links.check_mcp(call))


def test_retain_immediate_parent_not_newest_directory():
    a, b, c = [dict(release=f"202612{day}") for day in (27, 28, 29)]
    assert retention.superseded([c, b], [b, a]) == [a]
    assert retention.superseded([c, b], [c, b]) == []
    with pytest.raises(ValueError):
        retention.superseded([c, a], [b, a])
    with pytest.raises(ValueError):
        retention.superseded([a, b], [b, a])


def test_mount_and_symlink_protection(tmp_path, monkeypatch):
    monkeypatch.setattr(q, "ROOT", tmp_path)
    x = tmp_path / "releases/20261227"
    y = x / "snapshot"
    y.mkdir(parents=True)
    retention.protect(y, {x / "venv"})
    for point in (x, y, y / "db"):
        with pytest.raises(ValueError, match="mounted"):
            retention.protect(y, {point})
    (y / "alias").symlink_to(tmp_path)
    with pytest.raises(ValueError, match="link"):
        retention.protect(y, set())


def test_trial_cleanup_skips_unfinished_and_protects_latest(tmp_path):
    base = {"release": "20261228"}

    def make(n):
        name = f"trial-20261228T04150000000{n}"
        path = tmp_path / name
        path.mkdir()
        (path / "sources.sqlite3").write_bytes(b"fixture")
        info = dict(
            mode="trial",
            published=False,
            baseline=base,
            run_id=name,
            status="partial",
            index_sha256=q.digest(path / "sources.sqlite3"),
        )
        (path / "report.json").write_text(json.dumps(info))
        return path, info

    old, _ = make(1)
    keep, last = make(2)
    for name in ("latest", "attempt"):
        (tmp_path / (name + ".json")).write_text(json.dumps(last))
    assert retention.trial_paths(tmp_path, base) == [old]
    (tmp_path / "attempt.json").write_text('{"status":"running"}')
    with pytest.raises(ValueError, match="unfinished"):
        retention.trial_paths(tmp_path, base)
    assert keep.exists() and old.exists()
