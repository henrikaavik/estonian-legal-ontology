"""Public portal's read-only MCP client. The caller supplies the only credential."""

import asyncio
from datetime import date, datetime
import re
from urllib.parse import urlsplit

from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client

from .store import TZ

# MCP 2 uses HTTPX2 and returns a pair of streams instead of the SDK 1 triple.
if "structured_content" in types.CallToolResult.model_fields:
    import httpx2 as httpx
else:
    import httpx

ENDPOINT = "https://mcp.estleg.ee/mcp"
BAD_UPSTREAM = "EstLegi andmepäring ebaõnnestus. Proovi mõne aja pärast uuesti."
AUTH = "Kontrolli oma EstLegi API-võtit ja selle kehtivust."
LIMIT = "Päringupiir on täis. Oota minut ja proovi uuesti."


class SearchError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def inputs(data, key):
    if set(data) - {"law", "paragraph", "on", "compare"} or not all(
        isinstance(value, str) for value in data.values()
    ):
        raise SearchError("Kontrolli otsinguvälju.")
    # Titles copied from the registry may contain non-breaking or thin spaces.
    law = re.sub(r"[^\S\r\n\t]+", " ", data.get("law", "")).strip()
    if (
        not 2 <= len(law) <= 2048
        or not law.isprintable()
        or "§" in law
        or key in law
        or re.search(r"estleg_[A-Za-z0-9_-]{16,}", law)
    ):
        raise SearchError("Sisesta seaduse nimi või lühend. Paragrahvil on oma väli.")
    paragraph = data.get("paragraph", "").strip().removeprefix("§").strip().rstrip(".")
    if paragraph and not re.fullmatch(
        r"[0-9]{1,6}(?:[¹²³⁰⁴⁵⁶⁷⁸⁹]{1,4}|[_^][0-9]{1,4})?", paragraph
    ):
        raise SearchError("Sisesta paragrahvi number, näiteks 101 või 22¹.")
    on, compare = data.get("on", ""), data.get("compare", "")
    for day in (on, compare):
        if day:
            try:
                if date.fromisoformat(day).isoformat() != day:
                    raise ValueError
            except ValueError:
                raise SearchError("Kontrolli kuupäeva.") from None
    if compare and (not on or on >= compare):
        raise SearchError("Võrdluseks vali kaks kuupäeva varasemast hilisemani.")
    return law, paragraph.replace("^", "_"), on, compare


def source(url, domain="riigiteataja.ee"):
    if not isinstance(url, str) or not url.startswith("https://"):
        return ""
    try:
        host = urlsplit(url).netloc.lower()
    except ValueError:
        return ""
    return url if re.fullmatch(r"(?:[a-z0-9-]+\.)*" + re.escape(domain), host) else ""


def related(graph):
    refs, cases = [], []
    for field in ("references_out", "referenced_by"):
        for row in graph.get(field, []):
            refs.append(
                {
                    "law": row.get("law"),
                    "label": row.get("label") or row["id"],
                    "url": source(row.get("rt_url")),
                    "incoming": field == "referenced_by",
                }
            )
    for row in graph.get("court_decisions", []):
        cases.append(
            {
                "number": row["case_number"],
                "url": source(row.get("decision_link"), "riigikohus.ee"),
            }
        )
    counts = graph["counts"]
    return {
        "references": refs,
        "cases": cases,
        "reference_count": counts["references_out"] + counts["referenced_by"],
        "case_count": counts["court_decisions"],
    }


async def collect(call, law, paragraph, on, compare):
    graph = await call("explain_provision", iri=f"{law} § {paragraph}") if paragraph else {}
    if not graph.get("id"):
        found = await call("search_laws", query=law, limit=8)
        choices = [
            {
                "name": row["name"],
                "title": row["title"],
                "abbrev": row["abbrev"],
                "url": source(row.get("rt_url")),
            }
            for row in found["result"]
            if row.get("title") and row.get("name")
        ]
        if not choices:
            raise SearchError("Seadust ei leitud. Proovi lühemat nime või nimeosa.", 404)
        return {"choices": choices, "unresolved": bool(paragraph)}

    # The source observation and the legal effective date are different facts.
    info = graph.get("source_comparison") or {}
    graph_day = graph.get("corpus_as_of")
    observed = info.get("as_of") or graph_day
    warning = ""
    if info.get("same_redaction") is False:
        warning = (
            "Riigi Teataja allikaindeksis on teine redaktsioon. "
            "Uuemat sõnastust kontrolli Riigi Teatajast."
        )
        if not graph_day:
            raise SearchError(warning + " Graafi vaatluskuupäev puudub.", 422)
        observed = min(graph_day, observed)
    if observed and (compare or on) > observed:
        raise SearchError(
            f"{warning} Viimane kasutatav vaatlus on {observed}. Vali see või varasem kuupäev.".strip(),
            422,
        )
    if not observed:
        warning = (
            "Vaatluskuupäev puudub. See on ajalooline väljavõte. "
            "Seaduse kehtivus valitud kuupäeval ei ole kinnitatud. Kontrolli Riigi Teatajast."
        )
        if not on:
            raise SearchError("Vaatluskuupäev puudub. Vali ajaloolise teksti jaoks kuupäev.", 422)
        if (compare or on) > datetime.now(TZ).date().isoformat():
            raise SearchError("Tulevase kuupäeva kohta puudub kinnitatud tekst.", 422)
    day = on or observed
    versions = []
    for stamp in (day, compare):
        if not stamp:
            continue
        row = await call("get_provision", law=law, paragraph=paragraph, as_of=stamp, full_text=True)
        if row.get("note") or not row.get("legal_text"):
            raise SearchError(
                f"{stamp} kohta pole selle sätte teksti kinnitatud. Kontrolli kuupäeva Riigi Teatajas.",
                422,
            )
        if (
            row["id"] != graph["id"]
            or row["as_of"] != stamp
            or not row.get("valid_from")
            or row["valid_from"] > stamp
            or (row.get("valid_to") and row["valid_to"] < stamp)
        ):
            raise SearchError(BAD_UPSTREAM, 502)
        # Do not silently link a historical text to the latest act.
        versions.append(
            {
                "date": stamp,
                "period": "edition" if row.get("source_as_of") else "provision",
                "from": row["valid_from"],
                "to": row.get("valid_to"),
                "url": source(row.get("redaction_rt_url")),
                "text": row["legal_text"],
                "truncated": bool(row.get("truncated")),
            }
        )
    return {
        "law": graph["law"],
        "abbrev": graph["abbrev"],
        "paragraph": graph.get("paragrahv") or f"§ {paragraph}",
        "versions": versions,
        "warning": warning,
        "unverified": not observed,
        "snapshot": graph["snapshot"]["corpus_ref"],
        **related(graph),
    }


async def search(data, header):
    if not re.fullmatch(r"Bearer [!-~]{1,4096}", header):
        raise SearchError(AUTH, 401)
    params = inputs(data, header[7:])
    failure = None
    revision = None

    async def observe(response):
        nonlocal failure
        if response.request.method == "POST":
            if response.status_code in (401, 403):
                failure = SearchError(AUTH, 401)
            elif response.status_code == 429:
                failure = SearchError(LIMIT, 429)

    async def call(name, **args):
        nonlocal revision
        result = await session.call_tool(name, args)
        reply = result.model_dump(by_alias=True)
        payload = reply.get("structuredContent")
        if reply.get("isError") or not isinstance(payload, dict):
            raise SearchError(BAD_UPSTREAM, 502)
        ref = payload.get("snapshot", {}).get("corpus_ref")
        if not ref or (revision and revision != ref):
            raise SearchError("Andmeväljaanne vahetus või puudub. Korda otsingut.", 503)
        revision = ref
        return payload

    # Only the fixed MCP endpoint receives this request's credential. No cookies,
    # environment proxies, redirects, shared connections or arbitrary tool names.
    headers = {"Authorization": header, "Accept": "application/json, text/event-stream"}
    try:
        async with (
            asyncio.timeout(105),
            httpx.AsyncClient(
                headers=headers,
                trust_env=False,
                follow_redirects=False,
                timeout=httpx.Timeout(95, connect=6),
                event_hooks={"response": [observe]},
            ) as client,
            streamable_http_client(ENDPOINT, http_client=client) as streams,
            ClientSession(*streams[:2]) as session,
        ):
            await session.initialize()
            try:
                return await collect(call, *params)
            except SearchError as error:
                # Exit the AnyIO task groups normally to retain the user-facing error.
                failure = failure or error
    except Exception:
        # Never pass SDK diagnostics, request contents or response excerpts to the user.
        failure = failure or SearchError(BAD_UPSTREAM, 502)
    raise failure
