# EstLeg trial updater

This is a shadow build. It checks sources, builds a separate SQLite index and
reports changes relative to the installed release. There is no publish command.
The worker cannot replace the serving files, load TDB2 or restart services.

## Deployment

Run `python -Bu -m estleg.trial_updater serve` in a dedicated container with
`PYTHONPATH=/app/src`, Python 3.13, the locked requests and Beautiful Soup
dependencies and Europe/Tallinn timezone data. Run as an unprivileged user.
The worker needs outbound access to the public sources. It needs no inbound
ports, Docker socket, SSH key, MCP token or GitHub token.

| Mount | Access | Contents |
| --- | --- | --- |
| `/app` | Read | Exported source tree with a separately provisioned server copy of `data/riigiteataja/rt_source_evidence.json`, `REVISION` containing the commit SHA, empty `krr_outputs/{riigikohus,eelnoud}` directories for imports, and an installation-specific `baseline.json` |
| `/baseline` | Read | Installed snapshot with `SHA256SUMS`, JSON-LD files and `krr_outputs/.cache/sources.sqlite3` |
| `/graphs` | Read | Seven installed compressed N-Quads inputs and `SHA256SUMS` |
| `/state` | Write | Persistent trial directory dedicated to this baseline |

Bind the snapshot and graph manifest SHA-256 values from the verified release
to the keys `snapshot` and `graphs` in `baseline.json`. Use a new state directory
for a different baseline. Retain the previous baseline until the new one has
been checked. Keep server paths and operational manifests outside Git.

The worker starts a trial on first launch, then checks daily at 04:15 in
Europe/Tallinn, including a catch-up after downtime. The scheduler lives in
the worker. Do not configure a second cron job. A manual `run` is protected
by the same file lock. The `health` command detects failed or overdue jobs.
A partial result is operationally healthy and **requires review**.

## What to check

- Inspect `attempt.json` for the latest attempt and `latest.json` for the latest
  completed report. A failed build never replaces the previous report.
- The report lists each source's original observation date, row count, digest,
  changes, and status. First-run `staged` batches are complete source downloads
  collected on the same day and pinned by `bootstrap/ready.json`. Later runs
  check six sources online plus the EIS inbox daily. The Supreme Court and EU
  inventories refresh every seven days,
  or on the next run after a failure.
- Unchanged RT revisions reuse indexed sections with the same source, TID,
  GID and verified XML digest. New revisions require valid XML. A failed
  source is rolled back as a unit and marked `fallback`. Changes from a
  truncated weekly feed are quarantined. Review the missing-ID file.
- Each completed trial stores its own `sources.sqlite3`, `changes.json`,
  `graph-diff.json` and `report.json`. Only the two latest completed trial
  directories are kept. Trials require 15 GiB free before starting and
  check for 12 GiB free between sources.
- The RT check compares identifiers and stored law hashes against JSON-LD
  files and Fuseki **load files**. Test the actual running SPARQL endpoint
  separately using `estleg.check_rt_release` from the service network.
  A matching identifier does not establish full-text equivalence.
- Treat all trial outputs as unpublished. Before an actual release, rebuild
  the graphs from the same frozen inputs, verify freshness, run corpus parity
  and SHACL checks, and test the staged MCP and Fuseki together. Do not use
  the trial database as a standalone replacement for the active database.

## Handling incomplete sources

**EIS.** The scheduled worker never crawls the portal. Until a supported
feed is available, a trusted operator can supply a complete UTF-8 snapshot
at `/state/inbox/eis/YYYY-MM-DD.json` before the scheduled run. After the
first completed trial, run these commands inside the updater with the export
on standard input. The first command checks the file. The second repeats
validation and installs it atomically without overwriting a different file.

```bash
python -B -m estleg.stage_eis < export.json
python -B -m estleg.stage_eis --stage < export.json
```

Check the totals, additions, changes and SHA-256 against the delivery record.
The command compares identifiers with the previous verified trial, including
repeated stages. A busy trial lock, rejected file or conflicting delivery
returns a nonzero exit code. The original observation day must still be today
in Tallinn. Staging does not start a trial. If the daily run has already
finished, run the trial again before midnight and recheck any candidate inputs.
Retain the original source and retrieval record outside Git.
The schema below belongs to EstLeg. It does not imply that EIS offers an
export service.

- `source` must be `https://eelnoud.valitsus.ee/main`. The top-level `as_of`
  and filename must equal the actual Tallinn observation date of this run.
- `totals` contains positive integer counts for `publicConsult`, `review`
  and `submission`. `rows` contains all three sets, including repeated stages.
- Each row contains exactly `code`, `title`, `phase`, `stage`, `kind`,
  `date` (YYYY-MM-DD) and `deadline`. Values are strings, with null also
  allowed for a missing deadline. Initiation dates cannot be later than the
  observation day. The file limit is 64 MB.
- The worker checks these declarations, counts and previous identifiers.
  It cannot authenticate the origin of a supplied file. Never redate an old
  snapshot or substitute an RSS window. A missing file produces
  `awaiting_authorized_export`. Missing or rejected input retains the
  previous observation and marks the report partial.

**Chancellor of Justice.** The [public listing](https://www.oiguskantsler.ee/seisukohad-ja-algatused/seisukohad)
is a rolling first-page sample. The identified EstLeg client checks HTTP
status, HTML, the displayed range, row count (up to 20), unique keys, dates
and official links. When a record leaves a full sample, the worker checks
page two and rereads page one. The total must stay fixed, the first page
must repeat exactly and the two pages must have unique identifiers in
descending date order. The displaced records must lead page two with
matching identifiers, titles, dates and links. The report counts them as
`rotated` and records the digest of `inputs/opinions-next.json`. The sample
still contains only page one. An unconfirmed move retains the previous
observation and blocks publication. The admin view shows confirmed moves
separately from missing records.

**Riigikohus.** The worker sends searches and document requests directly to
`rikos.riigikohus.ee` and rejects redirects. Existing graph links and permanent
identifiers stay stable. Repeated RIK document IDs across result pages trigger a
retry of the year. A repeated ID may have displaced a different document
even when the row count matches. Distinct documents in one case keep
their own links and text cache entries.

For up to five missing published files, a fresh sweep repeats the affected
years and checks for a unique one-to-one replacement. The canonical short
IRI, date, case number, decision type and sealed full text must agree.
Both RIK URLs must return the new document ID and the same extracted
text. The trial records the new file ID and a proof containing the old ID,
stable IRI and text digest. The `replaced` mapping in `changes.json`
survives weekly cache reuse. A failed check keeps the last observation.
The dashboard counts a confirmed replacement as a changed document.

**EUR-Lex and CURIA.** The worker asks CELLAR for the Estonian titles of
previously observed CELEX identifiers missing from the bulk results.
If more than 2% of previously listed identifiers are absent, the worker
keeps the previous observation and writes the missing IDs to
`<source>-missing.json`. This check allows two gaps in small inventories.
It applies to the combined CURIA listing and to each EUR-Lex primary act
type separately. Corrections and other sectors fall outside the primary
queries. The overall limit is 2,000 lookups per source, in batches of
80. Only unresolved IDs are retried. Even a successful lookup cannot
establish whether a truncated response omitted newly issued documents.
For up to 50 remaining primary EU acts, a separate CELLAR branch notice
can confirm an exact CELEX, work, act type and Estonian title. The worker
records the XML digest in `inputs/eurlex-notices.json`. This step only runs
after the bulk gap check passes. The extra titles, including corrections, go into
`inputs/supplement-titles.json`. Their categories follow the CELEX type.
When several Estonian titles are available, both the graph and the
listing use the lexicographically first nonblank title after trimming.
A remaining gap triggers the fallback
to the previous observation. A missing legal force statement stays
unknown in the graph and MCP index. When the baseline comes from the
graph, the EUR-Lex title comparison uses the graph’s 500-character limit.
The rich index trims any trailing whitespace after that cut, including
non-breaking spaces. Candidate checks use the same order of operations.
Comparisons between two full title lists include the entire title.

**Referenced directives.** The EUR-Lex graph and weekly inventory both
query CELLAR for directives cited or interpreted by covered EU court
documents and for Estonian national implementing measures. They also check
asserted and unresolved CELEX numbers from `reports/ntm_directives.json`
when available. A separate exact lookup confirms the directive type, work
URI, English title and absence of an Estonian title. The weekly inventory
stores these records in `inputs/directive-references.json`. They do not
increase the loss allowance for the primary Estonian list. Missing official
targets fail the refresh. Title matches alone cannot add records.

After refreshing EUR-Lex, rerun `extract_ntm_directives.py` and
`generate_transposition_mapping.py` before rebuilding the MCP index.
Check the RT corrections in `reports/ntm_directives.json` against the
revision, subject and Official Journal reference. The two verified
references are [91/226/EEC](https://eur-lex.europa.eu/eli/dir/1991/226/oj)
in [RT 103092021009](https://www.riigiteataja.ee/akt/103092021009) and
[2015/652](https://eur-lex.europa.eu/eli/dir/2015/652/oj)
in [RT 113072023060](https://www.riigiteataja.ee/akt/113072023060).

**CURIA.** Each weekly run queries the Publications Office
[knowledge graph](https://op.europa.eu/en/web/cellar/cellar-data/metadata/knowledge-graph)
by CDM class and by explicit resource type. Each path requires a titled
Estonian expression. The two inventories in `inputs/curia-by-class.json`
and `inputs/curia-by-type.json` support review of the combined list.
If exact title checks also leave gaps, the worker can check up to 250
[branch notices](https://op.europa.eu/en/web/cellar/cellar-data/metadata/metadata-notices).
It validates the CELEX, document type, work link, language and title and
records the XML digest in `inputs/curia-notices.json`. It waits one second
between checks and stops on HTTP 401, 403, 429 or five failed checks.
Any unconfirmed loss retains the previous entire inventory. Review
`curia-missing.json` before considering a removal. The list records
identifiers only. CURIA labels and search keys use CELEX, including on
fallback from an older index that stored names in its titles.
