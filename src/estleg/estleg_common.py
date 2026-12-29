"""
Shared constants, regex patterns, and helpers for Estonian Legal Ontology scripts.

This module centralises abbreviation mappings, JSON-LD context, and utility
functions used by extract_cross_references.py and
extract_court_provision_links.py so they stay in sync.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests

# ---------------------------------------------------------------------------
# Law abbreviation -> full law name, derived from the registry (#696)
#
# ``data/law_abbreviations.json`` is the single source of truth for law
# abbreviations (AGENTS.md "abbreviation registry"). ``KNOWN_ABBREVIATIONS``
# is DERIVED from it at import time:
#
#   1. every ``source == "rt_api"`` entry contributes its official Riigi
#      Teataja ``lyhend`` -> law title. A registry abbrev carrying a
#      compact-prefix collision suffix (``RÕS_2``, ``REOS_2``) is cited in
#      text without the suffix, so the suffix is stripped for the key; when
#      two rt_api laws then share a key (``EKSS`` / ``EKSS_2``) the entry
#      that owns the UNSUFFIXED prefix wins;
#   2. ``_CITATION_ALIASES`` adds the documented exceptions: abbreviations
#      used in legal text whose law is either absent from the registry or
#      registered under a non-lyhend corpus prefix (``KarS`` ->
#      ``KARIST_2``). An alias may never shadow an rt_api lyhend of another
#      law — the official lyhend wins (``TTKS``, ``KELS``, ``AVVKHS``,
#      ``KOS``) — and ``tests/test_known_abbreviations_registry.py`` fails
#      on any such drift.
#
# Values are the canonical law title (== the corpus ``estleg:sourceAct``),
# which the resolvers use as their sourceAct fallback. The registry
# abbrev(s) for each key are exposed separately in
# ``KNOWN_ABBREVIATION_REGISTRY_ABBREVS`` so resolvers mint IRIs through
# the registry's corpus prefix (``sanitize_id(abbrev)``) rather than by
# re-slugifying titles.
# ---------------------------------------------------------------------------
LAW_ABBREVIATIONS_PATH = Path(__file__).resolve().parents[2] / "data" / "law_abbreviations.json"

# Registry entries whose ``title`` field is not a usable law title.
_REGISTRY_TITLE_OVERRIDES: dict[str, str] = {
    # The RT API returned the act URL instead of the title for this law.
    "elektrituruseadus": "Elektrituruseadus",
}

# Documented exceptions (see the block comment above): citation
# abbreviation -> canonical law title. Every key here is either an official
# lyhend that the registry records under a legacy corpus prefix, or a
# legacy synthetic key that committed data / FULLNAME_GENITIVE still uses.
_CITATION_ALIASES: dict[str, str] = {
    "KarS": "Karistusseadustik",
    "VÕS": "Võlaõigusseadus",
    "AÕS": "Asjaõigusseadus",
    "PKS": "Perekonnaseadus",
    "ÄS": "Äriseadustik",
    "HMS": "Haldusmenetluse seadus",
    "TsMS": "Tsiviilkohtumenetluse seadustik",
    "KrMS": "Kriminaalmenetluse seadustik",
    # #350: court texts cite HKMS; registered so it resolves to HALDUS_*.
    "HKMS": "Halduskohtumenetluse seadustik",
    "KOKS": "Kohaliku omavalitsuse korralduse seadus",
    "PS": "Eesti Vabariigi põhiseadus",
    "PankrS": "Pankrotiseadus",
    "MKS": "Maksukorralduse seadus",
    "TLS": "Töölepingu seadus",
    # The registry's ``RLS`` is an auto-derived acronym (Riigikogu liikme
    # staatuse seadus), not an official lyhend; RLS is the Riigilõivuseadus.
    "RLS": "Riigilõivuseadus",
    "TKS": "Tolliseadus",
    "TPTS": "Tööturuteenuste ja -toetuste seadus",
    "IKS": "Isikuandmete kaitse seadus",
    "RahaPTS": "Rahapesu ja terrorismi rahastamise tõkestamise seadus",
    # #696: KELS is the rt_api lyhend of the Koolieelse lasteasutuse seadus.
    "KHaS": "Kõrgharidusseadus",
    "PPVS": "Politsei ja piirivalve seadus",  # #588
    # #696: AVVKHS is the rt_api lyhend of the Riigi poolt ... hüvitamise seadus.
    "ATS": "Avaliku teenistuse seadus",
    "RHS": "Riigihangete seadus",
    "SHS": "Sotsiaalhoolekande seadus",
    "EhS": "Ehitusseadus",
    "KVS": "Korruptsioonivastane seadus",
    "MSVS": "Meresõiduvahendite seadus",
    "RSVS": "Riigisaladuse seadus",  # #588
    "PlanS": "Planeerimisseadus",  # #588
    "EKS": "Elektroonilise side seadus",
    "KES": "Keskkonnaseadustiku eriosa seadus",
    "KeÜS": "Keskkonnaseadustiku üldosa seadus",
    "MaaRS": "Maareformi seadus",
    "AVTS": "Avaliku teabe seadus",
    "KLS": "Kalapüügiseadus",
    "KAVS": "Kaitseväeteenistuse seadus",
    "TTÜKS": "Tööstusomandi kaitse seadus",
    "TuMS": "Tulumaksuseadus",
    "SMMS": "Sotsiaalmaksuseadus",
    "KindlTS": "Kindlustustegevuse seadus",
    "PGS": "Põhikooli- ja gümnaasiumiseadus",
    "RuumS": "Ruumiandmete seadus",
    "ÜVVKS": "Ühisveevärgi ja -kanalisatsiooni seadus",
    "KaugKS": "Kaugkütteseadus",
    "ElamuS": "Elamuseadus",
    "RaamatS": "Rahvaraamatukogu seadus",
    "RHS_HÄDA": "Hädaolukorra seadus",  # legacy synthetic key
    "EhSE": "Ehitusseadustik",  # legacy synthetic key (court data uses it)
    "RahvaS": "Rahvahääletuse seadus",
    "RKVS": "Riigikogu valimise seadus",
    "RaamatPS": "Raamatupidamise seadus",
    "ÜTS": "Ühistranspordiseadus",
    "KNS": "Kohanimeseadus",  # #390
    "AluS": "Alusharidusseadus",  # #390
    "KOFS": "Kohaliku omavalitsuse üksuse finantsjuhtimise seadus",  # #390
    "KOVVS": "Kohaliku omavalitsuse volikogu valimise seadus",  # #390
    "KorrS": "Korrakaitseseadus",  # #363
    "RES": "Riigieelarve seadus",  # #363
    "VeeS": "Veeseadus",  # #363
    "LS": "Liiklusseadus",  # #363
    "VKTS": "Välisriigi kutsekvalifikatsiooni tunnustamise seadus",  # #363
    "KeÜSE": "Keskkonnaseadustiku üldosa seadus",  # legacy synthetic key
    "MsÜS": "Majandustegevuse seadustiku üldosa seadus",  # #363
    "KAS": "Krediidiasutuste seadus",  # #363
    "AÕKS": "Atmosfääriõhu kaitse seadus",  # #363
    "TOAS": "Tööstusomandi õiguskorralduse aluste seadus",  # #363
    "PPVSE": "Politsei ja piirivalve seadus",  # legacy synthetic key
    "ÄRS": "Äriregistri seadus",  # #363
    "KarRS": "Karistusregistri seadus",  # #363
    "VMS": "Välismaalaste seadus",  # #363
    "ITDS": "Isikut tõendavate dokumentide seadus",  # #363
    "LasteKS": "Lastekaitseseadus",  # #363
    "MERAS": "Makseasutuste ja e-raha asutuste seadus",  # #363
}

# Registry sources in preference order (the official RT lyhend first).
_REGISTRY_SOURCE_RANK: dict[str, int] = {"rt_api": 0, "existing": 1, "auto": 2}

_COLLISION_SUFFIX_RE = re.compile(r"_\d+$")


def registry_cited_abbrev(registry_abbrev: str) -> str:
    """Return the in-text citation form of a registry abbrev (``RÕS_2`` -> ``RÕS``)."""
    return _COLLISION_SUFFIX_RE.sub("", registry_abbrev)


def registry_law_title(slug: str, entry: dict) -> str:
    """Return the canonical law title of one registry entry.

    Strips the trailing provenance parenthetical some entries carry
    (``"Advokatuuriseadus (Riigi Teataja, kehtiv terviktekst)"``) and
    applies ``_REGISTRY_TITLE_OVERRIDES`` for broken titles.
    """
    if slug in _REGISTRY_TITLE_OVERRIDES:
        return _REGISTRY_TITLE_OVERRIDES[slug]
    title = str(entry.get("title") or "")
    return re.sub(r"\s*\(.*\)\s*$", "", title).strip()


def load_law_abbreviation_registry(path: Path | None = None) -> dict[str, dict]:
    """Load ``data/law_abbreviations.json`` (``{}`` when absent/unreadable)."""
    try:
        data = json.loads((path or LAW_ABBREVIATIONS_PATH).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def build_known_abbreviations(
    registry: dict[str, dict],
    aliases: dict[str, str] | None = None,
) -> tuple[dict[str, str], dict[str, tuple[str, ...]], dict[str, tuple[str, ...]]]:
    """Derive the abbreviation tables from the registry (#696).

    Returns ``(known, abbrev_to_registry_abbrevs, title_to_registry_abbrevs)``:

    * ``known`` — citation abbrev -> canonical law title (rt_api lyhend
      first, then ``aliases`` that do not collide with an rt_api key);
    * ``abbrev_to_registry_abbrevs`` — citation abbrev -> the registry
      abbrev(s) of that law, preference-ordered (rt_api first). Resolvers
      mint the corpus prefix as ``sanitize_id(registry_abbrev)``;
    * ``title_to_registry_abbrevs`` — casefolded law title -> registry
      abbrev(s), preference-ordered (the full-name resolver's index).
    """
    aliases = _CITATION_ALIASES if aliases is None else aliases
    title_to_entries: dict[str, list[tuple[int, int, str]]] = {}
    known: dict[str, str] = {}
    abbrev_regs: dict[str, tuple[str, ...]] = {}
    for slug in sorted(registry):
        entry = registry[slug]
        if not isinstance(entry, dict) or not entry.get("abbrev"):
            continue
        reg_abbrev = str(entry["abbrev"])
        title = registry_law_title(slug, entry)
        rank = _REGISTRY_SOURCE_RANK.get(str(entry.get("source")), 3)
        suffixed = int(reg_abbrev != registry_cited_abbrev(reg_abbrev))
        if title:
            title_to_entries.setdefault(title.casefold(), []).append(
                (rank, suffixed, reg_abbrev)
            )
        if entry.get("source") != "rt_api" or not title:
            continue
        cited = registry_cited_abbrev(reg_abbrev)
        if cited in known and suffixed:
            continue  # the entry owning the unsuffixed prefix wins
        known[cited] = title
        abbrev_regs[cited] = (reg_abbrev,)
    title_index = {
        t: tuple(a for _r, _s, a in sorted(entries))
        for t, entries in title_to_entries.items()
    }
    for alias, title in aliases.items():
        if alias in known:
            continue  # the official rt_api lyhend wins over an alias
        known[alias] = title
        abbrev_regs[alias] = title_index.get(title.casefold(), ())
    return known, abbrev_regs, title_index


(
    KNOWN_ABBREVIATIONS,
    KNOWN_ABBREVIATION_REGISTRY_ABBREVS,
    LAW_TITLE_REGISTRY_ABBREVS,
) = build_known_abbreviations(load_law_abbreviation_registry())

# ---------------------------------------------------------------------------
# Genitive / partitive full-name forms -> abbreviation
# ---------------------------------------------------------------------------
FULLNAME_GENITIVE: dict[str, str] = {
    "karistusseadustiku": "KarS",
    "võlaõigusseaduse": "VÕS",
    "tsiviilseadustiku üldosa seaduse": "TsÜS",
    "asjaõigusseaduse": "AÕS",
    "perekonnaseaduse": "PKS",
    "äriseadustiku": "ÄS",
    "haldusmenetluse seaduse": "HMS",
    "tsiviilkohtumenetluse seadustiku": "TsMS",
    "kriminaalmenetluse seadustiku": "KrMS",
    "täitemenetluse seadustiku": "TMS",
    "kohaliku omavalitsuse korralduse seaduse": "KOKS",
    "põhiseaduse": "PS",
    "pankrotiseaduse": "PankrS",
    "maksukorralduse seaduse": "MKS",
    "töölepingu seaduse": "TLS",
    "riigilõivuseaduse": "RLS",
    # M7 — match against parser's lowercased law_ref output. Entries
    # whose abbrev resolves through KNOWN_ABBREVIATIONS to a corpus
    # peep file produce real triples.
    # Four entries (sotsiaalhoolekande seaduse → SHS, avaliku teabe
    # seaduse → AVTS, avaliku teenistuse seaduse → AVVKHS,
    # planeerimisseaduse → PPVS) reuse abbreviations already in
    # KNOWN_ABBREVIATIONS from Layer 2a — only the genitive form is new.
    # #390 — KNS/AluS/KOFS/KOVVS are now registered in
    # KNOWN_ABBREVIATIONS (their peep files exist), so these four
    # genitives resolve end-to-end instead of falling through.
    "kohanimeseaduse": "KNS",
    "põhikooli- ja gümnaasiumiseaduse": "PGS",
    "koolieelse lasteasutuse seaduse": "KELS",  # #696: official lyhend
    "alusharidusseaduse": "AluS",
    "huvikooli seaduse": "HuviKS",
    "ruumiandmete seaduse": "RuumS",
    "kohaliku omavalitsuse üksuse finantsjuhtimise seaduse": "KOFS",
    "ühisveevärgi ja -kanalisatsiooni seaduse": "ÜVVKS",
    "kaugkütteseaduse": "KaugKS",
    "elamuseaduse": "ElamuS",
    "rahvaraamatukogu seaduse": "RaamatS",
    "hädaolukorra seaduse": "RHS_HÄDA",
    "ehitusseadustiku": "EhSE",
    "jäätmeseaduse": "JäätS",
    "teeseaduse": "TeeS",
    "rahvahääletuse seaduse": "RahvaS",
    "riigikogu valimise seaduse": "RKVS",
    "kohaliku omavalitsuse volikogu valimise seaduse": "KOVVS",
    "raamatupidamise seaduse": "RaamatPS",
    "ühistranspordiseaduse": "ÜTS",
    "sotsiaalhoolekande seaduse": "SHS",
    "avaliku teabe seaduse": "AVTS",
    "avaliku teenistuse seaduse": "ATS",  # #696: AVVKHS is another law
    "planeerimisseaduse": "PlanS",
    # #363 — genitive forms for laws whose abbreviation ALREADY existed
    # in KNOWN_ABBREVIATIONS but lacked a genitive entry, so Pattern 3
    # silently dropped their citations. Each resolves through the
    # existing abbrev to a corpus peep file.
    "tulumaksuseaduse": "TuMS",
    "sotsiaalmaksuseaduse": "SMMS",
    "relvaseaduse": "RelvS",
    "kaitseväeteenistuse seaduse": "KAVS",
    "kindlustustegevuse seaduse": "KindlTS",
    "looduskaitseseaduse": "LKS",
    "ravimiseaduse": "RavS",
    "elektroonilise side seaduse": "EKS",
    "maareformi seaduse": "MaaRS",
    # #363 — genitive forms for the 25 newly-registered abbreviations
    # above. These were the heavily-cited corpus laws that previously
    # had neither an abbreviation nor a genitive entry.
    "korrakaitseseaduse": "KorrS",
    "riigieelarve seaduse": "RES",
    "veeseaduse": "VeeS",
    "liiklusseaduse": "LS",
    "väärtpaberituru seaduse": "VPTS",
    "välisriigi kutsekvalifikatsiooni tunnustamise seaduse": "VKTS",
    "keskkonnaseadustiku üldosa seaduse": "KeÜSE",
    "majandustegevuse seadustiku üldosa seaduse": "MsÜS",
    "krediidiasutuste seaduse": "KAS",
    "atmosfääriõhu kaitse seaduse": "AÕKS",
    "tööstusomandi õiguskorralduse aluste seaduse": "TOAS",
    "kogumispensionide seaduse": "KoPS",
    "politsei ja piirivalve seaduse": "PPVSE",
    "äriregistri seaduse": "ÄRS",
    "karistusregistri seaduse": "KarRS",
    "ravikindlustuse seaduse": "RaKS",
    "notariaadiseaduse": "NotS",
    "tulundusühistuseaduse": "TÜS",
    "välismaalaste seaduse": "VMS",
    "julgeolekuasutuste seaduse": "JAS",
    "isikut tõendavate dokumentide seaduse": "ITDS",
    "tervishoiuteenuste korraldamise seaduse": "TTKS",  # #696: official lyhend
    "finantsinspektsiooni seaduse": "FIS",
    "lastekaitseseaduse": "LasteKS",
    "makseasutuste ja e-raha asutuste seaduse": "MERAS",
}

# ---------------------------------------------------------------------------
# Aggregate registry IRI prefixes — files whose @id values use these
# prefixes are registry/aggregate maps (not classifiable as a single
# act). Centralised here so EuroVoc classification and any future
# pipeline that needs to skip these files share one source of truth.
# ---------------------------------------------------------------------------
AGGREGATE_REGISTRY_PREFIXES: tuple[str, ...] = (
    "estleg:Municipalities_",
    "estleg:Issuers_",
    "estleg:LegalConcepts_",
    "estleg:Citations_",
    "estleg:Similarity_",
)

# Public section 2 / Seadusloome load surface. Consumers should load
# ``combined_ontology.jsonld`` plus these subcorpora and sidecar directories
# when they need to follow enrichment links from the published graph.
PUBLIC_LOAD_SUBDIRS: tuple[str, ...] = (
    "eelnoud",
    "riigikohus",
    "kohtud",
    "curia",
    "eurlex",
    "concepts",
    "sanctions",
    "amendments",
    "institutions",
    "provision_versions",
    "annotations",
    "harmonisation",
    "regulations",
    "analytical",
    # #699: the EuroVoc overlay (dcterms:subject / eli:is_about join nodes on
    # act IRIs). Also in COMBINED_OVERLAY_SUBDIRS; listing it here makes
    # validate_all treat its untyped join nodes as a sidecar surface rather than
    # as duplicate @ids.
    "eurovoc",
    # #707: identity bridges. ``bridges/act_iri_v2_sameas.jsonld`` maps every
    # legacy act IRI (pre-#445 ``_Map_<year>`` / non-ASCII) to the current one
    # with owl:sameAs. Load surface only, not combined: the legacy IRIs are
    # aliases, not corpus nodes, and would add ~14k nodes to the flagship file.
    "bridges",
)

PUBLIC_LOAD_JSONLD_SUFFIXES: tuple[str, ...] = (".json", ".jsonld")

# Canonical non-data stem suffixes (#452). Every load surface starts from
# this list; named per-surface deltas live beside the classifier so a new
# sidecar class is added once.
NON_DATA_STEM_SUFFIXES: tuple[str, ...] = (
    "_index",
    "_report",
    "_summary",
    "_review",
    "_mapping",
    "_classification",
    "_coverage",
    "_probe",
)
# Public / Seadusloome surface additionally drops ``*_schema`` files (T-Box
# declarations, not instance data). validate_all keeps them so enum-ID
# sources stay in the parity corpus (#270 / #452).
PUBLIC_SURFACE_EXTRA_SUFFIXES: tuple[str, ...] = ("_schema",)
_PUBLIC_NON_DATA_STEM_SUFFIXES: tuple[str, ...] = (
    NON_DATA_STEM_SUFFIXES + PUBLIC_SURFACE_EXTRA_SUFFIXES
)


def is_non_data_file(
    path: Path,
    *,
    extra_suffixes: tuple[str, ...] = (),
) -> bool:
    """Return True for operational-state or sidecar-report files.

    Shared classifier for validate_all / public load / SHACL buckets (#452).
    ``OPERATIONAL_STATE_FILES`` (and the derived-projection / integration
    report dirs) are always excluded so every counter inherits #240.
    """
    if is_operational_state_file(path):
        return True
    stem = path.stem.lower()
    if stem == "index" or stem.endswith("index"):
        return True
    suffixes = NON_DATA_STEM_SUFFIXES + extra_suffixes
    return any(stem.endswith(suffix) for suffix in suffixes)


def is_public_jsonld_data_file(path: Path) -> bool:
    """Return True for JSON-LD data files in the public load surface.

    Sidecar directories contain reports, indexes, and schemas next to actual
    ``@graph`` data. The public loader should include the data files and skip
    those aggregate artifacts so SHACL and graph-closure checks see the same
    consumer-facing graph.
    """
    if path.suffix.lower() not in PUBLIC_LOAD_JSONLD_SUFFIXES:
        return False
    return not is_non_data_file(path, extra_suffixes=PUBLIC_SURFACE_EXTRA_SUFFIXES)


def iter_public_load_files(
    krr_dir: Path,
    *,
    include_combined: bool = True,
) -> list[Path]:
    """Return sorted JSON-LD inputs for the public section 2 load surface."""
    inputs: set[Path] = set()
    combined = krr_dir / "combined_ontology.jsonld"
    if include_combined and combined.exists():
        inputs.add(combined)

    for subdir_name in PUBLIC_LOAD_SUBDIRS:
        subdir = krr_dir / subdir_name
        if not subdir.is_dir():
            continue
        for suffix in PUBLIC_LOAD_JSONLD_SUFFIXES:
            for path in subdir.rglob(f"*{suffix}"):
                if path.is_file() and is_public_jsonld_data_file(path):
                    inputs.add(path)
    return sorted(inputs)


# ---------------------------------------------------------------------------
# Combined-ontology composition (#416)
# ---------------------------------------------------------------------------
# `combined_ontology.jsonld` is the flagship "load-everything" artifact. Beyond
# the law peeps it fully MERGES these enrichment overlays (their target nodes
# are part of the law graph) and emits lightweight STUB nodes for every
# remaining cross-corpus object reference (court/EU/draft/regulation/
# harmonisation) so the file is graph-closed when loaded on its own. The
# amendment layer is now MERGED (not stubbed) and version forward edges are
# stripped (separate load surface) — see COMBINED_OVERLAY_SUBDIRS /
# COMBINED_STRIPPED_PREDICATES below (#561). The
# builder (`fix_all_issues.generate_combined_jsonld`) and the parity/closure
# gate (`validate_all`) BOTH read these constants — keep them as the one
# source of truth so the two never drift.
COMBINED_OVERLAY_SUBDIRS: tuple[str, ...] = (
    "sanctions",
    "institutions",
    "concepts",
    "annotations",
    # #561 (hybrid release-surface decision): fold the amendment layer into
    # combined so estleg:amendedBy / amends / hasAmendment targets resolve in
    # the flagship file instead of dangling. The amendment layer is moderate
    # (~40k nodes); the far larger version layer (provision_versions/, 211k
    # ProvisionVersion nodes) stays a separate surface and its forward edges are
    # stripped instead (see COMBINED_STRIPPED_PREDICATES).
    "amendments",
    # #463: EuroVoc subjects live in an overlay so a law regen cannot wipe them.
    "eurovoc",
)

# Compact-IRI prefixes each overlay subdir owns. The parity gate uses these to
# exempt an overlay's merged nodes from the stale-extra check ONLY when that
# overlay's source could not be ingested (an un-materialised LFS pointer). When
# the source IS materialised the normal check applies, so a stale overlay node
# left in combined is still flagged. Prefixes (not @type) are used so the
# exemption also covers an overlay's generic ``owl:Ontology`` wrapper/map node
# — e.g. annotations' ``estleg:Annotations_Oiguskantsler_Map`` — which a
# type-based rule would miss.
COMBINED_OVERLAY_ID_PREFIXES: dict[str, tuple[str, ...]] = {
    "sanctions": ("estleg:Sanction_",),
    "institutions": ("estleg:Institution_",),
    "concepts": ("estleg:Concept_", "estleg:LegalConcept_"),
    # covers both the estleg:Annotation_* nodes and the Annotations_*_Map wrapper
    "annotations": ("estleg:Annotation",),
}

# Marker placed on synthesised stub nodes so the parity gate can tell a
# graph-closure stub apart from a genuine source node.
STUB_NODE_MARKER: str = "estleg:isStubNode"

# Object predicates whose `estleg:` targets live ONLY in the separate "full
# load surface" (provision_versions/), NOT in combined. Per the hybrid
# release-surface decision (#561), the version layer is far too large (211k
# ProvisionVersion nodes) to fold into the flagship file, so combined must NOT
# emit forward edges into it — they are STRIPPED at build time
# (generate_combined_jsonld) rather than left dangling-but-exempt. A consumer
# that needs version history loads the full surface (PUBLIC_LOAD_SUBDIRS), where
# the edge and its target co-resolve.
COMBINED_STRIPPED_PREDICATES: frozenset[str] = frozenset(
    {
        "estleg:hasVersion",
        # #618: estleg:interpretsVersion links a court decision to the
        # estleg:ProvisionVersion in force at its decision date. Those version
        # nodes live in the separate provision_versions/ load surface (like
        # estleg:hasVersion), so the edge would dangle in the combined-only
        # graph. Strip it — the self-contained estleg:interpretationOutdated /
        # estleg:earliestSupersedingDate signals are retained instead, and the
        # full edge resolves on the seadusloome load surface.
        "estleg:interpretsVersion",
        # #681: estleg:resultedInVersion links an AmendmentEvent (amendments/
        # overlay, merged into combined since #561) to the ProvisionVersion it
        # produced (#429). The target lives only in provision_versions/, so
        # left in place the edge dangled 60,377 times in the rebuilt
        # combined-only graph. Strip it like the other version-layer forward
        # edges; it resolves on the full load surface.
        "estleg:resultedInVersion",
    }
)

# #589 (the enforcement half of #561): with version forward-edges stripped
# (above) and the amendment layer now merged into combined
# (COMBINED_OVERLAY_SUBDIRS), every estleg: INSTANCE-DATA object ref remaining in
# combined resolves to a present node or a graph-closure stub. The combined-alone
# closure gate therefore carries no exemptions for instance refs — a residual
# dangling estleg: ref is a real defect, not silently "Closed".
#
# The sole exemption is ``owl:versionIRI`` (#516): it is OWL ontology-header
# METADATA on the owl:Ontology node, pointing at the ontology's own version IRI
# (``https://w3id.org/estleg/<version>``), a project identifier that is
# deliberately NOT a corpus instance node. Under the legacy hash namespace the
# version IRI did not compact to ``estleg:`` so it was never closure-checked;
# the w3id SLASH namespace makes it compact to ``estleg:<version>``, which the
# closure loop would otherwise mis-flag as a dangling instance ref.
# ``prov:wasGeneratedBy`` (#456) points at the dataset-level
# ``estleg:Activity_CorpusBuild_*`` individual, which lives in void.ttl and is
# not a corpus instance node.
COMBINED_CLOSURE_EXEMPT_PREDICATES: frozenset[str] = frozenset(
    {"owl:versionIRI", "prov:wasGeneratedBy"}
)

# #488: a graph-closure stub keeps its real (often SHACL-shaped) `@type`, so the
# *standalone* combined artifact must publish a SHACL-conforming node for that
# type — not a label-only leaf. This maps each shaped `@type` to the
# minCount>=1, NON-`graphClosureExempt` property paths of the SHACL shape(s)
# targeting it that the stub must carry from its source node. `rdfs:label` is
# already covered by `fix_all_issues.STUB_KEEP_PROPS`, so it is omitted here.
#
# The enum-like `graphClosureExempt` classifiers (`estleg:caseType` /
# `estleg:draftType` / `estleg:legislativePhase` / `estleg:euDocumentType`) are
# DELIBERATELY excluded: their individuals live in the controlled vocabulary
# (`controlled_vocabulary.jsonld`), not on the instance, and the combined-only
# SHACL gate skips them exactly as the graph-closure gate does. Keep this map in
# lock-step with `shacl/estonian_legal_shapes.ttl`.
SHAPE_REQUIRED_CLOSURE_PROPS: dict[str, tuple[str, ...]] = {
    # NationalRegulationShape targets BOTH NationalRegulation and
    # MunicipalRegulation: documentType + terviktekstId (+ label).
    "estleg:NationalRegulation": ("estleg:documentType", "estleg:terviktekstId"),
    # MunicipalRegulation additionally satisfies MunicipalRegulationLayer1Shape
    # (enactedBy / enactedByMunicipality / titleNormalized).
    "estleg:MunicipalRegulation": (
        "estleg:documentType",
        "estleg:terviktekstId",
        "estleg:enactedBy",
        "estleg:enactedByMunicipality",
        "estleg:titleNormalized",
    ),
    # ProvisionRequires{Paragrahv,Summary,PartOfAct}Shape (#709/#741):
    # `sh:targetClass estleg:LegalProvision` with `sh:or ([sh:class
    # estleg:Subsection] [sh:path <prop>; sh:minCount 1])`. Every non-lõige
    # provision stub — state-regulation provisions typed LegalProvision directly,
    # and KovProvision / `Regulation_<id>` stubs, which the build-time type rollup
    # (#519) also types LegalProvision — must carry all three. The `sh:or`
    # Subsection escape is mirrored in SHAPE_REQUIRED_CLOSURE_WAIVERS below.
    # `paragrahv` / `summary` are leaf literals; `partOfAct` is an IRI edge in
    # STUB_SEMANTIC_EDGE_PREDICATES (its target is closed by the builder fixpoint).
    "estleg:LegalProvision": (
        "estleg:paragrahv",
        "estleg:summary",
        "estleg:partOfAct",
    ),
    # KovProvisionShape. (KovProvision ⊑ LegalProvision, so a KOV provision stub
    # also picks up the LegalProvision entry above once its supertypes are
    # materialised — see fix_all_issues._make_closure_stub.)
    "estleg:KovProvision": (
        "estleg:enactedBy",
        "estleg:enactedByMunicipality",
        "estleg:partOfAct",
    ),
    # SubsectionShape: a lõige carries its text and its parent §. Regulations
    # gained lõige nodes in the 2026-10-09 refresh (#722), and amendment events
    # (#713), law back-references, competence and sanction rows now point at
    # 55k of them, so combined holds them as stubs; a stub must still conform.
    # `parentProvision` is an IRI edge in STUB_SEMANTIC_EDGE_PREDICATES (the
    # builder fixpoint closes the parent § stub).
    "estleg:Subsection": ("estleg:legalText", "estleg:parentProvision"),
    # ProposedAmendmentShape — amendingDraft is the only required IRI edge
    # (rdfs:label comes from STUB_KEEP_PROPS).
    "estleg:ProposedAmendment": ("estleg:amendingDraft",),
    # HarmonisationLinkShape is optional, but combined stubs were dropping
    # the EE transposing-law edge that makes the layer queryable (#557).
    "estleg:HarmonisationLink": (
        "estleg:harmonises",
        "estleg:sharedDirective",
    ),
}

# The `sh:or` escapes of the shapes above: a shaped type's requirement is WAIVED
# for a node that also carries one of the listed types. The #741 provision trio
# excuses a lõige (`[sh:class estleg:Subsection]`), so a Subsection stub — which
# the type rollup also types LegalProvision — stays a lean leaf and does not
# copy paragrahv/summary/partOfAct. Keep in lock-step with the shapes' `sh:or`.
SHAPE_REQUIRED_CLOSURE_WAIVERS: dict[str, frozenset[str]] = {
    "estleg:LegalProvision": frozenset({"estleg:Subsection"}),
}

# The IRI-valued subset of SHAPE_REQUIRED_CLOSURE_PROPS: the only `estleg:`
# object-reference predicates a closure stub is allowed to carry. Every other
# `estleg:` ref is still stripped so the stub stays a graph-closure leaf. The
# combined graph-closure gate uses this to tell an intended semantic edge apart
# from a stripping regression — a stub may carry ONLY these predicates, and each
# target must still resolve inside combined (closed transitively by the builder).
# NB: each must be a FLAT IRI ref (`{"@id": …}`) — all four are sh:nodeKind
# sh:IRI / sh:class in the shapes. `iter_node_estleg_refs` attributes a nested
# `@id` to its innermost enclosing key, so a future shaped prop holding an
# estleg `@id` nested under some other key would be checked against that inner
# key, not the predicate name here.
STUB_SEMANTIC_EDGE_PREDICATES: frozenset[str] = frozenset(
    {
        "estleg:enactedBy",
        "estleg:enactedByMunicipality",
        "estleg:partOfAct",
        # SubsectionShape: a lõige stub's parent § (closed by the fixpoint).
        "estleg:parentProvision",
        # #520: its inverse, which materialize_combined_inverses re-asserts onto
        # the parent § stub from a lõige stub already in combined — closed by
        # construction, like estleg:references below.
        "estleg:hasSubsection",
        "estleg:amendingDraft",
        "estleg:harmonises",
        "estleg:sharedDirective",
        # #520: dropped-forward / inverse edges re-asserted onto stubs.
        "estleg:issuedUnder",
        "estleg:interpretsLaw",
        "estleg:transposedBy",
        "estleg:governs",
        # #520: the forward half of (references, referencedBy). Law peeps carry
        # `estleg:referencedBy` pointing at regulation provisions that combined
        # only holds as stubs (e.g. haldusmenetluse_seadus_Par_8 referencedBy
        # Reg_1048944_Par_1), and materialize_combined_inverses re-asserts the
        # forward `estleg:references` onto the stub. The edge is closed by
        # construction: the inverse pass mints it only from a node already
        # present in combined, so its target can never dangle.
        "estleg:references",
        # #708: the build copies estleg:partOfAct onto eli:is_part_of
        # (fix_all_issues.materialize_eli_alignments), so a provision stub that
        # carries partOfAct carries the same target under eli:is_part_of. It is
        # closed by construction: the target is the partOfAct target.
        "eli:is_part_of",
    }
)


def required_closure_props(node_type: object) -> tuple[str, ...]:
    """Return the union of SHACL-required closure props for a node's `@type`(s).

    Accepts the raw ``@type`` value (a string, a list, or ``None``) and returns
    the order-preserving, de-duplicated union of
    :data:`SHAPE_REQUIRED_CLOSURE_PROPS` entries for every shaped type present.
    A node typed by several shaped classes (e.g. ``MinisterialRegulation`` +
    ``NationalRegulation``) accumulates all their requirements. A type whose
    shape's ``sh:or`` escape is met (:data:`SHAPE_REQUIRED_CLOSURE_WAIVERS`, e.g.
    a ``Subsection`` that is also a ``LegalProvision``) contributes nothing.
    Lookup is on the ASSERTED types only; callers that need the RDFS-entailed
    supertypes (as combined materialises them, #519) must expand them first.
    """
    if node_type is None:
        return ()
    types = node_type if isinstance(node_type, list) else [node_type]
    out: list[str] = []
    for type_iri in types:
        waivers = SHAPE_REQUIRED_CLOSURE_WAIVERS.get(type_iri)
        if waivers and any(t in waivers for t in types):
            continue
        for prop in SHAPE_REQUIRED_CLOSURE_PROPS.get(type_iri, ()):
            if prop not in out:
                out.append(prop)
    return tuple(out)


#: #712: registry JSON-LD files outside ``krr_outputs/`` that combined merges,
#: relative to the repository root (``krr_dir.parent``). They stay out of
#: ``krr_outputs/`` to keep the krr file-count statistics stable, but their nodes
#: are edge targets (estleg:historicalMunicipality /
#: estleg:enactedByHistoricalMunicipality), so combined must carry them for a
#: combined-only graph to stay closed. validate_seadusloome_sync and
#: shacl_validate_all load the same file by path.
COMBINED_REGISTRY_RELPATHS: tuple[str, ...] = (
    "data/ehak/historical_municipalities.jsonld",
)


def iter_combined_registry_files(krr_dir: Path) -> list[Path]:
    """Return the existing registry files merged into combined (#712).

    Kept separate from :func:`iter_combined_overlay_files` because callers of
    that function resolve each overlay path relative to ``krr_dir``.
    """
    root = krr_dir.parent
    return [root / rel for rel in COMBINED_REGISTRY_RELPATHS if (root / rel).is_file()]


def iter_combined_overlay_files(krr_dir: Path) -> list[Path]:
    """Return the sorted overlay data files merged into combined (#416)."""
    files: set[Path] = set()
    for subdir_name in COMBINED_OVERLAY_SUBDIRS:
        subdir = krr_dir / subdir_name
        if not subdir.is_dir():
            continue
        for suffix in PUBLIC_LOAD_JSONLD_SUFFIXES:
            for path in subdir.rglob(f"*{suffix}"):
                if path.is_file() and is_public_jsonld_data_file(path):
                    files.add(path)
    return sorted(files)


def walk_object_refs(value: object, predicate: str) -> Iterator[tuple[str, str]]:
    """Yield ``(predicate, ref)`` for every JSON-LD ``@id`` under ``value``.

    Single graph-closure walker (#453): a nested object keeps the nearest
    non-``@list``/``@set`` key as its predicate. Used by the Seadusloome
    sync gate, ``validate_all.collect_internal_refs``, and
    ``iter_node_estleg_refs``.
    """
    if isinstance(value, dict):
        ref = value.get("@id")
        if isinstance(ref, str):
            yield predicate, ref
        for key, child in value.items():
            if key in {"@context", "@id"}:
                continue
            child_predicate = predicate if key in {"@list", "@set"} else key
            yield from walk_object_refs(child, child_predicate)
    elif isinstance(value, list):
        for item in value:
            yield from walk_object_refs(item, predicate)


# Back-compat alias — older call sites imported the private name.
_walk_object_refs = walk_object_refs


def canonical_estleg_ref(ref: str) -> str | None:
    """Return the compact ``estleg:`` form of an internal IRI, else ``None``.

    Recognises BOTH the compact ``estleg:Foo`` form and the expanded
    ``https://w3id.org/estleg/Foo`` form, so a closure check can
    never be fooled by a serialisation that uses full IRIs. Mirrors the
    Seadusloome sync gate's ``_canonical_estleg_id``.
    """
    if ref.startswith("estleg:"):
        return ref
    if ref.startswith(NS):
        return "estleg:" + ref[len(NS):]
    return None


def iter_node_estleg_refs(node: dict) -> Iterator[tuple[str, str]]:
    """Yield ``(predicate, target)`` for each internal ``estleg:`` object ref.

    ``predicate`` is the nearest enclosing property (matching the sync gate's
    walker — a ref nested inside a structured value is attributed to its
    innermost key, not the top-level one), and ``target`` is canonicalised to
    the compact ``estleg:`` form so a ref expressed as a full
    ``https://w3id.org/estleg/…`` IRI is still recognised.
    ``@id``/``@type``/``@context`` are skipped: ``@type`` class IRIs are not
    object references for closure purposes (matching how the corpus treats
    per-law ``estleg:LegalProvision_*`` classes).
    """
    for key, value in node.items():
        if key in ("@id", "@type", "@context"):
            continue
        for pred, ref in _walk_object_refs(value, key):
            canonical = canonical_estleg_ref(ref)
            if canonical is not None:
                yield pred, canonical


# ---------------------------------------------------------------------------
# JSON-LD shared context
# ---------------------------------------------------------------------------
NS = "https://w3id.org/estleg/"

# ---------------------------------------------------------------------------
# Act-root IRI mint / parse (#444)
# ---------------------------------------------------------------------------
# Every act/regulation (and the handful of subcorpus-map wrappers) uses
# ``estleg:<prefix>_Map``. The snapshot year is NOT part of the work IRI
# (#445); it lives on ``estleg:kehtiv`` / ActExpression. ``MAP_IRI_YEAR``
# is the year the pre-v2 corpus stamped and is still stripped by the parser.
MAP_IRI_YEAR = 2026
MAP_IRI_SUFFIX = "_Map"
MAP_IRI_TOKEN_RE = re.compile(r"_Map_\d{4}")
MAP_IRI_RE = re.compile(r"_Map(?:_\d{4})?$")
_ESTONIAN_TRANSLIT = str.maketrans("äöüõšžÄÖÜÕŠŽ", "aouoszAOUOSZ")
_ACT_IRI_SUFFIX_PATTERNS: tuple[re.Pattern[str], ...] = (
    MAP_IRI_RE,
    re.compile(r"_Map$"),
    re.compile(r"_(?:Procedure|Substantive)Map_\d{4}$"),
    re.compile(r"_Osa\d+(?:_.+)?$"),
    re.compile(r"_Par_?\d+(?:_.+)?$"),
    re.compile(r"_Chapter_?\d+(?:_.+)?$"),
    re.compile(r"_Division_?\d+(?:_.+)?$"),
    re.compile(r"_TopicScheme\d*$"),
    re.compile(r"_Ontology(?:_v\d+)?$"),
)


def compact_iri_local(iri: str) -> str:
    """Local name of an ``estleg:`` / expanded-NS IRI (empty if neither)."""
    if iri.startswith("estleg:"):
        return iri[len("estleg:") :]
    if iri.startswith(NS):
        return iri[len(NS) :].lstrip("/#")
    return ""


def ascii_iri_key(local: str) -> str:
    """Transliterate Estonian letters in an IRI local name (Ä→A, Õ→O, …)."""
    return local.translate(_ESTONIAN_TRANSLIT)


def mint_act_iri(prefix: str, *, year: int | None = None) -> str:
    """Mint ``estleg:<prefix>_Map``. ``prefix`` may already be compact.

    ``year`` is accepted for call-site compatibility and ignored: the
    snapshot stamp is not part of the work IRI (#445).
    """
    _ = year
    local = compact_iri_local(prefix) if prefix.startswith(("estleg:", "http")) else prefix
    local = local.strip().removeprefix("estleg:").strip("_")
    local = MAP_IRI_TOKEN_RE.sub("", local)
    local = re.sub(r"_(?:Procedure|Substantive)Map$", "", local)
    if local.endswith("_Map"):
        local = local[: -len("_Map")]
    local = ascii_iri_key(local).strip("_")
    return f"estleg:{local}_Map"


def is_map_iri(iri: str) -> bool:
    """True when ``iri`` is an act/map root (``_Map`` / ``_Map_<year>``)."""
    local = compact_iri_local(iri) or iri
    return bool(
        MAP_IRI_RE.search(local)
        or re.search(r"_(?:Procedure|Substantive)Map(?:_\d{4})?$", local)
    )


def act_prefix_from_iri(iri: str) -> str | None:
    """Recover the mint prefix from an act, part, or provision IRI.

    Multi-segment prefixes stay intact: ``estleg:KARIST_2_Osa1_1_87`` →
    ``KARIST_2``; ``estleg:Reg_1052132_Map_2026`` → ``Reg_1052132``.
    Returns ``None`` when ``iri`` is not an estleg local name.
    """
    local = compact_iri_local(iri)
    if not local:
        if iri and ":" not in iri and "/" not in iri:
            local = iri
        else:
            return None
    prev = None
    while prev != local:
        prev = local
        for pat in _ACT_IRI_SUFFIX_PATTERNS:
            match = pat.search(local)
            if match:
                local = local[: match.start()]
                break
    return local or None

# ---------------------------------------------------------------------------
# Ontology version (#616)
# ---------------------------------------------------------------------------
# Single source of truth for the published ontology version. SemVer, matching
# the Keep-a-Changelog history in CHANGELOG.md (last cut 0.10.0). Kept in lockstep
# with ``[project].version`` in ``pyproject.toml`` — a drift guard in
# ``tests/test_ontology_version.py`` fails CI if they diverge. Bump this (and
# pyproject, and cut a CHANGELOG section + git tag) on every release so consumers
# can pin/cite a version.
ONTOLOGY_VERSION = "1.0.0"
# The ontology IRI (the namespace ``NS`` without its trailing separator, ``#``
# for the legacy hash form or ``/`` for the slash form); ``versionIRI`` is this
# plus the version, so each release is independently dereferenceable.
ONTOLOGY_IRI = NS.rstrip("#/")
ONTOLOGY_VERSION_IRI = f"{ONTOLOGY_IRI}/{ONTOLOGY_VERSION}"


COMBINED_RIGHTS_STATEMENT = (
    "Layered rights (DRAFT). This graph is NOT licensed as a whole: it is "
    "predominantly third-party legal text (Riigi Teataja, EIS, RIK/Riigikohus; "
    "EU material (c) European Union, reused under Commission Decision "
    "2011/833/EU) that keeps its source terms. Only the original compilation "
    "layer (selection and arrangement, minted estleg: IRIs, TBox, derived "
    "links) is offered under CC BY 4.0. See NOTICE and docs/DATA_RIGHTS.md."
)


def combined_ontology_header(version: str = ONTOLOGY_VERSION) -> dict:
    """Build the ``owl:Ontology`` / Dataset header stamped into combined (#616, #517).

    ``combined_ontology.jsonld`` is synthesised from scratch each build and has
    no dataset-level header, so consumers had no in-graph version to pin. This
    returns a single header node (inserted at ``@graph[0]`` by the builder)
    carrying ``owl:versionInfo`` + ``owl:versionIRI`` so the shipped graph is
    self-describing, plus the in-band VoID/DCAT Dataset typing and the
    publisher and a layered ``dcterms:rights`` statement (#517, #710: only the
    compilation layer is CC BY 4.0, so there is no whole-graph licence). It carries no
    ``estleg:`` object references (and no ``void:exampleResource`` pointing at
    a corpus node), so it is inert for the graph-closure gate. No wall-clock
    date — keeping the build deterministic (the version string is the
    pinnable identity). ``estleg:consistencyChecked`` is the #522 T-Box
    checker stamp (not an owlrl run over this 265 MB graph).
    ``prov:wasGeneratedBy`` is the #456 dataset-level activity (future
    combined builds only — the committed 265 MB graph is not rewritten).
    """
    activity_id = f"estleg:Activity_CorpusBuild_{version.replace('.', '_')}"
    return {
        "@id": ONTOLOGY_IRI,
        "@type": ["owl:Ontology", "void:Dataset", "dcat:Dataset"],
        "rdfs:label": "Estonian Legal Ontology — combined graph",
        "dcterms:title": {
            "@value": "Estonian Legal Ontology",
            "@language": "en",
        },
        "dcterms:publisher": {"@id": "https://github.com/henrikaavik"},
        # #710: no whole-graph dcterms:license. The graph is predominantly
        # third-party legal text; only the compilation layer is CC BY 4.0
        # (NOTICE, docs/DATA_RIGHTS.md, metadata.jsonld per-distribution licences).
        "dcterms:rights": COMBINED_RIGHTS_STATEMENT,
        "owl:versionInfo": version,
        "owl:versionIRI": {"@id": f"{ONTOLOGY_IRI}/{version}"},
        "void:uriSpace": NS,
        "prov:wasGeneratedBy": {"@id": activity_id},
        "estleg:consistencyChecked": {"@value": True, "@type": "xsd:boolean"},
    }

# Unused in instance JSON-LD: rdf:type is ``@type``; rdf:langString is a
# SHACL/Turtle datatype, not a JSON-LD term. Ticket #392.
UNUSED_RDF_CONTEXT_LINE = '    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",\n'
# schema.org is used on act roots (``schema:Legislation``, #543) and in
# metadata.jsonld. Official IRI is https://schema.org/ (with the slash).
# Kept as a named constant so callers can detect the historical
# ``http://schema.org/`` line; it is no longer stripped.
UNUSED_SCHEMA_CONTEXT_LINE = '    "schema": "https://schema.org/",\n'


def strip_unused_jsonld_context_prefixes(
    text: str, *, drop_schema: bool = False
) -> str:
    """Remove unused ``rdf:`` @context lines.

    ``schema:`` is used (#543) and is never stripped, even if
    ``drop_schema`` is True (parameter kept for call-site compatibility).
    """
    _ = drop_schema
    return text.replace(UNUSED_RDF_CONTEXT_LINE, "")


CONTEXT: dict[str, str] = {
    "estleg": NS,
    "owl": "http://www.w3.org/2002/07/owl#",
    "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
    "xsd": "http://www.w3.org/2001/XMLSchema#",
    "dc": "http://purl.org/dc/elements/1.1/",
    "skos": "http://www.w3.org/2004/02/skos/core#",
    "dcterms": "http://purl.org/dc/terms/",
    "eli": "http://data.europa.eu/eli/ontology#",
    "void": "http://rdfs.org/ns/void#",
    "dcat": "http://www.w3.org/ns/dcat#",
    "prov": "http://www.w3.org/ns/prov#",
    "schema": "https://schema.org/",
}

# Prefixes a combined JSON-LD @context must publish so in-band Dataset terms
# compact. dcterms is included because the head uses dcterms:title/publisher/license.
COMBINED_DATASET_CONTEXT_PREFIXES: tuple[str, ...] = (
    "void",
    "dcat",
    "dcterms",
    "prov",
)

# Combined JSON-LD distributions that carry an in-band Dataset head (#517).
# ``relpath`` is relative to ``krr_outputs/``. Flagship uses
# :func:`combined_ontology_header` unchanged; others may rename the label.
# #720: ``contains_personal_data`` is stamped in-band on each head as
# ``estleg:containsPersonalData`` (mirrors the metadata.jsonld distributions).
# CURIA carries named-party EU decisions. The flagship is False on a measured
# basis: its Riigikohus layer is 9,339 closure stubs (label "RK <case number>",
# decisionLink, decisionDate; no names in-graph as of 2026-10-08) and the full
# decisions stay in the riigikohus/ bucket, which is not a combined target; the
# flag therefore agrees with the un-flagged laws distribution in metadata.jsonld.
# eelnoud is not assessed for author names and is False pending that review.
COMBINED_JSONLD_TARGETS: tuple[dict[str, object], ...] = (
    {
        "relpath": "combined_ontology.jsonld",
        "flagship": True,
        "label": None,
        "contains_personal_data": False,
    },
    {
        "relpath": "eurlex/eurlex_combined.jsonld",
        "flagship": False,
        "label": "Estonian Legal Ontology — EUR-Lex combined",
        "contains_personal_data": False,
    },
    {
        "relpath": "curia/curia_combined.jsonld",
        "flagship": False,
        "label": "Estonian Legal Ontology — CURIA combined",
        "contains_personal_data": True,
    },
    {
        "relpath": "eelnoud/eelnoud_combined.jsonld",
        "flagship": False,
        "label": "Estonian Legal Ontology — drafts combined",
        "contains_personal_data": False,
    },
    {
        "relpath": "concepts/concepts_combined.jsonld",
        "flagship": False,
        "label": "Estonian Legal Ontology — concepts combined",
        "contains_personal_data": False,
    },
    {
        "relpath": "act_expressions_combined.jsonld",
        "flagship": False,
        "label": "Estonian Legal Ontology — act expressions combined",
        "ontology_id": f"{ONTOLOGY_IRI}/dataset/act-expressions",
        "contains_personal_data": False,
    },
)


def combined_dataset_header(
    *,
    label: str | None = None,
    ontology_id: str | None = None,
    title: str | None = None,
    version: str = ONTOLOGY_VERSION,
) -> dict:
    """Thin variant of :func:`combined_ontology_header` for non-flagship files.

    Same compilation-layer license (CC BY 4.0), publisher, and Dataset types.
    Callers may rename the distribution via ``label`` / ``ontology_id`` so a
    subset graph is not published under the flagship ontology IRI. Still omits
    ``void:exampleResource`` so it stays closure-inert.
    """
    header = combined_ontology_header(version)
    if label is not None:
        header["rdfs:label"] = label
    if title is not None:
        header["dcterms:title"] = {"@value": title, "@language": "en"}
    elif label is not None:
        header["dcterms:title"] = {"@value": label, "@language": "en"}
    if ontology_id is not None:
        header["@id"] = ontology_id
    return header


def _jsonld_type_list(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, str)]
    return []


def is_ontology_or_dataset_head(node: object) -> bool:
    """True when ``node`` is already an ontology / Dataset graph head."""
    if not isinstance(node, dict):
        return False
    types = _jsonld_type_list(node.get("@type"))
    return any(
        item in types
        for item in ("owl:Ontology", "void:Dataset", "dcat:Dataset", "schema:Dataset")
    )


def merge_dataset_context(context: object) -> dict:
    """Copy ``context`` and ensure void / dcat / dcterms prefixes from CONTEXT."""
    merged = dict(context) if isinstance(context, dict) else dict(CONTEXT)
    for prefix in COMBINED_DATASET_CONTEXT_PREFIXES:
        merged.setdefault(prefix, CONTEXT[prefix])
    return merged


def apply_inband_dataset_fields(node: dict, *, label: str | None = None) -> dict:
    """Upgrade an existing ontology head with in-band Dataset fields (#517)."""
    types = _jsonld_type_list(node.get("@type"))
    for type_iri in ("owl:Ontology", "void:Dataset", "dcat:Dataset"):
        if type_iri not in types:
            types.append(type_iri)
    node["@type"] = types
    template = combined_ontology_header()
    if label is not None:
        node["rdfs:label"] = label
        node["dcterms:title"] = {"@value": label, "@language": "en"}
    elif "dcterms:title" not in node:
        node["dcterms:title"] = template["dcterms:title"]
    # #710: drop a stale whole-graph licence; the rights statement replaces it.
    node.pop("dcterms:license", None)
    for key in ("dcterms:publisher", "dcterms:rights", "void:uriSpace"):
        if key not in node:
            node[key] = template[key]
    # #705: the version keys are build-derived, so they are overwritten
    # unconditionally -- every combined head (sub-corpus aggregates included)
    # must say which ontology version produced it.
    node["owl:versionInfo"] = ONTOLOGY_VERSION
    node["owl:versionIRI"] = {"@id": ONTOLOGY_VERSION_IRI}
    return node


def combined_target_contains_personal_data(relpath: str) -> bool | None:
    """The #720 personal-data flag of a ``COMBINED_JSONLD_TARGETS`` entry.

    Returns ``None`` for a path that is not a registered combined target.
    """
    for target in COMBINED_JSONLD_TARGETS:
        if target.get("relpath") == relpath:
            value = target.get("contains_personal_data")
            return value if isinstance(value, bool) else None
    return None


def stamp_personal_data_flag(head: dict, contains_personal_data: bool | None) -> None:
    """Stamp the #720 ``estleg:containsPersonalData`` flag on a Dataset head."""
    if contains_personal_data is not None:
        head["estleg:containsPersonalData"] = {
            "@value": contains_personal_data,
            "@type": "xsd:boolean",
        }


def stamp_combined_dataset_head(
    doc: dict,
    *,
    flagship: bool = False,
    label: str | None = None,
    ontology_id: str | None = None,
    contains_personal_data: bool | None = None,
) -> dict:
    """Insert or upgrade ``@graph[0]`` as an in-band Dataset head (#517).

    Flagship ``combined_ontology.jsonld`` always gets
    :func:`combined_ontology_header` at ``@graph[0]``. Other combined files
    keep an existing ``owl:Ontology`` head (adding Dataset types + rights)
    or receive :func:`combined_dataset_header` when no head is present.
    ``contains_personal_data`` (#720), when given, is stamped on the chosen
    head as ``estleg:containsPersonalData``.
    """
    doc["@context"] = merge_dataset_context(doc.get("@context"))
    graph = doc.get("@graph")
    if not isinstance(graph, list):
        graph = []
        doc["@graph"] = graph

    if flagship:
        header = combined_ontology_header()
        if graph and isinstance(graph[0], dict) and graph[0].get("@id") == header["@id"]:
            graph[0] = header
        else:
            graph.insert(0, header)
    elif graph and is_ontology_or_dataset_head(graph[0]):
        apply_inband_dataset_fields(graph[0], label=label)
    else:
        graph.insert(
            0,
            combined_dataset_header(label=label, ontology_id=ontology_id),
        )
    stamp_personal_data_flag(graph[0], contains_personal_data)
    return doc

# ---------------------------------------------------------------------------
# KOV body-word canonicalization and issuer-name normalization (Layer 2c PR #3)
# ---------------------------------------------------------------------------
# Court summaries cite KOV bodies using genitive forms (Linnavalitsuse,
# Vallavalitsuse); KOV peep estleg:issuer fields use nominative (Linnavalitsus,
# Vallavalitsus). The volikogu forms are identical in both cases. BODY_CANON
# normalizes either side's body word to the nominative form so issuer-string
# compare works after normalize_issuer_name().
BODY_CANON: dict[str, str] = {
    "linnavalitsuse": "linnavalitsus",
    "vallavalitsuse": "vallavalitsus",
    "linnavalitsus":  "linnavalitsus",
    "vallavalitsus":  "vallavalitsus",
    "linnavolikogu":  "linnavolikogu",
    "vallavolikogu":  "vallavolikogu",
}


def normalize_issuer_name(s: str) -> str:
    """Lowercase + Estonian diacritic transliteration + whitespace collapse.

    Same approach as Layer 1 ``titleNormalized``. Used at both index-build
    time (over KOV peep ``estleg:issuer`` strings) and citation-resolve
    time (over reconstructed display name from a regex match).
    """
    s = s.lower()
    for src, dst in (
        ("õ", "o"), ("ä", "a"), ("ö", "o"),
        ("ü", "u"), ("š", "s"), ("ž", "z"),
    ):
        s = s.replace(src, dst)
    return " ".join(s.split())


def act_deprecation(doc: object) -> tuple[bool, str | None]:
    """Return ``(is_deprecated, replaced_by_iri)`` for a law-peep document.

    Reads the act root (the ``owl:Ontology`` / ``*_Map`` node): a truthy
    ``owl:deprecated`` marks the act family retired (#426/#445), and
    ``dcterms:isReplacedBy`` points at the canonical replacement act ``@id``.

    Shared by every law-matching/indexing path (cross-references, transposition,
    harmonisation) so a deprecated/replaced act (e.g. ``PGS_Map_2026`` →
    ``POHIKO_Map_2026``, or the corrupt ``volaigusseadus`` VÕS slug) is rejected
    *before* it becomes a resolution candidate — #573/#578.
    """
    graph = doc.get("@graph", []) if isinstance(doc, dict) else (doc if isinstance(doc, list) else [])
    for node in graph:
        if not isinstance(node, dict):
            continue
        if not is_domain_individual(node) and "owl:Ontology" not in node_type_list(node):
            continue
        dep = node.get("owl:deprecated")
        if isinstance(dep, dict):
            dep = dep.get("@value")
        if dep is True or (isinstance(dep, str) and dep.strip().lower() == "true"):
            repl = node.get("dcterms:isReplacedBy")
            repl_iri = repl.get("@id") if isinstance(repl, dict) else (repl if isinstance(repl, str) else None)
            return True, repl_iri
    return False, None


def et_literal(text: str) -> dict[str, str]:
    """JSON-LD language-tagged Estonian string (#437)."""
    return {"@value": text, "@language": "et"}


def bilingual_label(et: str, en: str) -> list[dict[str, str]]:
    """``rdfs:label`` array with ``@et`` and ``@en`` (#437)."""
    return [
        {"@value": et, "@language": "et"},
        {"@value": en, "@language": "en"},
    ]


def title_langstrings(
    title_et: str, title_en: str | None = None
) -> dict[str, str] | list[dict[str, str]]:
    """``dcterms:title`` as an ``@et`` literal, plus ``@en`` when present (#510)."""
    et = {"@value": title_et, "@language": "et"}
    if title_en:
        return [et, {"@value": title_en, "@language": "en"}]
    return et


def merge_title_langstring(node: dict, language: str, text: str) -> bool:
    """Ensure ``dcterms:title`` carries ``text`` tagged ``language``.

    A bare string is treated as untagged Estonian and promoted to a
    langString list so an English title can sit beside it (#510 / #437).
    Returns True when the node changed.
    """
    if not text:
        return False
    wanted = {"@value": text, "@language": language}
    current = node.get("dcterms:title")
    if current is None:
        node["dcterms:title"] = wanted
        return True
    if isinstance(current, dict):
        if current.get("@value") == text and current.get("@language") == language:
            return False
        items = [current]
    elif isinstance(current, str):
        if language == "et" and current == text:
            return False
        items = [{"@value": current, "@language": "et"}]
    elif isinstance(current, list):
        items = list(current)
    else:
        items = []
    for item in items:
        if (
            isinstance(item, dict)
            and item.get("@language") == language
            and item.get("@value") == text
        ):
            return False
        if isinstance(item, dict) and item.get("@language") == language:
            item["@value"] = text
            node["dcterms:title"] = items
            return True
    items.append(wanted)
    node["dcterms:title"] = items
    return True


def jsonld_text(
    value: object, default: str = "", *, prefer_language: str | None = None
) -> str:
    """Return a plain string from common JSON-LD text shapes.

    Generated corpus fields may be plain strings, value objects such as
    ``{"@value": "...", "@language": "et"}``, or lists of those objects.
    Semantic extractors should call this before regex/token processing so
    fresh generator output and enriched normalized output use one contract.
    When ``prefer_language`` is set, language-tagged lists prefer matching
    values but fall back to the default joined text if no match exists.
    """
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        # Issue #600: the scalar-dict branch previously returned ``default``
        # (empty) when ``prefer_language`` did not match the dict's
        # ``@language`` — so ``jsonld_text(et_title, prefer_language="en")``
        # silently yielded "" with no error, contradicting the docstring's
        # promise of a fallback. Always return the available ``@value``;
        # language *preference* (not exclusion) is applied at the list level
        # via ``_jsonld_language_matches`` so a list with both languages can
        # still prefer the requested one while a lone off-language scalar
        # still surfaces its text.
        text = value.get("@value")
        return text if isinstance(text, str) else default
    if isinstance(value, list):
        if prefer_language:
            preferred = [
                text
                for item in value
                if _jsonld_language_matches(item, prefer_language)
                and (text := jsonld_text(item))
            ]
            if preferred:
                return " ".join(preferred)
        parts = [text for item in value if (text := jsonld_text(item))]
        return " ".join(parts) if parts else default
    return default


def _jsonld_language_matches(item: object, prefer_language: str) -> bool:
    """Return True when ``item`` is acceptable for ``prefer_language``.

    A value-object with an explicit, differing ``@language`` is rejected so
    a mixed-language list can prefer the requested language; everything else
    (plain strings, language-less value objects, matching objects, nested
    lists) is accepted so language *preference* never hides a value that has
    no competing same-language alternative (#600).
    """
    if isinstance(item, dict):
        language = item.get("@language")
        if isinstance(language, str) and language != prefer_language:
            return False
    return True


def jsonld_texts(value: object, *, prefer_language: str | None = None) -> list[str]:
    """Return all plain strings from common JSON-LD text shapes.

    When ``prefer_language`` is set, value objects whose explicit
    ``@language`` differs are dropped (untagged / matching values are kept).
    #600: this filtering is applied here via ``_jsonld_language_matches``
    rather than relying on ``jsonld_text`` returning "" on a mismatch — the
    scalar-dict branch of ``jsonld_text`` no longer silently empties an
    off-language value (that masked et-only titles under ``prefer_language``).
    """
    if isinstance(value, list):
        out: list[str] = []
        for item in value:
            out.extend(jsonld_texts(item, prefer_language=prefer_language))
        return out
    if prefer_language and not _jsonld_language_matches(value, prefer_language):
        return []
    text = jsonld_text(value)
    return [text] if text else []


def classifier_text(node: dict) -> str:
    """Return the provision text heuristic classifiers should read (#368).

    Prefer ``estleg:legalText`` so a 500-character ``estleg:summary``
    preview cannot hide the rest of the provision. Fall back to summary
    when legal text is absent (stubs, pre-legalText peeps).
    """
    text = jsonld_text(node.get("estleg:legalText", ""))
    if text:
        return text
    return jsonld_text(node.get("estleg:summary", ""))


# ---------------------------------------------------------------------------
# Source provenance helper (issue #113)
# ---------------------------------------------------------------------------

def source_provenance(
    rt_url: str | None = None,
    db_name: str | None = None,
    label: str | None = None,
    *,
    language: str | None = "et",
) -> dict:
    """Build the canonical source-provenance field pair for an act node.

    Implements the "Source provenance" contract documented in
    ``docs/SCHEMA_REFERENCE.md``. The contract is:

    - ``dcterms:source`` — reserved for a resolvable IRI object
      ``{"@id": "https://..."}``. Emitted only when ``rt_url`` is a
      non-empty string. Validated by
      ``validate_all.validate_source_provenance``.
    - ``dcterms:title`` — the structured (preferably language-tagged)
      canonical title. Emitted from ``label`` when given; this is the
      field downstream enrichers should prefer for titles.
    - ``dc:source`` — the **legacy human-readable source descriptor**.
      It is intentionally overloaded across document types: an RT/source
      citation string, the act title, or the originating-database name.
      Set to ``label`` if given, else ``db_name``. Stable but legacy —
      not to be removed; new data should also emit ``dcterms:source``
      where an authoritative IRI exists. Validated (typing only) by
      ``validate_all.validate_dc_source``.

    The consumer fallback chain documented in SCHEMA_REFERENCE is:
    for a resolvable URL — ``dcterms:source`` IRI → URL parsed from
    ``dc:source`` (only if it is a URL) → none; for a title —
    ``dcterms:title`` → ``dc:source`` string → ``rdfs:label``.

    Note: most generators currently build these fields inline; this
    helper centralises and documents the shape rather than being wired
    through every generator. Returned dict contains only the keys that
    have a value, so callers can ``ontology_node.update(...)`` it.
    """
    fields: dict = {}
    # dc:source — legacy human-readable descriptor (title preferred, else
    # the originating-database / source label).
    legacy = label if label else db_name
    if legacy:
        fields["dc:source"] = legacy
    # dcterms:title — structured canonical title.
    if label:
        fields["dcterms:title"] = (
            {"@value": label, "@language": language} if language else label
        )
    # dcterms:source — resolvable IRI object only; never a bare string.
    if isinstance(rt_url, str) and rt_url:
        fields["dcterms:source"] = {"@id": rt_url}
    return fields


# ---------------------------------------------------------------------------
# Run-counters helper (Layer 2c PR #3)
# ---------------------------------------------------------------------------
# Pipelines that read many JSON files and need to record malformed inputs
# under coverage-report fields share this accumulator so failure
# bookkeeping (files_skipped + skip_reasons + error_count + failure_samples)
# stays atomic. _safe_load wraps json.load with the four bumps; callers
# treat None as "skip this file."

# In-memory cap on failures samples. The downstream coverage-report writer
# (kov_pipeline_coverage.write_coverage_report) enforces a final cap of 20
# samples in the JSON output. We over-provision 10× that cap here so a
# single run can collect a diverse pool across reasons before the writer
# truncates — otherwise a single high-frequency failure (e.g. a corrupt
# fixture) could fill the 20-slot budget and crowd out other failure modes.
_FAILURE_SAMPLES_INMEMORY_CAP = 200


@dataclass
class _RunCounters:
    """Mutable accumulator threaded through every read site of a pipeline.

    De-dup set ``seen_error_paths`` ensures the same malformed file
    encountered by multiple walks (cleanup, index-build, processing)
    counts once toward ``file_skips`` rather than once per walk.
    """

    file_skips: int = 0
    error_count: int = 0
    skip_reasons: dict[str, int] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)
    seen_error_paths: set[Path] = field(default_factory=set)

    def bump_skip(self, reason: str, sample: str) -> None:
        self.file_skips += 1
        self.error_count += 1
        self.skip_reasons[reason] = self.skip_reasons.get(reason, 0) + 1
        if len(self.failures) < _FAILURE_SAMPLES_INMEMORY_CAP:
            self.failures.append(sample)

    def bump_citation_skip(self, reason: str, sample: str) -> None:
        """Citation-level skip: bumps skip_reasons + failures only.

        Use this for per-citation routing (ambiguous_key, unknown_issuer,
        etc.) where the underlying file is fine and only one citation
        within it is skipped. Use bump_skip() instead when the entire
        file is unreadable (file_skips/error_count get bumped there).
        """
        self.skip_reasons[reason] = self.skip_reasons.get(reason, 0) + 1
        if len(self.failures) < _FAILURE_SAMPLES_INMEMORY_CAP:
            self.failures.append(sample)

    def bump_citation_count(self, reason: str) -> None:
        """Counter-only bump (no failure sample) — for known-deferred buckets."""
        self.skip_reasons[reason] = self.skip_reasons.get(reason, 0) + 1


def _safe_load(path: Path, counters: _RunCounters) -> dict | None:
    """Load JSON from ``path``; return ``None`` and bump counters on failure.

    Same path counted only once across the whole run via
    ``counters.seen_error_paths``.
    """
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (ValueError, OSError) as exc:
        # Issue #600: split corruption (ValueError/JSONDecodeError) from
        # transient I/O failure (OSError: PermissionError, EIO, ...). An
        # OSError on a *valid* file is not corruption — recording it as
        # ``json_decode_error`` over-counts corruption and masks a
        # recoverable I/O fault. Bucket the two reasons separately.
        reason = "io_error" if isinstance(exc, OSError) else "json_decode_error"
        if path not in counters.seen_error_paths:
            counters.seen_error_paths.add(path)
            counters.bump_skip(
                reason,
                f"{reason} | {path.name} | "
                f"{type(exc).__name__}: {str(exc)[:80]}",
            )
        return None


# ---------------------------------------------------------------------------
# Paragraph citation regex fragment
#
# Handles all Estonian grammatical cases for the § symbol:
#   §, §§, §-de, §-des, §-d, §-s, §-st, §-le, §-i, §-ga
# Also accepts non-breaking hyphen (\u2011).
# ---------------------------------------------------------------------------
PAR_SUFFIX = r"§§?(?:[\-\u2011](?:de(?:s)?|d|s|st|le|i|ga))?"


# ---------------------------------------------------------------------------
# Estonian month names (genitive) -- single source of truth (#602)
#
# The genitive month form "<day>. <month-genitive> <year>" appears in three
# extractors (preamble citation in extract_cross_references, state-reg date
# parsing there, and KOV act-date matching in
# extract_court_provision_links). The 12-entry table was copy-pasted into
# each, so a new surface form had to be patched in three places. Hoisted
# here as ``ESTONIAN_MONTHS_GENITIVE`` (ordered genitive -> 2-digit number)
# with ``ESTONIAN_MONTH_ALT`` a ready-made regex alternation built FROM it
# so the dict and the pattern can never drift apart.
# ---------------------------------------------------------------------------
ESTONIAN_MONTHS_GENITIVE: dict[str, str] = {
    "jaanuari": "01", "veebruari": "02", "märtsi": "03", "aprilli": "04",
    "mai": "05", "juuni": "06", "juuli": "07", "augusti": "08",
    "septembri": "09", "oktoobri": "10", "novembri": "11", "detsembri": "12",
}

# Regex alternation of the genitive month forms (no capturing group, no
# anchors) for callers that match a date in text. Built from the mapping so
# adding a form in one place updates every consumer.
ESTONIAN_MONTH_ALT: str = "|".join(ESTONIAN_MONTHS_GENITIVE)


# ---------------------------------------------------------------------------
# Output paths
# ---------------------------------------------------------------------------
def discover_repo_root() -> Path:
    """Locate the checkout that owns this package (issue #472)."""
    start = Path(__file__).resolve().parent
    for candidate in [start, *start.parents]:
        if (candidate / "pyproject.toml").is_file() and (
            candidate / "estleg_client"
        ).is_dir():
            return candidate
    return Path(__file__).resolve().parents[2]


REPO_ROOT = discover_repo_root()
KRR_DIR = REPO_ROOT / "krr_outputs"

# Domain individuals that must not also be typed owl:Ontology (#435).
# Dataset/graph headers may stay owl:Ontology when they are NOT these classes.
DOMAIN_INDIVIDUAL_TYPES: frozenset[str] = frozenset(
    {
        "estleg:Act",
        "estleg:Law",
        "estleg:Part",
        "estleg:DomesticRegulation",
        "estleg:NationalRegulation",
        "estleg:GovernmentRegulation",
        "estleg:MinisterialRegulation",
        "estleg:MunicipalRegulation",
    }
)


def node_type_list(node: dict) -> list[str]:
    raw = node.get("@type")
    if isinstance(raw, str):
        return [raw]
    if isinstance(raw, list):
        return [item for item in raw if isinstance(item, str)]
    return []


def is_domain_individual(node: dict) -> bool:
    """True when the node is a law/regulation individual, not a graph header."""
    return bool(DOMAIN_INDIVIDUAL_TYPES.intersection(node_type_list(node)))


def is_graph_header(node: dict) -> bool:
    """True for a bare ``owl:Ontology`` header with no act/regulation class."""
    types = node_type_list(node)
    return "owl:Ontology" in types and not DOMAIN_INDIVIDUAL_TYPES.intersection(types)


def act_root_node(doc: dict) -> dict | None:
    """Return the act/regulation individual, else a bare ontology header."""
    fallback = None
    for node in doc.get("@graph") or []:
        if not isinstance(node, dict):
            continue
        if is_domain_individual(node):
            return node
        if fallback is None and "owl:Ontology" in node_type_list(node):
            fallback = node
    return fallback


def strip_ontology_from_domain_individual(node: dict) -> bool:
    """Drop ``owl:Ontology`` from an Act/Law/regulation individual.

    Returns True when the node changed. Graph-only ``owl:Ontology``
    headers (no domain class) are left untouched.
    """
    types = node_type_list(node)
    if "owl:Ontology" not in types:
        return False
    if not DOMAIN_INDIVIDUAL_TYPES.intersection(types):
        return False
    node["@type"] = [item for item in types if item != "owl:Ontology"]
    return True


def jsonld_id_values(value: object) -> list[str]:
    """Flatten a JSON-LD IRI value (string, ``{"@id"}``, or list) to strings."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        iri = value.get("@id")
        return [iri] if isinstance(iri, str) else []
    if isinstance(value, list):
        iris: list[str] = []
        for item in value:
            iris.extend(jsonld_id_values(item))
        return iris
    return []


def is_xml_sameas_iri(iri: str) -> bool:
    """True for a manifestation file IRI (``…/akt/<id>.xml``)."""
    return iri.rsplit("?", 1)[0].endswith(".xml")


def strip_xml_sameas(node: dict) -> bool:
    """Drop ``owl:sameAs`` targets that end in ``.xml`` (#447).

    ``dcterms:source`` is left untouched. Remaining sameAs values are
    rewritten as a single object or a list. Returns True when the node
    changed.
    """
    if "owl:sameAs" not in node:
        return False
    kept = [iri for iri in jsonld_id_values(node.get("owl:sameAs")) if not is_xml_sameas_iri(iri)]
    original = jsonld_id_values(node.get("owl:sameAs"))
    if kept == original:
        return False
    if not kept:
        del node["owl:sameAs"]
    elif len(kept) == 1:
        node["owl:sameAs"] = {"@id": kept[0]}
    else:
        node["owl:sameAs"] = [{"@id": iri} for iri in kept]
    return True


# #471: report/index/mapping/classification sidecars live under reports/,
# not at the krr_outputs/ root among peeps.
REPORTS_SUBDIR = "reports"
REPORTS_DIR = KRR_DIR / REPORTS_SUBDIR
ROOT_REPORT_SIDECARS: tuple[str, ...] = (
    "amendment_history_report.json",
    "court_provision_links_report.json",
    "cross_references_report.json",
    "deontic_classification_report.json",
    "draft_impact_report.json",
    "eurovoc_classification.json",
    "institutional_competence_report.json",
    "inverse_references_report.json",
    "sanctions_report.json",
    "similarity_index.json",
    "similarity_report.json",
    "target_group_report.json",
    "temporal_data_report.json",
    "transposition_mapping.json",
)


def report_file(krr_dir: Path, name: str) -> Path:
    """Path of a #471 sidecar under ``<krr_dir>/reports/``."""
    return krr_dir / REPORTS_SUBDIR / name


# Keyword-classifier confidence written onto peep nodes (#456).
# Scraped ``estleg:legalText`` is never stamped. Values are xsd:decimal in [0, 1].
DEONTIC_ASSERTION_CONFIDENCE = "0.70"
TARGET_GROUP_ASSERTION_CONFIDENCE = "0.65"
EUROVOC_ASSERTION_CONFIDENCE = "0.55"


def emit_assertion_confidence(value: str) -> dict[str, str]:
    """JSON-LD typed decimal for ``estleg:assertionConfidence``."""
    return {"@value": value, "@type": "xsd:decimal"}


def stamp_assertion_confidence(node: dict, value: str) -> bool:
    """Set ``estleg:assertionConfidence`` if missing or different. Returns True if changed."""
    typed = emit_assertion_confidence(value)
    if node.get("estleg:assertionConfidence") == typed:
        return False
    node["estleg:assertionConfidence"] = typed
    return True


def heuristic_confidence_for_node(node: dict) -> str | None:
    """Lowest applicable classifier confidence, or None if the node is source-only."""
    scores: list[str] = []
    if "estleg:normativeType" in node:
        scores.append(DEONTIC_ASSERTION_CONFIDENCE)
    if "estleg:targetGroup" in node:
        scores.append(TARGET_GROUP_ASSERTION_CONFIDENCE)
    subject = node.get("dcterms:subject")
    if subject:
        scores.append(EUROVOC_ASSERTION_CONFIDENCE)
    if not scores:
        return None
    return min(scores)


# ---------------------------------------------------------------------------
# Declared build / evaluation date (#295).
#
# Git-tracked report and index artifacts must be byte-stable across reruns over
# the same corpus: embedding a wall-clock ``datetime.now()`` in a ``generated``
# field re-diffs the artifact on every run (timestamp-only churn). Generators
# therefore stamp this pinned date instead of the wall clock. It is the
# committed-corpus baseline and can be overridden per-release via the
# ``ESTLEG_BUILD_EVALUATION_DATE`` environment variable (YYYY-MM-DD); it MUST
# stay in sync with the date the corpus was last regenerated. The orchestrator
# (``run_all_integration``) imports this value and passes it to the temporal step
# via ``--evaluation-date``.
BUILD_EVALUATION_DATE: str = os.environ.get(
    "ESTLEG_BUILD_EVALUATION_DATE", "2026-12-27"
)
# Single pinned coverage-report timestamp (#295 / #465). Deterministic and
# tied to the evaluation date so tracked sidecars do not churn on reruns
# and do not look like 1970 data (#533).
PINNED_RUN_TIMESTAMP: str = f"{BUILD_EVALUATION_DATE}T00:00:00+00:00"


# ---------------------------------------------------------------------------
# Operational state files — the SINGLE SOURCE OF TRUTH (#240).
#
# These are pipeline bookkeeping artifacts written under ``krr_outputs/``
# that are NOT corpus data and must never be counted by any file-counter
# or fed to the validators. Both ``validate_all`` and ``fix_all_issues``
# import these three names (and re-export ``OPERATIONAL_STATE_FILES`` as a
# module-level alias for backward compatibility); a literal copy must
# never be reintroduced in either module. ``is_operational_state_file``
# is the classifier and ``iter_krr_jsonld_files`` is the ONE shared
# enumerator every counter routes through — this is the anti-drift
# mechanism that keeps local and CI file counts identical.
#
# The corpus count this exclusion yields is pinned by ``metadata.jsonld``
# ``estleg:totalFiles`` / ``estleg:fileCount`` (currently 29047), which
# ``validate_metadata_catalog`` enforces — treat that file as the source of
# truth rather than this prose. Any change here that moves that number means
# the classifier was broadened or narrowed incorrectly.
# ---------------------------------------------------------------------------
OPERATIONAL_STATE_FILES: frozenset[str] = frozenset(
    {
        ".regen_state.json",
        "generation_manifest_laws.json",
        "latest_pipeline_manifest.json",
        "concept_crossref_report.json",
        "kov_similarity_index.json",
    }
)

# Operational directories whose generated ``*.json`` state manifests should
# also be excluded even when they don't match a basename in
# ``OPERATIONAL_STATE_FILES``. Kept deliberately conservative (a single
# known integration-report directory) so the pinned ``metadata.jsonld``
# count (currently 29047) is unchanged: the only ``*.json`` currently living under
# ``reports/integration`` is ``latest_pipeline_manifest.json``, which is
# already excluded by basename. The pattern guard is forward-looking — it
# stops a *new* generated state manifest dropped into that directory from
# silently inflating counts (the PR #232 drift bug).
_OPERATIONAL_STATE_DIR_SUFFIXES: tuple[tuple[str, ...], ...] = (
    ("reports", "integration"),
)

# Derived consumer-projection subtrees directly under the krr root (#523).
# Everything the retrieval projection emits under ``krr_outputs/retrieval/``
# (RAG/agent chunks, per-law outlines, denormalised context packs, samples,
# manifest) is a DERIVED artifact, not source corpus data — the same status as
# the ``reports/integration`` pipeline manifests above. Excluding the whole
# subtree (at any nesting depth) keeps it out of the corpus file counter so it
# never drifts the pinned ``metadata.jsonld`` ``estleg:totalFiles`` count, and
# out of ``validate_all`` / SHACL, regardless of how the projection is run.
_DERIVED_PROJECTION_DIRS: frozenset[str] = frozenset({"retrieval"})


def is_operational_state_file(path: Path) -> bool:
    """Return True if ``path`` is a pipeline state file, not corpus data.

    Three ways a path qualifies:

    1. **Basename match** — ``path.name`` is one of
       ``OPERATIONAL_STATE_FILES``.
    2. **Generated-state-manifest pattern** — a ``*.json`` whose parent
       directory ends with a known operational subpath (currently only
       ``reports/integration``). This conservative guard keeps the corpus
       count stable today while preventing future generated manifests in
       that directory from drifting the count.
    3. **Derived-projection subtree** — any file under a
       ``krr_outputs/<dir>/`` whose ``<dir>`` is in
       ``_DERIVED_PROJECTION_DIRS`` (currently ``retrieval``). This excludes
       the whole subtree at any depth so a derived consumer projection never
       inflates the corpus count.
    4. **Local cache subtree** — any file under ``krr_outputs/.cache/`` (the
       git-ignored regeneration ledgers of #722 and the ``--only-changed``
       hash manifest of #729): machine state, never corpus data, so the
       catalogue count cannot drift with what a checkout happens to cache.
    """
    if path.name in OPERATIONAL_STATE_FILES:
        return True
    parts = path.parts
    for parent, child in zip(parts, parts[1:]):
        if parent == "krr_outputs" and (
            child in _DERIVED_PROJECTION_DIRS or child == ".cache"
        ):
            return True
    if path.suffix.lower() == ".json":
        parent_parts = path.parent.parts
        for suffix in _OPERATIONAL_STATE_DIR_SUFFIXES:
            if len(parent_parts) >= len(suffix) and parent_parts[-len(suffix):] == suffix:
                return True
    return False


def iter_krr_jsonld_files(krr_dir: Path) -> Iterator[Path]:
    """Yield every corpus JSON/JSON-LD file under ``krr_dir``.

    This is the ONE shared enumerator that every file-counter must go
    through (the anti-drift mechanism for #240). It recursively walks the
    tree and yields every file whose suffix is (case-insensitively)
    ``.json`` or ``.jsonld`` and that is not an operational state file (per
    ``is_operational_state_file``). The suffix check is case-insensitive
    (#600) so an uppercase-suffix file (e.g. a corrupt ``.JSON``) is still
    counted and validated rather than silently skipped — a lowercase-only
    glob would exclude it from every validator and let it pass CI
    invisibly. Results are de-duplicated and sorted so callers get a stable
    order.
    """
    _CORPUS_SUFFIXES = {".json", ".jsonld"}
    seen: set[Path] = set()
    for path in krr_dir.rglob("*"):
        if path.suffix.lower() not in _CORPUS_SUFFIXES:
            continue
        if not path.is_file():
            continue
        seen.add(path)
    for path in sorted(seen):
        if not is_operational_state_file(path):
            yield path


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------

def _sup_to_unicode(text: str) -> str:
    """Preserve superscript digits when flattening literal RT HTML markup."""
    if not text or "<sup>" not in text:
        return text
    digits = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")
    converted = re.sub(r"<sup>\s*(\d+)\s*</sup>", lambda m: m.group(1).translate(digits), text)
    return converted.replace("<sup>", "").replace("</sup>", "")


def save_json(filepath: Path, doc: dict | list) -> None:
    """Write JSON-LD document to file with consistent formatting.

    Uses a tempfile + atomic ``os.replace`` so partial writes never appear
    at ``filepath``. If serialization fails (non-serialisable payload, OS
    error mid-write), the tempfile is unlinked best-effort before the
    original exception propagates so failed runs don't litter ``.tmp``
    droppings in the target directory.
    """
    filepath.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(
        "w",
        encoding="utf-8",
        dir=filepath.parent,
        prefix=f".{filepath.name}.",
        suffix=".tmp",
        delete=False,
    )
    tmp_name = tmp.name
    try:
        with tmp as f:
            json.dump(doc, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp_name, filepath)
    except BaseException:
        # Best-effort cleanup of the tempfile so failed writes never
        # leave ``.<name>.<rand>.tmp`` droppings in the target directory.
        # Suppress FileNotFoundError so we don't mask the original error
        # if the tempfile was already removed (e.g. by os.replace).
        try:
            os.unlink(tmp_name)
        except FileNotFoundError:
            pass
        raise


def iter_peep_files(
    *,
    include_laws: bool = True,
    include_regulations: bool = True,
    include_kov: bool = True,
) -> list[Path]:
    """Return every ``*_peep.json`` ontology file managed by the pipeline.

    Pipeline-wide file iterator that includes top-level laws, state-level
    regulations under ``regulations/riik/``, and KOV regulations under
    ``regulations/kov/``. The Layer 2a default flip (2026-05-03) made KOV
    inclusion the new baseline; pipelines that aren't yet KOV-ready opt
    out explicitly via ``include_kov=False`` (Layer 2b/2c/3 deferrals,
    or KOV-irrelevant pipelines like harmonisation links).
    """
    files: list[Path] = []
    if include_laws:
        files.extend(KRR_DIR.glob("*_peep.json"))
    if include_regulations:
        riik_dir = KRR_DIR / "regulations" / "riik"
        if riik_dir.exists():
            files.extend(riik_dir.glob("*_peep.json"))
        if include_kov:
            kov_dir = KRR_DIR / "regulations" / "kov"
            if kov_dir.exists():
                files.extend(kov_dir.glob("**/*_peep.json"))
    # Sort by absolute posix path (casefold) — using relative_to(KRR_DIR)
    # would raise ValueError for any path outside KRR_DIR, which is a
    # footgun for future callers, symlinks, or test scaffolding.
    return sorted(files, key=lambda p: p.as_posix().casefold())


def build_globalid_xml_lookup(rt_root: Path) -> dict[str, Path]:
    """Recursively scan rt_root for *.xml files and build a
    globalId → Path lookup keyed by the root element's globaalID
    attribute. Files without a recognisable globaalID are skipped.

    Walks rt_root and all subdirectories so KOV XML under
    ``maarus_kov/`` and state regulation XML under ``maarus/`` are
    paired alongside law XML at the root.
    """
    lookup: dict[str, Path] = {}
    if not rt_root.is_dir():
        return lookup
    for xml_path in sorted(rt_root.rglob("*.xml"), key=lambda p: str(p.relative_to(rt_root)).casefold()):
        try:
            tree = ET.parse(str(xml_path))
        except ET.ParseError:
            continue
        root = tree.getroot()
        # Primary: root element's globaalID attribute (most RT XML).
        gid = root.get("globaalID")
        if gid is None:
            # Fallback: scan top-level <metaandmed> children for a
            # globaalID leaf element.
            #
            # NOTE: ElementTree's truthiness on Element is False when
            # the element has no children, so `child.find(a) or
            # child.find(b)` would silently discard a leaf hit. Use
            # explicit `is None` checks throughout.
            for child in root:
                if not child.tag.endswith("metaandmed"):
                    continue
                gid_el = child.find("globaalID")
                if gid_el is None:
                    gid_el = child.find("{*}globaalID")
                if gid_el is not None and gid_el.text:
                    gid = gid_el.text.strip()
                    break
        if gid:
            gid = str(gid)
            if gid in lookup:
                print(
                    "WARN: duplicate globalId "
                    f"{gid} in {lookup[gid].relative_to(rt_root)} and {xml_path.relative_to(rt_root)}; "
                    "keeping first"
                )
                continue
            lookup[gid] = xml_path
    return lookup


_MULTIPART_SUFFIX_RE = re.compile(r"_(?:osa\d+|map)$")
_ATTESTED_CACHE: dict[Path, tuple[int, dict[str, dict]]] = {}


def _load_attested_rows(hashes_path: Path) -> dict[str, dict]:
    """``fetch_content_hashes.json`` rows, memoised per file mtime."""
    try:
        mtime = hashes_path.stat().st_mtime_ns
    except OSError:
        return {}
    cached = _ATTESTED_CACHE.get(hashes_path)
    if cached is not None and cached[0] == mtime:
        return cached[1]
    try:
        loaded = json.loads(hashes_path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        loaded = {}
    rows = {
        key: row
        for key, row in (loaded.items() if isinstance(loaded, dict) else ())
        if isinstance(row, dict)
    }
    _ATTESTED_CACHE[hashes_path] = (mtime, rows)
    return rows


def _attested_row_for(peep_path: Path, gid: str) -> dict | None:
    rows = _load_attested_rows(peep_path.parent / FETCH_HASH_FILENAME)
    slug = peep_path.stem.removesuffix("_peep")
    for key in dict.fromkeys((slug, _MULTIPART_SUFFIX_RE.sub("", slug))):
        row = rows.get(key)
        if row and str(row.get("globalId") or "") == gid:
            return row
    return None


def _attested_xml_for(
    peep_path: Path, gid: str, data_dir: Path | None
) -> Path | None:
    """The cached XML ``fetch_content_hashes.json`` attests for this root.

    The manifest sits beside the law peeps (``krr_outputs/``) and is keyed
    by law slug; a multipart act's ``_osaN`` / ``_map`` peeps share the
    base slug's row. The row is used only when its ``globalId`` equals the
    root's, so a peep never pairs to a different redaction than the one it
    was generated from. ``cacheFile`` is repo-relative
    (``data/riigiteataja/<file>.xml``); it is resolved against the
    manifest's repo root, then by basename under ``data_dir``.
    """
    hashes_path = peep_path.parent / FETCH_HASH_FILENAME
    row = _attested_row_for(peep_path, gid)
    if not row:
        return None
    cache_file = str(row.get("cacheFile") or "")
    if not cache_file:
        return None
    candidates = [hashes_path.parent.parent / cache_file]
    if data_dir is not None:
        candidates.append(data_dir / Path(cache_file).name)
    for candidate in candidates:
        if candidate.is_file():
            # The tid-keyed cache is mutable across redactions. The row's
            # globalId alone does not attest the bytes currently on disk.
            digest = row.get("sha256")
            if digest and sha256_hex(candidate.read_bytes()) != digest:
                continue
            return candidate
    return None


def pair_peep_with_xml(
    peep_path: Path,
    lookup: dict[str, Path],
    *,
    data_dir: Path | None = None,
    counters: _RunCounters | None = None,
) -> Path | None:
    """Pair a peep file to its XML.

    Three paths in priority order:

    1. **Attested redaction** (laws since the 2026-10-09 refresh): when the
       act root carries ``estleg:globalId`` and the sibling
       ``fetch_content_hashes.json`` row for the peep's slug (or, for a
       multipart ``_osaN`` / ``_map`` peep, its base slug) attests the same
       ``globalId``, return that row's ``cacheFile``. This pins every part
       of a multipart act to the exact redaction it was built from.

    2. **globalId lookup** (KOV + state regs, and laws without an
       attestation row): the generators stamp ``estleg:globalId`` on every
       act root (``estleg:Part`` roots included), and the lookup maps each
       cached XML's ``globaalID`` to its path.

    3. **Slug-based fallback** (legacy peeps without a globalId): match the peep file's stem
       (sans ``_peep``) against ``<data_dir>/<stem>.xml``, then the
       ``_osaN``-stripped base slug. ``data_dir`` is required for the
       fallback; if not supplied, only paths 1-2 run.

    Returns the XML path or None if no path resolves.
    """
    try:
        with open(peep_path, "r", encoding="utf-8") as fh:
            doc = json.load(fh)
    except (ValueError, OSError) as exc:
        # Issue #600: distinguish corruption from a transient I/O fault on
        # an otherwise-valid peep (see ``_safe_load``). An OSError must not
        # be filed as ``json_decode_error``.
        reason = "io_error" if isinstance(exc, OSError) else "json_decode_error"
        if counters is not None:
            if peep_path not in counters.seen_error_paths:
                counters.seen_error_paths.add(peep_path)
                counters.bump_skip(
                    reason,
                    f"{reason} | {peep_path.name} | "
                    f"{type(exc).__name__}: {str(exc)[:80]}",
                )
        else:
            # No counters provided — still surface the corruption signal so
            # callers that haven't been wired into the run-counter framework
            # don't silently conflate "corrupt peep" with "no XML found".
            print(
                f"pair_peep_with_xml: corrupt peep {peep_path}: "
                f"{type(exc).__name__}: {exc}",
                file=sys.stderr,
            )
        return None
    gid = None
    for node in doc.get("@graph", []):
        if not isinstance(node, dict):
            continue
        types = node_type_list(node)
        if not (
            is_domain_individual(node)
            or any(t.endswith("Regulation") or t == "owl:Ontology" for t in types)
        ):
            continue
        gid = node.get("estleg:globalId")
        if gid:
            break
    if gid:
        # Path 1: the attested redaction (fetch_content_hashes.json)
        xml = _attested_xml_for(peep_path, str(gid), data_dir)
        if xml is not None:
            return xml
        # Path 2: globalId lookup
        xml = lookup.get(str(gid))
        if xml is not None:
            row = _attested_row_for(peep_path, str(gid)) or {}
            digest = row.get("sha256") or node.get("estleg:contentHash")
            if digest and sha256_hex(xml.read_bytes()) != digest:
                return None
            return xml
        # A known redaction must not silently fall back to a different
        # consolidation under the same law slug.
        return None
    # Path 3: slug fallback (laws without globalId)
    if data_dir is not None:
        slug = peep_path.stem.replace("_peep", "")
        xml = data_dir / f"{slug}.xml"
        if xml.exists():
            return xml
        # Stripped-_osa fallback for multi-part laws
        base_slug = re.sub(r"_osa\d+$", "", slug)
        xml = data_dir / f"{base_slug}.xml"
        if xml.exists():
            return xml
    return None


_ESTONIAN_TRANSLITERATION: dict[str, str] = {
    "ö": "o", "ä": "a", "ü": "u", "õ": "o",
    "Ö": "O", "Ä": "A", "Ü": "U", "Õ": "O",
    "š": "s", "ž": "z", "Š": "S", "Ž": "Z",
}
_TRANSLIT_TABLE = str.maketrans(_ESTONIAN_TRANSLITERATION)


def sanitize_id(
    value: str,
    *,
    max_len: int | None = None,
    replace_dash: bool = False,
    replace_slash: bool = False,
    canonicalize_ranges: bool = True,
    collapse_underscores: bool = False,
    unknown_char: str = "",
) -> str:
    """Create a safe ID component from a string (#449).

    Default (laws / provisions): transliterate Estonian letters, map a
    numeric §-range (ASCII hyphen or typographic dash) to ``_to_`` so
    ``1-94`` / ``1–94`` stay distinct from ``194``, then drop leftover
    non-ASCII. Callers that mint case-number or EIS-key IDs pass
    ``replace_dash=True`` (and court decisions also ``replace_slash=True``,
    ``canonicalize_ranges=False``, ``unknown_char="_"``, ``max_len=80``).
    """
    s = value.replace(" ", "_")
    if replace_slash:
        s = s.replace("/", "_")
    if replace_dash:
        s = re.sub(r"[-‐-―−]", "_", s)
    elif canonicalize_ranges:
        # Issue #354/#449/#600: a ``paragrahvNr`` like ``1–94`` or ``1-94``
        # must not collapse to ``194``. Map a numeric range separator to
        # ``_to_`` before the non-ASCII strip.
        s = re.sub(r"(\d+)\s*[‐-―−-]\s*(\d+)", r"\1_to_\2", s)
    s = s.translate(_TRANSLIT_TABLE)
    if unknown_char:
        s = re.sub(r"[^0-9A-Za-z_]", unknown_char, s)
    else:
        s = re.sub(r"[^0-9A-Za-z_]", "", s)
    if collapse_underscores:
        s = re.sub(r"_+", "_", s).strip("_")
    if max_len is not None:
        s = s[:max_len]
    return s or "Unknown"


_XML_MAX_BYTES = 50_000_000
_XML_DTD_RE = re.compile(br"<!DOCTYPE|<!ENTITY", re.IGNORECASE)


def parse_xml(
    xml_text: str | bytes,
    *,
    max_bytes: int = _XML_MAX_BYTES,
) -> ET.Element:
    """Parse XML from a string/bytes without expanding a DTD (#356).

    Rejects oversized payloads and any document that declares ``<!DOCTYPE``
    or ``<!ENTITY`` in the first 64 KiB (XXE / billion-laughs). Call this
    on every fetch-then-parse path instead of ``ET.fromstring``.
    """
    raw = xml_text.encode("utf-8") if isinstance(xml_text, str) else xml_text
    if len(raw) > max_bytes:
        raise ValueError(f"XML exceeds {max_bytes} byte cap")
    if _XML_DTD_RE.search(raw[:65536]):
        raise ValueError("XML DTD/entity declarations are not allowed")
    return ET.fromstring(raw)


def parse_xml_file(
    path: str | Path,
    *,
    max_bytes: int = _XML_MAX_BYTES,
) -> ET.Element:
    """Read ``path`` and parse it with :func:`parse_xml` (#356)."""
    data = Path(path).read_bytes()
    return parse_xml(data, max_bytes=max_bytes)


def slugify(text: str, max_len: int = 80) -> str:
    """Convert Estonian text to a filename-safe slug.

    Lowercases, transliterates Estonian diacritics, replaces non-alnum
    runs with underscores, and truncates to ``max_len`` characters.
    Centralised here so callers (laws, regulations, downstream scripts)
    share one definition.

    The truncation can land on a ``_`` (when the boundary character at
    ``max_len`` was an underscore), so a final ``rstrip('_')`` runs AFTER
    the cut. Without it, a title slugifying to exactly ``max_len`` chars
    ending in ``_`` would produce double-underscore IRIs once a suffix
    like ``_Map_2026`` / ``_Par_N`` is appended (#346).
    """
    text = text.translate(_TRANSLIT_TABLE)
    text = text.lower().strip()
    text = re.sub(r"[^a-z0-9]+", "_", text)
    return text.strip("_")[:max_len].rstrip("_")


# ---------------------------------------------------------------------------
# HTTP fetch policy (issue #558)
# ---------------------------------------------------------------------------

# Official legal-source hosts the scrapers may contact. Hostname match is
# exact (no parent-domain wildcard) so an attacker-controlled absolute URL
# or a 30x off this set cannot be fetched as law text.
ALLOWED_HTTP_HOSTS: frozenset[str] = frozenset(
    {
        "www.riigiteataja.ee",
        "riigiteataja.ee",
        "eelnoud.valitsus.ee",
        "www.eelnoud.valitsus.ee",
        "www.oiguskantsler.ee",
        "rikos.rik.ee",
        "rikos.riigikohus.ee",
        "www.rikos.rik.ee",
        "publications.europa.eu",
        "www.publications.europa.eu",
        "eur-lex.europa.eu",
        "www.eur-lex.europa.eu",
        # Riigikogu open-data REST API (#717): parliamentary stages of drafts.
        # CC BY-SA 3.0; the client keeps to 1 request/s and caches every
        # response under data/riigikogu/ (generate_riigikogu_proceedings.py).
        "api.riigikogu.ee",
    }
)


def assert_allowed_http_url(url: str) -> str:
    """Return the lowercase hostname if ``url`` is on the HTTP allow-list.

    Only ``http``/``https`` URLs whose hostname is in
    :data:`ALLOWED_HTTP_HOSTS` are accepted. A trailing DNS-dot is stripped
    so ``www.riigiteataja.ee.`` cannot slip past the exact-host check.
    Raises ``ValueError`` for a missing host, a non-http(s) scheme, or any
    other host (issue #558).
    """
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"}:
        raise ValueError(f"URL scheme {parts.scheme!r} is not allow-listed: {url}")
    host = (parts.hostname or "").lower().rstrip(".")
    if not host or host not in ALLOWED_HTTP_HOSTS:
        raise ValueError(f"Host {host!r} is not on the HTTP allow-list: {url}")
    return host


def _response_hooks(value: object) -> list:
    if value is None:
        return []
    if callable(value):
        return [value]
    return list(value)


def _reject_off_host_redirect(response: object, *_args: object, **_kwargs: object) -> object:
    """requests response hook: re-check a redirect ``Location`` hop."""
    headers = getattr(response, "headers", None) or {}
    location = headers.get("Location")
    if location and (
        getattr(response, "is_redirect", False)
        or getattr(response, "is_permanent_redirect", False)
    ):
        assert_allowed_http_url(urljoin(getattr(response, "url", "") or "", location))
    return response


def allowed_get(url: str, **kwargs):
    """``requests.get`` gated on the official legal-source host allow-list.

    Parses ``url``, rejects any host outside :data:`ALLOWED_HTTP_HOSTS` with
    ``ValueError``, and defaults ``allow_redirects`` to ``False`` so a 30x
    cannot bounce the fetch off-host (issue #558). If the caller explicitly
    sets ``allow_redirects=True``, each hop's ``Location`` is re-checked
    against the same allow-list.

    Fetched bodies are hashed with :func:`sha256_hex`. Callers persist
    the digest as ``estleg:contentHash`` on the act node / fetch manifest
    (issue #558).
    """
    assert_allowed_http_url(url)
    kwargs.setdefault("allow_redirects", False)
    if kwargs.get("allow_redirects"):
        hooks = dict(kwargs.get("hooks") or {})
        hooks["response"] = [
            _reject_off_host_redirect,
            *_response_hooks(hooks.get("response")),
        ]
        kwargs["hooks"] = hooks
    return requests.get(url, **kwargs)


# ---------------------------------------------------------------------------
# estleg:derivationMethod provenance stamps (#717)
# ---------------------------------------------------------------------------

DERIVATION_METHOD_PREDICATE = "estleg:derivationMethod"
# Closed value set (docs/DRAFT_LIFECYCLE.md "Provenance"). Each value names
# both the method and the property it qualifies, so a node may carry several.
DERIVATION_METHODS: frozenset[str] = frozenset(
    {
        "eis-feed",  # ProcessStep: observed in an EIS RSS feed
        "riigikogu-eis-number",  # ProcessStep: Riigikogu join via quoted EIS number
        "riigikogu-mark",  # ProcessStep: Riigikogu join via "(NNN SE)" in the EIS title
        "riigikogu-title-date",  # ProcessStep: Riigikogu join via title + date window
        "minted-ecli",  # CourtDecision.ecliIdentifier minted locally, not published
        "rederived-case-type",  # CourtDecision.caseType re-derived from the chamber text
        "title-regex",  # EUCourtDecision title match (legacy interpretsEULaw fallback)
        "cellar-cites",  # EUCourtDecision.citesEULaw from CELLAR
        "cellar-interprets",  # EUCourtDecision.interpretsEULaw from CELLAR
    }
)


def derivation_methods(node: dict) -> list[str]:
    """The ``estleg:derivationMethod`` values on ``node`` (always a list)."""
    raw = node.get(DERIVATION_METHOD_PREDICATE)
    items = raw if isinstance(raw, list) else ([raw] if raw is not None else [])
    out: list[str] = []
    for item in items:
        value = item.get("@value") if isinstance(item, dict) else item
        if isinstance(value, str) and value not in out:
            out.append(value)
    return out


def _set_derivation_methods(node: dict, values: list[str]) -> None:
    values = sorted(set(values))
    if not values:
        node.pop(DERIVATION_METHOD_PREDICATE, None)
    else:
        node[DERIVATION_METHOD_PREDICATE] = values[0] if len(values) == 1 else values


def add_derivation_method(node: dict, method: str) -> bool:
    """Stamp ``method`` on ``node``; returns True when it was added."""
    if method not in DERIVATION_METHODS:
        raise ValueError(f"unknown estleg:derivationMethod {method!r}")
    current = derivation_methods(node)
    if method in current:
        return False
    _set_derivation_methods(node, [*current, method])
    return True


def remove_derivation_method(node: dict, method: str) -> bool:
    """Drop ``method`` from ``node``; returns True when it was present."""
    current = derivation_methods(node)
    if method not in current:
        return False
    _set_derivation_methods(node, [m for m in current if m != method])
    return True


def sha256_hex(data: bytes | str) -> str:
    """Return the hex SHA-256 of *data* (UTF-8 if *data* is ``str``)."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


FETCH_HASH_FILENAME = "fetch_content_hashes.json"


def record_fetch_hash(
    key: str,
    digest: str,
    *,
    source: str = "",
    nbytes: int = 0,
    path: Path | None = None,
) -> Path:
    """Merge one ``estleg:contentHash`` row into the fetch-hash manifest (#558)."""
    dest = path if path is not None else KRR_DIR / FETCH_HASH_FILENAME
    payload: dict = {}
    if dest.is_file():
        try:
            loaded = json.loads(dest.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                payload = loaded
        except json.JSONDecodeError:
            payload = {}
    payload[key] = {
        "sha256": digest,
        "bytes": nbytes,
        "source": source,
    }
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return dest


def record_fetch_hashes(rows: dict[str, dict], *, path: Path | None = None) -> Path:
    """Merge many fetch-hash rows into the manifest in one write (#692).

    ``rows`` maps a key (the law output slug) to its full row; a row replaces
    the stored one for that key wholesale, so a stale field from an earlier
    redaction cannot survive. Keys not in ``rows`` are kept (a missing-only
    run attests only what it fetched). Keys are written sorted, so a re-run
    over unchanged sources is byte-identical.
    """
    dest = path if path is not None else KRR_DIR / FETCH_HASH_FILENAME
    payload: dict = {}
    if dest.is_file():
        try:
            loaded = json.loads(dest.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                payload = loaded
        except json.JSONDecodeError:
            payload = {}
    payload.update(rows)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(
        json.dumps(dict(sorted(payload.items())), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return dest


# ---------------------------------------------------------------------------
# Estonian personal identification code (isikukood) screening (#683).
#
# Riigikohus decision text is scraped verbatim from rikos.rik.ee, and a party's
# or witness's isikukood occasionally survives the court's own anonymisation
# (typically as "isikukoodiga 3xxxxxxxxxx"). An isikukood is a direct
# identifier under the GDPR, so it must never reach a published
# ``estleg:summary`` / ``estleg:legalText`` literal. These helpers are the
# single source of truth for detection, masking, and the replacement
# placeholder: the generator write sites and the offline backfill pass
# (``estleg.screen_court_personal_data``) both call ``screen_personal_data``,
# and ``validate_all.validate_no_personal_codes`` reuses the same detector as
# the release gate.
# ---------------------------------------------------------------------------

# An isikukood is exactly 11 ASCII digits. The lookarounds keep the match
# *isolated*: a longer digit run (a 12-digit registry id, a document number, a
# truncated account number) must never be partially masked. ``[0-9]`` rather
# than ``\d`` so non-ASCII Unicode decimal digits cannot enter the checksum.
ISIKUKOOD_RE = re.compile(r"(?<![0-9])[0-9]{11}(?![0-9])")

# Written in place of a detected code. Estonian, because the surrounding
# literal is Estonian court text. Deliberately digit-free so screening an
# already-screened string is a no-op.
PERSONAL_CODE_PLACEHOLDER = "[isikukood eemaldatud]"

# Word forms that label the number that follows as a personal code:
# ``isikukood`` with any Estonian inflection (isikukoodi, isikukoodiga,
# isikukoodide, ...), the abbreviation ``ik``, and its dotted form ``i.k.``.
PERSONAL_CODE_LABEL_RE = re.compile(
    r"isikukood\w*|(?<!\w)i\.\s?k\.|(?<!\w)ik(?!\w)",
    re.IGNORECASE,
)

# How far back from a digit run a label still counts as labelling it. Wide
# enough for "isikukoodiga 37... " and "isiku (ik 37...)", narrow enough that
# an unrelated earlier sentence does not label the run.
PERSONAL_CODE_LABEL_WINDOW = 40

# Labels that state the following number is NOT a personal code: an Estonian
# or foreign company registry code (a Latvian registrikood is also 11 digits
# and collides with the checksum roughly one time in eleven) and an
# administrative decision number. Replacing either with the placeholder
# distorts the court text without protecting anyone, so a run carrying one of
# these labels and no personal-code label is left alone.
# ``otsus`` carries the same Estonian inflection as ``isikukood`` above, so
# the stem is left open: the corpus writes both "otsuse nr" and "otsusega nr"
# for the same administrative decision number.
PERSONAL_CODE_NEGATIVE_LABEL_RE = re.compile(
    r"(?:registrikood\w*|reg\.?\s*kood\w*|otsus\w*\s+nr\.?)"
    r"[ \t:=(\"\']*$",
    re.IGNORECASE,
)

# Tighter than the positive window, and cut at a line break: a negative label
# only disarms the run it directly introduces. An earlier sentence mentioning
# a registry code must not silently exempt a personal code further down.
PERSONAL_CODE_NEGATIVE_WINDOW = 25

_ISIKUKOOD_WEIGHTS_ROUND1 = (1, 2, 3, 4, 5, 6, 7, 8, 9, 1)
_ISIKUKOOD_WEIGHTS_ROUND2 = (3, 4, 5, 6, 7, 8, 9, 1, 2, 3)


def isikukood_check_digit(digits: str) -> int:
    """Check digit for the first ten digits of an Estonian personal ID code.

    Round 1 weights the ten body digits 1..9,1 and takes the sum modulo 11.
    A remainder below 10 is the check digit; a remainder of 10 forces round 2
    with weights 3..9,1,2,3, where a remainder of 10 in turn yields 0.
    """
    body = [int(c) for c in digits[:10]]
    remainder = sum(d * w for d, w in zip(body, _ISIKUKOOD_WEIGHTS_ROUND1)) % 11
    if remainder < 10:
        return remainder
    remainder = sum(d * w for d, w in zip(body, _ISIKUKOOD_WEIGHTS_ROUND2)) % 11
    return 0 if remainder == 10 else remainder


def is_valid_isikukood(code: str) -> bool:
    """True when *code* is a structurally valid Estonian personal ID code.

    Requires all three of: a leading century/sex digit in 1-8, a plausible
    ``YYMMDD`` birth date in digits 2-7 (month 01-12, day 01-31), and a
    matching check digit. Structural validity only — it cannot tell a real
    person's code from a checksum collision, which is why the policy in
    :func:`screen_personal_data` masks on the checksum rather than on the
    label alone.
    """
    if len(code) != 11 or not code.isascii() or not code.isdigit():
        return False
    if code[0] not in "12345678":
        return False
    month = int(code[3:5])
    day = int(code[5:7])
    if not (1 <= month <= 12) or not (1 <= day <= 31):
        return False
    return int(code[10]) == isikukood_check_digit(code)


def mask_isikukood(code: str) -> str:
    """Non-reversible display form of a personal code, e.g. ``344****38``.

    Keeps the century/sex digit and the birth year so a report row stays
    diagnosable, and drops the birth day and the serial that identify the
    person. Reports and log lines carry this form, never the full code.
    """
    if len(code) < 5:
        return "*" * len(code)
    return f"{code[:3]}****{code[-2:]}"


def _has_negative_label(text: str, start: int) -> bool:
    """True when the run at *start* is introduced by a not-a-person label.

    The window is cut at the nearest line break so a registry code mentioned
    on the previous line cannot exempt a personal code on this one.
    """
    window = text[max(0, start - PERSONAL_CODE_NEGATIVE_WINDOW):start]
    break_at = window.rfind("\n")
    if break_at != -1:
        window = window[break_at + 1:]
    return PERSONAL_CODE_NEGATIVE_LABEL_RE.search(window) is not None


def iter_personal_code_matches(
    text: str, *, labelled_only: bool = False
) -> Iterator[tuple[re.Match[str], dict]]:
    """Yield ``(match, finding)`` for every maskable personal code in *text*.

    Single source of truth for the #683 policy. ``screen_personal_data``
    rewrites from it and ``validate_all.validate_no_personal_codes`` detects
    from it, so the screener and the release gate cannot drift apart on what
    counts as a code.
    """
    if not isinstance(text, str) or not text:
        return
    for match in ISIKUKOOD_RE.finditer(text):
        code = match.group(0)
        if not is_valid_isikukood(code):
            continue
        start = match.start()
        window = text[max(0, start - PERSONAL_CODE_LABEL_WINDOW):start]
        labelled = PERSONAL_CODE_LABEL_RE.search(window) is not None
        if labelled_only and not labelled:
            continue
        # A personal-code label always wins: "registrikood 12345678, isikukood
        # <code>" is a personal code despite the nearby registry mention.
        if not labelled and _has_negative_label(text, start):
            continue
        yield match, {
            "masked": mask_isikukood(code),
            "labelled": labelled,
            "offset": start,
        }


def find_personal_codes(text: str, *, labelled_only: bool = False) -> list[dict]:
    """Findings for every maskable personal code in *text*, without rewriting."""
    return [finding for _match, finding in iter_personal_code_matches(
        text, labelled_only=labelled_only
    )]


def screen_personal_data(
    text: str, *, labelled_only: bool = False
) -> tuple[str, list[dict]]:
    """Replace Estonian personal ID codes in *text* with the placeholder.

    Returns ``(screened_text, findings)``. Each finding is
    ``{"masked": "344****38", "labelled": bool, "offset": int}``: the masked
    display form, whether an ``isikukood`` / ``ik`` / ``i.k.`` label appears
    within :data:`PERSONAL_CODE_LABEL_WINDOW` characters before the run, and
    the character offset of the run in the *input* text. The full code is
    never returned, logged, or persisted.

    Policy: every isolated, checksum-valid, date-plausible 11-digit run is
    replaced, labelled or not — an occasional over-mask of a checksum
    collision is the accepted trade, because leaking a personal code is not
    recoverable. The one carve-out is a run introduced by a label that states
    it is not a person: ``registrikood`` / ``reg. kood`` (a Latvian company
    registry code is 11 digits too) or ``otsuse nr``. Those are left intact
    unless a personal-code label also precedes them. Pass
    ``labelled_only=True`` to restrict the pass to explicitly labelled runs.

    Idempotent: the placeholder contains no digits, so screening an already
    screened string yields the same string and no findings.
    """
    if not isinstance(text, str) or not text:
        return text, []

    findings: list[dict] = []
    parts: list[str] = []
    cursor = 0
    for match, finding in iter_personal_code_matches(
        text, labelled_only=labelled_only
    ):
        findings.append(finding)
        parts.append(text[cursor:match.start()])
        parts.append(PERSONAL_CODE_PLACEHOLDER)
        cursor = match.end()

    if not findings:
        return text, []
    parts.append(text[cursor:])
    return "".join(parts), findings


PERSONAL_DATA_SCREENED_PROP = "estleg:personalDataScreened"
PERSONAL_DATA_MASKED_COUNT_PROP = "estleg:personalDataMaskedCount"


def stamp_personal_data_screening(node: dict, masked_count: int) -> bool:
    """Record #683 screening provenance on *node*. True when the node changed.

    ``estleg:personalDataMaskedCount`` accumulates rather than overwrites: the
    summary and the full text are written by different passes, and a rerun
    that finds nothing new must not reset a count an earlier pass established.
    That is also what makes the backfill idempotent — a second run adds zero.
    """
    changed = node.get(PERSONAL_DATA_SCREENED_PROP) is not True
    node[PERSONAL_DATA_SCREENED_PROP] = True

    prior = node.get(PERSONAL_DATA_MASKED_COUNT_PROP)
    if not isinstance(prior, int) or isinstance(prior, bool):
        prior = 0
    total = prior + masked_count
    if node.get(PERSONAL_DATA_MASKED_COUNT_PROP) != total:
        changed = True
    node[PERSONAL_DATA_MASKED_COUNT_PROP] = total
    return changed
