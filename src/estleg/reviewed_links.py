"""Minimum reviewed CURIA → directive references shared by the updater and release probes.

The independent fixtures use only public identifiers. Reviewed against the
29 December release and the corrections in curia_reference_review, not
regenerated from the candidate being tested. The reviewed channels are a
minimum. Only reviewed interpretations may appear on these pairs.
"""

import json


# Document CELEX, directive, ECLI, superseded target (if any), evidence.
# C = CELLAR citation, I = interpretation, T = title, F = full text.
LINKS = (
    ("61985CC0158", "31981L0177", "ECLI:EU:C:1986:108", "31982L0177", "C"),
    ("61985CC0235", "31983L0648", "ECLI:EU:C:1987:83", "", "F"),
    ("61985CJ0054", "31979L0117", "ECLI:EU:C:1986:123", "31976L0117", "C"),
    ("61986CJ0307", "31976L0135", "ECLI:EU:C:1988:253", "31976L0013", "C"),
    ("61987CO0065", "31974L0378", "ECLI:EU:C:1987:194", "", "F"),
    ("61988CJ0369", "31985L0432", "ECLI:EU:C:1991:137", "31985L0342", "CF"),
    ("61989CC0011", "31981L0853", "ECLI:EU:C:1990:150", "", "F"),
    ("61990CC0042", "31971L0160", "ECLI:EU:C:1990:408", "", "F"),
    ("61990CC0042", "31974L0062", "ECLI:EU:C:1990:408", "", "F"),
    ("61990CC0048", "31973L0403", "ECLI:EU:C:1991:390", "", "F"),
    ("61990CC0048", "31979L0174", "ECLI:EU:C:1991:390", "", "F"),
    ("61990CC0048", "31981L0006", "ECLI:EU:C:1991:390", "", "F"),
    ("61990CC0048", "31981L1060", "ECLI:EU:C:1991:390", "", "F"),
    ("61990CJ0042", "31971L0160", "ECLI:EU:C:1990:475", "", "F"),
    ("61990CJ0042", "31974L0062", "ECLI:EU:C:1990:475", "", "F"),
    ("61990CJ0062", "31985L0432", "ECLI:EU:C:1992:169", "31985L0342", "CF"),
    ("61991CC0186", "31985L0580", "ECLI:EU:C:1992:424", "", "F"),
    ("61992CC0285", "31985L0007", "ECLI:EU:C:1993:321", "", "F"),
    ("61992CC0285", "31986L0197", "ECLI:EU:C:1993:321", "", "F"),
    ("61992CC0285", "31991L0072", "ECLI:EU:C:1993:321", "", "F"),
    ("61992CC0331", "31993L0004", "ECLI:EU:C:1993:923", "", "F"),
    ("61993CC0017", "31991L0072", "ECLI:EU:C:1994:95", "", "F"),
    ("61993CC0017", "31993L0102", "ECLI:EU:C:1994:95", "", "F"),
    ("61993CC0144", "31985L0007", "ECLI:EU:C:1994:255", "", "F"),
    ("61993CC0144", "31986L0197", "ECLI:EU:C:1994:255", "", "F"),
    ("61993CC0144", "31991L0072", "ECLI:EU:C:1994:255", "", "F"),
    ("61993CC0144", "31993L0102", "ECLI:EU:C:1994:255", "", "F"),
    ("61993CC0303", "31984L0529", "ECLI:EU:C:1994:131", "", "F"),
    ("61993CC0315", "31980L1101", "ECLI:EU:C:1995:35", "", "F"),
    ("61993CC0484", "31989L0647", "ECLI:EU:C:1995:140", "", "F"),
    ("61993CJ0303", "31984L0529", "ECLI:EU:C:1994:204", "", "F"),
    ("61994TJ0266", "31994L0073", "ECLI:EU:T:1996:153", "", "F"),
    ("61995CC0262", "31990L0656", "ECLI:EU:C:1996:326", "", "F"),
    ("61995CJ0262", "31990L0656", "ECLI:EU:C:1996:427", "", "F"),
    ("61995CJ0262", "31993L0080", "ECLI:EU:C:1996:427", "", "F"),
    ("61996CC0385", "31986L0197", "ECLI:EU:C:1998:72", "", "F"),
    ("61996CC0385", "31991L0072", "ECLI:EU:C:1998:72", "", "F"),
    ("61996CC0385", "31993L0102", "ECLI:EU:C:1998:72", "", "F"),
    ("61997CC0383", "31991L0072", "ECLI:EU:C:1998:502", "", "F"),
    ("61997CJ0383", "31991L0072", "ECLI:EU:C:1999:64", "", "F"),
    ("61997TO0238", "31994L0073", "ECLI:EU:T:1998:126", "", "F"),
    ("61998CC0314", "31983L0189", "ECLI:EU:C:2000:89", "31983L0089", "CF"),
    ("61998CC0366", "31986L0197", "ECLI:EU:C:1999:585", "", "F"),
    ("61998CJ0101", "31985L0007", "ECLI:EU:C:1999:615", "", "F"),
    ("61998CJ0296", "31992L0049", "ECLI:EU:C:2000:227", "31992L0094", "CTF"),
    ("61998CJ0366", "31993L0102", "ECLI:EU:C:2000:430", "", "F"),
    ("61998CJ0376", "31994L0021", "ECLI:EU:C:2000:544", "", "F"),
    ("61998CJ0465", "31988L0593", "ECLI:EU:C:2000:184", "", "F"),
    ("61999CC0512", "31996L0094", "ECLI:EU:C:2002:312", "", "F"),
    ("61999CJ0003", "31988L0315", "ECLI:EU:C:2000:560", "", "F"),
    ("61999CJ0232", "31993L0016", "ECLI:EU:C:2002:291", "31996L0013", "CTF"),
    ("61999TJ0228", "31989L0647", "ECLI:EU:T:2003:57", "", "F"),
    ("61999TJ0228", "31992L0121", "ECLI:EU:T:2003:57", "", "F"),
    ("62000CC0115", "31986L0364", "ECLI:EU:C:2001:644", "", "F"),
    ("62000CC0166", "31992L0087", "ECLI:EU:C:2001:475", "", "F"),
    ("62000CC0293", "31987L0486", "ECLI:EU:C:2003:372", "", "F"),
    ("62000CJ0166", "31992L0087", "ECLI:EU:C:2001:670", "", "F"),
    ("62001CC0059", "31992L0049", "ECLI:EU:C:2002:421", "31992L0094", "CTF"),
    ("62001CJ0030", "31987L0405", "ECLI:EU:C:2003:489", "", "F"),
    ("62001CJ0290", "31983L0371", "ECLI:EU:C:2004:120", "", "F"),
    ("62002CJ0010", "31993L0016", "ECLI:EU:C:2004:721", "31996L0013", "CITF"),
    ("62002CJ0157", "31993L0089", "ECLI:EU:C:2004:76", "31983L0089", "CIF"),
    ("62005CJ0430", "31994L0018", "ECLI:EU:C:2007:410", "", "F"),
    ("62007CC0466", "31977L0187", "ECLI:EU:C:2008:614", "31977L0178", "CF"),
    ("62007CJ0187", "31991L0629", "ECLI:EU:C:2008:197", "31991L0620", "CIF"),
    ("62007CJ0447", "31975L0084", "ECLI:EU:C:2008:502", "", "F"),
    ("62008CJ0366", "31988L0593", "ECLI:EU:C:2009:546", "", "F"),
    ("62011CC0059", "31966L0403", "ECLI:EU:C:2012:28", "", "F"),
    ("62011CC0059", "31969L0208", "ECLI:EU:C:2012:28", "", "F"),
    ("62011CJ0059", "31966L0403", "ECLI:EU:C:2012:447", "", "F"),
    ("62011CJ0059", "31969L0208", "ECLI:EU:C:2012:447", "", "F"),
    ("62012CC0314", "31996L0009", "ECLI:EU:C:2013:781", "31996L0006", ""),
    ("62012CC0475", "32002L0021", "ECLI:EU:C:2014:44", "32002L0012", "CF"),
    ("62012CC0556", "32002L0019", "ECLI:EU:C:2014:17", "32002L0012", "CTF"),
    ("62012CJ0475", "32002L0021", "ECLI:EU:C:2014:285", "32002L0012", "CIF"),
    ("62016CC0528", "31966L0403", "ECLI:EU:C:2018:20", "", "F"),
    ("62016CC0528", "31969L0208", "ECLI:EU:C:2018:20", "", "F"),
    ("62017CC0127", "31986L0364", "ECLI:EU:C:2018:742", "", "F"),
    ("62018CC0620", "31996L0071", "ECLI:EU:C:2020:392", "31996L0017", "CF"),
    ("62018CC0626", "31996L0071", "ECLI:EU:C:2020:394", "31996L0017", "CF"),
    ("62019CC0063", "31975L0273", "ECLI:EU:C:2020:596", "", "F"),
    ("62019CC0235", "32002L0012", "ECLI:EU:C:2020:380", "", "F"),
    ("62019CJ0063", "31975L0273", "ECLI:EU:C:2021:18", "", "F"),
    ("62019CJ0235", "32002L0012", "ECLI:EU:C:2020:801", "", "F"),
)
PREDICATES = {"C": "citesEULaw", "I": "interpretsEULaw", "T": "mentionsEULawInTitle"}
METHODS = {"C": "cellar-cites", "I": "cellar-interprets", "T": "title-regex", "F": "full-text"}
EXPECTED = {(d, a) for d, a, *_ in LINKS}
EXCLUDED = {(d, o) for d, _, _, o, _ in LINKS if o}
DOCS = {d: e for d, _, e, *_ in LINKS}
ACTS = {a for _, a in EXPECTED}
INTERPRETATIONS = {(d, a) for d, a, _, _, methods in LINKS if "I" in methods}
# This fixture also runs standalone in the MCP container. The channel of
# the original misprint can differ from evidence for the corrected act.
TITLE_ERRORS = {"62007CJ0187", "62012CC0475", "62012CJ0475"}
CORRECTIONS = {
    (d, old, a): "title-regex" if d in TITLE_ERRORS else "full-text"
    for d, a, _, old, _ in LINKS
    if old
}


def require(ok, label):
    if not ok:
        raise ValueError("Reviewed EU links: " + label)


def check_document(row, doc):
    refs = set(row.get("references_eu_law", []))
    interpretations = set(row.get("interprets_eu_law", []))
    require(row.get("graph_id") == "estleg:EUCJ_" + doc and row.get("ecli") == DOCS[doc], doc)
    for d, a in EXPECTED:
        if doc == d:
            require("estleg:EU_" + a in refs, f"missing {doc} -> {a}")
            if "estleg:EU_" + a in interpretations:
                require((d, a) in INTERPRETATIONS, f"unexpected interpretation {doc} -> {a}")
    for d, a in EXCLUDED:
        if doc == d:
            require(
                "estleg:EU_" + a not in refs | interpretations,
                f"retired {doc} -> {a}",
            )


def details(db, source, code, *, live=False):
    schema = "live" if live else "main"
    row = db.execute(
        f"SELECT details FROM {schema}.records WHERE source=? AND identifier=?", (source, code)
    ).fetchone()
    require(row, f"missing {source} {code}")
    return json.loads(row[0])


def check_index(db, *, trial=False):
    for d in DOCS:
        check_document(details(db, "curia", d), d)
    for a in ACTS:
        row = details(db, "eurlex", a)
        # Fresh title lists are sparse. A supplied graph ID must match.
        if not trial or "graph_id" in row:
            require(row.get("graph_id") == "estleg:EU_" + a, a)


def preserve_trial(db):
    """Overlay only reviewed identifiers on the sparse CELEX observation, never party names."""
    for doc in DOCS:
        base = details(db, "curia", doc, live=True)
        check_document(base, doc)
        row = details(db, "curia", doc)
        for key in ("ecli", "graph_id"):
            require(row.setdefault(key, base[key]) == base[key], f"conflicting {key} {doc}")
        row["references_eu_law"] = sorted(
            set(base["references_eu_law"]) | set(row.get("references_eu_law", []))
        )
        db.execute(
            "UPDATE main.records SET details=? WHERE source='curia' AND identifier=?",
            (json.dumps(row, ensure_ascii=False, sort_keys=True), doc),
        )
    for a in ACTS:
        require(details(db, "eurlex", a, live=True).get("graph_id") == "estleg:EU_" + a, a)
    check_index(db, trial=True)
    return len(EXPECTED)


async def check_mcp(call, db=None):
    async def lookup(source, code):
        result = await call("search_source_records", {"source": source, "query": code, "limit": 1})
        (row,) = result.get("result", result)["results"]
        require(row["identifier"] == code, code)
        return row

    async def cases(a, **filters):
        hits = {}
        while True:
            args = dict(celex=a, limit=500, offset=len(hits), **filters)
            page = (await call("eu_case_law_for_directive", args))["result"]
            if len(page) == 1 and set(page[0]) == {"note"}:
                break
            for item in page:
                key = item["ecli_or_celex"]
                require(key not in hits, "duplicate MCP case " + key)
                hits[key] = item
            if len(page) < args["limit"]:
                break
        return hits

    for d in DOCS:
        document = await lookup("curia", d)
        check_document(document, d)
        if db is not None:
            indexed = details(db, "curia", d)
            for key in ("references_eu_law", "interprets_eu_law"):
                require(set(document.get(key, [])) == set(indexed.get(key, [])), f"MCP {key} {d}")
    for a in sorted(ACTS):
        require((await lookup("eurlex", a))["graph_id"] == "estleg:EU_" + a, a)
        hits = await cases(a, evidence="reviewed-reference")
        for d, target, ecli, old, methods in LINKS:
            if target != a:
                continue
            row = hits.get(ecli, {})
            found = set(row.get("evidence", []))
            require(
                "reviewed-reference" in found
                and {METHODS[m] for m in methods} <= found
                and (METHODS["I"] in found) == ("I" in methods),
                f"MCP {d} -> {a}",
            )
            if old:
                correction = row.get("reference_correction", {})
                require(
                    (
                        correction.get("document"),
                        correction.get("original"),
                        correction.get("corrected"),
                    )
                    == (d, old, a)
                    and correction.get("method") == CORRECTIONS[d, old, a],
                    "lost correction " + d,
                )
    for a in sorted({code for _, code in EXCLUDED}):
        hits = await cases(a)
        require(
            not hits.keys() & {DOCS[d] for d, target in EXCLUDED if target == a},
            "retired " + a,
        )
    return len(EXPECTED)


def check_graph(query):
    ns = "https://w3id.org/estleg/"
    prefix = f"PREFIX e: <{ns}> PREFIX g: <{ns}graph/> PREFIX d: <http://purl.org/dc/terms/> "
    rows = query(
        prefix
        + """SELECT ?doc ?act ?id ?celex ?ecli WHERE {
        GRAPH g:curia { ?doc d:references ?act ; a e:EUCourtDecision ;
            e:celexNumber ?id ; e:ecliIdentifier ?ecli . }
        GRAPH g:eurlex { ?act a e:EULegislation ; e:celexNumber ?celex . }
    }"""
    )
    found = set()
    for row in rows:
        d, a = row["id"]["value"], row["celex"]["value"]
        pair = (
            row["doc"]["value"].removeprefix(ns + "EUCJ_"),
            row["act"]["value"].removeprefix(ns + "EU_"),
        )
        if (d, a) in EXPECTED or pair in EXPECTED:
            require(
                row["doc"]["value"] == ns + "EUCJ_" + d
                and row["act"]["value"] == ns + "EU_" + a
                and row["ecli"]["value"] == DOCS[d],
                "wrong RDF identity",
            )
            found.add((d, a))
    require(found == EXPECTED, "unresolved graph references")

    def pairs(pattern):
        data = query(prefix + "SELECT ?d ?a WHERE { GRAPH g:curia { " + pattern + " } }")
        return {
            (r["d"]["value"].removeprefix(ns + "EUCJ_"), r["a"]["value"].removeprefix(ns + "EU_"))
            for r in data
        }

    require(EXPECTED <= pairs("?a ^d:references ?d"), "inverse references")
    for code, prop in PREDICATES.items():
        required = {(d, a) for d, a, _, _, tags in LINKS if code in tags}
        actual = pairs("?d d:references ?a ; e:" + prop + " ?a")
        require(required <= actual, "missing " + prop)
        if code == "I":
            require(actual & EXPECTED == required, "incorrect " + prop)
    values = " ".join(f"(e:EUCJ_{d} e:EU_{a})" for d, a in EXCLUDED)
    require(not pairs("VALUES (?d ?a) { " + values + " } ?d ?p ?a"), "retired graph target")
    return len(found)
