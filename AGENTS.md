# AGENTS.md - Estonian Legal Ontology

This repository builds, enriches, and validates JSON-LD outputs for the Estonian
Legal Ontology. Keep changes focused on ontology data quality, generator
correctness, validation gates, and project documentation.

## Repo Layout

- `src/estleg/` - generator, enrichment, validation, and orchestration implementations.
- `scripts/` - compatibility command-line entry points. The release builder is
  `scripts/build_release_artifacts.py` (INDEX + combined). Spent one-shots
  live in `scripts/archive/` and must not be run on the live corpus;
  `migrate_uris.py` stays in `scripts/`.
- `tests/` - unit and regression tests for generator behavior and validators.
- `shacl/` - SHACL shapes used by local validation and downstream sync gates.
- `krr_outputs/` - generated JSON-LD corpus and aggregate artifacts.
- `mcp_server/` - estleg-mcp natural-language query layer (20 tools).
- `docs/` - schema references, validation notes, and release documentation.
  See `docs/ARCHITECTURE.md` for load surfaces and consumer paths.
- `.github/workflows/validate.yml` - CI validation entry point.

## Generated Artifacts

- Do not edit `krr_outputs/combined_ontology.jsonld` by hand. Regenerate it
  through the canonical builder in `scripts/fix_all_issues.py`.
- Treat root `*_peep.json` files and the documented allowlisted JSON-LD files as
  canonical combined inputs.
- If generated data changes, run the parity and SHACL gates before considering
  the artifact release-ready.
- Avoid timestamp-only churn and nondeterministic ordering in generated outputs.

## Node ID naming convention

The adopted shape for ontology node `@id`s under the `estleg:` prefix is the
**underscore-separated, abbreviation-prefixed** form
`estleg:<ABBREV>_<segment>_<segment>…`. This was migrated in commits
`3880cb688` and `c5c0f88b2` (issue #83); the slash-hierarchy proposal in the
original ticket (`estleg:provision/PKS/par-12`) was a sketch, not a
requirement — underscores are SPARQL-friendlier (no escaping needed in
`PREFIX`-shortened names) and are already shipped, so underscores are the
convention.

- **`<ABBREV>`** is the law's compact abbreviation from
  `data/law_abbreviations.json` (≤ 12 chars). Preference order, highest first:
  the official Riigi Teataja `lyhend` (e.g. `PKS`, `KarS`, `TsÜS` — Estonian
  letters are allowed); else a short prefix already used in the corpus; else an
  acronym auto-derived from the title (stop words dropped, treaty years
  appended). Collisions are resolved by suffixing `_2`, `_3`, … The registry,
  the old→new rename map, and the apply/idempotency machinery all live in
  `scripts/migrate_uris.py`; see also `data/migration_state.json` (the sentinel
  recording the registry+corpus hashes the migration was last applied at) and
  `data/uri_migration_report.json` (the last dry-run preview).
- **Segments** encode the law's structure, e.g. `_Par_<n>` (section §),
  `_Lg_<n>` (lõige / subsection), `_Osa<n>` (osa / part), `_Chapter_<n>`,
  `_Division_<n>`, `_Map_2026` (act-level topic map node), `_TopicScheme`,
  `Cluster_<ABBREV>_<Label>` (concept cluster). Superscripted section numbers
  become a trailing `_<n>`: `§ 22¹` → `…_Par_22_1`. Bare-number forms such as
  `_Par271` are normalised to `_Par_271` by the migration tool.
- **Non-law node families are intentionally not abbreviation-prefixed.**
  `Amendment_*`, `AmendmentChain_*`, `AmendmentLink_*`, `Citation_*`,
  `Sanction_*` / `Sanctions_*`, `Draft_*`, `Institution_*` etc. use a
  `<Type>_<key-or-hash>` shape (for amendments/drafts the key is the Riigi
  Teataja document id plus an ordinal, e.g.
  `estleg:Amendment_<base_slug>_t322297_1`,
  `estleg:Draft_SOM23_0398`). These are out of scope for `migrate_uris.py`'s
  prefix remap, which only rewrites the law/regulation
  `<prefix>_Par_/_Lg/_Osa/_Map_/Cluster_/LegalProvision_/LegalConcept_`
  families.
- **Riigikohus decisions are frozen (#697).** A decision's `@id` is
  `estleg:RK_<sanitize(caseNumber)>`. The 121 second documents that share a
  case number keep the `estleg:RK_<sanitize(caseNumber)>_<oid>` form listed in
  `data/rk_iri_collisions.json`; a new collision gets the same `_<oid>` form
  and is appended there. A replacement file for the same decision can keep
  the short IRI only when the old holder is absent, a single non-empty
  object ID matches the case, decision date and type, and no collision is
  registered. Discard the previous file's text and citations on replacement.
  Changing this scheme is a MAJOR change (see
  `docs/ARCHITECTURE.md` and `docs/STABILITY.md`).
- **The "≤ 60 chars" goal is met for the law/provision/cluster families but
  not corpus-wide.** ~78k `@id`s still exceed 60 chars, almost all
  `Amendment_*` / `AmendmentChain_*` / `AmendmentLink_*` where the length comes
  from a long `<base_slug>`, plus a small tail of raw-slug provision nodes
  (`estleg:rakkude_…`, `estleg:narkootiliste_…`). This is a length artefact of
  `base_slug`, not a naming-scheme defect; a future cleanup could shorten
  amendment ids by substituting the law abbreviation for `base_slug`
  (`estleg:Amendment_<ABBREV>_t322297_1`) — track that as a follow-up rather
  than blocking on it.
- **Registry coverage is 601 keys in `data/law_abbreviations.json` against
  1,122 laws in `krr_outputs/INDEX.json`.** `load_peep_prefixes` currently
  returns 1,141 root-peep slugs; 542 of those slugs are not in the registry
  (the file was last generated against the pre-expansion INDEX). A smaller
  set is skipped by the loader even though the `@id` already carries a short
  prefix: no `dc:source`/`dcterms:title` (`estleg:KONKS_Map_2026`,
  `estleg:PANKR_Map_2026`, `estleg:TLS_Map_2026`), or an ontology-`@id`
  shape outside `_Map_2026` / `_OsaN` (`estleg:ARIS_Ontology_v1`,
  `estleg:KrMS_ProcedureMap_2026` — the latter is also flagged in
  `INDEX.json`'s `registry_exceptions`), plus two `*_owl.jsonld` artifacts
  (`karistusseadustik_eriosa_owl`, `tsus_osa7_138_169_owl`) that aren't
  `*_peep.json` files. Those already use compact prefixes. Follow-up is
  to broaden `load_peep_prefixes` (accept `rdfs:label` as a title fallback;
  parse `_ProcedureMap_2026` / `*_Ontology_v1`; also scan `*_owl.jsonld`)
  and regenerate the registry against the current INDEX — not a rename
  blocker.
- **When generating new nodes**, reuse the registry abbreviation for the law
  rather than re-slugifying the title, and keep the human-readable name in
  `rdfs:label`, not in the `@id`.
- **`sanitize_id` lives only in `src/estleg/estleg_common.py`** (issues #449/#472).
  Default behaviour transliterates Estonian letters and maps a numeric
  §-range (`1-94` / `1–94`) to `1_to_94` so it cannot collide with `194`.
  Court/draft/EIS callers pass `replace_dash=True` (and court also
  `replace_slash=True`, `canonicalize_ranges=False`, `unknown_char="_"`,
  `max_len=80`). Do not add a new local `sanitize_id` — import the shared
  one or a `functools.partial` of it.

## Validation Commands

Use the narrowest relevant command while developing, then broaden before
finishing data-quality work:

```bash
python3 -m ruff check scripts/ src/estleg/ tests/ mcp_server/
python3 -m pytest -q
python3 scripts/validate_all.py
python3 scripts/shacl_validate_all.py --all
python3 scripts/validate_seadusloome_sync.py --report seadusloome-shacl-report.ttl
```

`scripts/validate_seadusloome_sync.py` mirrors the downstream Seadusloome load
path: `combined_ontology.jsonld` plus the `eelnoud`, `riigikohus`, `curia`, and
`eurlex` subcorpora, with SHACL inference disabled.

## Dependency Setup

Install project tooling from the committed Python metadata:

```bash
python3 -m pip install -e ".[dev]"
```

Supported Python versions are declared in `pyproject.toml`.

## Integration Pipeline

`scripts/run_all_integration.py` documents the intended enrichment order. When
changing one phase, check downstream phases that consume its outputs. In
particular:

- transposition mapping feeds harmonisation links,
- EuroVoc subjects feed act-level discovery and metadata,
- KOV issuer and citation enrichment feed KOV validation and coverage reports,
- combined ontology regeneration must happen before consumer sync validation.

## SHACL Policy

See `shacl/README.md` for severity policy. Omitted severity is a violation by
default; explicit `sh:Warning` is reserved for quality and coverage checks that
the zero-warning gate still reports distinctly.

## Working Practice

- Prefer existing helpers in `src/estleg/estleg_common.py` and
  `src/estleg/riigiteataja_common.py` over duplicating parsing or filesystem
  logic.
- Add focused regression tests for every bug fix.
- Keep public metadata counts and validation documentation in sync with corpus
  discovery.
- Do not hide missing corpus inputs behind `pytest.skip` when a test is meant to
  be a release or invariant gate.
- Never commit credentials, private data, local memory files, or machine-specific
  state.
