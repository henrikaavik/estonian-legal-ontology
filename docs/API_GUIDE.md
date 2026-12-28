# API Guide for Estonian Legal Ontology

[Eestikeelne juhend](et/local.md) · [English guide](en/local.md) · [Handbook](README.en.md)

## Overview

For hosted queries, request an API key on [estleg.ee](https://estleg.ee/), check the decision on your account page and reveal the approved key once. Use `https://mcp.estleg.ee/mcp` with Streamable HTTP and Bearer authentication. The hosted service offers 27 tools, including `source_status()`. See the [API key guide](../mcp_server/KEYS.md) and [client settings](../mcp_server/README.md#connect-a-client-to-the-remote-endpoint).

The examples below use local Python and SPARQL. The [server implementation in this branch](../mcp_server/README.md#tools) exposes 24 tools. The hosted SPARQL endpoint is internal. Run Python examples from the repository root after the [setup steps](../README.md#setup). Use [project status](README.en.md#project-status) and [VALIDATION_REPORT.md](VALIDATION_REPORT.md) to assess corpus limitations.

For the counts and scope of the repository corpus, see the [catalogue](../metadata.jsonld) and [data statement](ANDMED.en.md).

> **Maintenance note:** The counts in this guide are sourced from `krr_outputs/INDEX.json`, the per-pipeline reports under `krr_outputs/reports/` (e.g. `amendment_history_report.json`, `institutional_competence_report.json`, `sanctions_report.json`), and `metadata.jsonld` (`estleg:statistics`). Update them from those canonical files when the corpus is regenerated.

## Directory Structure

```
krr_outputs/
  *.json              # Enacted law files (*_peep.json)
  amendments/         # Amendment chain files
  concepts/           # Legal concept graph + report
  curia/              # EU court decisions (CJEU/CURIA)
  eelnoud/            # Draft legislation (EIS)
  eurlex/             # EU legislation (EUR-Lex)
  institutions/       # Institutional competence files
  regulations/        # Domestic regulations (maarused)
    riik/                              # State-level regulations
      *_peep.json                      # One file per regulation
      REGULATIONS_RIIK_INDEX.json      # State regulation registry (byIssuer counts)
    kov/                               # KOV/municipal (opt-in via --kov)
      <issuer_slug>/
        *_peep.json
      REGULATIONS_KOV_INDEX.json
  riigikohus/         # Supreme Court decisions (1993-2026)
  sanctions/          # Sanction sidecars
  INDEX.json          # Master registry of all enacted laws
```

## Python Client (`estleg_client`)

`estleg_client` is the supported read-only client. It is published as the
`estleg-client` distribution, which depends only on `rdflib`, and it also
ships inside this repository. It covers all five corpora. Each corpus has one
`load_*` function that returns an `rdflib.Graph` and one `iter_*` function
that yields typed rows. The full reference, including the stability promise,
is [estleg_client/README.md](../estleg_client/README.md). The raw-file
recipes under [Loading Data with Python](#loading-data-with-python) remain
valid for custom pipelines.

| Corpus | Loader (one record) | Iterator (rows) | Keys |
|---|---|---|---|
| Enacted laws | `load_law(name)` | `iter_rows(graph, "provisions" \| "sanctions" \| "citations")` | INDEX slug, abbreviation (`ABIPOL`), title substring |
| State + KOV regulations | `load_regulation(key, kov=None)` | `iter_regulations(kov=, issuer=)` | RT terviktekst id, RT global id, `Reg_<id>`, title |
| Riigikohus | `load_court_decision(key)`, `load_court_decisions(year)` | `iter_court_decisions(year=)` | case number, ECLI, `RK_...` |
| EIS drafts | `load_draft(key)` | `iter_drafts(phase=)` | EIS number, `Draft_...`, title |
| EU acts | `load_eu_act(celex)` | `iter_eu_acts(doc_type=, in_force=, estonia_relevant=)` | CELEX, `EU_<celex>` |

```py
from estleg_client import load_regulation, provision_rows, iter_eu_acts, sanction_rows, load_law

kov = load_regulation("1039736", kov=True)           # a municipal regulation
for row in provision_rows(kov):
    print(row.paragraph, row.label, row.is_kov, row.temporal_status, row.source_url)

for row in sanction_rows(load_law("ABIPOL")):
    print(row.sanction_type, row.max_amount, row.unit, row.amount_eur, row.subject)

in_force_directives = [r.celex for r in iter_eu_acts(doc_type="Directive", in_force=True)]
print(len(in_force_directives))
```

Type matching is exact. `provisions_of` returns `estleg:LegalProvision` and
`estleg:KovProvision` nodes, and `sanctions_of` returns only `estleg:Sanction`
nodes. Use `has_type(node, ...)` for your own filters. In `SanctionRow`,
`amount_eur` is filled for `monetary` amounts in EUR or EEK and for
`fine_units`, at 4 EUR per unit. It is `None` for daily rates, turnover shares
and custodial terms. `subject` is inferred from the penalty kind.

Without a clone, run `fetch_corpus()` (or `estleg-load download`). It
downloads the tagged release assets, verifies them against `SHA256SUMS`, and
unpacks them into the user cache, where `corpus_root()` finds them. Laws,
drafts and EU acts work from a release download. Regulations and Riigikohus
decisions require a checkout with the individual files. The `v1.0.0` release
lacks the full named-graph dump.

## Loading Data with Python

### Enacted Laws

```python
from rdflib import Graph

g = Graph()
g.parse("krr_outputs/perekonnaseadus_peep.json", format="json-ld")

for s, p, o in g:
    print(f"Subject: {s}, Predicate: {p}, Object: {o}")
```

### Loading Multiple Files

```python
import json

# INDEX.json is an object; the enacted-law entries live under index["laws"].
# Each entry has a "name" and a "files" LIST (not a scalar "file" key).
with open("krr_outputs/INDEX.json") as f:
    index = json.load(f)

# Load a specific law by name
for entry in index["laws"]:
    if "perekonnaseadus" in entry["name"]:
        for filename in entry["files"]:
            with open(f"krr_outputs/{filename}") as fh:
                law = json.load(fh)
            print(f"{filename}: {len(law.get('@graph', []))} nodes")
```

### Domestic Regulations

Domestic regulations (`maarused`) are state-level acts issued by Vabariigi Valitsus or by individual ministers. Each regulation file follows the same `@context` + `@graph` shape as a law file. The act-level node is typed `["owl:Ontology", "estleg:NationalRegulation", "estleg:GovernmentRegulation" | "estleg:MinisterialRegulation"]` and carries metadata such as `estleg:documentType` (`"maarus"`), `estleg:issuer`, `estleg:actNumber`, `estleg:globalId`, `estleg:terviktekstId`, `estleg:isKov`, `estleg:preambleText`, and `estleg:hasAnnex`.

```python
import json
from pathlib import Path

# Load all state-level regulations
regulations_dir = Path("krr_outputs/regulations/riik")
total = 0
for path in sorted(regulations_dir.glob("*_peep.json")):
    with open(path) as fh:
        data = json.load(fh)
    total += len(data.get("@graph", []))
print(f"Total state-regulation nodes: {total}")
```

```python
import json

# Load the state-regulation index for byIssuer counts
with open("krr_outputs/regulations/riik/REGULATIONS_RIIK_INDEX.json") as f:
    index = json.load(f)

print(f"Total state regulations: {index['totalRegulations']}")
for issuer, count in index.get("byIssuer", {}).items():
    print(f"  {issuer}: {count}")
```

```python
import json
from pathlib import Path

# Find every regulation issued by a specific ministry/authority
target_issuer = "Sotsiaalminister"
matches = []
for path in sorted(Path("krr_outputs/regulations/riik").glob("*_peep.json")):
    with open(path) as fh:
        data = json.load(fh)
    for node in data.get("@graph", []):
        if "estleg:NationalRegulation" in (node.get("@type") or []):
            if node.get("estleg:issuer") == target_issuer:
                matches.append(path.name)
            break
print(f"{target_issuer}: {len(matches)} regulations")
```

```python
import json
from pathlib import Path

# Read a regulation's enabling-law preamble (legal basis)
sample = next(Path("krr_outputs/regulations/riik").glob("*_peep.json"))
with open(sample) as fh:
    data = json.load(fh)
for node in data.get("@graph", []):
    if "estleg:NationalRegulation" in (node.get("@type") or []):
        print("Issuer:", node.get("estleg:issuer"))
        print("Act number:", node.get("estleg:actNumber"))
        print("Preamble:", node.get("estleg:preambleText"))
        break
```

### Draft Legislation

```python
import json

# Load the draft legislation index
with open("krr_outputs/eelnoud/EELNOUD_INDEX.json") as f:
    index = json.load(f)
print(f"Total drafts: {index['total_drafts']}")

# Load drafts by legislative phase
with open("krr_outputs/eelnoud/eelnoud_submission_peep.json") as f:
    submitted = json.load(f)
for node in submitted["@graph"][:3]:
    print(node.get("rdfs:label"), node.get("estleg:eisNumber"))
```

### Supreme Court Decisions

```python
import json

# Load decisions for a specific year
with open("krr_outputs/riigikohus/riigikohus_2025_peep.json") as f:
    decisions = json.load(f)

for node in decisions["@graph"][:3]:
    print(node.get("estleg:caseNumber"), node.get("rdfs:label"))
```

### EU Legislation (EUR-Lex)

```python
import json

# Load EU directives
with open("krr_outputs/eurlex/eurlex_directives_peep.json") as f:
    directives = json.load(f)

for node in directives["@graph"][:3]:
    print(node.get("estleg:celexNumber"), node.get("rdfs:label"))
```

### EU Court Decisions (CURIA)

```python
import json

# Load CJEU judgments
with open("krr_outputs/curia/curia_judgments_peep.json") as f:
    judgments = json.load(f)

for node in judgments["@graph"][:3]:
    print(node.get("estleg:ecliIdentifier"), node.get("estleg:euCaseNumber"))
```

### Sanctions

```python
import json
from pathlib import Path

# Read three sanction sidecars
sanctions_dir = Path("krr_outputs/sanctions")
for f in sorted(sanctions_dir.glob("sanctions_*.json"))[:3]:
    with open(f) as fh:
        data = json.load(fh)
    print(f"{f.name}: {len(data.get('@graph', []))} sanctions")
```

### Institutions

```python
import json
from pathlib import Path

# Load institutional competence mappings
institutions_dir = Path("krr_outputs/institutions")
for f in sorted(institutions_dir.glob("*.json"))[:3]:
    with open(f) as fh:
        data = json.load(fh)
    print(f"{f.name}: {len(data.get('@graph', []))} nodes")
```

### Amendment Chains

```python
import json
from pathlib import Path

# Read three amendment-history sidecars
amendments_dir = Path("krr_outputs/amendments")
for f in sorted(amendments_dir.glob("amendments_*.json"))[:3]:
    with open(f) as fh:
        data = json.load(fh)
    print(f"{f.name}: {len(data.get('@graph', []))} amendment events")
```

### Legal Concepts

```python
from rdflib import Graph

g = Graph()
g.parse("krr_outputs/concepts/concepts_combined.jsonld", format="json-ld")
print(f"Total triples: {len(g)}")
```

## CSV Exports

`scripts/serialize_tabular.py` flattens the peeps (never
`combined_ontology.jsonld`) into ten star-schema CSV tables for pandas, R,
spreadsheets and BI tools (issues #559, #716). Parquet is written next to each
CSV when `pyarrow` is importable (`--full` only).

```bash
# the committed sample in krr_outputs/exports/ (deterministic; ~1.3 MB of CSV)
python3 scripts/serialize_tabular.py --sample
# everything, outside the repo (~310 MB of CSV, ~30 s, ~1.7 GB RAM)
python3 scripts/serialize_tabular.py --full --out /tmp/estleg-tabular
# per-corpus overrides on top of the sample preset
python3 scripts/serialize_tabular.py --out /tmp/estleg-tabular --laws-glob '*_peep.json'
```

**Sample scope.** Five laws (`ABIPOL`, `AVTS`, `ISIKUA`, `KOKS`, `TUIS`) with
their sanction sidecars; the state regulations of two issuers
(*Rahvastikuminister*, *Sotsiaalkaitseminister ning tervise- ja tööminister*)
and the KOV regulations of two issuers (`abja_vallavolikogu`, abolished;
`kastre_vallavalitsus`, current); Riigikohus 2020 and 2024; 200 drafts and 200
EU acts drawn by `sha256("estleg-716:" + iri)` with half the quota reserved for
rows that link into the corpus (`amendsLaw` / `enactedAs`,
`transposedBy`); every institution; the competences of the sampled
provisions. A fresh `--sample` run must reproduce the committed files byte for
byte (`tests/test_serialize_tabular.py`, `corpus` tier).

**Contract.** Column order is append-only: new columns are added at the end,
existing ones are never renamed, removed or reordered. IRIs are compact
(`estleg:…`); multi-valued cells are joined with `;`; booleans are
`true`/`false`; dates are ISO `YYYY-MM-DD`; an empty cell means the corpus has
no value. The KOV legality view (`kov_legality.csv`, `--kov-legality`, #712)
is documented in the module docstring.

### `laws.csv` — enacted-law act roots

| Column | Meaning |
|---|---|
| `iri` | Act root (`estleg:<ABBREV>_Map`) |
| `slug` | Peep file slug (`<slug>_peep.json`) |
| `title` | Estonian title (`dcterms:title@et`, else `dc:source`) |
| `abbreviation` | Registry abbreviation (`data/law_abbreviations.json`) |
| `temporalStatus` | `inForce` / `unknown` today (`repealed` / `notYetEffective` reserved) |
| `kehtiv` | Riigi Teataja consolidation date the peep was built from |

### `provisions.csv` — § and lõige rows of laws and regulations

| Column | Meaning |
|---|---|
| `iri` | Provision (`…_Par_<n>`, lõige `…_Par_<n>_Lg_<m>`) |
| `act` | Act root |
| `paragrahv` | § label (inherited by a lõige from its §) |
| `subsection` | Lõige number (empty on a §) |
| `legalText` | Text (else summary), truncated to 2,000 characters |
| `in_force` | `estleg:inForce`, else derived from `temporalStatus` |
| `temporalStatus` | Own stamp; else from the § redaction in force on the act's `kehtiv` date (`repealed` when it ended before, `notYetEffective` when the first one starts after); else the act's status |
| `valid_from` | Own stamp; else `versionValidFrom` of that redaction; else the act's `entryIntoForce` |
| `valid_to` | Own stamp; else `versionValidTo` of that redaction; else the act's `repealDate` |
| `current_version` | `estleg:ProvisionVersion` of that redaction (`provision_versions/`) |

### `citations.csv`

| Column | Meaning |
|---|---|
| `source` | Citing node |
| `target` | Cited node |
| `predicate` | `estleg:references` or `estleg:referencedBy` |

### `sanctions.csv`

| Column | Meaning |
|---|---|
| `iri` | `estleg:Sanction_…` |
| `provision` | `estleg:applicableProvision` |
| `type` | `fine`, `imprisonment`, `pecuniary_punishment`, `coercive_payment`, `arrest`, `confiscation`, `compulsory_dissolution` |
| `min`, `max` | Amounts as written |
| `unit` | `monetary`, `fine_units`, `daily_rates`, `days`, `years`, `percent_of_turnover` |
| `act` | Act root of the provision |
| `subject` | Who the sanction applies to: explicit `estleg:sanctionSubject`; else the provision's `dutyHolder`, else its `targetGroup` (own, then its lõiked's, then its parent §'s); else the act IRI |
| `subject_source` | `sanctionSubject` / `dutyHolder` / `targetGroup` / `act` |
| `subject_person_type` | `natural_person` / `legal_person` inferred from the penalty kind (KarS §§ 44-48), as in `estleg_client.rows` |
| `currency` | `EUR` / `EEK` for `monetary` amounts |
| `amount_eur_min`, `amount_eur_max` | EUR: `monetary` EUR as is, EEK ÷ 15.6466 (to cents), `fine_units` × 4 EUR (KarS § 47); empty for custodial, `daily_rates` and `percent_of_turnover` units |
| `statutory_default` | `estleg:isStatutoryDefault` |
| `label` | Human-readable summary |

### `court_decisions.csv` — Riigikohus

| Column | Meaning |
|---|---|
| `iri`, `caseNumber`, `date`, `ecli`, `chamber` | Decision metadata (no full text) |

### `regulations.csv` — state and KOV regulations

| Column | Meaning |
|---|---|
| `iri` | `estleg:Reg_<terviktekstId>_Map` |
| `rt_id`, `global_id` | Riigi Teataja terviktekst id and global id |
| `title` | Title |
| `level` | `state` / `kov` |
| `regulation_type` | Specific state class (`GovernmentRegulation`, `MinisterialRegulation`); empty for KOV; `;`-joined |
| `document_type`, `act_number` | RT document type and number |
| `issuer`, `issuer_iri` | Issuing body (text; `estleg:Issuer_…` for KOV) |
| `municipality_ehak`, `municipality` | Current municipality (EHAK code, name); for an abolished issuer this is the successor |
| `county_code`, `county` | County EHAK code and name |
| `municipality_status` | `current` / `abolished` |
| `historical_municipality` | Pre-merger `estleg:HistoricalMunicipality_<EHAK>` |
| `kehtiv` | RT snapshot date of the regulation corpus |
| `temporal_status`, `entry_into_force`, `repeal_date`, `last_amended`, `publication_date` | Temporal stamps |
| `issued_under` | Enabling acts (`estleg:issuedUnder`) |
| `enabling_provisions`, `enabling_provision_count` | Cited enabling provisions (`implementsCitation` → `citationTarget`) |
| `enabling_provision_outdated`, `earliest_superseding_date` | #712 stamps: an enabling provision was rewritten after the regulation entered into force |
| `provision_count` | Number of § rows |
| `source_url` | Riigi Teataja URL |

### `drafts.csv` — EIS drafts

| Column | Meaning |
|---|---|
| `iri`, `eis_number`, `title` | Draft |
| `phase` | `PublicConsultation` / `Review` / `Submission` |
| `draft_type` | `Bill`, `AmendmentBill`, `MinisterialRegulation`, `GovernmentRegulation`, `DraftIntent`, `EUPosition`, `Other`, … |
| `initiator`, `publication_date`, `change_type` | EIS metadata |
| `amends_law` | Laws the draft amends (`estleg:amendsLaw`) |
| `enacted_as` | Act it became (`estleg:enactedAs`) |
| `affected_laws` | Law names as written in EIS |
| `eis_link` | EIS URL |

### `eu_acts.csv` — EUR-Lex

| Column | Meaning |
|---|---|
| `iri`, `celex`, `title` | Act |
| `doc_type` | `Regulation` / `Decision` / `Directive` / `InternationalAgreement` / `ParliamentPosition` |
| `document_date`, `in_force` | Date and in-force flag |
| `institution` | Authoring institution |
| `eli` | ELI URI |
| `transposition_deadline` | Directive deadline |
| `transposed_by_count`, `transposed_by` | Estonian transposing acts |
| `subjects_count` | EuroVoc subjects |
| `estonia_relevant` | Relevance flag |
| `source_url` | EUR-Lex URL |

### `institutions.csv`

| Column | Meaning |
|---|---|
| `iri`, `label`, `type` | Institution (`agency`, `minister`, `ministry`, `court`, `local_government`, …) |
| `registrikood` | Estonian business-register code |
| `xtee_member_code` | X-tee member code (`EE/GOV/<code>`) |
| `same_as` | `owl:sameAs` (Wikidata, aliases) |
| `predecessor`, `successor`, `replaced_by` | Succession links |
| `valid_from`, `valid_to` | Existence period |
| `competence_count` | Number of `estleg:Competence` bindings |

### `competences.csv` — provision × institution (#718)

| Column | Meaning |
|---|---|
| `provision` | Provision the competence applies to |
| `institution` | Competent institution |
| `competence_type` | `general`, `enforcement`, `regulation`, `supervision`, `licensing` |
| `competence` | `estleg:Competence` node |
| `competence_area` | Policy area |
| `granted_by` | Act granting it |

## SPARQL Queries

The most powerful way to query this dataset is loading files into a semantic graph database (Apache Jena, Blazegraph, Oxigraph, etc.) and using SPARQL.

### SPARQL quickstart (`docker compose up`)

The in-repo quickstart is Oxigraph via `docker compose up` →
[http://localhost:7878](http://localhost:7878) (issues #474, #716). Each corpus
is a named graph (`https://w3id.org/estleg/graph/laws` and siblings). The
default loads the real seven-graph dump `estleg_all.nq.gz` (10.06 M quads,
196 MB gzipped, 2.4 GB as N-Quads). `scripts/compose_fetch_dump.sh` picks the
first of three sources:

1. **`ESTLEG_DUMP`** — an explicit host file:
   `ESTLEG_DUMP=/path/to/dump.nq.gz docker compose up`.
2. **`release/estleg_all.nq.gz`** — built locally by
   `python3 scripts/build_release_assets.py` and checked against
   `release/SHA256SUMS`.
3. **The tagged GitHub release asset** —
   `https://github.com/henrikaavik/estonian-legal-ontology/releases/download/v<version>/estleg_all.nq.gz`
   with its `SHA256SUMS`, verified before loading and cached in the `dumpvol`
   volume. `<version>` is `ESTLEG_VERSION` (default: the ontology version).

The `v1.0.0` GitHub release lacks `estleg_all.nq.gz`. For that version use a
verified local dump or the sample profile. See [local setup](en/local.md).

The 14-quad fixture `krr_outputs/exports/estleg_all_sample.nq.gz` is only for
smoke tests and loads into separate volumes:

```bash
docker compose --profile sample up sample-sparql
```

**Resources.** Oxigraph is a Rust binary on RocksDB, so there is no JVM heap
(`-Xmx`) to size; memory is native and bounded by what Docker grants the
container. The full load has not been timed here (no Docker daemon in CI).
Budget **8 GB RAM** for Docker and **~10 GB free disk** (2.4 GB of
decompressed N-Quads in `dumpvol` plus the RocksDB store in `store`). Every
`docker compose up` re-runs the idempotent load; restart only the endpoint
with `docker compose up --no-deps sparql`.

> **Which graph to query.** Provisions are typed `estleg:LegalProvision` on the
> instance (issue #434), so `?x a estleg:LegalProvision` works on a single peep
> and on `combined_ontology.jsonld` without RDFS inference. Act-class rollup
> (`?x a estleg:Act`) is still materialised at combined-build time (issue #519)
> for the `*Regulation` / `Law` hierarchy. Types stamped directly on instances
> (`estleg:CourtDecision`, `estleg:Sanction`, `estleg:Institution`, `estleg:EULegislation`,
> the `*Regulation` act classes, and `estleg:Act` on act roots) match without the combined
> graph, but each lives in its own subdirectory — load that subcorpus. Several examples below
> join across subcorpora; the prerequisite files are noted inline.

### Find All Provisions for a Specific Topic Cluster
```sparql
PREFIX estleg: <https://w3id.org/estleg/>

# Topic clusters are per-law concept nodes (estleg:Cluster_<ABBREV>_<n>); a
# provision links to one via estleg:requestedCluster. Load
# krr_outputs/perekonnaseadus_peep.json for this example.
SELECT ?provision ?text WHERE {
  ?provision a estleg:LegalProvision ;
             estleg:requestedCluster estleg:Cluster_PKS_1 ;
             estleg:summary ?text .
}
```

### Trace Cross-References Between Laws
```sparql
PREFIX estleg: <https://w3id.org/estleg/>

SELECT ?source ?target WHERE {
  ?source a estleg:LegalProvision ;
          estleg:references ?target .
  ?target estleg:referencedBy ?source .
}
```

### Court Decision to Provision Links
```sparql
PREFIX estleg: <https://w3id.org/estleg/>

SELECT ?decision ?provision WHERE {
  ?decision a estleg:CourtDecision ;
            estleg:interpretsLaw ?provision .
}
```

### Government Regulations with No Recorded Repeal Date

Load `regulations/riik/*_peep.json`. This query reports the stored entry date
and absence of a recorded repeal date; neither proves current legal force.
Check the source consolidation and freshness before relying on that status.

```sparql
PREFIX estleg: <https://w3id.org/estleg/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?regulation ?label ?actNumber ?entry WHERE {
  ?regulation a estleg:GovernmentRegulation ;
              rdfs:label ?label ;
              estleg:issuer "Vabariigi Valitsus" ;
              estleg:actNumber ?actNumber ;
              estleg:entryIntoForce ?entry .
  FILTER NOT EXISTS { ?regulation estleg:repealDate ?repeal . }
} ORDER BY DESC(?entry)
```

### Draft Legislation Impacting a Specific Law

Drafts record the affected law as a string (`estleg:affectedLawName`), not as an
IRI edge, so match on it. Load `eelnoud/*_peep.json` plus
`controlled_vocabulary.jsonld` (for the phase label):

```sparql
PREFIX estleg: <https://w3id.org/estleg/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?draft ?phase ?name WHERE {
  ?draft a estleg:DraftLegislation ;
         estleg:affectedLawName ?affected ;
         estleg:legislativePhase ?phaseNode ;
         rdfs:label ?name .
  ?phaseNode rdfs:label ?phase .
  FILTER(CONTAINS(LCASE(STR(?affected)), "perekonnaseadus"))
}
```

### EU Directives Transposed into Estonian Law

Load the enacted-law peeps (which carry `estleg:transposesDirective`) together
with `eurlex/*_peep.json` (which type each directive `estleg:EULegislation`):

```sparql
PREFIX estleg: <https://w3id.org/estleg/>

SELECT ?directive ?estonianLaw WHERE {
  ?estonianLaw estleg:transposesDirective ?directive .
  ?directive a estleg:EULegislation .
}
```

### Sanctions by Penalty Type

The `sanctions/*.json` files anchor on the `estleg:Sanction` node and point to
the provision via `estleg:applicableProvision` (the inverse of the
`estleg:hasSanction` edge carried by the law peeps). Query that direction so the
example resolves from the `sanctions/` subcorpus alone:

```sparql
PREFIX estleg: <https://w3id.org/estleg/>

SELECT ?provision ?sanctionType ?maxPenalty WHERE {
  ?sanction a estleg:Sanction ;
            estleg:applicableProvision ?provision ;
            estleg:sanctionType ?sanctionType ;
            estleg:maxPenalty ?maxPenalty .
}
```

### Institutional Competence

`estleg:competentAuthority` is asserted on provisions in the enacted-law peeps,
while the `estleg:Institution` nodes live in `institutions/*.json`. Load both:

```sparql
PREFIX estleg: <https://w3id.org/estleg/>

SELECT ?institution ?provision WHERE {
  ?provision estleg:competentAuthority ?institution .
  ?institution a estleg:Institution .
}
```

### Deontic Classification
```sparql
PREFIX estleg: <https://w3id.org/estleg/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?provision ?label WHERE {
  ?provision estleg:normativeType estleg:NormType_Obligation ;
             rdfs:label ?label .
}
```

### Amendment History

Effected amendment events live in `amendments/amendments_<law>.json`. Query them
directly through `estleg:amends` (the populated direction; the `estleg:amendedBy`
back-link on act roots is not materialised across the corpus):

```sparql
PREFIX estleg: <https://w3id.org/estleg/>

SELECT ?amendment ?amended ?date WHERE {
  ?amendment a estleg:AmendmentEvent ;
             estleg:amends ?amended ;
             estleg:amendmentDate ?date .
} ORDER BY DESC(?date)
```

### EuroVoc Subject Classification

EuroVoc subjects are classified at the **act level** — `dcterms:subject` is
attached to the act's metadata node (the one typed `estleg:Act`), not to
individual provisions. To list all acts tagged with a given EuroVoc
descriptor (here `4050` = "social security"; see
`data/eurovoc_domain_mapping.json` for the full verified id table):

```sparql
PREFIX estleg: <https://w3id.org/estleg/>
PREFIX dcterms: <http://purl.org/dc/terms/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?act ?label WHERE {
  ?act a estleg:Act ;
       dcterms:subject <http://eurovoc.europa.eu/4050> ;
       rdfs:label ?label .
}
```

To go the other way, load `perekonnaseadus_peep.json` and list its subjects.
Titles may be plain strings or language-tagged values (including bilingual
arrays in JSON-LD). Compare `STR(?title)` so both literal forms match:

```sparql
PREFIX estleg: <https://w3id.org/estleg/>
PREFIX dcterms: <http://purl.org/dc/terms/>

SELECT ?subject WHERE {
  ?act a estleg:Act ;
       dcterms:title ?title ;
       dcterms:subject ?subject .
  FILTER(STR(?title) = "Perekonnaseadus")
  FILTER(STRSTARTS(STR(?subject), "http://eurovoc.europa.eu/"))
}
```

For the full list of classes, properties, and SPARQL examples, see [SCHEMA_REFERENCE.md](SCHEMA_REFERENCE.md).

## REST API Design Suggestions (not implemented)

The following paths are proposals only; no server in this repository serves
them. Current interfaces are MCP and locally loaded RDF/SPARQL. A future API
could expose:

- `GET /api/provisions/:id` - Returns a specific legal provision and its full text.
- `GET /api/provisions/:id/references` - Returns cross-references from a provision.
- `GET /api/clusters/:id/provisions` - Returns all provisions mapped to a cluster.
- `GET /api/concepts/:id/definitions` - Retrieves definitions associated with a legal concept.
- `GET /api/laws/:id/amendments` - Returns amendment history for a law.
- `GET /api/laws/:id/sanctions` - Returns sanctions defined in a law.
- `GET /api/courts/decisions?year=2025` - Returns Supreme Court decisions by year.
- `GET /api/drafts?phase=submission` - Returns draft legislation by phase.
- `GET /api/eu/legislation?type=directive` - Returns EU directives.
- `GET /api/eu/decisions?court=CourtOfJustice` - Returns CJEU decisions.
- `GET /api/institutions/:id/provisions` - Returns provisions under an institution's competence.
