# Sources and coverage

[Eesti keeles](ANDMED.et.md) · [Home](../README.en.md) · [Handbook](README.en.md)

## 1. Which dataset are you using?

EstLeg connects Estonian and EU legal sources in a JSON-LD knowledge graph. Check the linked act or decision at the original source for official wording and validity.

For the **running service**, call `source_status()` [over MCP](en/access.md). Compare dates in `source_index` and `graph_indexes`. Administrators can also see checks and trial changes on the [data overview](https://admin.estleg.ee/#data).

## 2. Coverage

The server indexes laws, national and municipal regulations, resolutions, parliamentary and EIS proceedings, Chancellor of Justice opinions, Supreme Court decisions, EUR-Lex and CURIA documents. Some records contain only an identifier and title. Lower court coverage is a sample. Verify each revision at its original source.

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

| Server check | Maximum age |
| --- | --- |
| Monitored laws | 45 days |
| Regulations and drafts | 60 days |
| Court decisions and EU acts | 120 days |

The server checks [age limits](../src/estleg/check_rt_staleness.py) against the current date. See the [update process](en/updates.md) and check the original source for changes.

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
