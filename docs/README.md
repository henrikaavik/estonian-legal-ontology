# Estonian Legal Ontology Project

## Project Overview and Purpose
This project provides a comprehensive, machine-readable ontology of Estonian and EU legislation using JSON-LD. It creates a semantic graph of **enacted laws** (from Riigi Teataja), **domestic regulations (määrused)**, **draft legislation** (from EIS), **Supreme Court decisions** (from RIK), **EU legal acts** (from EUR-Lex), and **EU court decisions**, enabling advanced search, cross-referencing, and automated legal analysis.

Canonical headline counts live in the root [README.md](../README.md) and `metadata.jsonld` (`estleg:statistics`). Do not edit those two independently.

**Status: 1,127 enacted laws (1,200 law files) + 22,832 drafts + 3,893 state regulations + 11,845 municipal regulations (opt-in) + 12,104 court decisions + 33,242 EU acts + 22,290 EU court decisions** | **28,624 JSON/JSON-LD files** | ontology **1.0.0** (catalogue updated 2026-09-07)

## Project status

Documentation checked against `main` at `0cb9ac91bc` on **2026-09-07**:

- Tier 0 (#677–#690) and the validator/report work (#702) are merged and
  closed. The remaining Tier 1–3 work is tracked by
  [epic #676](https://github.com/henrikaavik/estonian-legal-ontology/issues/676).
- The measured JSON gate reports **26,961 files / 122 errors / 2 warnings**.
  CURIA and EUR-Lex bucket checks pass; other corpus/SHACL gates still fail.
  Required merge checks (`lint`, `pytest`, `estleg-mcp tests`) passing is not
  full-graph conformance. See [VALIDATION_REPORT.md](VALIDATION_REPORT.md).
- The latest tag remains [v1.0.0](https://github.com/henrikaavik/estonian-legal-ontology/releases/tag/v1.0.0),
  published 2026-08-19. September fixes on `main` are not a new tagged release.
  Metadata refresh dates do not establish that the legal text was refreshed.
- The RT public-API migration (#691), current-date freshness checks (#693),
  reproducible ingest/overlay handling (#697/#704), and release-asset parity
  (#705) remain open. Heuristic coverage is not measured legal accuracy (#698).

## Documentation map

| Need | Document |
|---|---|
| Install, load, and contribute | [Root README](../README.md), [CONTRIBUTING.md](../CONTRIBUTING.md) |
| Hosted service, storage and data flow | [Architecture](ARCHITECTURE.md#hosted-estleg-service) · [Estonian HTML diagrams](eesti-oigusontoloogia-arhitektuur.html) |
| Connect to `https://mcp.estleg.ee/mcp` | [Request a key on estleg.ee](https://estleg.ee/) · [Approval and client setup](../mcp_server/KEYS.md) |
| Load surfaces and producer layout | [ARCHITECTURE.md](ARCHITECTURE.md) |
| Python and SPARQL examples | [API_GUIDE.md](API_GUIDE.md) |
| MCP tools and deployment configuration | [MCP README](../mcp_server/README.md) |
| Classes, properties, and literal shapes | [SCHEMA_REFERENCE.md](SCHEMA_REFERENCE.md) |
| Correcting classifier output so it survives regeneration | [HEURISTIC_OVERRIDES.md](HEURISTIC_OVERRIDES.md) |
| Release procedure and validation evidence | [RELEASE.md](RELEASE.md), [VALIDATION_REPORT.md](VALIDATION_REPORT.md) |
| Rights and personal-data handling | [DATA_RIGHTS.md](DATA_RIGHTS.md), [DATA_PROTECTION.md](DATA_PROTECTION.md) |
| Estonian data statement for lawyers and decision makers | [ANDMED.et.md](ANDMED.et.md) |
| Estonian overview | [Download and open the HTML overview](eesti-oigusontoloogia-ulevaade.html) |
| Refreshing the corpus, rebuilding layers, running gates | [OPERATOR_RUNBOOK.md](OPERATOR_RUNBOOK.md) |
| Governance, security reporting, release notes | [GOVERNANCE.md](../GOVERNANCE.md), [SECURITY.md](../SECURITY.md), [RELEASE_NOTES.md](RELEASE_NOTES.md) |
| Amendment chains and release deltas (#713) | [AMENDMENT_HISTORY.md](AMENDMENT_HISTORY.md) |
| Legal-reasoning benchmark (#727) | [BENCHMARK.md](BENCHMARK.md) |
| How often a heuristic layer is wrong: gold sets, accuracy floors, fitness report (#698) | [eval/README.md](../eval/README.md), [FITNESS_REPORT.md](../eval/FITNESS_REPORT.md) |
| Proposed ADR: Sätla reference-resolution service (#725) | [proposals/2026-10-satla-reference-resolution.md](proposals/2026-10-satla-reference-resolution.md) |
| Proposed ADR: provision-level draft impact and HÕNTE impact areas (#724) | [proposals/2026-10-draft-provision-impact.md](proposals/2026-10-draft-provision-impact.md) |

| DCAT-AP catalogue record (`metadata.jsonld`) | [DCAT_CATALOGUE.md](DCAT_CATALOGUE.md) |
| Estonian overview | [Download and open the HTML overview](eesti-oigusontoloogia-ulevaade.html) |
| Historical review and roadmap rationale | [September review](PUBLIC_SECTOR_REVIEW_2026-09.md) |

Historical reviews, worksheets, and `superpowers/` plans record their original
trees and measurements. They are not current operating instructions or live
issue-status lists.

## Enacted Laws (1,122 total)

The indexed corpus contains laws sourced from [Riigi Teataja](https://www.riigiteataja.ee), including:

### Civil Law (7)
1. Tsiviilseadustiku üldosa seadus (TsÜS) - General Part of Civil Code
2. Võlaõigusseadus (VÕS) - Law of Obligations
3. Asjaõigusseadus (AÕS) - Property Law
4. Perekonnaseadus (PKS) - Family Law
5. Notari seadus (NotS) - Notaries Act
6. Tõestamisseadus (TõS) - Authentication Act
7. Pärimisseadus - Inheritance Law

### Commercial & Economic Law (6)
8. Äriseadustik (ÄS) - Commercial Code
9. Konkurentsiseadus - Competition Act
10. Pankrotiseadus (PankrS) - Bankruptcy Act
11. Saneerimisseadus (SanS) - Reorganisation Act
12. Füüsilise isiku maksejõuetuse seadus (FIMS) - Personal Insolvency Act
13. Maksukorralduse seadus (MKS) - Taxation Act

### Labor & Social Law (3)
14. Töölepinguseadus (TLS) - Employment Contracts Act
15. Ametiühingute seadus (AÜS) - Trade Unions Act
16. Töötervishoiu ja tööohutuse seadus

### Criminal Law (2)
17. Karistusseadustik (KarS) - Penal Code
18. Kriminaalmenetluse seadustik (KrMS) - Code of Criminal Procedure

### + 1,104 more laws
See `krr_outputs/INDEX.json` for the complete list.

## Domestic regulations (määrused)

State and municipal regulations sit under `krr_outputs/regulations/` and take
part in the same `iter_peep_files()` enrichment passes as enacted laws.

| Level | Path | Count |
|-------|------|-------|
| State (`estleg:NationalRegulation`) | `krr_outputs/regulations/riik/` | 3,893 |
| Municipal (`estleg:MunicipalRegulation`) | `krr_outputs/regulations/kov/` | 11,845 |

## Draft Legislation (EIS)

Draft legislation is sourced from [EIS – Eelnõude infosüsteem](https://eelnoud.valitsus.ee), Estonia's official legislative drafting system.

### Coverage

| Phase | Estonian | English | Count |
|-------|----------|---------|-------|
| Public Consultation | Avalik konsultatsioon | Open for public comment | 122 |
| Review | Kooskõlastamine | Inter-ministerial coordination | 13,670 |
| Submission | Esitatud VV-le | Submitted to Government | 9,040 |

### Draft Types

| Type | Estonian | Description |
|------|----------|-------------|
| Bill | Seaduseelnõu | New law proposal |
| AmendmentBill | Seaduse muutmise eelnõu | Proposal to amend existing law |
| GovernmentRegulation | VV määruse eelnõu | Government regulation draft |
| MinisterialRegulation | Ministri määruse eelnõu | Minister's regulation draft |
| GovernmentOrder | Korralduse eelnõu | Government order draft |
| EUPosition | EL seisukoha eelnõu | Estonian position on EU matters |
| DraftIntent | Väljatöötamiskavatsus | Pre-draft intent document |
| ActionPlan | Tegevuskava | Action plan / strategy |

### Integration with Enacted Laws

Drafts link to existing laws via `estleg:affectedLawName`, enabling queries like:
- "Which drafts propose changes to Karistusseadustik?"
- "What new laws are in public consultation?"
- "Which ministry has the most active drafts?"

## Schema

The ontology uses the `estleg` namespace (`https://w3id.org/estleg/`):

### Core Classes
- `estleg:LegalProvision` — Enacted legal provisions (paragraphs, sections)
- `estleg:DomesticRegulation` — Domestic määrus (state or municipal)
- `estleg:TopicCluster` — Thematic groupings of provisions
- `estleg:LegalConcept` — Legal concepts and definitions
- `estleg:DraftLegislation` — Legislative drafts (eelnõud)
- `estleg:LegislativePhase` — Draft processing stages
- `estleg:DraftType` — Draft classification

- `estleg:CourtDecision` — Estonian court decisions (Riigikohus + first/second instance)
- `estleg:CaseType` — Case type classification
- `estleg:DecisionType` — Decision type classification
- `estleg:EULegislation` — EU legal acts (regulations, directives, decisions)
- `estleg:EUDocumentType` — EU document type classification
- `estleg:EUInstitution` — EU institution classification
- `estleg:EUCourtDecision` — EU court decisions (CJEU)
- `estleg:EUCourtDecisionType` — EU court decision type classification
- `estleg:EUCourt` — EU court classification

**Integration & Analysis:**
- `estleg:Sanction` — Penalties and sanctions extracted from law text
- `estleg:Institution` — State institutions with legal competences
- `estleg:NormativeType` — Deontic classification (Obligation, Right, Permission, Prohibition)
- `estleg:Section` — Section structure in KarS special parts
- `estleg:AmendmentEvent` — Amendment events linking provisions to amending acts

See [SCHEMA_REFERENCE.md](SCHEMA_REFERENCE.md) for complete documentation.

## Supreme Court Decisions (Riigikohus)

12,104 decisions from 1993-2026, sourced from [rikos.rik.ee](https://rikos.rik.ee).

<!-- case types: keep in sync with krr_outputs/riigikohus/RIIGIKOHUS_INDEX.json case_type_counts — tests/test_validate_all.py::test_riigikohus_case_type_tables_match_index enforces both this table and the one in README.md -->

| Case Type | Count |
|-----------|-------|
| Civil (Tsiviilasi) | 4,988 |
| Criminal (Kriminaalasi) | 3,686 |
| Administrative (Haldusasi) | 2,434 |
| Constitutional Review | 800 |
| Misdemeanor (Vaarteoasi) | 107 |
| Other | 89 |

## EU Legislation (EUR-Lex)

33,242 EU legal acts available in Estonian, sourced from [EUR-Lex](https://eur-lex.europa.eu) via SPARQL.

| Type | Estonian | Total | In Force |
|------|----------|-------|----------|
| Regulation | EL maarus | 18,784 | 5,095 |
| Directive | EL direktiiv | 3,114 | 939 |
| Decision | EL otsus | 11,344 | 6,097 |

Each act includes CELEX number, Estonian title, document date, in-force status, ELI identifier, and EUR-Lex link.

## EU Court Decisions (CURIA)

22,290 CJEU decisions available in Estonian, sourced from [EUR-Lex](https://eur-lex.europa.eu) via SPARQL.

| Type | Estonian | Count |
|------|----------|-------|
| AG Opinion | Kohtujuristi ettepanek | 9,952 |
| Order | Kohtumaarus | 6,619 |
| Judgment | Kohtuotsus | 5,641 |
| Other | — | 61 |
| Court Opinion | Kohtu arvamus | 17 |

Courts: Court of Justice (17,720), General Court (4,036), Civil Service Tribunal (534).

## How to Use

1. Download JSON-LD files from `krr_outputs/` (enacted), `krr_outputs/regulations/` (määrused), `krr_outputs/eelnoud/` (drafts), `krr_outputs/riigikohus/` (Supreme Court), `krr_outputs/kohtud/` (first/second-instance courts), `krr_outputs/eurlex/` (EU), `krr_outputs/curia/` (EU court)
2. Load into a graph database (GraphDB, Neo4j with RDF plugin, Apache Jena)
3. Parse with RDF/JSON-LD libraries (Python: rdflib, JavaScript: jsonld.js)

## Repository Structure
```
.
├── krr_outputs/            # JSON/JSON-LD corpus (~27k files; see headline)
│   ├── *_peep.json         # Individual enacted law mappings
│   ├── combined_ontology.jsonld  # Combined load surface (Git LFS)
│   ├── INDEX.json          # Enacted law registry
│   ├── eelnoud/            # Draft legislation
│   ├── riigikohus/         # Supreme Court decisions
│   ├── kohtud/             # First/second-instance decisions (#525)
│   ├── eurlex/             # EU legislation
│   ├── curia/              # EU court decisions
│   ├── regulations/        # State (riik/) + municipal (kov/) määrused
│   ├── concepts/           # Legal concept cross-reference graph
│   ├── institutions/       # Institutional competence mappings
│   ├── sanctions/          # Penalty and sanction index
│   ├── amendments/         # Amendment chain data
│   └── provision_versions/ # Point-in-time provision redactions
├── data/                   # Registries (abbreviations, EHAK, migrations)
├── mcp_server/             # estleg-mcp natural-language query layer
├── docs/                   # Documentation
├── shacl/                  # SHACL validation shapes
├── src/estleg/             # Generation, enrichment, and validation implementations
├── estleg_client/          # Read-only Python client
├── scripts/                # Compatibility command-line entry points
├── tests/                  # Unit + corpus invariant tests
├── reviews/                # Law review request files
├── .github/workflows/      # CI pipeline
└── README.md               # Main project readme (canonical counts)
```

## Repository
https://github.com/henrikaavik/estonian-legal-ontology

## Contribution Guidelines
Please submit pull requests with improvements. Follow
[CONTRIBUTING.md](../CONTRIBUTING.md) for required checks and how to report
existing corpus failures. Release validation checks include:
- Valid JSON syntax
- Consistent @context
- No duplicate @id values within files
- Proper estleg: namespace usage

## License

The MIT `LICENSE` covers repository **software** only (`scripts/`,
`mcp_server/`, `tests/`). The legal-text corpus keeps its source rights;
the project's compilation layer is offered as draft CC BY 4.0. See the
top-level `NOTICE` and [DATA_RIGHTS.md](DATA_RIGHTS.md).

## Data Sources

| Source | URL | Data | Format |
|--------|-----|------|--------|
| Riigi Teataja | https://www.riigiteataja.ee | Enacted laws | XML API |
| EIS | https://eelnoud.valitsus.ee | Draft legislation | RSS 2.0 |
| RIK / Riigikohus | https://rikos.rik.ee | Supreme Court decisions | HTML search |
| EUR-Lex | https://eur-lex.europa.eu | EU legislation | SPARQL |
| EUR-Lex / CURIA | https://eur-lex.europa.eu | EU court decisions | SPARQL |

---
*Last updated: 2026-09-04 to match `metadata.jsonld` (`dcterms:modified`) / ontology 1.0.0. Court case-type split from `krr_outputs/riigikohus/RIIGIKOHUS_INDEX.json`.*
