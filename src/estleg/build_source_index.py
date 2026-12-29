"""Build the read-only, dated source index for MCP, independently of RDF releases.

Run python -m estleg.build_source_index --fetch to collect a fresh inventory.
A replay uses the same dated search results and redaction-keyed XML. A failed
build never replaces the previous database. No generator writes to the graph.
"""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing
from datetime import date, datetime
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import tempfile
import time
import unicodedata
from urllib.parse import quote
from xml.etree import ElementTree as ET

from requests import RequestException

from estleg import (
    cellar_inventory,
    curia_notices,
    eis_listings,
    law_structure,
    riigiteataja_common as rt,
    rt_source_evidence as proof,
)
from estleg.eurlex_common import sparql_query_with_retry
from estleg.generate_eu_legislation import (
    CELLAR_WORK,
    fetch_referenced_directives,
    reference_url,
)
from estleg.estleg_common import KRR_DIR, allowed_get, save_json
from estleg.generate_court_decisions import rikos_url_from_object_id
from estleg.generate_regulations import html_paragraph_id_suffix

CACHE = KRR_DIR / ".cache"
INDEX = CACHE / "sources.sqlite3"
RT_KINDS = {"laws": ("seadus", None), "riik": ("määrus", False), "kov": ("määrus", True)}
SCHEMA = """
PRAGMA user_version=1;
CREATE TABLE inventory(
    source TEXT PRIMARY KEY, as_of TEXT NOT NULL, coverage TEXT NOT NULL,
    records INTEGER NOT NULL, digest TEXT NOT NULL
);
CREATE TABLE records(
    source TEXT NOT NULL, identifier TEXT NOT NULL, label TEXT NOT NULL,
    alias TEXT NOT NULL, lookup TEXT NOT NULL, details TEXT NOT NULL,
    PRIMARY KEY (source, identifier)
) WITHOUT ROWID;
CREATE INDEX aliases ON records(source, alias);
CREATE TABLE sections(
    gid TEXT NOT NULL, number TEXT NOT NULL, display TEXT NOT NULL,
    heading TEXT NOT NULL, body TEXT NOT NULL, status TEXT NOT NULL,
    PRIMARY KEY (gid, number)
) WITHOUT ROWID;
"""


def _key(value: str) -> str:
    return unicodedata.normalize("NFC", value).casefold().strip()


def inventory(rows: list[dict], day: str) -> dict[str, dict]:
    """Two distinct acts can have the same title. Only redactions share a TID."""
    result = {}
    seen = set()
    for row in rows:
        tid, gid = str(row.get("terviktekstID")), str(row.get("globaalID"))
        if not tid.isdecimal() or not gid.isdecimal() or not row.get("pealkiri"):
            raise ValueError(f"Missing RT identity or title: {tid}/{gid}")
        validity = row.get("kehtivus") or {}
        start, end = validity.get("algus"), validity.get("lopp")
        if (start and start > day) or (end and end < day):
            raise ValueError(f"RT returned {gid} outside the requested window")
        if gid in seen:
            raise ValueError(f"Duplicate RT redaction {gid} across pages")
        seen.add(gid)
        if tid not in result or rt.redaction_rank(row) > rt.redaction_rank(result[tid]):
            result[tid] = row
    if not result:
        raise ValueError("Empty RT inventory")
    return result


_EU_TYPES = {"regulation": "R", "directive": "L", "decision": "D"}


def _primary_act_pattern(letter: str) -> str:
    return rf"3[0-9]{{4}}{letter}[0-9]+(?:[(][0-9]+[)])?"


def _cellar(*, classes: tuple[str, ...] = (), legislation: str | None = None) -> dict[str, str]:
    # Separate queries avoid losing large classes from the DISTINCT/ORDER
    # BY result. The public endpoint may return HTTP 200 on truncation.
    if legislation:
        # A CDM class alone misses subclasses, e.g. decision_implementing.
        # Keep the original legal acts, excluding separately numbered corrigenda.
        letter = _EU_TYPES[legislation]
        pattern = _primary_act_pattern(letter)
        selection = f'FILTER(REGEX(str(?celex),"^3[0-9]{{4}}{letter}[0-9]"))'
        columns = "?celex ?title"
    else:
        types = " UNION ".join("{ ?work a cdm:" + name + " }" for name in classes)
        selection = "{ " + types + ' } FILTER(STRSTARTS(?celex,"6") || STRSTARTS(?celex,"E"))'
        columns = "?celex"
    query = f"""PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>
    SELECT DISTINCT {columns} WHERE {{
        ?work cdm:resource_legal_id_celex ?celex .
        {selection}
        ?exp cdm:expression_belongs_to_work ?work .
        ?exp cdm:expression_uses_language <http://publications.europa.eu/resource/authority/language/EST> .
        ?exp cdm:expression_title ?title .
    }} LIMIT 100000"""
    rows = sparql_query_with_retry(query)
    if not rows or len(rows) >= 100000:
        raise ValueError(f"Empty or capped CELLAR response: {classes}")
    result = {}
    for row in rows:
        key = row["celex"]["value"]
        if legislation and not re.fullmatch(pattern, key):
            continue
        title = row["title"]["value"].strip() if legislation else key
        if not title:
            continue
        result[key] = min(result.get(key, title), title)
    if not result:
        raise ValueError("No matching CELLAR results")
    return result


def _retry_page_size(rows: list[dict], tried: set[int]) -> int:
    """Avoid splitting groups of equally titled acts across page boundaries."""
    titles = [_key(row.get("pealkiri") or "") for row in rows]

    def rank(size):
        split = sum(titles[i - 1] == titles[i] for i in range(size, len(titles), size))
        return split, -size

    return min(set(range(300, 501)) - tried, key=rank)


def fetch_rt(source: str, day: str) -> list[dict]:
    kind, kov = RT_KINDS[source]
    # The API can return the same GID twice at a page boundary. Retry
    # a whole search with fewer tied titles at the edges, never union pages
    # from different searches. Only a complete, validated batch can pass.
    size = 500
    tried = set()
    for _ in range(3):
        tried.add(size)
        rows = list(rt.fetch_acts(kind, kov=kov, kehtiv=day, limiit=size, require_total=True))
        if len({str(r.get("globaalID")) for r in rows}) == len(rows):
            inventory(rows, day)
            return rows
        size = _retry_page_size(rows, tried)
    raise ValueError(f"Duplicate redactions in {source} after three attempts")


def fetch_listings(folder: Path) -> None:
    fetch_resolutions(folder)
    fetch_eis(folder)
    fetch_opinions(folder)


def fetch_resolutions(folder: Path):
    from estleg.generate_rt_act_kinds import KINDS

    for kind, config in KINDS.items():
        rows = list(
            rt.fetch_acts(kind, text_filter=config["text_filter"], require_total=True, max_pages=20)
        )
        save_json(folder / f"res-{kind}.json", rows)
        time.sleep(0.5)


def fetch_eis(folder: Path):
    save_json(folder / "eis.json", eis_listings.fetch_all())


def fetch_opinion_page(page_number: int):
    from bs4 import BeautifulSoup
    from estleg.generate_annotations import SEISUKOHAD_LISTING_URL, parse_listing_html

    if page_number not in (0, 1):
        raise ValueError("Unexpected Chancellor of Justice page")
    response = allowed_get(
        SEISUKOHAD_LISTING_URL + ("?page=1" if page_number else ""),
        headers={
            "User-Agent": "EstLeg/0.3 (+https://github.com/henrikaavik/estonian-legal-ontology)"
        },
        timeout=30,
    )
    response.raise_for_status()
    if (
        response.status_code != 200
        or "text/html" not in response.headers.get("Content-Type", "").lower()
    ):
        raise ValueError("Unexpected Chancellor of Justice response")
    listing = response.content.decode("utf-8")
    page = " ".join(BeautifulSoup(listing, "html.parser").stripped_strings)
    window = re.search(r"Leitud vasteid:\s*([0-9]+)\s*[-–]\s*([0-9]+)\s*/\s*([0-9]+)", page)
    start, end, total = map(int, window.groups()) if window else (0, 0, 0)
    offset = 20 * page_number
    rows = parse_listing_html(listing)
    if (
        start != offset + 1
        or end != min(offset + 20, total)
        or not rows
        or len(rows) != end - offset
        or len({r.opinion_id for r in rows}) != len(rows)
        or any(
            not r.opinion_id
            or not r.date_iso
            or not r.url.startswith("https://www.oiguskantsler.ee/")
            for r in rows
        )
    ):
        raise ValueError("Invalid Chancellor of Justice listing")
    return total, [
        {key: getattr(row, key) for key in ("opinion_id", "title", "url", "date_iso")}
        for row in rows
    ]


def fetch_opinions(folder: Path):
    total, rows = fetch_opinion_page(0)
    save_json(folder / "opinions.json", rows)
    return total


def index_listings(db, folder: Path, day: str) -> None:
    index_resolutions(db, folder, day)
    index_eis(db, folder, day)
    index_opinions(db, folder, day)


def index_resolutions(db, folder: Path, day: str):
    for kind in ("otsus", "seadlus"):
        rows = _read(folder / f"res-{kind}.json")
        if not rows:
            raise ValueError(f"Empty {kind} inventory")
        for row in rows:
            gid = str(row["globaalID"])
            if not gid.isdecimal() or row["liik"] != kind:
                raise ValueError(f"Invalid RT record for {kind}")
            window = row.get("kehtivus") or {}
            _record(
                db,
                "resolutions",
                gid,
                row["pealkiri"],
                str(row["terviktekstID"]),
                kind=kind,
                issuer=row["valjaandja"],
                valid_from=window.get("algus"),
                valid_to=window.get("lopp"),
                rt_url=rt.build_act_page_url(gid),
            )
    _mark(db, "resolutions", day, "metadata")


def index_eis(db, folder: Path, day: str):
    # Repeated stages and even two observations on the same day are possible.
    items = eis_listings.verified_rows(_read(folder / "eis.json"))
    seen = Counter()
    for item in sorted(items, key=lambda x: json.dumps(x, sort_keys=True)):
        row = dict(item)
        code, title = row.pop("code"), row.pop("title")
        key = f"{code}/{row['phase']}/{row['date']}"
        seen[key] += 1
        identifier = key if seen[key] == 1 else f"{key}/{seen[key]}"
        _record(db, "eis", identifier, title, code, number=code, url=eis_listings.EIS_HOME, **row)
    _mark(db, "eis", day, "public_lists")


def index_opinions(db, folder: Path, day: str):
    for row in _read(folder / "opinions.json"):
        _record(
            db,
            "oiguskantsler",
            row["opinion_id"],
            row["title"],
            row["opinion_id"],
            date=row["date_iso"],
            url=row["url"],
        )
    _mark(db, "oiguskantsler", day, "first_page_sample")


def fetch_lists(folder: Path, day: str) -> None:
    """Collect all pages before marking the inventory ready for an offline build."""
    for source in RT_KINDS:
        save_json(folder / f"{source}.json", fetch_rt(source, day))
    fetch_listings(folder)
    fetch_parliament(folder)
    fetch_court(folder, day)
    fetch_eurlex(folder)
    fetch_curia(folder)
    (folder / "supplement-titles.json").unlink(missing_ok=True)
    if INDEX.is_file():
        with closing(sqlite3.connect(INDEX.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            for source in ("curia", "eurlex"):
                old = db.execute("SELECT identifier FROM records WHERE source=?", (source,))
                supplement_cellar(folder, source, {row[0] for row in old}, report=True)


def fetch_parliament(folder: Path):
    from estleg.generate_riigikogu_proceedings import RiigikoguClient, load_draft_listing

    drafts, skipped = load_draft_listing(
        RiigikoguClient(cache_dir=folder / "parliament"), refresh=True
    )
    if skipped or not drafts:
        raise ValueError("Incomplete Riigikogu listing")
    save_json(folder / "parliament.json", drafts)


def fetch_court(folder: Path, day: str) -> None:
    from estleg.generate_court_decisions import RATE_DELAY, fetch_year

    for year in range(1993, date.fromisoformat(day).year + 1):
        # No names, summaries or full-text fields in the source lookup.
        rows = [
            {key: r[key] for key in ("date", "case_nr", "object_id", "decision_type")}
            for r in fetch_year(year)
        ]
        save_json(folder / f"rk{year}.json", rows)
        time.sleep(RATE_DELAY)


def _bulk_gap_too_large(source: str, previous: set[str], missing: set[str]) -> bool:
    if source == "curia":
        return cellar_inventory.excessive_gap(previous, missing)
    # Corrections and other sectors cannot occur in the primary-act
    # queries. Bound their lookups too, but measure truncation per query.
    if len(missing) > cellar_inventory.MAX_CONFIRMATIONS:
        return True
    for letter in _EU_TYPES.values():
        pattern = re.compile(_primary_act_pattern(letter))
        expected = set(filter(pattern.fullmatch, previous))
        if cellar_inventory.excessive_gap(expected, missing & expected):
            return True
    return False


def supplement_cellar(
    folder: Path, source: str, previous: set[str], *, report: bool = False
) -> int:
    """Recheck the previous release's identifiers outside the current bulk query."""
    if source == "curia":
        current = set(_read(folder / "curia.json"))
    elif source == "eurlex":
        current = {key for kind in _EU_TYPES for key in _read(folder / f"{kind}-titles.json")}
        # These targets have a separate, freshly verified inventory. They
        # are absent from the Estonian bulk query by design.
        references = _reference_titles(folder)
        (folder / "eurlex-notices.json").unlink(missing_ok=True)
        # Exclude these from both sides of the bulk-loss calculation. A
        # growing English inventory must not increase the Estonian budget.
        previous = previous - references.keys()
    else:
        raise ValueError(f"Unknown CELLAR source: {source}")
    missing = previous - current
    confirmed = {}
    if not _bulk_gap_too_large(source, previous, missing):
        confirmed = cellar_inventory.confirm_gaps(missing)
        unresolved = missing - confirmed.keys()
        if source == "eurlex" and unresolved and all(
            curia_notices.ACT.fullmatch(key) for key in unresolved
        ):
            notices = curia_notices.reconcile(folder, unresolved, legislation=True)
            confirmed.update({key: row["title"] for key, row in notices.items()})
    if report:
        path = folder / f"{source}-missing.json"
        unresolved = missing - confirmed.keys()
        if unresolved:
            save_json(path, sorted(unresolved))
        else:
            path.unlink(missing_ok=True)
    if source == "curia":
        save_json(folder / "curia.json", sorted(current.union(confirmed)))
    else:
        save_json(folder / "supplement-titles.json", confirmed)
    return len(confirmed)


def fetch_eurlex(folder: Path):
    for kind in _EU_TYPES:
        save_json(folder / f"{kind}-titles.json", _cellar(legislation=kind))
        time.sleep(1)
    present = set(_read(folder / "directive-titles.json"))
    references = fetch_referenced_directives(present, KRR_DIR)
    save_json(
        folder / "directive-references.json",
        {
            row["celex"]: {"title": row["title_en"].strip(), "work": row["cellar_uri"]}
            for row in references
        },
    )


def _reference_titles(folder: Path) -> dict:
    # Inventories captured before support for reference-only titles lack this file.
    path = folder / "directive-references.json"
    return _read(path) if path.exists() else {}


def fetch_curia(folder: Path):
    ids = set(
        _cellar(classes=("case-law", "opinion_advocate-general", "order_cjeu", "opinion_cjeu"))
    )
    time.sleep(1)
    ids.update(_cellar(classes=("judgement",)))
    save_json(folder / "curia.json", sorted(ids))


def _section_text(body: str, kind: str) -> tuple[str, str]:
    """Some legacy documents put an editorial placeholder in the text itself."""
    text = body.strip()
    if text in {"", "-", "–", "—"}:
        return "", "no_text"
    if (text[0], text[-1]) in {("[", "]"), ("(", ")")}:
        text = text[1:-1].strip()
        # A note inside a section with surviving subsections is not a repeal.
        if re.fullmatch(r"kehtetud?\s*[-–—][^\[\]()]+", text, re.IGNORECASE):
            return "", "repealed"
    if text.casefold().rstrip(".") in {"kehtetu", "kehtetud"}:
        return "", "repealed"
    if text.casefold().rstrip(".") == "välja jäetud":
        return "", "omitted"
    return body, kind


def _paragraphs(root):
    structured = False
    for el in root.iter():
        if rt.ln(el.tag) != "paragrahv":
            continue
        structured = True
        key = law_structure._paragraph_id_suffix(el)
        body, status = _section_text(law_structure.collect_full_text(el), "text")
        if status == "no_text":
            if law_structure.is_omitted_paragraph(el):
                status = "omitted"
            elif law_structure.is_repealed_paragraph(el):
                status = "repealed"
        yield (
            key,
            law_structure.paragraph_display(el),
            rt.ct(el, "paragrahvPealkiri") or "",
            body,
            status,
        )
    if not structured:
        for el in root.iter():
            if rt.ln(el.tag) == "HTMLKonteiner" and el.text:
                _, items = rt.parse_html_konteiner(el.text)
                for item in items:
                    nr = item["nr"]
                    yield (
                        html_paragraph_id_suffix(nr),
                        f"§ {nr}",
                        item["title"],
                        *_section_text(item["text"], "html"),
                    )
                break


def _xml(row: dict, source: str, laws: dict, cache: Path, fetch: bool, proofs: dict):
    gid, tid = str(row["globaalID"]), str(row["terviktekstID"])
    path = cache / f"{gid}.xml"
    attestation = proofs.get(gid)
    expected = laws[gid]["sha256"] if source == "laws" and gid in laws else None
    if attestation:
        if expected and expected != attestation["sha256"]:
            raise ValueError(f"Conflicting RT XML hashes: {gid}")
        expected = attestation["sha256"]
    if not path.exists():
        if source == "laws" and gid in laws:
            entry = laws[gid]
            path = rt.REPO_ROOT / entry["cacheFile"]
            expected = entry["sha256"]
        elif source != "laws":
            subdir = "maarus" if source == "riik" else "maarus_kov"
            path = rt.DATA_DIR / subdir / f"reg_{gid}.xml"
    if not path.is_file() and fetch:
        time.sleep(0.35)
        path = cache / f"{gid}.xml"
        if attestation:
            proof.download_pinned(path, gid, expected)
        else:
            rt.fetch_xml(rt.build_xml_url(gid), gid, cache_dir=cache, strict=True)
    if not path.is_file():
        return None, "xml_missing"
    root, digest = proof.read_xml(path, expected)
    if attestation:
        if proof.evidence(row, root, digest, attestation["metadata"]) != attestation:
            raise ValueError(f"RT evidence mismatch: {gid}")
        return root, digest
    meta = rt.parse_act_metadata(root)
    if rt.ln(root.tag) != "oigusakt" or str(meta.get("terviktekstId")) != tid:
        return None, "identity_mismatch"
    # Some legacy XML uses a UUID instead of a numeric global ID. Only
    # accept that exception when the committed digest attests the bytes.
    actual = str(meta.get("globalId") or "")
    if actual != gid and (actual.isdigit() or not expected):
        return None, "identity_mismatch"
    return root, digest


def _record(db, source, identifier, label, alias, **details):
    db.execute(
        "INSERT INTO records VALUES (?,?,?,?,?,?)",
        (
            source,
            identifier,
            label,
            _key(alias),
            _key(label),
            json.dumps(details, ensure_ascii=False, sort_keys=True),
        ),
    )


def _record_digest(db, source, *, prior=False):
    table = "prior.records" if prior else "main.records"
    digest = hashlib.sha256()
    count = 0
    for row in db.execute(
        f"SELECT identifier,label,alias,details FROM {table} WHERE source=? ORDER BY identifier",
        (source,),
    ):
        count += 1
        digest.update(json.dumps(row, ensure_ascii=False).encode())
    if not count:
        raise ValueError(f"Refusing empty {source} inventory")
    return count, digest


def _mark(db, source, day, coverage):
    count, digest = _record_digest(db, source)
    if source in RT_KINDS:
        for section in db.execute(
            """
            SELECT s.* FROM records r JOIN sections s ON s.gid=json_extract(r.details,'$.global_id')
            WHERE r.source=? ORDER BY r.identifier, s.number
        """,
            (source,),
        ):
            digest.update(json.dumps(section, ensure_ascii=False).encode())
    db.execute(
        "INSERT INTO inventory VALUES (?,?,?,?,?)",
        (source, day, coverage, count, digest.hexdigest()),
    )


def index_rt(db, source, rows, day, cache, laws, *, fetch=False, allow_gaps=False, reuse=None):
    """Optionally reuse verified sections for the same source, TID and GID.

    The callback copies matching sections into this build and returns their
    original XML evidence. Metadata is always derived from today's listing.
    """
    counts = Counter()
    proofs = proof.load_evidence()
    for tid, row in sorted(inventory(rows, day).items()):
        gid = str(row["globaalID"])
        cached = reuse(db, source, tid, gid) if reuse else None
        if cached is not None:
            sha, state, count, excluded = cached
            counts["reused"] += 1
        else:
            try:
                root, info = _xml(row, source, laws, cache, fetch, proofs)
            except (
                ValueError,
                ET.ParseError,
                rt.RTFormatError,
                RequestException,
                TimeoutError,
            ) as exc:
                if not allow_gaps:
                    raise
                print(f"{source} {gid}: {exc}")
                root, info = None, "xml_rejected"
            if root is None and not allow_gaps:
                raise ValueError(f"{gid}: {info}")
            sections = list(_paragraphs(root)) if root is not None else []
            # Never choose arbitrarily between two identically numbered sections.
            keys = Counter(p[0] for p in sections)
            unique = [p for p in sections if keys[p[0]] == 1 and p[0] != "Unknown"]
            db.executemany("INSERT INTO sections VALUES (?,?,?,?,?,?)", ((gid, *p) for p in unique))
            state = info if root is None else ("indexed" if unique else "no_sections")
            sha = info if root is not None else None
            count, excluded = len(unique), len(sections) - len(unique)
        counts[state] += 1
        counts["sections"] += count
        counts["ambiguous"] += excluded
        window = row.get("kehtivus") or {}
        _record(
            db,
            source,
            tid,
            row["pealkiri"],
            row.get("lyhend") or "",
            global_id=gid,
            abbreviation=row.get("lyhend") or "",
            issuer=row.get("valjaandja") or "",
            valid_from=window.get("algus"),
            valid_to=window.get("lopp"),
            rt_url=rt.build_act_page_url(gid),
            xml_sha256=sha,
            text_status=state,
            sections=count,
            excluded_sections=excluded,
        )
    if not counts["indexed"] and not counts["no_sections"]:
        raise ValueError(f"No verified XML for {source}")
    _mark(db, source, day, "redactions")
    return dict(counts)


def _read(path):
    return json.loads(path.read_bytes())


def index_metadata(db, folder: Path, day: str):
    index_listings(db, folder, day)
    index_court(db, folder, day)
    index_parliament(db, folder, day)
    index_eurlex(db, folder, day)
    index_curia(db, folder, day)


def index_court(db, folder: Path, day: str):
    for year in range(1993, date.fromisoformat(day).year + 1):
        for row in _read(folder / f"rk{year}.json"):
            oid = str(row["object_id"])
            if not oid.isdecimal():
                raise ValueError("Invalid RIK object id")
            _record(
                db,
                "riigikohus",
                oid,
                row["case_nr"],
                row["case_nr"],
                date=datetime.strptime(row["date"], "%d.%m.%Y").date().isoformat(),
                kind=row["decision_type"],
                url=rikos_url_from_object_id(oid, row["case_nr"]),
            )
    _mark(db, "riigikohus", day, "metadata")


def index_parliament(db, folder: Path, day: str):
    from estleg.generate_riigikogu_proceedings import draft_volume_url

    drafts = {}
    for row in _read(folder / "parliament.json"):
        uid = row["uuid"]
        if drafts.setdefault(uid, row) != row:
            raise ValueError(f"Conflicting Riigikogu rows: {uid}")
    for uid, row in drafts.items():
        if not re.fullmatch(r"[a-fA-F0-9-]{36}", uid):
            raise ValueError("Invalid Riigikogu uuid")
        mark = f"{row['mark']} {row['draftTypeCode']}"
        _record(
            db,
            "riigikogu",
            uid,
            row["title"],
            mark,
            mark=mark,
            membership=row["membership"],
            stage=row["activeDraftStage"],
            status=row["activeDraftStatus"],
            date=row["activeDraftStatusDate"],
            url=draft_volume_url(uid),
        )
    _mark(db, "riigikogu", day, "metadata")


def index_eurlex(db, folder: Path, day: str):
    _index_celex(db, folder, _EU_TYPES)
    path = folder / "supplement-titles.json"
    if path.exists() and _read(path):
        _index_celex(db, folder, ("supplement",))
    for celex, row in _reference_titles(folder).items():
        if not CELLAR_WORK.fullmatch(row["work"]) or not row["title"].strip():
            raise ValueError(f"Invalid directive reference for {celex}")
        _record(
            db,
            "eurlex",
            celex,
            row["title"],
            celex,
            url=reference_url(celex),
            category="directive",
            reference_only=True,
            title_language="en",
            cellar_uri=row["work"],
        )
    _mark(db, "eurlex", day, "titles")


def index_curia(db, folder: Path, day: str):
    _index_celex(db, folder, ("curia",))
    _mark(db, "curia", day, "identifiers")


def _supplement_category(celex: str) -> str:
    from estleg.generate_eu_legislation import classify_eu_doc_type

    for kind, letter in _EU_TYPES.items():
        if re.match(rf"3[0-9]{{4}}{letter}[0-9]", celex):
            return kind
    # Reuse the graph's sector 4 and 5 overrides.
    effective = classify_eu_doc_type(celex, "Regulation")
    if effective is None:
        raise ValueError(f"Unknown EUR-Lex document type for {celex}")
    return effective.lower()


def _index_celex(db, folder: Path, kinds):
    # No inference about legal force from the presence/absence of a CELEX.
    for kind in kinds:
        if kind == "curia":
            items = {celex: celex for celex in _read(folder / "curia.json")}
        else:
            items = _read(folder / f"{kind}-titles.json")
        if not items:
            raise ValueError(f"Empty CELLAR class: {kind}")
        for celex, title in items.items():
            source = "curia" if kind == "curia" else "eurlex"
            url = "https://eur-lex.europa.eu/legal-content/ET/TXT/?uri=CELEX:" + quote(
                celex, safe=""
            )
            category = kind
            if kind == "supplement":
                # The supplement is a transport file, not a document type.
                category = _supplement_category(celex)
            _record(db, source, celex, title, celex, url=url, category=category)


def missing_identifiers(db, source: str) -> list[str]:
    return [
        row[0]
        for row in db.execute(
            """
            SELECT identifier FROM prior.records WHERE source=?
            EXCEPT SELECT identifier FROM main.records WHERE source=?
            ORDER BY identifier""",
            (source, source),
        )
    ]


def require_court_eu_identifiers(db, target: Path) -> None:
    """Reject silent losses during a full rebuild or a graph-only refresh."""
    uri = target.resolve().as_uri() + "?mode=ro"
    db.execute("ATTACH DATABASE ? AS prior", (uri,))
    for source in ("riigikohus", "eurlex", "curia"):
        if missing_identifiers(db, source):
            raise ValueError(f"Unconfirmed {source} identifier loss")


def build(folder: Path, day: str, cache: Path, target: Path, *, fetch=False, allow_gaps=False):
    if (folder / "date").read_text().strip() != day:
        raise ValueError("The inventory date differs from the requested snapshot")
    laws = {v["globalId"]: v for v in _read(KRR_DIR / "fetch_content_hashes.json").values()}
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        pending = Path(tmp) / "pending.db"
        with closing(sqlite3.connect(pending, uri=True)) as db:
            db.executescript(SCHEMA)
            with db:
                for source in RT_KINDS:
                    stats = index_rt(
                        db,
                        source,
                        _read(folder / f"{source}.json"),
                        day,
                        cache,
                        laws,
                        fetch=fetch,
                        allow_gaps=allow_gaps,
                    )
                    print(source, stats, flush=True)
                index_metadata(db, folder, day)
                if target.is_file():
                    require_court_eu_identifiers(db, target)
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("SQLite integrity check failed")
        pending.replace(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fetch", action="store_true", help="Refresh inventories and fetch absent XML"
    )
    parser.add_argument("--date", default=date.today().isoformat(), help="Offline inventory date")
    parser.add_argument(
        "--allow-gaps",
        action="store_true",
        help="Keep missing XML as explicit metadata-only records",
    )
    args = parser.parse_args()
    day = date.fromisoformat(args.date).isoformat()
    folder = CACHE / "sources" / day
    if args.fetch:
        if day != date.today().isoformat():
            parser.error("Live searches must use today's date")
        folder.mkdir(exist_ok=True, parents=True)
        (folder / "date").unlink(missing_ok=True)
        fetch_lists(folder, day)
        unresolved = [s for s in ("curia", "eurlex") if (folder / f"{s}-missing.json").exists()]
        if unresolved:
            parser.error(
                f"Identifier loss for {', '.join(unresolved)}. See {folder}/*-missing.json"
            )
        (folder / "date").write_text(day)
    build(
        folder, day, CACHE / "sources" / "xml", INDEX, fetch=args.fetch, allow_gaps=args.allow_gaps
    )


if __name__ == "__main__":
    main()
