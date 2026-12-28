# Data updates and quality checks

[Eesti keeles](../et/updates.md) · [Home](../../README.en.md) · [Handbook](../README.en.md)

## How fresh is an answer?

1. Run `source_status()` and locate the source. Check `inventory.as_of`, coverage and gaps.
2. Inspect the graph index and the result's `snapshot`. Compare the effective interval of the act with the date of interest.
3. Consult the official source for dates beyond the verified interval. If `available=false`, the relevant index is unavailable. An empty result cannot establish repeal.

## What does the updater do?

The [trial updater](../UPDATER_TRIAL.md) checks on first launch, then daily at **04:15 Europe/Tallinn**, catching up after downtime. The Supreme Court and EU inventories run on a seven-day cycle and retry on the next run after failure.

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

## How the checks work

- All corpus regression tests must run without skips. Both municipal similarity indexes are built from the same release and stored with its check inputs. Where a layer has too few adjudicated examples, the dashboard shows the example count and the required minimum. A passing run does not establish accuracy for that layer.
- The law index date must agree with the Riigi Teataja source inventory. The observation date counts toward the age limit only when the consolidated act ID, revision ID, source URL and XML digest all match. The original `estleg:kehtiv` is preserved. The server also compares every section of these three laws with the live XML. Changes to section identifiers, headings, status or text fail the check. A changed XML digest with matching sections raises a dashboard warning. Review the source file before publication.
- The frozen lower court example is checked by exact reconstruction. It provides no live coverage. Other court extracts retain the 120-day limit. Saving live lower court decisions requires documented sign-off.
- A Supreme Court identifier remains reserved for its original document. When a historical holder is absent, the full official year of document IDs must agree with the server inventory. Evidence is bound to the release.
- The server stores registries, the file catalogue and frozen regression inputs. A verified catalogue for an existing release may differ in just two file counters. The dashboard shows both counts. Correct the next release catalogue before computing checksums.

## Building a server release

The local build and hosted trial updater run independently. Preview the 36 steps in dependency order with `python3 scripts/run_all_integration.py --dry-run`. The [step table](../RELEASE.md#steps-dependencies-and-outputs) lists dependencies and outputs.

| Steps | Result |
| --- | --- |
| 1–5 | Provision versions, opinions, EIS and parliamentary proceedings. Existing inputs are used unless `--with-ingest` is set. |
| 6–32 | Municipal issuers, cross-references, transposition, classification, amendments and similarity. |
| 33 | Combined graph `combined_ontology.jsonld` and register `INDEX.json`. |
| 34–36 | Analytical overlay, change list, distribution files and checksums. |

## Before publication

Check input provenance and dates. Build JSON-LD, SQLite and N-Quads from the same input and load a separate TDB2. Check artifact parity, SHACL constraints and matching sample queries against both staged services. Replacing SQLite alone would create version skew.

The host checks [freshness](../ANDMED.en.md), the Riigi Teataja schema, text fidelity and MCP, JSON-LD and Fuseki parity at 05:00 Tallinn time. JSON-LD, version links, SHACL and the combined graph follow at 06:00. The [admin view](https://admin.estleg.ee/#data) distinguishes the active release, latest attempt and completed trials. GitHub Actions runs code checks and synthetic tests. See [server setup](../../ops/README.md).

---

Next → [Reading the legal graph](model.md)
