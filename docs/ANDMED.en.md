# Sources and coverage

[Eesti keeles](ANDMED.et.md) · [Home](../README.en.md) · [Handbook](README.en.md)

## 1. Which dataset are you using?

EstLeg connects Estonian and EU legal sources in a JSON-LD knowledge graph. Check the linked act or decision at the original source for official wording and validity.

**For the hosted service**, call `source_status()` [through MCP](en/access.md). Compare the `source_index` and `graph_indexes` dates separately. **The counts below refer to the default GitHub branch.** The active dataset, repository copy and tagged release can differ.

## 2. Coverage

Indexes checked on 2026-12-28. Dates identify the index or snapshot. Some records supply just a title and an identifier.

| Collection | Records | Date | Coverage |
| --- | ---: | --- | --- |
| Laws | 1,127 | 2026-10-09 | 1,200 law files. A law can span multiple parts. |
| National regulations | 3,893 | 2026-10-09 | 3,888 active in the index. |
| Municipal regulations | 11,845 | 2026-10-09 | 11,775 active in the index. Loaded separately. |
| Parliamentary resolutions | 253 | 2026-06-01 | Title index with selected texts. |
| Presidential decrees | 123 | 2026-06-01 | Title index with selected texts. |
| Drafts | 22,832 | 2026-03-07 | Procedure records. A draft can pass through several stages. |
| Supreme Court decisions | 12,104 | 2026-03-03 | Full text available for 10,941 decisions as of 2026-05-26. |
| Lower courts | 1 | 2026-06-01 | One sample (`estleg:isSampleData`). |
| EU acts | 33,242 | 2026-03-03 | 12,131 marked in force. |
| EU decisions | 22,290 | 2026-03-03 | Court of Justice, General Court and Civil Service Tribunal. |

The [catalogue](../metadata.jsonld) lists 28,624 JSON and JSON-LD files. The [validation report](VALIDATION_REPORT.md) covers 28,572 files with **0 errors / 1 warning**. The total includes indexes, reports and other files excluded from validation.

### Supreme Court decisions by case type

| Case type | Count |
| --- | ---: |
| Civil | 4,988 |
| Criminal | 3,686 |
| Administrative | 2,434 |
| Constitutional Review | 800 |
| Misdemeanor | 107 |
| Other | 89 |

<details>
<summary>Machine-readable index checks</summary>

<!-- estleg:andmed-counts -->
```json
{
  "measuredOn": "2026-10-09",
  "ontologyVersion": "1.0.0",
  "versionIRI": "https://w3id.org/estleg/1.0.0",
  "snapshotDate": "2026-10-09",
  "lawFileCount": 1200,
  "corpora": [
    {"key": "laws", "index": "krr_outputs/INDEX.json", "countField": "total_laws", "count": 1127, "stampField": "generated", "stamp": "2026-10-09"},
    {"key": "regulations-riik", "index": "krr_outputs/regulations/riik/REGULATIONS_RIIK_INDEX.json", "countField": "totalRegulations", "count": 3893, "stampField": "kehtiv", "stamp": "2026-10-09"},
    {"key": "regulations-kov", "index": "krr_outputs/regulations/kov/REGULATIONS_KOV_INDEX.json", "countField": "totalRegulations", "count": 11845, "stampField": "kehtiv", "stamp": "2026-10-09"},
    {"key": "resolutions-otsus", "index": "krr_outputs/resolutions/RESOLUTIONS_INDEX.json", "countField": "kinds.otsus.rt_total", "count": 253, "stampField": "generated", "stamp": "2026-06-01"},
    {"key": "resolutions-seadlus", "index": "krr_outputs/resolutions/RESOLUTIONS_INDEX.json", "countField": "kinds.seadlus.rt_total", "count": 123, "stampField": "generated", "stamp": "2026-06-01"},
    {"key": "eelnoud", "index": "krr_outputs/eelnoud/EELNOUD_INDEX.json", "countField": "total_drafts", "count": 22832, "stampField": "generated", "stamp": "2026-03-07"},
    {"key": "riigikohus", "index": "krr_outputs/riigikohus/RIIGIKOHUS_INDEX.json", "countField": "total_decisions", "count": 12104, "stampField": "generated", "stamp": "2026-03-03"},
    {"key": "riigikohus-full-text", "index": "krr_outputs/riigikohus/RIIGIKOHUS_INDEX.json", "countField": "full_text.decisions_with_full_text", "count": 10941, "stampField": "full_text.generated", "stamp": "2026-05-26"},
    {"key": "kohtud-sample", "index": "krr_outputs/kohtud/KOHTUD_INDEX.json", "countField": "ingested", "count": 1, "stampField": "generated", "stamp": "2026-06-01"},
    {"key": "eurlex", "index": "krr_outputs/eurlex/EURLEX_INDEX.json", "countField": "total_acts", "count": 33242, "stampField": "generated", "stamp": "2026-03-03"},
    {"key": "eurlex-in-force", "index": "krr_outputs/eurlex/EURLEX_INDEX.json", "countField": "lens.in_force", "count": 12131, "stampField": "generated", "stamp": "2026-03-03"},
    {"key": "curia", "index": "krr_outputs/curia/CURIA_INDEX.json", "countField": "total_decisions", "count": 22290, "stampField": "generated", "stamp": "2026-03-03"}
  ]
}
```

</details>

## 3. Sources

| Source | Interpreting a result |
| --- | --- |
| [Riigi Teataja](https://www.riigiteataja.ee/) | Act search, version XML and metadata. TID identifies the act group and GID the version. |
| [EIS](https://eelnoud.valitsus.ee/main) and Parliament | Public consultation, review and submission to government in EIS, plus a separate parliamentary inventory. |
| Supreme Court and RIK | Case number, date, summary and full text where available. |
| [EUR-Lex](https://eur-lex.europa.eu/) and CURIA | Legislation and case law via the Publications Office's CELLAR. A CELEX identifier alone does not provide full text. |
| Chancellor of Justice | The service indexes a first-page sample of the published opinions. |
| EHAK and EuroVoc | Municipal identities and successors, plus subject concepts. |

## 4. Freshness

`estleg:kehtiv` records the reference date for the text. Index build time and the catalogue's `dcterms:modified` can differ from it.

| Default branch check | Maximum age |
| --- | --- |
| Monitored laws | 45 days |
| Regulations and drafts | 60 days |
| Court decisions and EU acts | 120 days |

On 2026-12-28 all monitored groups exceeded the [age limits](../src/estleg/check_rt_staleness.py). The sampled laws and regulations were dated 2026-10-09. See the [update process](en/updates.md) and check current law at the original source.

## 5. Source text and derived layers

Titles, `estleg:legalText`, CELEX and ECLI come from source records. Conversion may omit a section or table. Links to cases, EuroVoc subjects, sanctions, competence and transposition links can be inferred. Check their [meaning and provenance](en/model.md).

## 6. Personal data

Supreme Court and CURIA decisions can include names. The Supreme Court index records 27 masked identifiers in 21 decisions. The project's [processing record](DATA_PROTECTION.md) discusses offence data (GDPR Article 10), names, lawful basis and reidentification risk. Republication may make you an independent controller. Read the [privacy guide](en/privacy.md).

## 7. Rights and licensing

The MIT license covers software. The [rights statement](DATA_RIGHTS.md) proposes CC BY 4.0 for the project's contributions. Source texts and databases have separate terms.

## 8. Citation

Use the [citation record](../CITATION.cff) and include the snapshot identifier. The version IRI is <https://w3id.org/estleg/1.0.0>.

## 9. Version

The ontology version is 1.0.0. [Release v1.0.0](https://github.com/henrikaavik/estonian-legal-ontology/releases/tag/v1.0.0) was published on 2026-08-19. See the [project history](en/archive.md) for later changes.

## 10. Contact

Report public data errors in [GitHub Issues](https://github.com/henrikaavik/estonian-legal-ontology/issues). For personal data or security issues follow the [private reporting process](../SECURITY.md).

---

Next → [Architecture and storage](en/architecture.md)
