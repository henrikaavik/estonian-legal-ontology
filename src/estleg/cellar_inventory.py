"""Recheck CELEX gaps in a source inventory before accepting a shorter list.

The EUR-Lex primary-act query deliberately excludes corrections. Class-based
case-law listings can also miss earlier results. Only include a missing record
if CELLAR still provides an Estonian title for that exact CELEX identifier.
"""

from __future__ import annotations

import re
import time

from estleg.eurlex_common import sparql_query_with_retry


def confirm_titles(missing: set[str]) -> dict[str, str]:
    """Look up small batches, leaving unconfirmed identifiers for the loss check."""
    if len(missing) > 2000:
        raise ValueError("Unexpectedly large CELLAR gap, review the bulk query")
    if any(not re.fullmatch(r"[A-Za-z0-9._()-]+", key) for key in missing):
        raise ValueError("Invalid CELEX identifier")
    titles = {}
    # CELLAR replicas can return different inventories even with HTTP 200.
    # Retry only unconfirmed identifiers and keep the original bulk result.
    for attempt in range(3):
        keys = sorted(missing - titles.keys())
        if not keys:
            break
        for start in range(0, len(keys), 80):
            if attempt or start:
                time.sleep(1)
            batch = keys[start : start + 80]
            values = " ".join(f'"{key}"^^xsd:string' for key in batch)
            query = f"""PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>
                PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
                SELECT DISTINCT ?celex ?title WHERE {{
                    VALUES ?celex {{ {values} }}
                    ?work cdm:resource_legal_id_celex ?celex .
                    ?exp cdm:expression_belongs_to_work ?work ;
                        cdm:expression_uses_language <http://publications.europa.eu/resource/authority/language/EST> ;
                        cdm:expression_title ?title .
                }} # confirmation {attempt}"""
            for row in sparql_query_with_retry(query):
                key = row["celex"]["value"]
                title = row["title"]["value"].strip()
                if key not in batch or not title:
                    raise ValueError("Unexpected CELLAR confirmation")
                titles[key] = min(titles.get(key, title), title)
    return titles
