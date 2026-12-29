#!/usr/bin/env python3
"""
Fetch EU legislation from EUR-Lex via SPARQL and generate JSON-LD ontology files.

Data source: EUR-Lex SPARQL endpoint (https://publications.europa.eu/webapi/rdf/sparql)
Queries acts available in Estonian and verified directive targets of official references.

Generates:
  - krr_outputs/eurlex/eurlex_regulations_peep.json     (EU regulations)
  - krr_outputs/eurlex/eurlex_directives_peep.json      (EU directives)
  - krr_outputs/eurlex/eurlex_decisions_peep.json       (EU decisions)
  - krr_outputs/eurlex/eurlex_schema.json               (schema definitions)
  - krr_outputs/eurlex/eurlex_combined.jsonld            (all combined)
  - krr_outputs/eurlex/EURLEX_INDEX.json                 (registry)
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections.abc import Iterable
from datetime import date, datetime
from pathlib import Path

from estleg.curia_reference_review import BODY_REFERENCES
from estleg.ingest_overlay import (
    IngestLayer,
    add_replace_overlays_argument,
    log_replace_overlays_mode,
    prepare_write,
)
from estleg.estleg_common import (
    BUILD_EVALUATION_DATE,
    CONTEXT,
    mint_act_iri,
    save_json,
    title_langstrings,
)
from estleg.eurlex_common import (
    SPARQL_ENDPOINT,
    graph_act_title,
    sanitize_celex,
    sparql_query,
)
from estleg.eurlex_common import (
    sparql_query_with_retry as _sparql_query_with_retry,
)
from estleg.fetch_eurovoc_official import (
    fetch_official_subjects,
    load_cache as load_eurovoc_cache,
    save_cache as save_eurovoc_cache,
    stamp_official_subjects,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
KRR_DIR = REPO_ROOT / "krr_outputs"
EURLEX_DIR = KRR_DIR / "eurlex"

NS = "https://w3id.org/estleg/"

PAGE_SIZE = 5000
RATE_DELAY = 1.0  # seconds between SPARQL requests


# EU document types to query
EU_DOC_TYPES = {
    "regulation": {
        "cdm_class": "cdm:regulation",
        "type_id": "Regulation",
        "label_et": "EL määrus",
        "label_en": "EU Regulation",
        "description": "Euroopa Liidu määrus – otsekohaldatav õigusakt kõigis liikmesriikides.",
    },
    "directive": {
        "cdm_class": "cdm:directive",
        "type_id": "Directive",
        "label_et": "EL direktiiv",
        "label_en": "EU Directive",
        "description": "Euroopa Liidu direktiiv – liikmesriikide poolt ülevõetav õigusakt.",
    },
    "decision": {
        "cdm_class": "cdm:decision",
        "type_id": "Decision",
        "label_et": "EL otsus",
        "label_en": "EU Decision",
        "description": "Euroopa Liidu otsus – konkreetsele adressaadile suunatud siduv akt.",
    },
}

# CELEX sector/document-type override table (#394).
#
# The ``cdm:regulation`` query returns a small tail of records whose CELEX
# is NOT a sector-3 type-R regulation: sector-4 type-X (UN-ECE vehicle
# type-approval rules, e.g. ``42024X0211``) and sector-5 type-AP (European
# Parliament legislative positions, e.g. ``52025AP0047``). Typing these as
# ``EUDocType_Regulation`` is semantically wrong, so we route them to a
# distinct document-type individual keyed on ``(sector, type_letters)``.
#
# A CELEX is ``S YYYY T NNNN`` (sector digit, 4-digit year, 1–2 type
# letters, running number). Only the regulations query is reclassified —
# directives (all sector-3 L) and decisions (all sector-3 D) are clean.
EU_DOC_TYPE_OVERRIDES: dict[tuple[str, str], dict] = {
    ("4", "X"): {
        "type_id": "InternationalAgreement",
        "label_et": "rahvusvaheline kokkulepe",
        "label_en": "International Agreement",
        "description": (
            "Rahvusvaheline kokkulepe (CELEX-i sektor 4) — nt ÜRO Euroopa "
            "Majanduskomisjoni (UN-ECE) sõidukite tüübikinnituse eeskirjad."
        ),
    },
    ("5", "AP"): {
        "type_id": "ParliamentPosition",
        "label_et": "Euroopa Parlamendi seisukoht",
        "label_en": "European Parliament Position",
        "description": (
            "Euroopa Parlamendi seadusandlik seisukoht (CELEX-i sektor 5, "
            "tüüp AP) — ei ole jõustunud määrus."
        ),
    },
}

_CELEX_RE = re.compile(r"^(?P<sector>\d)\d{4}(?P<type>[A-Z]+)\d+")


def classify_eu_doc_type(celex: str, nominal_type_id: str) -> str | None:
    """Resolve the effective ``EUDocType`` id for a CELEX from the regulations query.

    Returns the document-type id (``"Regulation"``, ``"InternationalAgreement"``,
    ``"ParliamentPosition"``, …) to use for ``estleg:euDocumentType``, or
    ``None`` when the record is a non-Regulation CELEX with no override mapping
    (caller should drop it rather than mistype it as a Regulation).

    Only the regulations query (``nominal_type_id == "Regulation"``) is
    reclassified; directives/decisions pass through unchanged because the
    upstream ``cdm:directive``/``cdm:decision`` queries are sector-3-clean
    (#394). A regulations record is only typed ``Regulation`` when its CELEX
    actually matches a sector-3 type-R pattern (``^3\\d{4}R``).
    """
    if nominal_type_id != "Regulation":
        return nominal_type_id

    m = _CELEX_RE.match(celex or "")
    if m is not None and m.group("sector") == "3" and m.group("type") == "R":
        return "Regulation"

    # Non-sector-3-R record routed through the regulations query: map it to a
    # distinct type if known, else signal the caller to drop it.
    if m is not None:
        override = EU_DOC_TYPE_OVERRIDES.get((m.group("sector"), m.group("type")))
        if override is not None:
            return override["type_id"]

    return None


def _node_types(node: dict) -> list[str]:
    raw = node.get("@type", [])
    return [raw] if isinstance(raw, str) else list(raw)


def retarget_non_regulation_types(graph: list) -> int:
    """Rewrite ``euDocumentType`` on legislation nodes using CELEX sector/type.

    Sector-4 type-X → InternationalAgreement; sector-5 type-AP →
    ParliamentPosition. Real ``^3\\d{4}R`` regulations are left alone.
    Returns the number of nodes whose type changed (#394).
    """
    changed = 0
    for node in graph:
        if not isinstance(node, dict):
            continue
        if "estleg:EULegislation" not in _node_types(node):
            continue
        celex = node.get("estleg:celexNumber")
        if not isinstance(celex, str) or not celex:
            continue
        effective = classify_eu_doc_type(celex, "Regulation")
        if not effective or effective == "Regulation":
            continue
        new_id = f"estleg:EUDocType_{effective}"
        current = node.get("estleg:euDocumentType")
        cur_id = current.get("@id") if isinstance(current, dict) else current
        if cur_id != new_id:
            node["estleg:euDocumentType"] = {"@id": new_id}
            changed += 1
    return changed


def ensure_override_type_individuals(graph: list) -> int:
    """Append missing EUDocType individuals for the #394 override types."""
    have = {
        n.get("@id")
        for n in graph
        if isinstance(n, dict) and isinstance(n.get("@id"), str)
    }
    added = 0
    by_id = {n["@id"]: n for n in generate_schema_nodes() if "@id" in n}
    for override in EU_DOC_TYPE_OVERRIDES.values():
        iri = f"estleg:EUDocType_{override['type_id']}"
        if iri in have:
            continue
        node = by_id.get(iri)
        if node is not None:
            graph.append(node)
            added += 1
    return added


def strip_doc_type_declarations(graph: list) -> int:
    """Drop ``estleg:EUDocType_*`` T-Box individuals from an A-Box graph.

    The document-type individuals are declared once, in the controlled
    vocabulary and ``eurlex_schema.json`` (SKOS concepts in
    ``estleg:EUDocumentTypeScheme``, #709). A copy inside a peep is a
    divergent duplicate the parity gate reports as ``@type`` drift; acts only
    reference the type by ``{"@id": ...}``. Returns the number removed.
    """
    if not isinstance(graph, list):
        return 0
    kept = [
        n for n in graph
        if not (
            isinstance(n, dict)
            and str(n.get("@id", "")).startswith("estleg:EUDocType_")
            and "estleg:EUDocumentType" in _node_types(n)
        )
    ]
    removed = len(graph) - len(kept)
    graph[:] = kept
    return removed


# EU institution mapping (corporate-body authority code → labels)
EU_INSTITUTIONS = {
    "COM": ("EuropeanCommission", "Euroopa Komisjon", "European Commission"),
    "CONSIL": ("CouncilOfEU", "Euroopa Liidu Nõukogu", "Council of the European Union"),
    "EP": ("EuropeanParliament", "Euroopa Parlament", "European Parliament"),
    "ECB": ("EuropeanCentralBank", "Euroopa Keskpank", "European Central Bank"),
    "SANTE": ("DG_SANTE", "Tervise ja toiduohutuse peadirektoraat", "DG Health and Food Safety"),
    "MARE": ("DG_MARE", "Merenduse ja kalanduse peadirektoraat", "DG Maritime Affairs and Fisheries"),
    "GROW": ("DG_GROW", "Siseturu peadirektoraat", "DG Internal Market"),
    "COMP": ("DG_COMP", "Konkurentsi peadirektoraat", "DG Competition"),
    "AGRI": ("DG_AGRI", "Põllumajanduse peadirektoraat", "DG Agriculture"),
    "ENV": ("DG_ENV", "Keskkonna peadirektoraat", "DG Environment"),
    "ENER": ("DG_ENER", "Energia peadirektoraat", "DG Energy"),
}


def sparql_query_with_retry(
    query: str, *, retries: int = 3, backoff: float = 2.0
) -> list[dict]:
    # Forwards to the shared helper, but resolves ``sparql_query`` from
    # this module so tests that monkeypatch it on this module still take
    # effect.
    return _sparql_query_with_retry(
        query, query_fn=sparql_query, retries=retries, backoff=backoff
    )


def fetch_legislation_type(
    cdm_class: str, *, allow_partial: bool = False
) -> tuple[list[dict], bool]:
    """
    Fetch all legislation of a given type with Estonian translations.
    Uses OFFSET/LIMIT pagination. Deduplicates by CELEX.

    Returns ``(items, partial)`` where ``partial`` is ``True`` iff the
    sweep stopped early due to terminal SPARQL failure under
    ``allow_partial``. Without ``allow_partial``, terminal failures
    propagate as ``RuntimeError`` so the run exits non-zero rather than
    silently truncating the dataset.
    """
    by_celex: dict[str, dict] = {}
    offset = 0
    partial = False

    while True:
        # ``cdm:directive_date_transposition`` only exists on directive
        # works; including it as an OPTIONAL for the other types is a
        # no-op (it simply never binds). It is the transposition deadline
        # surfaced as ``estleg:transpositionDeadline`` (#96).
        query = f"""
PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>

SELECT DISTINCT ?work ?celex ?title ?title_en ?date ?inforce ?eli ?author ?deadline WHERE {{
  ?work a {cdm_class} .
  ?work cdm:resource_legal_id_celex ?celex .
  ?exp cdm:expression_belongs_to_work ?work .
  ?exp cdm:expression_uses_language <http://publications.europa.eu/resource/authority/language/EST> .
  ?exp cdm:expression_title ?title .
  OPTIONAL {{
    ?exp_en cdm:expression_belongs_to_work ?work .
    ?exp_en cdm:expression_uses_language <http://publications.europa.eu/resource/authority/language/ENG> .
    ?exp_en cdm:expression_title ?title_en .
  }}
  OPTIONAL {{ ?work cdm:work_date_document ?date }}
  OPTIONAL {{ ?work cdm:resource_legal_in-force ?inforce }}
  OPTIONAL {{ ?work cdm:resource_legal_eli ?eli }}
  OPTIONAL {{ ?work cdm:work_created_by_agent ?author }}
  OPTIONAL {{ ?work cdm:directive_date_transposition ?deadline }}
}} ORDER BY ?work LIMIT {PAGE_SIZE} OFFSET {offset}
"""
        print(f"    Fetching offset {offset}...")
        try:
            bindings = sparql_query_with_retry(query)
        except Exception as e:
            if allow_partial:
                print(f"    ERROR at offset {offset} (partial run): {e}")
                partial = True
                break
            raise

        if not bindings:
            break

        _merge_legislation_rows(by_celex, bindings)

        if len(bindings) < PAGE_SIZE:
            break

        offset += PAGE_SIZE
        time.sleep(RATE_DELAY)

    return list(by_celex.values()), partial


def _merge_legislation_rows(by_celex: dict[str, dict], bindings: list[dict]) -> None:
    """Merge one CELLAR result page by CELEX, preserving bulk-query order."""
    for b in bindings:
        celex = b.get("celex", {}).get("value", "")
        if not celex:
            continue

        deadline = b.get("deadline", {}).get("value", "")
        if not _is_valid_iso_date(deadline):
            deadline = ""
        force = b.get("inforce", {}).get("value", "")
        title = b.get("title", {}).get("value", "").strip()
        if celex in by_celex:
            item = by_celex[celex]
            # Select the same Estonian variant as the source listing,
            # independent of SPARQL result order and before truncation.
            if title and (not item["title"] or title < item["title"]):
                item["title"] = title
            # Merge author into existing item
            author_uri = b.get("author", {}).get("value", "")
            if author_uri and "/authority/country/" not in author_uri:
                author_code = author_uri.split("/")[-1]
                if author_code not in item["authors"]:
                    item["authors"].append(author_code)
            # A directive may carry several ``directive_date_transposition``
            # values (corrigenda). Keep the earliest so the node has a
            # single deterministic deadline.
            current_deadline = item["transposition_deadline"]
            if deadline and (not current_deadline or deadline < current_deadline):
                item["transposition_deadline"] = deadline
            # A missing statement on the first row cannot overrule
            # explicit evidence from another author or expression.
            previous = _force_status(item["in_force"])
            status = _force_status(force)
            if status is not None:
                if previous is not None and previous != status:
                    raise ValueError(f"Conflicting CELLAR legal force for {celex}")
                if previous is None:
                    item["in_force"] = force
            title_en = b.get("title_en", {}).get("value", "")
            if title_en and not item.get("title_en"):
                item["title_en"] = title_en
            continue

        author_uri = b.get("author", {}).get("value", "")
        # A country can be a co-author in CELLAR but is not an EU institution.
        author_code = (
            author_uri.split("/")[-1] if author_uri and "/authority/country/" not in author_uri else ""
        )

        by_celex[celex] = {
            "celex": celex,
            "cellar_uri": b.get("work", {}).get("value", ""),
            "title": title,
            "title_en": b.get("title_en", {}).get("value", ""),
            "date": b.get("date", {}).get("value", ""),
            "in_force": force,
            "eli": b.get("eli", {}).get("value", ""),
            "authors": [author_code] if author_code else [],
            "transposition_deadline": deadline,
        }


_DIRECTIVE_ID = re.compile(r"3[0-9]{4}L[0-9]{4}")
CELLAR_WORK = re.compile(
    r"http://publications\.europa\.eu/resource/cellar/"
    r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}"
)

# Match the Estonian NIM and CURIA imports, including the latter's court
# classes and sectors. A mention in a free-text judgment title is insufficient.
_COURT_REFERENCE = """
    ?case %s ?work ;
          cdm:resource_legal_id_celex ?court .
    { { ?case a cdm:case-law } UNION { ?case a cdm:judgement }
      UNION { ?case a cdm:opinion_advocate-general }
      UNION { ?case a cdm:order_cjeu } UNION { ?case a cdm:opinion_cjeu } }
    FILTER(STRSTARTS(?court, "6") || STRSTARTS(?court, "E"))
    ?opinion cdm:expression_belongs_to_work ?case ;
             cdm:expression_uses_language <http://publications.europa.eu/resource/authority/language/EST> ;
             cdm:expression_title ?title .
"""
_REFERENCE_SOURCES = {
    "NIM": """
    ?nim cdm:measure_national_implementing_implemented_by_country <http://publications.europa.eu/resource/authority/country/EST> ;
         cdm:measure_national_implementing_implements_directive ?work .
    """,
    "CURIA interpretations": _COURT_REFERENCE % "cdm:case-law_interpretes_resource_legal",
    "CURIA citations": _COURT_REFERENCE % "cdm:work_cites_work",
}


def _referenced_directives() -> set[str]:
    # The reviewed court references are absent from both CDM relationships.
    # Ask CELLAR for the actual directive work, title and status on every run.
    result = set(BODY_REFERENCES)
    for name, relation in _REFERENCE_SOURCES.items():
        # Start from directives. Joining all citations first can exhaust
        # the public endpoint's time limit before it returns any rows.
        rows = sparql_query_with_retry(f"""
PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>
SELECT DISTINCT ?celex WHERE {{
    ?work a cdm:directive ; cdm:resource_legal_id_celex ?celex .
    FILTER(REGEX(str(?celex),"^{_DIRECTIVE_ID.pattern}$"))
    FILTER NOT EXISTS {{
      ?et cdm:expression_belongs_to_work ?work ;
          cdm:expression_uses_language <http://publications.europa.eu/resource/authority/language/EST> ;
          cdm:expression_title ?title_et .
    }}
    FILTER EXISTS {{ {relation} }}
}} LIMIT 10000""")
        if not rows or len(rows) >= 10000:
            raise ValueError(f"Empty or capped CELLAR directive references for {name}")
        for row in rows:
            key = row["celex"]["value"]
            if not _DIRECTIVE_ID.fullmatch(key):
                raise ValueError(f"Invalid directive reference from {name}")
            result.add(key)
    return result


def _ntm_references(root: Path) -> set[str]:
    """Retry unresolved RT references and retain resolved ones on later sweeps."""
    path = root / "reports" / "ntm_directives.json"
    if not path.exists():
        return set()
    report = json.loads(path.read_bytes())
    ids = set(report.get("last_run", {}).get("directives_not_in_eurlex", []))
    for act in report.get("acts", []):
        ids.update(iri.removeprefix("estleg:EU_") for iri in act["asserted"])
    return {key for key in ids if _DIRECTIVE_ID.fullmatch(key)}


def fetch_referenced_directives(present: set[str], root: Path) -> list[dict]:
    """Resolve missing primary directives without relaxing the Estonian bulk query.

    Require a typed work, an English title and no Estonian title. A missing
    bulk row that actually has an Estonian title must not be hidden here.
    """
    required = _referenced_directives() - present
    keys = sorted(required | (_ntm_references(root) - present))
    found: dict[str, dict] = {}
    for start in range(0, len(keys), 60):
        if start:
            time.sleep(RATE_DELAY)
        batch = keys[start : start + 60]
        values = " ".join(f'"{key}"^^xsd:string' for key in batch)
        rows = sparql_query_with_retry(f"""
PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
SELECT DISTINCT ?work ?celex ?title_en ?date ?inforce ?eli ?author ?deadline WHERE {{
  VALUES ?celex {{ {values} }}
  ?work a cdm:directive ; cdm:resource_legal_id_celex ?celex .
  ?en cdm:expression_belongs_to_work ?work ;
      cdm:expression_uses_language <http://publications.europa.eu/resource/authority/language/ENG> ;
      cdm:expression_title ?title_en .
  FILTER NOT EXISTS {{
    ?et cdm:expression_belongs_to_work ?work ;
        cdm:expression_uses_language <http://publications.europa.eu/resource/authority/language/EST> ;
        cdm:expression_title ?title_et .
  }}
  OPTIONAL {{ ?work cdm:work_date_document ?date }}
  OPTIONAL {{ ?work cdm:resource_legal_in-force ?inforce }}
  OPTIONAL {{ ?work cdm:resource_legal_eli ?eli }}
  OPTIONAL {{ ?work cdm:work_created_by_agent ?author }}
  OPTIONAL {{ ?work cdm:directive_date_transposition ?deadline }}
}} ORDER BY ?celex ?title_en ?author ?deadline""")
        works = {}
        for row in rows:
            key = row["celex"]["value"]
            work = row["work"]["value"]
            if (
                key not in batch
                or not CELLAR_WORK.fullmatch(work)
                or not row["title_en"]["value"].strip()
                or works.setdefault(key, work) != work
            ):
                raise ValueError(f"Invalid CELLAR directive result for {key}")
        _merge_legislation_rows(found, rows)
        for key in works:
            found[key]["reference_only"] = True
    if missing := required - found.keys():
        raise ValueError(f"Unresolved CELLAR directive references: {sorted(missing)}")
    return [found[key] for key in sorted(found)]


def reference_url(celex: str) -> str:
    if not _DIRECTIVE_ID.fullmatch(celex):
        raise ValueError(f"Invalid directive CELEX: {celex}")
    return f"https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:{celex}"


def attach_official_eurovoc(
    items: list[dict], cache: dict[str, list[str]]
) -> dict[str, int]:
    """Set ``item["eurovoc_ids"]`` from CELLAR (#699), filling ``cache``."""
    # Keep typed VALUES lists within the endpoint's accepted request size.
    subjects, stats = fetch_official_subjects(
        [item["celex"] for item in items if item.get("celex")], cache=cache, batch_size=80
    )
    for item in items:
        ids = subjects.get(item.get("celex", ""))
        if ids:
            item["eurovoc_ids"] = ids
    with_subjects = sum(1 for item in items if item.get("eurovoc_ids"))
    print(f"  Official EuroVoc: {with_subjects}/{len(items)} acts ({stats})")
    return stats


# #709: document-type individuals are SKOS concepts in
# estleg:EUDocumentTypeScheme, typed exactly as in controlled_vocabulary.jsonld.
EU_DOC_TYPE_NODE_TYPES: tuple[str, ...] = (
    "owl:NamedIndividual", "estleg:EUDocumentType", "skos:Concept",
)
EU_DOC_TYPE_SCHEME_REFS: dict[str, dict[str, str]] = {
    "skos:inScheme": {"@id": "estleg:EUDocumentTypeScheme"},
    "skos:topConceptOf": {"@id": "estleg:EUDocumentTypeScheme"},
}


def generate_schema_nodes() -> list[dict]:
    """Generate OWL schema nodes for EU legislation."""
    nodes: list[dict] = [
        # EULegislation class
        {
            "@id": "estleg:EULegislation",
            "@type": ["owl:Class"],
            "rdfs:label": {"@value": "EL õigusakt (EU Legislation)", "@language": "et"},
            "rdfs:comment": {"@value": "Euroopa Liidu õigusakt — määrus, direktiiv või otsus.", "@language": "et"},
            "dc:description": {"@value": "A European Union legal act — regulation, directive, or decision.", "@language": "en"},
        },
        # EUDocumentType class
        {
            "@id": "estleg:EUDocumentType",
            "@type": ["owl:Class"],
            "rdfs:label": {"@value": "EL õigusakti liik (EU Document Type)", "@language": "et"},
            "rdfs:comment": {"@value": "Euroopa Liidu õigusakti klassifikatsioon.", "@language": "et"},
        },
        # EUInstitution class
        {
            "@id": "estleg:EUInstitution",
            "@type": ["owl:Class"],
            "rdfs:label": {"@value": "EL institutsioon (EU Institution)", "@language": "et"},
            "rdfs:comment": {"@value": "Euroopa Liidu institutsioon või organ, mis on õigusakti autor.", "@language": "et"},
        },
    ]

    # Document type individuals
    for doc_key, doc_info in EU_DOC_TYPES.items():
        nodes.append({
            "@id": f"estleg:EUDocType_{doc_info['type_id']}",
            "@type": list(EU_DOC_TYPE_NODE_TYPES),
            **EU_DOC_TYPE_SCHEME_REFS,
            "rdfs:label": {"@value": doc_info["label_et"], "@language": "et"},
            "skos:prefLabel": {"@value": doc_info["label_en"], "@language": "en"},
            "rdfs:comment": {"@value": doc_info["description"], "@language": "et"},
        })

    # Override document-type individuals (#394): distinct types for the
    # sector-4/sector-5 records that arrive through the regulations query but
    # are NOT sector-3 type-R regulations. Declared here so the
    # ``estleg:euDocumentType`` references emitted by ``legislation_to_node``
    # resolve to a defined individual. Sorted by type_id for byte-stable output.
    for override in sorted(
        EU_DOC_TYPE_OVERRIDES.values(), key=lambda o: o["type_id"]
    ):
        nodes.append({
            "@id": f"estleg:EUDocType_{override['type_id']}",
            "@type": list(EU_DOC_TYPE_NODE_TYPES),
            **EU_DOC_TYPE_SCHEME_REFS,
            "rdfs:label": {"@value": override["label_et"], "@language": "et"},
            "skos:prefLabel": {"@value": override["label_en"], "@language": "en"},
            "rdfs:comment": {"@value": override["description"], "@language": "et"},
        })

    # Institution individuals
    for code, (inst_id, label_et, label_en) in EU_INSTITUTIONS.items():
        nodes.append({
            "@id": f"estleg:EUInst_{inst_id}",
            "@type": ["owl:NamedIndividual", "estleg:EUInstitution"],
            "rdfs:label": {"@value": label_et, "@language": "et"},
            "skos:prefLabel": {"@value": label_en, "@language": "en"},
            "estleg:euInstitutionCode": code,
        })

    # Object properties
    nodes.extend([
        {
            "@id": "estleg:euDocumentType",
            "@type": ["owl:ObjectProperty"],
            "rdfs:label": {"@value": "EL õigusakti liik", "@language": "et"},
            "rdfs:domain": {"@id": "estleg:EULegislation"},
            "rdfs:range": {"@id": "estleg:EUDocumentType"},
        },
        {
            "@id": "estleg:euInstitution",
            "@type": ["owl:ObjectProperty"],
            "rdfs:label": {"@value": "EL institutsioon", "@language": "et"},
            "rdfs:domain": {"@id": "estleg:EULegislation"},
            "rdfs:range": {"@id": "estleg:EUInstitution"},
            "rdfs:comment": {"@value": "The EU institution that authored or adopted the legal act.", "@language": "en"},
        },
    ])

    # Datatype properties
    nodes.extend([
        {
            "@id": "estleg:celexNumber",
            "@type": ["owl:DatatypeProperty"],
            "rdfs:label": "CELEX number",
            "rdfs:domain": {"@id": "estleg:EULegislation"},
            "rdfs:range": {"@id": "xsd:string"},
            "rdfs:comment": {"@value": "CELEX identifier for the EU legal act (e.g., 32016R0679).", "@language": "en"},
        },
        {
            "@id": "estleg:eliIdentifier",
            "@type": ["owl:DatatypeProperty"],
            "rdfs:label": {"@value": "ELI identifikaator", "@language": "et"},
            "rdfs:domain": {"@id": "estleg:EULegislation"},
            "rdfs:range": {"@id": "xsd:anyURI"},
            # #610: kept as an xsd:anyURI literal for string consumers; the SAME
            # canonical URI is ALSO emitted as an ``owl:sameAs`` object-link on
            # each act (see ``legislation_to_node``) so follow-your-nose
            # dereference into the EU ELI register actually works.
            "rdfs:comment": {"@value": "European Legislation Identifier (ELI) URI. Also emitted as owl:sameAs for dereference.", "@language": "en"},
        },
        {
            "@id": "estleg:eurLexLink",
            "@type": ["owl:DatatypeProperty"],
            "rdfs:label": "EUR-Lex link",
            "rdfs:domain": {"@id": "estleg:EULegislation"},
            "rdfs:range": {"@id": "xsd:anyURI"},
            "rdfs:comment": {"@value": "Link to the legal act in EUR-Lex (English for reference-only directives).", "@language": "en"},
        },
        {
            "@id": "estleg:documentDate",
            "@type": ["owl:DatatypeProperty"],
            "rdfs:label": {"@value": "dokumendi kuupäev", "@language": "et"},
            "rdfs:domain": {"@id": "estleg:EULegislation"},
            "rdfs:range": {"@id": "xsd:date"},
            "rdfs:comment": {"@value": "Date of the legal act.", "@language": "en"},
        },
        # NOTE: ``estleg:transpositionDeadline`` (#96) is a corpus-wide
        # reusable property declared in ``controlled_vocabulary.jsonld`` — not
        # here — so it is defined exactly once (re-declaring it in this
        # subcorpus schema would trip ``validate_all.validate_id_uniqueness``).
        {
            "@id": "estleg:inForce",
            "@type": ["owl:DatatypeProperty"],
            "rdfs:label": {"@value": "jõus", "@language": "et"},
            "rdfs:domain": {"@id": "estleg:EULegislation"},
            "rdfs:range": {"@id": "xsd:boolean"},
            "rdfs:comment": {"@value": "Whether the legal act is currently in force.", "@language": "en"},
        },
    ])

    return nodes


def _force_status(value: object) -> bool | None:
    token = str(value).strip().casefold()
    if token in {"0", "false", "no", "n"}:
        return False
    if token in {"1", "true", "yes", "y"}:
        return True
    return None


def is_in_force_value(value: object) -> bool:
    """Best-effort coercion of EUR-Lex ``in_force`` payloads to a Python bool.

    EUR-Lex returns this field as ``"1"``/``"0"``, ``"true"``/``"false"``,
    or occasionally upper-case (``"TRUE"``) — and the field can be entirely
    absent, in which case our SPARQL extractor leaves an empty string or
    ``None`` on the item dict. The previous implementation called
    ``str(None)`` and treated ``"none"`` as truthy-on-equality (which it
    isn't), masking a bug class where missing values silently became
    ``False`` only because ``"none" not in {"1", "true"}``. Make the
    semantics explicit so callers can rely on them.
    """
    return _force_status(value) is True


def _is_valid_iso_date(value: object) -> bool:
    """Return ``True`` iff ``value`` is a strict ``YYYY-MM-DD`` date string.

    Guards ``estleg:documentDate``/``estleg:transpositionDeadline`` against
    the malformed/partial dates CELLAR occasionally serves; an unchecked
    value would emit a syntactically invalid ``xsd:date`` literal and break
    downstream SHACL. Mirrors the court-decision generator's ``decisionDate``
    guard (#394). Also rejects years outside 1900..2100 so CELLAR's
    1001-01-01 / 1002-02-02 null sentinels are omitted rather than typed
    as xsd:date (#352).
    """
    if not isinstance(value, str):
        return False
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return False
    return 1900 <= parsed.year <= 2100


# #607(b): the ELI canonical URI -> its *natural id* segment. An ELI URI is
# ``http(s)://data.europa.eu/eli/<natural-id>/oj`` (the ``/oj`` OJ-version suffix
# is optional), where the natural id is e.g. ``reg/2008/15`` or
# ``reg_impl/2013/1247``. ``eli:id_local`` is meant to hold this natural id, NOT
# the CELEX (which lives in ``estleg:celexNumber``). Returns ``None`` for a URI
# that is not on the ELI host so callers can fall back rather than mislabel.
_ELI_URI_RE = re.compile(
    r"^https?://data\.europa\.eu/eli/(?P<natural>.+?)(?:/oj)?$"
)


def eli_natural_id(eli_uri: str) -> str | None:
    """Extract the ELI natural id (``reg/2008/15``) from an ELI canonical URI.

    Returns ``None`` when ``eli_uri`` is empty or not an ``data.europa.eu/eli``
    URI, so the caller can keep its existing fallback (CELEX) instead of writing
    a malformed local id.
    """
    if not eli_uri:
        return None
    match = _ELI_URI_RE.match(eli_uri.strip())
    if not match:
        return None
    natural = match.group("natural").strip("/")
    return natural or None


def legislation_to_node(item: dict, type_id: str) -> dict | None:
    """Convert a legislation dict to a JSON-LD node.

    Returns ``None`` when the record must be dropped — specifically, a
    non-sector-3-R CELEX that arrived through the regulations query with no
    override mapping (#394). Callers skip ``None`` rather than emitting a
    mistyped Regulation node.
    """
    # #394: resolve the effective document type from the CELEX sector/type
    # rather than blindly trusting the query's nominal ``type_id``. The
    # regulations query returns sector-4 (UN-ECE type-X) and sector-5 (EP
    # type-AP) records that must not be typed ``EUDocType_Regulation``.
    effective_type_id = classify_eu_doc_type(item["celex"], type_id)
    if effective_type_id is None:
        print(
            f"  WARNING: dropping non-Regulation CELEX {item['celex']!r} "
            f"returned by the {type_id} query (no override mapping)",
            file=sys.stderr,
        )
        return None

    safe_celex = sanitize_celex(item["celex"])
    title_et = graph_act_title(item["title"])
    title_en = graph_act_title(item.get("title_en") or "")
    # Keep historical plain Estonian titles (#697) and tag multilingual
    # titles (#510). An English-only reference never gets an Estonian tag.
    node: dict = {
        "@id": f"estleg:EU_{safe_celex}",
        "@type": ["owl:NamedIndividual", "estleg:EULegislation"],
        "rdfs:label": {"@value": title_et, "@language": "et"} if title_en else title_et,
        "dcterms:title": title_langstrings(title_et, title_en) if title_en else title_et,
        "estleg:celexNumber": item["celex"],
        "estleg:euDocumentType": {"@id": f"estleg:EUDocType_{effective_type_id}"},
    }

    eurlex_link = f"https://eur-lex.europa.eu/legal-content/ET/TXT/?uri=CELEX:{item['celex']}"
    if item.get("reference_only"):
        if (effective_type_id != "Directive" or title_et or not title_en
                or not CELLAR_WORK.fullmatch(item["cellar_uri"])):
            raise ValueError(f"Invalid reference-only directive: {item['celex']}")
        eurlex_link = reference_url(item["celex"])
        node["rdfs:label"] = node["dcterms:title"] = {"@value": title_en, "@language": "en"}
    node["estleg:eurLexLink"] = {"@value": eurlex_link, "@type": "xsd:anyURI"}

    # Canonical source URI (CELEX-based)
    node["dcterms:source"] = {"@id": f"http://publications.europa.eu/resource/celex/{item['celex']}"}

    # owl:sameAs to the canonical external resources. The CELEX CELLAR URI is
    # always available; the ELI canonical URI is appended below when the act has
    # an ELI (#610) so ``?act owl:sameAs ?eurlexResource`` dereferences both the
    # CELLAR and ELI register entries instead of only CELLAR. Built as a list so
    # multiple external identities coexist without one clobbering the other.
    same_as: list[dict] = [
        {"@id": f"http://publications.europa.eu/resource/celex/{item['celex']}"}
    ]

    if item.get("reference_only"):
        same_as.append({"@id": item["cellar_uri"]})

    # ELI
    eli_uri = item.get("eli")
    if eli_uri:
        node["estleg:eliIdentifier"] = {"@value": eli_uri, "@type": "xsd:anyURI"}
        # #610: the ELI canonical URI is a real, resolvable Linked-Data resource
        # — emit it as an owl:sameAs object-link too (not only the dead anyURI
        # literal) so the act is actually joined to the EU ELI register.
        same_as.append({"@id": eli_uri})
        # #607(b): the ELI *natural id* (``reg/2008/15``) is the value
        # ``eli:id_local`` is meant to carry — NOT the CELEX, which lives in
        # ``estleg:celexNumber``. Derive it from the ELI URI.
        natural = eli_natural_id(eli_uri)
        node["eli:id_local"] = natural if natural is not None else item["celex"]
    else:
        # No ELI URI to derive from. Keep CELEX as the local id (#607(b) "at
        # minimum stop mislabelling" — there is no ELI natural id available).
        node["eli:id_local"] = item["celex"]

    node["owl:sameAs"] = same_as if len(same_as) > 1 else same_as[0]

    # Date — validate before emitting an ``xsd:date`` literal. CELLAR has
    # served malformed/partial dates; an unchecked value breaks downstream
    # SHACL. Mirrors the ``documentDate`` guard in
    # ``generate_eu_court_decisions.py`` (skip + log, keep the rest of the
    # node).
    raw_date = item.get("date")
    if raw_date:
        if _is_valid_iso_date(raw_date):
            node["estleg:documentDate"] = {"@value": raw_date, "@type": "xsd:date"}
        else:
            print(
                f"  WARNING: skipping non-YYYY-MM-DD documentDate "
                f"{raw_date!r} for CELEX {item['celex']}",
                file=sys.stderr,
            )

    # Transposition deadline (directives ONLY). The SPARQL
    # ``cdm:directive_date_transposition`` predicate only binds on directive
    # works, but we guard on the document type rather than trusting that
    # CELLAR modelling assumption: a stray deadline on a regulation/decision
    # node is semantically wrong, so a non-directive never gets one (#288).
    # Many directives also have none, so emit only when present (#96). The
    # value is validated the same way as ``documentDate`` (skip + log).
    if effective_type_id == "Directive" and item.get("transposition_deadline"):
        raw_deadline = item["transposition_deadline"]
        if _is_valid_iso_date(raw_deadline):
            node["estleg:transpositionDeadline"] = {
                "@value": raw_deadline,
                "@type": "xsd:date",
            }
        else:
            print(
                f"  WARNING: skipping non-YYYY-MM-DD transpositionDeadline "
                f"{raw_deadline!r} for CELEX {item['celex']}",
                file=sys.stderr,
            )

    # In-force status
    force = _force_status(item.get("in_force"))
    if force is not None:
        in_force_bool = "true" if force else "false"
        node["estleg:inForce"] = {"@value": in_force_bool, "@type": "xsd:boolean"}

    if item.get("estonia_relevant"):
        node["estleg:estoniaRelevant"] = dict(ESTONIA_RELEVANT_TRUE)

    # Institutions
    if item.get("authors"):
        inst_refs = []
        # Authors accumulate in SPARQL endpoint row order, which can differ
        # between runs; sort (de-duplicated) so multi-author ``euInstitution``
        # output is byte-stable across regenerations (#288).
        for author_code in sorted(set(item["authors"])):
            if author_code in EU_INSTITUTIONS:
                inst_id = EU_INSTITUTIONS[author_code][0]
                inst_refs.append({"@id": f"estleg:EUInst_{inst_id}"})
            else:
                inst_refs.append({"@id": f"estleg:EUInst_{sanitize_celex(author_code)}"})

        if len(inst_refs) == 1:
            node["estleg:euInstitution"] = inst_refs[0]
        elif inst_refs:
            node["estleg:euInstitution"] = inst_refs

    # #699: official EuroVoc subjects from CELLAR
    # (``cdm:work_is_about_concept_eurovoc``), resolved by a separate batched
    # query in ``main`` so the paginated sweep above is not multiplied by the
    # ~6 descriptors per act. Marked ``estleg:subjectSource "cellar"``.
    if item.get("eurovoc_ids"):
        stamp_official_subjects(node, item["eurovoc_ids"])

    return node


# #697: what the EUR-Lex SPARQL ingest owns on the per-type peeps. Overlay
# keys survive a re-fetch: ``estleg:transposedBy`` / ``transpositionStatus``
# (generate_transposition_mapping), ``estleg:estoniaRelevant`` (#527 lens),
# and EuroVoc subjects when CELLAR returns none this run (stamp_official_
# subjects already replaces them when it does).
EURLEX_INGEST_LAYER = IngestLayer(
    name="generate_eu_legislation",
    raw_keys=frozenset(
        {
            "rdfs:label",
            "dc:description",
            "dc:source",
            "dcterms:title",
            "dcterms:source",
            "owl:sameAs",
            "eli:id_local",
            "estleg:celexNumber",
            "estleg:euDocumentType",
            "estleg:eurLexLink",
            "estleg:eliIdentifier",
            "estleg:documentDate",
            "estleg:transpositionDeadline",
            "estleg:inForce",
            "estleg:euInstitution",
        }
    ),
    raw_node_types=frozenset(
        {"estleg:EULegislation", "owl:Ontology", "estleg:EUDocumentType"}
    ),
)


def type_peep_header(doc_info: dict, item_count: int) -> dict:
    """The ``owl:Ontology`` header node of one ``eurlex_<type>s_peep.json``."""
    return {
        "@id": mint_act_iri(f"EURlex_{doc_info['type_id']}s"),
        "@type": ["owl:Ontology"],
        "rdfs:label": f"EL {doc_info['label_et'].lower()} – kõik ({item_count})",
        "dc:description": (
            "ELi direktiivid EUR-Lexist, sh viidatud direktiivid ingliskeelse pealkirjaga."
            if doc_info["type_id"] == "Directive"
            else f"Euroopa Liidu {doc_info['label_et'].lower()} eesti keeles EUR-Lexist."
        ),
        "dc:source": "EUR-Lex – eur-lex.europa.eu",
    }


def build_type_doc(doc_info: dict, items: list[dict]) -> dict:
    """Raw-layer peep for one EU document type from SPARQL rows (#697). Pure."""
    graph: list[dict] = [type_peep_header(doc_info, len(items))]
    for item in items:
        node = legislation_to_node(item, doc_info["type_id"])
        if node is not None:  # #394: skip dropped non-Regulation CELEX
            graph.append(node)
    return {"@context": CONTEXT, "@graph": graph}


def write_type_peep(
    out_path: Path, doc: dict, *, replace_overlays: bool = False
) -> dict:
    """Persist a per-type peep, keeping the existing overlay (#697)."""
    merged, _report = prepare_write(
        out_path, doc, EURLEX_INGEST_LAYER, replace_overlays=replace_overlays
    )
    save_json(out_path, merged)
    return merged


def _node_doc_type_id(node: dict) -> str | None:
    """Extract the effective ``EUDocType`` id suffix from an emitted node.

    Returns e.g. ``"Regulation"`` / ``"InternationalAgreement"`` from a node's
    ``estleg:euDocumentType`` ``{"@id": "estleg:EUDocType_<Type>"}`` reference,
    or ``None`` if the property is missing/malformed.
    """
    ref = node.get("estleg:euDocumentType")
    if not isinstance(ref, dict):
        return None
    doc_id = ref.get("@id")
    prefix = "estleg:EUDocType_"
    if isinstance(doc_id, str) and doc_id.startswith(prefix):
        return doc_id[len(prefix):]
    return None


def _node_in_force(node: dict) -> bool | None:
    """Preserve the distinction between an explicit false and no CELLAR statement."""
    ref = node.get("estleg:inForce")
    raw = ref.get("@value") if isinstance(ref, dict) else ref
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        return {"true": True, "false": False, "1": True, "0": False}.get(raw.strip().casefold())
    return None


def count_emitted_by_doc_type(nodes: Iterable[dict]) -> dict[str, dict[str, int]]:
    """Tally EMITTED legislation nodes by their effective ``euDocumentType``.

    The ``EURLEX_INDEX.json`` ``by_type`` counts MUST be derived from what the
    graph actually contains, not from the raw fetched-row ``type_counts``:
    a regulations-query row can be DROPPED (``legislation_to_node`` returns
    ``None``, so no node is emitted) or RETYPED (e.g. a sector-4 record →
    ``InternationalAgreement``). Counting raw rows under the query's nominal
    type would advertise more/mistyped legislation than is emitted (#398).

    Only legislation individuals are counted — nodes carrying an
    ``estleg:euDocumentType`` ref. The ``owl:Ontology`` header node and any
    other metadata nodes are skipped. Returns
    ``{type_id: {"total", "in_force", "not_in_force", optional "unknown"}}`` keyed by the effective
    document-type id suffix (``"Regulation"``, ``"InternationalAgreement"``, …).
    """
    counts: dict[str, dict[str, int]] = {}
    for node in nodes:
        type_id = _node_doc_type_id(node)
        if type_id is None:
            continue
        bucket = counts.setdefault(
            type_id, {"total": 0, "in_force": 0, "not_in_force": 0}
        )
        bucket["total"] += 1
        status = _node_in_force(node)
        if status is None:
            bucket["unknown"] = bucket.get("unknown", 0) + 1
        elif status:
            bucket["in_force"] += 1
        else:
            bucket["not_in_force"] += 1
    return counts


ESTONIA_RELEVANT_TRUE = {"@value": "true", "@type": "xsd:boolean"}


def collect_estonia_relevant_celex(krr_dir: Path | None = None) -> set[str]:
    """CELEX numbers Estonia has matched as transposing instruments (#527).

    Seeded from the committed transposition report and, as a belt-and-braces
    pass, from ``estleg:transposedBy`` already on EUR-Lex directive nodes.
    """
    root = krr_dir or KRR_DIR
    celex: set[str] = set()
    report = root / "reports" / "transposition_mapping.json"
    if report.exists():
        try:
            data = json.loads(report.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
        for mapping in data.get("mappings") or []:
            if not isinstance(mapping, dict):
                continue
            value = mapping.get("directive_celex")
            if isinstance(value, str) and value:
                celex.add(value)
    directives = root / "eurlex" / "eurlex_directives_peep.json"
    if directives.exists():
        try:
            doc = json.loads(directives.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            doc = {}
        for node in doc.get("@graph") or []:
            if not isinstance(node, dict):
                continue
            if not node.get("estleg:transposedBy"):
                continue
            value = node.get("estleg:celexNumber")
            if isinstance(value, str) and value:
                celex.add(value)
    return celex


def stamp_estonia_relevant(node: dict, relevant: bool) -> bool:
    """Set or clear ``estleg:estoniaRelevant``. Returns True if the node changed.

    Positive hits are stamped ``true``. Non-relevant nodes omit the property
    so the 33k-act historical pile is not rewritten with ``false``.
    """
    if relevant:
        if node.get("estleg:estoniaRelevant") == ESTONIA_RELEVANT_TRUE:
            return False
        node["estleg:estoniaRelevant"] = dict(ESTONIA_RELEVANT_TRUE)
        return True
    if "estleg:estoniaRelevant" in node:
        del node["estleg:estoniaRelevant"]
        return True
    return False


def _node_estonia_relevant(node: dict) -> bool:
    ref = node.get("estleg:estoniaRelevant")
    if isinstance(ref, dict):
        return str(ref.get("@value")).strip().casefold() == "true"
    return ref is True


def build_eurlex_lens(
    nodes: Iterable[dict], relevant_celex: set[str]
) -> dict[str, int | str]:
    """Consumer-surface counts: in-force vs historical, plus Estonia relevance."""
    in_force = 0
    not_in_force = 0
    unknown = 0
    estonia_relevant = 0
    both = 0
    for node in nodes:
        if _node_doc_type_id(node) is None:
            continue
        force = _node_in_force(node)
        if force is None:
            unknown += 1
        elif force:
            in_force += 1
        else:
            not_in_force += 1
        celex = node.get("estleg:celexNumber")
        relevant = (
            _node_estonia_relevant(node)
            or (isinstance(celex, str) and celex in relevant_celex)
        )
        if relevant:
            estonia_relevant += 1
            if force:
                both += 1
    return {
        "in_force": in_force,
        "not_in_force": not_in_force,
        "unknown": unknown,
        "estonia_relevant": estonia_relevant,
        "in_force_and_estonia_relevant": both,
        "source": "transposition_mapping.json + estleg:transposedBy",
        "note": (
            "Full CELLAR acquis is retained. This lens is the in-force / "
            "Estonia-pertinent consumer cut (#527)."
        ),
    }


def apply_estonia_relevance_lens(
    *,
    krr_dir: Path | None = None,
    dry_run: bool = False,
) -> dict[str, int]:
    """Stamp ``estoniaRelevant`` on EUR-Lex peeps and restamp INDEX ``lens``."""
    root = krr_dir or KRR_DIR
    eurlex_dir = root / "eurlex"
    relevant = collect_estonia_relevant_celex(root)
    stats = {"relevant_celex": len(relevant), "nodes_changed": 0, "peeps": 0}
    all_nodes: list[dict] = []
    changed_docs = {}
    for path in sorted(eurlex_dir.glob("*_peep.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        changed = False
        for node in doc.get("@graph") or []:
            if not isinstance(node, dict):
                continue
            if _node_doc_type_id(node) is None:
                continue
            all_nodes.append(node)
            celex = node.get("estleg:celexNumber")
            hit = isinstance(celex, str) and celex in relevant
            if stamp_estonia_relevant(node, hit):
                changed = True
                stats["nodes_changed"] += 1
        if changed:
            stats["peeps"] += 1
            changed_docs[path] = doc
    index_path = eurlex_dir / "EURLEX_INDEX.json"
    if index_path.exists():
        index = json.loads(index_path.read_text(encoding="utf-8"))
        counts = count_emitted_by_doc_type(all_nodes)
        if index.get("total_acts", len(all_nodes)) != len(all_nodes):
            raise ValueError("Incomplete EUR-Lex corpus for the offline lens")
        by_type = index.setdefault("by_type", {})
        for type_id in sorted(set(by_type) | counts.keys()):
            bucket = counts.get(type_id, {})
            entry = by_type.setdefault(type_id, {})
            for field in ("total", "in_force", "not_in_force", "unknown"):
                entry[field] = bucket.get(field, 0)
        index["lens"] = build_eurlex_lens(all_nodes, relevant)
        changed_docs[index_path] = index
    if not dry_run:
        for path, doc in changed_docs.items():
            save_json(path, doc)
    return stats


def rebuild_eurlex_combined_from_peeps(eurlex_dir: Path = EURLEX_DIR) -> dict:
    """Rebuild ``eurlex_combined.jsonld`` offline from schema + peeps (#417).

    The SPARQL generator used to write combined from fetched rows *before*
    transposition enrichment and without the schema graph, so consumers that
    load only combined missed ``transposedBy`` edges and the schema terms.
    Thin wrapper over
    :func:`estleg.rebuild_subcorpus_combined.rebuild_subcorpus_combined`, the
    single offline producer whose source list is the parity gate's own.
    """
    from estleg.rebuild_subcorpus_combined import rebuild_subcorpus_combined

    return rebuild_subcorpus_combined(
        "eurlex", eurlex_dir.parent, subcorpus_dir=eurlex_dir
    ).as_dict()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--allow-partial",
        action="store_true",
        help=(
            "Continue and write partial output (with ``partial: true`` in "
            "the index) if a SPARQL pagination request fails after retries."
        ),
    )
    parser.add_argument(
        "--rebuild-combined-from-peeps",
        action="store_true",
        help=(
            "Skip SPARQL fetch; rebuild eurlex_combined.jsonld from current "
            "peeps so transposition edges are not dropped (#417)."
        ),
    )
    parser.add_argument(
        "--retarget-non-regulation",
        action="store_true",
        help=(
            "Offline #394 pass: retarget sector-4/5 CELEX in the committed "
            "regulations peep + combined + schema (no SPARQL); also drops "
            "EUDocType_* T-Box re-declarations from the peep (#709)."
        ),
    )
    parser.add_argument(
        "--apply-lens",
        action="store_true",
        help=(
            "Offline #527 pass: stamp estleg:estoniaRelevant from the "
            "transposition mapping and write EURLEX_INDEX.json lens counts."
        ),
    )
    add_replace_overlays_argument(parser)
    return parser.parse_args()


def retarget_non_regulation_corpus(krr_dir: Path | None = None) -> dict[str, int]:
    """Apply #394 CELEX-type retargeting to committed eurlex artifacts."""
    root = krr_dir or (REPO_ROOT / "krr_outputs")
    stats: dict[str, int] = {}
    files = (
        root / "eurlex" / "eurlex_regulations_peep.json",
        root / "eurlex" / "eurlex_combined.jsonld",
        root / "eurlex" / "eurlex_schema.json",
    )
    for path in files:
        if not path.exists():
            stats[path.name] = -1
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        graph = doc.get("@graph", [])
        changed = retarget_non_regulation_types(graph)
        added = stripped = 0
        if path.name == "eurlex_schema.json":
            # Only the schema declares the doc-type individuals (#394/#709).
            added = ensure_override_type_individuals(graph)
        elif path.name.endswith("_peep.json"):
            # A-Box peeps reference them by @id only; a re-declaration here
            # drifts from the CV's skos:Concept typing.
            stripped = strip_doc_type_declarations(graph)
            stats[f"{path.name}:doc_type_declarations_removed"] = stripped
        if changed or added or stripped:
            save_json(path, doc)
        stats[path.name] = changed
    return stats


def main():
    args = parse_args()
    if args.retarget_non_regulation:
        stats = retarget_non_regulation_corpus()
        print("Retargeted non-Regulation CELEX types (#394):")
        for name, n in stats.items():
            print(f"  {name}: {n}")
        return
    if args.apply_lens:
        stats = apply_estonia_relevance_lens()
        print(
            f"Applied Estonia-relevance lens (#527): "
            f"{stats['relevant_celex']} CELEX, "
            f"{stats['nodes_changed']} nodes, "
            f"{stats['peeps']} peep file(s)"
        )
        return
    if args.rebuild_combined_from_peeps:
        stats = rebuild_eurlex_combined_from_peeps()
        print(
            f"Rebuilt {stats['path']} from peeps: "
            f"{stats['nodes']} nodes, {stats['files']} source files"
        )
        return
    log_replace_overlays_mode(EURLEX_INGEST_LAYER, args.replace_overlays)
    print("=" * 60)
    print("Fetching EU legislation from EUR-Lex SPARQL endpoint")
    print(f"Endpoint: {SPARQL_ENDPOINT}")
    print("=" * 60)

    # Generate schema
    print("\n--- Generating schema ---")
    schema_graph: list[dict] = [
        {
            "@id": "estleg:EURlex_Schema_2026",
            "@type": ["owl:Ontology"],
            "rdfs:label": {"@value": "EUR-Lex skeem (EU Legislation schema)", "@language": "et"},
            "dc:description": {
                "@value": (
                    "Schema-only ontology for EU legislation: classes, "
                    "object/datatype properties, and named individuals. "
                    "Imported by the combined dataset to avoid duplicate "
                    "schema declarations across per-type files."
                ),
                "@language": "en",
            },
        },
    ]
    schema_graph.extend(generate_schema_nodes())
    schema_doc = {"@context": CONTEXT, "@graph": schema_graph}
    schema_path = EURLEX_DIR / "eurlex_schema.json"
    save_json(schema_path, schema_doc)
    print(f"  Saved: {schema_path.name} ({len(schema_doc['@graph'])} nodes)")

    all_legislation: dict[str, list[dict]] = {}
    partial_types: dict[str, bool] = {}
    relevant_celex = collect_estonia_relevant_celex()
    eurovoc_cache = load_eurovoc_cache()

    for doc_key, doc_info in EU_DOC_TYPES.items():
        print(f"\n--- Fetching {doc_info['label_en']}s ({doc_info['cdm_class']}) ---")
        items, was_partial = fetch_legislation_type(
            doc_info["cdm_class"], allow_partial=args.allow_partial
        )
        if doc_key == "directive" and not was_partial:
            items.extend(fetch_referenced_directives({item["celex"] for item in items}, KRR_DIR))
        print(f"  Total unique: {len(items)} fetched (index counts the emitted subset)")

        for item in items:
            if item.get("celex") in relevant_celex:
                item["estonia_relevant"] = True
        attach_official_eurovoc(items, eurovoc_cache)
        all_legislation[doc_key] = items
        partial_types[doc_key] = was_partial

        # Generate per-type file (#697: raw layer merged onto the overlay)
        doc = build_type_doc(doc_info, items)
        out_path = EURLEX_DIR / f"eurlex_{doc_key}s_peep.json"
        merged = write_type_peep(out_path, doc, replace_overlays=args.replace_overlays)
        print(f"  Saved: {out_path.name} ({len(merged['@graph'])} nodes)")

        time.sleep(RATE_DELAY)

    save_eurovoc_cache(eurovoc_cache)

    # Generate combined file
    print("\n--- Generating combined file ---")
    # NOTE: The combined file imports the canonical schema from
    # ``eurlex_schema.json`` via ``owl:imports`` rather than embedding the
    # schema nodes inline. Keeping schema in a single file avoids
    # duplicate ``owl:Class``/``owl:NamedIndividual`` declarations that
    # break downstream reasoning when both files are loaded together.
    combined_graph: list[dict] = [
        {
            "@id": mint_act_iri("EURlex_Combined"),
            "@type": ["owl:Ontology"],
            "rdfs:label": {"@value": "EL õigusaktid – kõik liigid (Combined)", "@language": "et"},
            "dc:description": {"@value": "Euroopa Liidu õigusaktid EUR-Lexist.", "@language": "et"},
            "dc:source": "EUR-Lex – eur-lex.europa.eu",
            "owl:imports": {"@id": "estleg:EURlex_Schema_2026"},
        },
    ]

    total = 0
    for doc_key, doc_info in EU_DOC_TYPES.items():
        for item in all_legislation.get(doc_key, []):
            node = legislation_to_node(item, doc_info["type_id"])
            if node is None:  # #394: skip dropped non-Regulation CELEX
                continue
            combined_graph.append(node)
            total += 1

    # The aggregate itself is written by the offline rebuild (schema + peeps,
    # the parity gate's own source list) so the live and offline paths cannot
    # drift. ``combined_graph`` above still feeds the index tally below.
    stats = rebuild_eurlex_combined_from_peeps(EURLEX_DIR)
    print(f"  Saved: {stats['path'].name} ({stats['nodes']} nodes)")

    # Generate index
    print("\n--- Generating index ---")
    # #398: derive by_type/total/in_force from the EMITTED nodes' effective
    # ``estleg:euDocumentType`` + ``estleg:inForce``, NOT from raw fetched-row
    # ``type_counts``. ``combined_graph`` is exactly the emitted legislation
    # nodes (plus the owl:Ontology header, which carries no euDocumentType and
    # is skipped by the tally). A dropped (None) row contributes nothing; a
    # retyped row (e.g. sector-4 → InternationalAgreement) counts under its
    # effective type, never the regulations query's nominal ``Regulation``.
    emitted_counts = count_emitted_by_doc_type(combined_graph)

    any_partial = any(partial_types.values())
    index = {
        "fetched": date.today().isoformat(),
        "generated": BUILD_EVALUATION_DATE,  # #295: pinned deterministic stamp (no wall-clock churn in tracked artifact)
        "source": "https://eur-lex.europa.eu",
        "sparql_endpoint": SPARQL_ENDPOINT,
        "total_acts": total,
        "partial": any_partial,
        "by_type": {},
    }

    # The regulations query is the one that yields retyped (override) records,
    # so override-typed nodes physically live in the regulations peep file and
    # inherit its partial flag.
    reg_doc_key = next(
        (k for k, v in EU_DOC_TYPES.items() if v["type_id"] == "Regulation"), None
    )
    reg_file = f"eurlex_{reg_doc_key}s_peep.json" if reg_doc_key else None
    reg_partial = partial_types.get(reg_doc_key, False) if reg_doc_key else False

    # Canonical types first, in their declared order — always present (even at
    # zero) so the index shape is stable across regenerations.
    canonical_type_ids: set[str] = set()
    for doc_key, doc_info in EU_DOC_TYPES.items():
        type_id = doc_info["type_id"]
        canonical_type_ids.add(type_id)
        c = emitted_counts.get(type_id, {"total": 0, "in_force": 0, "not_in_force": 0})
        index["by_type"][type_id] = {
            "label_et": doc_info["label_et"],
            "label_en": doc_info["label_en"],
            "total": c["total"],
            "in_force": c["in_force"],
            "not_in_force": c["not_in_force"],
            "unknown": c.get("unknown", 0),
            "file": f"eurlex_{doc_key}s_peep.json",
            "partial": partial_types.get(doc_key, False),
        }

    # Override types (e.g. InternationalAgreement / ParliamentPosition): emitted
    # only when such nodes actually survive. Counting them under their effective
    # type — rather than folding them into Regulation — keeps the index honest
    # and ensures sum(by_type totals) == total_acts (#398). Sorted for stable
    # output.
    override_labels = {
        o["type_id"]: o for o in EU_DOC_TYPE_OVERRIDES.values()
    }
    for type_id in sorted(set(emitted_counts) - canonical_type_ids):
        c = emitted_counts[type_id]
        meta = override_labels.get(type_id, {})
        index["by_type"][type_id] = {
            "label_et": meta.get("label_et", type_id),
            "label_en": meta.get("label_en", type_id),
            "total": c["total"],
            "in_force": c["in_force"],
            "not_in_force": c["not_in_force"],
            "unknown": c.get("unknown", 0),
            "file": reg_file,
            "partial": reg_partial,
        }

    index["lens"] = build_eurlex_lens(combined_graph, relevant_celex)

    index_path = EURLEX_DIR / "EURLEX_INDEX.json"
    save_json(index_path, index)
    print(f"  Saved: {index_path.name}")

    # Summary — report the same EMITTED-node counts the index advertises (#398),
    # so the console total and per-type breakdown agree with EURLEX_INDEX.json
    # rather than the raw fetched-row tallies.
    print("\n" + "=" * 60)
    print(f"Done! Emitted {total} EU legal acts.")
    print(f"Files saved to: {EURLEX_DIR.relative_to(REPO_ROOT)}")
    print()
    for entry in index["by_type"].values():
        flag = " [PARTIAL]" if entry["partial"] else ""
        print(
            f"  {entry['label_en']:25s}: {entry['total']:6d} total "
            f"({entry['in_force']} in force){flag}"
        )
    print("=" * 60)
    if any_partial:
        # ``--allow-partial`` was set (otherwise the run would have raised
        # before reaching here). Non-zero exit signals downstream
        # pipelines that the index/peep files should be replaced as soon
        # as a clean run is possible.
        sys.exit(2)


if __name__ == "__main__":
    main()
