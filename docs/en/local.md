# Local setup, Python and SPARQL

[Eesti keeles](../et/local.md) · [Home](../../README.en.md) · [Handbook](../README.en.md)

The [hosted MCP service](access.md) works without a checkout. Git contains code and tests. Data examples require an isolated server workspace with `krr_outputs/`, `data/` and `metadata.jsonld` from one release. Keep the active release read-only.

## Prerequisites

Use Python 3.11 or later. These commands run the offline tests.

```bash
git clone https://github.com/henrikaavik/estonian-legal-ontology.git
cd estonian-legal-ontology
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -e ".[dev]" -c constraints.txt
python3 -m pytest -q
```

## Quick Start

### 5-minute start

```bash
test -f krr_outputs/INDEX.json
python3 -m pip install 'rdflib>=7.1,<8'
python3 examples/quickstart.py
```

The example falls back to the Family Law Act and sanctions sidecars when the aggregate is missing. Select a specific file with `--graph`.

### Python client

Install the package with `python3 -m pip install -e .`. This also enables `estleg-load abipolitseiniku_seadus`.

```python
from estleg_client import load_law

g = load_law("abipolitseiniku_seadus")
print(len(g))
```

`load_*` reads a record into an RDF graph. `iter_*` processes individual rows. Set the corpus root using `root=` or `ESTLEG_CORPUS_ROOT`. Run `estleg-load where` to see where the client looks for data.

| Data | Load a record | Select rows |
| --- | --- | --- |
| Laws | `load_law("ABIPOL")` | `provision_rows(g)`, `sanction_rows(g)` |
| Regulations | `load_regulation("1039736", kov=True)` | `iter_regulations(kov=True)` |
| Supreme Court | `load_court_decision("3-18-1432/93")` | `iter_court_decisions(year=2020)` |
| Drafts | `load_draft("JDM/26-0214")` | `iter_drafts(phase="PublicConsultation")` |
| EU acts | `load_eu_act("31981L0643")` | `iter_eu_acts(in_force=True)` |

You can also select provisions on the command line. `provisions_of` excludes subsections by default. Pass `include_subsections=True` for both levels. `resolve_iri` locates the owning file and checks that the node exists.

```bash
estleg-load law ABIPOL --rows sanctions
estleg-load regulation 1039736 --kov --rows provisions --format jsonl
```

### Load surfaces

- `krr_outputs/combined_ontology.jsonld` contains laws, enrichment layers and references to other collections.
- Add the relevant subdirectories for full texts, such as `riigikohus/`, `eurlex/`, `curia/`, `eelnoud/`, `regulations/` or `provision_versions/`.
- `kohtud/` is a lower-court sample (`generate_lower_court_decisions`). Exclude auxiliary files `reports/similarity_index.json` and `reports/sanctions_report.json` when loading RDF.

### RDF serializations

For bulk imports prefer N-Triples (`.nt`) or N-Quads for named graphs. Generate them from one JSON-LD revision. Historical benchmark #541 measured 2,247,778 triples, 44.4 s and 3,089 MB peak memory. Measure each new release separately.

```bash
python3 scripts/serialize_corpus.py --input krr_outputs/combined_ontology.jsonld \
  --format nq --output /tmp/estleg-combined.nq
```

### Local SPARQL with Oxigraph

Use the sample profile for a small test. Compose publishes port 7878. Run it in an access-controlled development environment.

```bash
python3 -m estleg.serialize_named_graphs --write-sample
docker compose --profile sample up sample-sparql
```

Open <http://localhost:7878>. Count records by named graph. The laws graph is `https://w3id.org/estleg/graph/laws`.

```sparql
SELECT ?g (COUNT(*) AS ?n) WHERE { GRAPH ?g { ?s ?p ?o } } GROUP BY ?g
```

For a full load, stop the sample service and check all inputs. `docker compose up` expects a full dump. The `v1.0.0` assets omit `estleg_all.nq.gz`. Build it locally or specify an existing verified file.

```bash
python3 -m estleg.serialize_named_graphs --write
ESTLEG_DUMP=./krr_outputs/estleg_all.nq.gz docker compose up
```

### Tabular export

Keep `krr_outputs/exports` outside Git. Write CSV files into a separate work directory. Parquet output requires `pyarrow`.

```bash
python3 scripts/serialize_tabular.py --out /tmp/estleg-tabular \
  --laws-glob '*_peep.json' --sanctions-glob 'sanctions/sanctions_*.json' \
  --court-glob 'riigikohus/riigikohus_*_peep.json'
```

### Load a single file with Python (rdflib)

```python
from rdflib import Graph

g = Graph()
g.parse("krr_outputs/perekonnaseadus_peep.json", format="json-ld")
print(len(g))
```

### Local MCP

`python3 -m pip install -e mcp_server` installs `estleg-mcp`. Run it over `stdio` in your MCP client and point `ESTLEG_CORPUS` to the absolute repository root. The local server reads local files and requires no portal key.

### Refresh SLA

The monthly target for laws is monitored by `python3 scripts/check_rt_staleness.py`. Comparing `estleg:kehtiv` to today reveals whether the [age budget](../ANDMED.en.md) is exceeded.

### SPARQL query examples

Load the corresponding collection into the default graph for each example or select a named graph with `GRAPH`.

**Supreme Court references to the Penal Code**

```sparql
PREFIX estleg: <https://w3id.org/estleg/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?decision ?label ?date WHERE {
  ?decision a estleg:CourtDecision ;
            rdfs:label ?label ;
            estleg:referencedLaw ?law ;
            estleg:decisionDate ?date .
  FILTER(CONTAINS(?law, "KarS"))
} ORDER BY DESC(?date) LIMIT 20
```

**Drafts amending the Penal Code**

```sparql
PREFIX estleg: <https://w3id.org/estleg/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?draft ?title ?phase WHERE {
  ?draft a estleg:DraftLegislation ;
         rdfs:label ?title ;
         estleg:legislativePhase ?phaseNode ;
         estleg:affectedLawName ?law .
  ?phaseNode rdfs:label ?phase .
  FILTER(CONTAINS(LCASE(?law), "karistusseadustik"))
}
```

**Directives marked in force in the snapshot**

```sparql
PREFIX estleg: <https://w3id.org/estleg/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>

SELECT ?act ?title ?date WHERE {
  ?act a estleg:EULegislation ;
       rdfs:label ?title ;
       estleg:euDocumentType estleg:EUDocType_Directive ;
       estleg:inForce "true"^^xsd:boolean ;
       estleg:documentDate ?date .
} ORDER BY DESC(?date) LIMIT 20
```

**EU judgments by date**

```sparql
PREFIX estleg: <https://w3id.org/estleg/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?decision ?title ?ecli ?date WHERE {
  ?decision a estleg:EUCourtDecision ;
            rdfs:label ?title ;
            estleg:euCourtDecisionType estleg:EUDecType_Judgment ;
            estleg:ecliIdentifier ?ecli ;
            estleg:documentDate ?date .
} ORDER BY DESC(?date) LIMIT 20
```

## Technical references

[Python client](../../estleg_client/README.md) · [API and queries](../API_GUIDE.md) · [Local MCP server](../../mcp_server/README.md)

---

Next → [Service operations and recovery](operations.md)
