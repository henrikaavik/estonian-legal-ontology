# Data updates and quality checks

[Eesti keeles](../et/updates.md) · [Home](../../README.en.md) · [Handbook](../README.en.md)

## How fresh is an answer?

1. Run `source_status()` and locate the source. Check `inventory.as_of`, coverage and gaps.
2. Inspect the graph index and the result's `snapshot`. Compare the effective interval of the act with the date of interest.
3. Consult the official source for dates beyond the verified interval. If `available=false`, the relevant index is unavailable. An empty result cannot establish repeal.

## What does the updater do?

The [trial updater](https://github.com/henrikaavik/estonian-legal-ontology/blob/estleg/code-only-20261228/docs/UPDATER_TRIAL.md) checks on first launch, then daily at **04:15 Europe/Tallinn**, catching up after downtime. The Supreme Court and EU inventories run on a seven-day cycle and retry on the next run after failure.

| Source | Check and limitation |
| --- | --- |
| Riigi Teataja | Reuse requires matching identifiers and a verified XML digest. A new version requires valid XML. |
| EIS | Requires an authorized same-day full export for three stages. Missing input yields `awaiting_authorized_export` and retains the previous observation. A recent RSS window is insufficient. |
| Chancellor of Justice | Checks the first page, up to 20 entries. Disappearance from that page does not prove deletion. |
| CURIA | Two CELLAR inventories use class and resource type. An Estonian title is required. Unconfirmed losses retain the previous list. Inspect `curia-missing.json`. |

## How to read the report

- `attempt.json` describes the most recent attempt. `latest.json` identifies the latest completed check. They can differ after a failed attempt.
- `partial` requires review even when the process health check succeeds. `fallback` means the previous observation for that source was retained.
- Read `report.json`, `changes.json` and `graph-diff.json` together. The comparison uses Fuseki load files. Check the running SPARQL service separately on the private network.

## Building the default branch dataset

The local build and hosted trial updater run independently. Preview the 36 steps in dependency order with `python3 scripts/run_all_integration.py --dry-run`. The [step table](../RELEASE.md#steps-dependencies-and-outputs) lists dependencies and outputs.

| Steps | Result |
| --- | --- |
| 1–5 | Provision versions, opinions, EIS and parliamentary proceedings. Existing inputs are used unless `--with-ingest` is set. |
| 6–32 | Municipal issuers, cross-references, transposition, classification, amendments and similarity. |
| 33 | Combined graph `combined_ontology.jsonld` and register `INDEX.json`. |
| 34–36 | Analytical overlay, change list, distribution files and checksums. |

## Before publication

Check input provenance and dates. Build JSON-LD, SQLite and N-Quads from the same input and load a separate TDB2. Check artifact parity, SHACL constraints and matching sample queries against both staged services. Replacing SQLite alone would create version skew.

Run `python3 scripts/check_rt_staleness.py` to check the default branch's age. Assess [index dates](../ANDMED.en.md), JSON integrity, SHACL and service readiness independently.

---

Next → [Reading the legal graph](model.md)
