# Kohalik kasutamine, Python ja SPARQL

[English](../en/local.md) · [Avaleht](../../README.md) · [Käsiraamat](../README.md)

Avaliku [MCP-teenuse](access.md) kasutamiseks pole vaja hoidlat alla laadida. Git sisaldab koodi ja teste. Andmeid vajavad näited eeldavad serveri eraldatud töökataloogi, kus on ühe väljaande `krr_outputs/` ja `data/` ning `metadata.jsonld`. Ära kirjuta aktiivse väljaande failidesse.

## Eeldused

Kasuta Pythonit 3.11 või uuemat. Koodi testimiseks piisab järgmistest käskudest.

```bash
git clone https://github.com/henrikaavik/estonian-legal-ontology.git
cd estonian-legal-ontology
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -e ".[dev]" -c constraints.txt
python3 -m pytest -q
```

## Kiirjuhend

### Viie minutiga esimese päringuni

```bash
test -f krr_outputs/INDEX.json
python3 -m pip install 'rdflib>=7.1,<8'
python3 examples/quickstart.py
```

Kui koondfaili pole, kasutab näide perekonnaseadust ja sanktsioonide lisafaile. Oma faili saad valida lipuga `--graph`.

### Pythoni klient

Paigalda pakett käsuga `python3 -m pip install -e .`. See lisab ka käsu `estleg-load abipolitseiniku_seadus`.

```python
from estleg_client import load_law

g = load_law("abipolitseiniku_seadus")
print(len(g))
```

`load_*` loeb kirje RDF-graafina. `iter_*` võimaldab töödelda ridu ükshaaval. Kliendile saad anda andmete juurkausta parameetriga `root=` või keskkonnamuutujaga `ESTLEG_CORPUS_ROOT`. Käsuga `estleg-load where` näed, kust klient andmeid otsib.

| Andmed | Ühe kirje lugemine | Ridade valik |
| --- | --- | --- |
| Seadused | `load_law("ABIPOL")` | `provision_rows(g)`, `sanction_rows(g)` |
| Määrused | `load_regulation("1039736", kov=True)` | `iter_regulations(kov=True)` |
| Riigikohus | `load_court_decision("3-18-1432/93")` | `iter_court_decisions(year=2020)` |
| Eelnõud | `load_draft("JDM/26-0214")` | `iter_drafts(phase="PublicConsultation")` |
| ELi õigusaktid | `load_eu_act("31981L0643")` | `iter_eu_acts(in_force=True)` |

Sätteid saab valida ka käsurealt. `provisions_of` jätab vaikimisi lõiked välja. Kasuta `include_subsections=True`, kui vajad mõlemat taset. `resolve_iri` otsib tunnuse järgi faili ja kontrollib sõlme olemasolu.

```bash
estleg-load law ABIPOL --rows sanctions
estleg-load regulation 1039736 --kov --rows provisions --format jsonl
```

### Millised failid laadida?

- `krr_outputs/combined_ontology.jsonld` sisaldab seadusi, rikastusi ja teiste kogude viitesõlmi.
- Täistekstide jaoks lisa vajalikud kaustad, näiteks `riigikohus/`, `eurlex/`, `curia/`, `eelnoud/`, `regulations/` või `provision_versions/`.
- `kohtud/` on alama astme kohtu näidis (`generate_lower_court_decisions`). `reports/similarity_index.json` ja `reports/sanctions_report.json` on abifailid. Jäta need RDF-i laadimisel välja.

### RDF-i failivormingud

Hulgilaadimisel eelista N-Triplesi (`.nt`) või nimega graafide jaoks N-Quadsi. Loo failid samast JSON-LD versioonist. Varasema jõudluskatse #541 tulemus oli 2 247 778 kolmikut, 44,4 s ja 3 089 MB mälu. Uue väljaande ressursikulu tuleb uuesti mõõta.

```bash
python3 scripts/serialize_corpus.py --input krr_outputs/combined_ontology.jsonld \
  --format nq --output /tmp/estleg-combined.nq
```

### Kohalik SPARQL Oxigraphiga

Väikese näite jaoks kasuta eraldi profiili. Compose avaldab pordi 7878. Kasuta seda ligipääsupiiranguga arenduskeskkonnas.

```bash
python3 -m estleg.serialize_named_graphs --write-sample
docker compose --profile sample up sample-sparql
```

Ava <http://localhost:7878>. Loenda nimega graafide kirjed. Seaduste graaf on `https://w3id.org/estleg/graph/laws`.

```sparql
SELECT ?g (COUNT(*) AS ?n) WHERE { GRAPH ?g { ?s ?p ?o } } GROUP BY ?g
```

Täiskoopia jaoks lõpeta näidisteenus ja kontrolli, et kõik sisendid on olemas. `docker compose up` otsib täisfaili. Sildi `v1.0.0` varade hulgas `estleg_all.nq.gz` puudub. Koosta see ise või määra olemasolev kontrollitud koopia.

```bash
python3 -m estleg.serialize_named_graphs --write
ESTLEG_DUMP=./krr_outputs/estleg_all.nq.gz docker compose up
```

### Tabelite eksport

Hoia `krr_outputs/exports` Gitist väljas. Kirjuta CSV-failid eraldi töökataloogi. Parqueti väljund vajab paketti `pyarrow`.

```bash
python3 scripts/serialize_tabular.py --out /tmp/estleg-tabular \
  --laws-glob '*_peep.json' --sanctions-glob 'sanctions/sanctions_*.json' \
  --court-glob 'riigikohus/riigikohus_*_peep.json'
```

### Ühe faili lugemine Pythoniga (rdflib)

```python
from rdflib import Graph

g = Graph()
g.parse("krr_outputs/perekonnaseadus_peep.json", format="json-ld")
print(len(g))
```

### Kohalik MCP

`python3 -m pip install -e mcp_server` paigaldab käsu `estleg-mcp`. Käivita see oma MCP-kliendis `stdio` kaudu ja määra `ESTLEG_CORPUS` väärtuseks hoidla juurkausta täistee. Kohalik server loeb kohalikke faile. Portaalivõtit pole vaja.

### Värskuse eesmärk

Seaduste igakuist uuenduseesmärki jälgib `python3 scripts/check_rt_staleness.py`. Kuupäeva `estleg:kehtiv` võrdlus tänasega näitab, kas [lubatud vanus](../ANDMED.et.md) on ületatud.

### SPARQL-i näidispäringud

Laadi iga näite juurde vastava alamkogu kirjed vaikimisi graafi või vali nimega graaf märksõnaga `GRAPH`.

**Riigikohtu viited karistusseadustikule**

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

**Karistusseadustiku muutmise eelnõud**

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

**Väljavõttes kehtivaks märgitud direktiivid**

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

**ELi kohtulahendid kuupäeva järgi**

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

## Tehnilised lisad inglise keeles

[Pythoni klient](../../estleg_client/README.md) · [API ja päringud](../API_GUIDE.md) · [Kohalik MCP-server](../../mcp_server/README.md)

---

Edasi → [Teenuse haldamine ja taastamine](operations.md)
