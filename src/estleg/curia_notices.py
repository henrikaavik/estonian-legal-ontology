"""Verify isolated gaps in CURIA and EUR-Lex against CELLAR branch notices.

Only explicit positive evidence can restore a missing identifier. An HTTP
success, a redirect or an earlier appearance in the corpus is insufficient.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
import re
import time
from urllib.parse import quote, urlsplit
from xml.etree.ElementTree import ParseError

from requests import RequestException

from estleg.estleg_common import allowed_get, parse_xml, save_json
from estleg.eurlex_common import sparql_query_with_retry

MAX_GAPS = 250
MAX_ACT_GAPS = 50
ACT = re.compile(r"3[0-9]{4}([RLD])[0-9]{4}")
ACT_TYPES = {
    "R": {"REG", "REG_DEL", "REG_IMPL"},
    "L": {"DIR", "DIR_DEL", "DIR_IMPL"},
    "D": {"DEC", "DEC_DEL", "DEC_IMPL"},
}
MAX_BYTES = 8_000_000
ORIGIN = "https://publications.europa.eu"
AUTHORITY = "http://publications.europa.eu/resource/authority/"
HEADERS = {"Accept": "application/xml;notice=branch", "Accept-Language": "est"}
TYPES = {
    "CC": "OPIN_AG",
    "CJ": "JUDG",
    "TJ": "JUDG",
    "FJ": "JUDG",
    "CO": "ORDER",
    "TO": "ORDER",
    "FO": "ORDER",
}


def check_identifier(celex: str) -> None:
    if not re.fullmatch(r"6[0-9]{4}(?:CC|CJ|TJ|FJ|CO|TO|FO)[0-9]+(?:\([0-9]+\))?", celex):
        raise ValueError("Unsupported court identifier")


def notice_url(celex: str) -> str:
    check_identifier(celex)
    return f"{ORIGIN}/resource/celex/{quote(celex, safe='')}"


def discover_by_type() -> set[str]:
    """Cross-check the CDM class query with the work's explicit resource type.

    Require a titled Estonian expression of the same work in both queries.
    Keep rare identifiers outside these seven families in the class query.
    """
    query = """PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>
    PREFIX rt: <http://publications.europa.eu/resource/authority/resource-type/>
    SELECT DISTINCT ?celex WHERE {
        VALUES ?kind { rt:JUDG rt:OPIN_AG rt:ORDER }
        ?work cdm:resource_legal_id_celex ?celex .
        ?work cdm:work_has_resource-type ?kind .
        FILTER(REGEX(str(?celex), "^6[0-9]{4}(CC|CJ|TJ|FJ|CO|TO|FO)[0-9]"))
        ?exp cdm:expression_belongs_to_work ?work .
        ?exp cdm:expression_uses_language <http://publications.europa.eu/resource/authority/language/EST> .
        ?exp cdm:expression_title ?title .
    } LIMIT 100000"""
    time.sleep(1)
    rows = sparql_query_with_retry(query)
    if not rows or len(rows) >= 100000:
        raise ValueError("Empty or capped court resource-type query")
    result = set()
    for row in rows:
        key = row["celex"]["value"]
        check_identifier(key)
        result.add(key)
    return result


def resolve_location(location: str) -> str:
    # CELLAR sometimes returns an http: Location. Only follow the exact
    # authority, over HTTPS, on the immutable XML branch path.
    parts = urlsplit(location)
    if (
        parts.scheme not in ("http", "https")
        or parts.netloc != "publications.europa.eu"
        or not re.fullmatch(r"/resource/cellar/[0-9a-fA-F-]{36}\.[0-9]+/xml/branch", parts.path)
        or parts.query not in ("", "decoding=et", "decoding=est")
        or parts.fragment
    ):
        raise ValueError("Unexpected notice location")
    return parts._replace(scheme="https").geturl()


def download(celex: str) -> bytes:
    if ACT.fullmatch(celex):
        url = f"{ORIGIN}/resource/celex/{celex}"
    else:
        url = notice_url(celex)
    for attempt in range(2):
        with allowed_get(url, headers=HEADERS, timeout=30, stream=True) as resp:
            if attempt == 0 and resp.status_code == 303:
                url = resolve_location(resp.headers.get("Location", ""))
                continue
            resp.raise_for_status()
            if (
                resp.status_code != 200
                or resp.headers.get("Content-Type", "").split(";")[0].strip().lower()
                != "application/xml"
            ):
                raise ValueError("Expected CELLAR XML")
            content = bytearray()
            for chunk in resp.iter_content(65536):
                content.extend(chunk)
                if len(content) > MAX_BYTES:
                    raise ValueError("Oversized notice")
            return bytes(content)
    raise ValueError("Unresolved notice")


def verify(celex: str, data: bytes, *, legislation=False) -> dict:
    if legislation:
        match = ACT.fullmatch(celex)
        if not match:
            raise ValueError("Unsupported primary act")
        types = ACT_TYPES[match[1]]
    else:
        check_identifier(celex)
        types = {TYPES[celex[5:7]]}
    doc = parse_xml(data, max_bytes=MAX_BYTES)
    if doc.tag != "NOTICE" or len(doc.findall("WORK")) != 1 or len(doc.findall("EXPRESSION")) != 1:
        raise ValueError("Expected one work and one expression")
    def single(path):
        values = doc.findall(path)
        if len(values) != 1 or not values[0].text:
            raise ValueError("Ambiguous notice identity")
        return values[0].text

    work = single("WORK/URI/VALUE")
    resource = single("WORK/WORK_HAS_RESOURCE-TYPE/URI/VALUE")
    titles = [
        (t.findtext("VALUE") or "").strip()
        for t in doc.findall("EXPRESSION/EXPRESSION_TITLE")
        if t.findtext("LANG") in ("et", "est") and (t.findtext("VALUE") or "").strip()
    ]
    if (
        single("EXPRESSION/EXPRESSION_BELONGS_TO_WORK/URI/VALUE") != work
        or single("WORK/RESOURCE_LEGAL_ID_CELEX/VALUE") != celex
        or resource not in {AUTHORITY + "resource-type/" + kind for kind in types}
        or single("EXPRESSION/EXPRESSION_USES_LANGUAGE/URI/VALUE")
        != AUTHORITY + "language/EST"
        or not titles
    ):
        raise ValueError("CELEX, type, expression or language mismatch")
    if legislation:
        from estleg.generate_eu_legislation import CELLAR_WORK

        if not CELLAR_WORK.fullmatch(work):
            raise ValueError("Invalid CELLAR work")
    return {
        "work": work,
        "sha256": hashlib.sha256(data).hexdigest(),
        "language": "EST",
        "type": resource.rsplit("/", 1)[1],
        **({"title": min(titles)} if legislation else {}),
    }


def reconcile(folder: Path, missing: set[str], *, legislation=False) -> dict[str, dict]:
    """Bound network work. The caller still rejects any remaining loss."""
    if len(missing) > (MAX_ACT_GAPS if legislation else MAX_GAPS):
        return {}
    source = "eurlex" if legislation else "curia"
    verified = {}
    failed = {}
    for key in sorted(missing):
        time.sleep(1)
        try:
            if legislation:
                if not ACT.fullmatch(key):
                    raise ValueError("Unsupported primary act")
            else:
                check_identifier(key)
            verified[key] = verify(key, download(key), legislation=legislation)
        except (ValueError, RequestException, ParseError) as e:
            status = getattr(getattr(e, "response", None), "status_code", None)
            failed[key] = status or type(e).__name__
            if status in (401, 403, 429) or len(failed) >= 5:
                break
    save_json(folder / f"{source}-notices.json", {"verified": verified, "failed": failed})
    return verified
