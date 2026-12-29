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
| Chancellor of Justice | The sample covers the first 20 entries. A move to page two counts as `rotated` only after the identifier, title, date and link match and the first page is unchanged on rereading. An unconfirmed move blocks publication. |
| Supreme Court | The worker queries `rikos.riigikohus.ee` directly. If a document identifier recurs across search pages, the updater retries the year. It requests the decision using both the case number and the document identifier. |
| CURIA | The updater combines CELLAR class and resource type listings. For missing CELEX identifiers it checks for an Estonian title, then checks the official document notice. |
| EUR-Lex | The updater checks previously observed identifiers missing from the primary act list, including corrections. If any remain unconfirmed, it retains the last verified list. |

If a referenced directive has no Estonian title in CELLAR, `search_source_records` returns the verified English title with `title_language: en` and `reference_only: true`. For example, `transposition("92/106/EEC")` and `transposition("31992L0106")` look up the same directive. The `rt_ntm` evidence code identifies a reference in the technical note of a law or state regulation. It does not establish complete transposition.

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

### Court and EU source index

When all three graph dates agree, update their entries together in the staging release’s existing MCP index. Point `--inventory` to the matching annual RIK lists starting with `rk1993.json`. Set `--as-of` to the common observation date in `fetched`. For older indexes without that field, use `generated`. The pinned build date can differ from the observation date.

```bash
python3 -m estleg.index_court_eu --krr-dir "$STAGING/krr_outputs" --inventory "$RIK_LISTS" --as-of "$GRAPH_DATE"
```

A partial graph, count mismatch or inconsistent RIK inventory leaves the previous index intact. Other sources retain their observation dates. Use the MCP tools `source_status` and `search_source_records` to check dates and `graph_id`. In EUR-Lex results, `in_force: null` means the source supplied no statement of legal force.

If the RIK inventory directory contains a `date` file, its date must match `--as-of`. When RIK replaces a document with a new file ID, fetch the full text again and rebuild citations before indexing. For a shared case number, `--fetch-full-text` checks previously stored text against the individual file. Review any failed verifications before publication. Search CURIA by CELEX, a CELEX fragment or the complete ECLI. The MCP source index omits party names from court titles.

The graph refresh stops if the existing index has a newer observation for any of the three sources. Both the graph refresh and a full index rebuild keep the previous index intact if a RIK or CELEX identifier disappears. Investigate missing identifiers even when the record count stays the same.

### Verified changes in the trial

The weekly trial can recognise a replacement RIK file for a unique decision. It repeats the whole year and checks the case, date and decision type. Both file links must identify the new file and return the exact text of the sealed decision. The trial records the two file IDs separately from the permanent graph identifier. Shared case numbers, changed text or missing proof require review.

EUR-Lex rechecks English-only directive references separately. After exact CELEX queries, a small gap in the Estonian list can be resolved by a matching CELLAR XML notice. A missing title, another work or language, or a truncated bulk listing still blocks acceptance. New acts and file replacements require [reviewed graph inputs](../../ops/README.md) before the candidate can be built.

## How is the next candidate built?

At **07:30 Tallinn time**, after the live release checks, a separate host job runs.

1. The builder verifies the current trial ID, timestamps, ten source inventories and checksums. A superseded, incomplete or stale attempt or a different baseline stops the build.
2. It creates a separate JSON-LD tree and SQLite index. Verified court and EU graph identifiers survive sparse source listings. Unchanged graph inputs permit reuse of seven verified N-Quads files. Changed revisions or links need reviewed JSON-LD and reference inputs bound to this trial. The builder then regenerates all seven graphs. Missing inputs stop the build.
3. The server repeats 18 checks, including the dataset tests. It imports the graphs into an empty TDB2, exercises Fuseki and MCP, checks sample provisions and compares Riigi Teataja identities. The disposable services have no public ports or user credentials.
4. The rehearsal reopens the previous release under its own reference. Only identical graphs can share the test import. The server compresses the candidate, compares the archive against the originals and retains the latest verified archive and rollback references.

The `held` state records publication blockers. Even when all technical tests pass, an older EIS snapshot, changed XML, a JSON-LD warning or different live releases may require attention. The `review` state means ready for human review. **Automatic publication is disabled.** The [recovery guide](../../ops/README.md) separates unpacking an archive from an explicit live rollback.

For a corrected duplicate XML subsection ID and repeated incomplete amendment citations, follow the [RT source repair procedure](../../ops/README.md#rt-lähtefailide-parandamine--repairing-rt-source-files). Keep the original files and validate the entire corrected candidate.

## Before publication

Check input provenance and dates. Build JSON-LD, SQLite and N-Quads from the same input and load a separate TDB2. Check artifact parity, SHACL constraints and matching sample queries against both staged services. Replacing SQLite alone would create version skew.

The host checks [freshness](../ANDMED.en.md), the Riigi Teataja schema, text fidelity and MCP, JSON-LD and Fuseki parity at 05:00 Tallinn time. JSON-LD, version links, SHACL and the combined graph follow at 06:00. The [admin view](https://admin.estleg.ee/#data) distinguishes the active release, latest attempt and completed trials. GitHub Actions runs code checks and synthetic tests. See [server setup](../../ops/README.md).

---

Next → [Reading the legal graph](model.md)
