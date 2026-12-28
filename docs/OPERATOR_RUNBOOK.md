# Operator runbook

[Eestikeelne juhend](et/operations.md) · [English guide](en/operations.md) · [Handbook](README.en.md)

How to refresh the corpus from its sources, rebuild the derived layers, run
the gates and package a release. These commands change `krr_outputs/` and
most of them call external services. Readers who only load or query the data
need the [root README](../README.en.md), [API_GUIDE.md](API_GUIDE.md) or the
[MCP server](../mcp_server/README.md) instead.

The step DAG, the release manifest and the asset policy are specified in
[RELEASE.md](RELEASE.md). This runbook is the operator's order of work; when
the two disagree, RELEASE.md and the code win.

## Hosted service and local release builds

The commands below operate on a local corpus. The deployed [trial updater](UPDATER_TRIAL.md) builds a separate candidate without replacing the active MCP or Fuseki release. Review the [deployment layout](ARCHITECTURE.md#hosted-estleg-service) before planning a release.

For access issues, consult the [key guide](../mcp_server/KEYS.md). The hosted MCP URL is `https://mcp.estleg.ee/mcp`. Keep credentials, private configuration, application records and usage counters outside the legal release and source control.

## 0. Before you start

Use a private server staging workspace with the matching inputs, never the active
read-only release. [Server monitoring](../ops/README.md) runs independently of CI.
Inspect [Data health](https://admin.estleg.ee/#data) for the release, latest trial
and individual checks. Git history and release downloads are not runtime inputs.

```bash
python3 -m pip install -e ".[dev]" -c constraints.txt   # Python 3.11+
test -s krr_outputs/INDEX.json && test -s data/registry_exceptions.json
python3 scripts/check_rt_staleness.py                   # which corpora are behind budget
```

Every `python3 scripts/<name>.py` command below is a shim onto
`python3 -m estleg.<name>`. The installed console scripts are
`estleg-generate-laws`, `estleg-run-pipeline` and `estleg-validate`.

Choose one snapshot date (`--kehtiv YYYY-MM-DD`) for the whole refresh and
record it in the server manifest. A zero exit status is not proof of a complete
refresh: read the manifest or index each generator writes.

## 1. Refresh the source corpora (network)

Riigi Teataja is read through its search API
(`/api/oigusakt_otsing/1/otsi`) and, since the RT relaunch on 2026-06-01,
the public API for act XML and metadata
(`/public-api/api/v1/akt/{id}/xml` and `/public-api/api/v1/akt/{id}`). Both
are wrapped by `src/estleg/riigiteataja_common.py`. An HTML answer where XML
was expected raises `RTFormatError` and stops the run.

```bash
# Enacted laws. Default mode is --missing-only, which also re-fetches a file
# whose stored estleg:kehtiv no longer matches --kehtiv.
python3 scripts/generate_all_laws.py --missing-only --kehtiv 2026-05-01
python3 scripts/generate_all_laws.py --refresh --kehtiv 2026-05-01
python3 scripts/generate_all_laws.py --force --kehtiv 2026-05-01
# Resume a long run after an interruption:
python3 scripts/generate_all_laws.py --refresh --kehtiv 2026-05-01 --regen-state
# Replay the law list of an earlier run (per-act XML is still fetched):
python3 scripts/generate_all_laws.py --from-manifest krr_outputs/generation_manifest_laws.json
# The run writes counts, the unchanged-vs-refreshed split and source-removed
# files (reported, never deleted) to krr_outputs/generation_manifest_laws.json.
```

What a laws run leaves behind, and what to commit (#692, #695, #707):

- `krr_outputs/generation_manifest_laws.json` is **committed**. It is the run's
  provenance, the slug freeze for later runs (#238) and the
  `--from-manifest` replay list.
- `krr_outputs/fetch_content_hashes.json` is committed. One row per law slug
  attests the cached XML file the peep was parsed from: its SHA-256 (the
  root's `estleg:contentHash`), size, public-API URL, globaalID, terviktekst
  group id, validity start and the `--kehtiv` snapshot.
- The XML itself stays out of git under `data/riigiteataja/`.
  `build_release_assets.py` packs it into `release/rt_xml_<kehtiv>.tar.gz` and
  fails if a hash row no longer matches its file. Keep the cache until the
  release is cut.
- A refresh keeps every committed slug and act IRI. Slugs come from the
  manifest, else from the peep already on disk; act prefixes come from the
  on-disk root's `@id`. Only a law new to the snapshot gets a derived IRI.
- `missing-only` treats a root without `estleg:terviktekstId` or
  `estleg:globalId` as stale, and so does a root whose stored globaalID differs
  from the search row's (a new redaction under the same `--kehtiv`).
- Multipart acts: the whole-act `<slug>_map_peep.json` root is restamped in place.

After a laws refresh, re-publish the legacy IRI bridge and repair any root the
run did not reach (dry run first; `--apply` writes):

```bash
python3 scripts/backfill_rt_eli.py
python3 scripts/backfill_rt_eli.py --apply
```

```bash
# State and municipal regulations. Source-list failures are fatal unless
# --allow-partial is given.
python3 scripts/generate_regulations.py --refresh --kehtiv 2026-05-01
python3 scripts/generate_regulations.py --refresh --kehtiv 2026-05-01 --kov

# Municipal issuer registry (after a KOV refresh)
python3 scripts/build_kov_registry.py
python3 scripts/enrich_kov_layer1.py

# Riigikogu otsused and presidential seadlused (title index + capped bodies)
python3 scripts/generate_rt_act_kinds.py --ingest-limit 12

# Rebuild existing draft history offline. This does not refresh EIS.
python3 scripts/generate_draft_legislation.py --lifecycle-from-peeps

# Riigikohus decisions from rikos.rik.ee, then full text (cached, resumable)
python3 scripts/generate_court_decisions.py
python3 scripts/generate_court_decisions.py --fetch-full-text --full-text-limit 0

# Lower-court sample (never a full corpus; flagged estleg:isSampleData)
python3 -m estleg.generate_lower_court_decisions --fetch --year 2026 --limit 50 --apply

# EU legislation and EU court decisions from the CELLAR SPARQL endpoint
python3 scripts/generate_eu_legislation.py
python3 scripts/generate_eu_court_decisions.py
```

EIS RSS access is restricted. The [trial updater](en/updates.md) expects an
authorized complete export for the observation date. Retain the previous
observation when it is unavailable.

After a Riigikohus refresh, run its personal-code screening before committing.
This command targets the Riigikohus decision type and directory; it is not a
screening pass for CURIA or the lower-court corpus. Run the validation gates
below and follow each corpus's policy in DATA_PROTECTION.md.

```bash
python3 scripts/screen_court_personal_data.py
```

Personal-data handling is described in [DATA_PROTECTION.md](DATA_PROTECTION.md).

## 2. Rebuild the derived layers

`scripts/run_all_integration.py` runs the 36-step DAG in
`src/estleg/run_all_integration.py`: ingest-tier sidecars, cross-references,
EU transposition, enrichment classifiers, the combined build
(`build_release_artifacts.py`), the analytical overlay and the release assets
(`build_release_assets.py`). It snapshots `krr_outputs/` and restores it if a
step fails.

```bash
python3 scripts/run_all_integration.py --dry-run          # print the topo order
python3 scripts/run_all_integration.py --validate-each    # serial, validate after each step
python3 scripts/run_all_integration.py --with-ingest      # also fetch the ingest-tier sidecars
python3 scripts/run_all_integration.py --resume-from classify_eurovoc.py
```

Ingest-tier steps (`generate_provision_versions.py`, the regulation version
sidecars, `generate_annotations.py`, EIS and parliamentary proceedings) are skipped unless `--with-ingest` is
given; their committed outputs are used instead. `--parallel N` with N > 1 is
rejected for the current DAG because steps share `*_peep.json` writes.

A single step can be run on its own, for example
`python3 scripts/extract_cross_references.py`. Run its DAG dependencies first.
The full list and dependencies are in [RELEASE.md](RELEASE.md#the-step-dag).
Reviewed corrections to classifier output go in
`data/heuristic_overrides.jsonl` ([HEURISTIC_OVERRIDES.md](HEURISTIC_OVERRIDES.md)),
never into the generated files.

## 3. Run the gates

```bash
python3 -m ruff check scripts/ src/estleg/ tests/ mcp_server/
python3 -m pytest -q                    # default tier, no LFS needed
python3 -m pytest -q -m corpus          # mounted release checks
python3 scripts/validate_all.py
python3 scripts/shacl_validate_all.py --all
python3 scripts/validate_seadusloome_sync.py
python3 scripts/check_rt_staleness.py
```

Then regenerate the measured reports and confirm them. Never edit their
numbers by hand.

```bash
python3 scripts/generate_validation_report.py
python3 scripts/generate_duplicate_ids_report.py
python3 scripts/generate_validation_report.py --check
python3 scripts/generate_duplicate_ids_report.py --check
```

If headline counts changed, update `metadata.jsonld` (`estleg:statistics`),
the [Estonian](ANDMED.et.md) and [English](ANDMED.en.md) data statements, and
the HTML overview. Tests check both tables against the corpus indexes.

## 4. Release build and assets

```bash
python3 scripts/run_all_integration.py --release                  # full DAG + three validators
python3 scripts/run_all_integration.py --release --validate-only  # validators only
python3 scripts/build_release_assets.py                           # release/ + SHA256SUMS
```

`--release` writes `krr_outputs/reports/integration/release_manifest.json` and
exits 0 only when `release_ok` is true. `build_release_assets.py` writes the
downloadable files to the git-ignored `release/` directory and refuses
unstamped combined heads unless `--allow-unstamped` is given. Keep the generated files in private server storage. Versioning rules are in
[RELEASE.md](RELEASE.md#versioning-policy).

## 5. Freshness budgets

`check_rt_staleness.py` compares each corpus stamp against today. The budgets
(`CORPUS_BUDGETS`) are 45 days for laws, 60 days for regulations and drafts,
and 120 days for court and EU corpora. `--fetch` additionally asks the RT
public API whether a newer consolidation exists; `--schema-canary` checks the
live XML schema. Both are network calls. See
[RELEASE.md](RELEASE.md#refresh-sla).
