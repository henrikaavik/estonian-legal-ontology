# MCP tools and worked examples

[Eesti keeles](../et/tools.md) · [Home](../../README.en.md) · [Handbook](../README.en.md)

## Which version applied?

Ask a [connected client](access.md) to find section 101 of the Family Law Act as it stood on 1 June 2022 and show its source. These examples show MCP tool calls. The client sends their parameters to the server.

```text
source_status()
search_source_records("laws", "PKS")
get_provision("PKS", "101", as_of="2022-06-01")
provision_history("PKS", "101")
```

Check the title, validity interval and linked consolidated text. The `snapshot` field identifies the graph version. `inventory.as_of` dates the source observation. Check `rt_coverage` for missing XML or excluded sections. If `truncated` is true, use `full_text=True` where supported or narrow the search.

MCP links the official Riigi Teataja abbreviation to a stable act ID. Exact spellings with diacritics take precedence. For ambiguous matches, use the `name` returned by `search_laws`. When `get_provision` returns `source_as_of`, the fields `valid_from` and `valid_to` describe the act’s edition. On historical rows, they describe the wording of the section. Without an observation date, the result includes `validity_warning` and an open-ended history row has `currently_in_force` set to `null`.

## How do the source and graph compare?

```text
search_source_records("laws", "TuMS")
get_rt_provision("161969", "6", full_text=True)
get_provision("TuMS", "6")
```

Take the intended act's `identifier` (TID) from the first result. Here it is `161969`. The `global_id` identifies a specific version. Inspect `found`, `text_status`, `rt_url` and, when available, `source_comparison`. A section may remain unchanged across different versions of the act. Consult the original for missing text, annexes and tables.

## The hosted service's 27 tools

The first three use the separate source index. All 27 tools share one source tree. Choose `language="et"` (default) or `language="en"` for the response. Legal quotations retain their original wording. Read the connected server's `tools/list` for the exact parameter schema.

| Tool | Purpose |
| --- | --- |
| `source_status()` | Source age, coverage and graph index dates |
| `search_source_records(source, query, limit=10)` | Search by identifier, title or abbreviation |
| `get_rt_provision(tid, paragraph, full_text=False)` | Section indexed from a Riigi Teataja XML snapshot |
| `search_laws(query, limit=10)` | Find a law by title or abbreviation |
| `get_law(law, as_of=None)` | Overview, status and EuroVoc subjects |
| `get_provision(law, paragraph, as_of=None, full_text=False)` | Section text at a selected date |
| `provision_history(law, paragraph, full_text=False)` | Recorded versions of a section |
| `who_references(law, paragraph=None, limit=50, offset=0)` | Incoming references |
| `references_of(law, paragraph=None)` | Outgoing references |
| `drafts_affecting_law(law, limit=20)` | Drafts affecting a law |
| `court_decisions_for_law(law, limit=20)` | Supreme Court decisions linked to a law |
| `sanctions_for_law(law, limit=50)` | Extracted sanctions |
| `competent_authority_for_law(law)` | Links to competent authorities |
| `transposition(query)` | Links between an EU directive and Estonian laws in either direction |
| `eu_case_law_for_directive(celex, limit=20, evidence="all", decision_type="all", offset=0)` | EU decisions citing a directive |
| `define_term(term, limit=10, law=None, full_text=False)` | Look up a legal concept |
| `laws_for_subject(subject, limit=20)` | Find laws by EuroVoc subject |
| `amendment_history(law, limit=50)` | Recorded amendments to a law |
| `harmonisation_for_directive(celex, limit=20)` | Compare measures implementing the same directive across countries |
| `layers_available()` | Layers available to MCP and those excluded |
| `regulations_for_law(law, limit=50)` | Regulations linked to a law |
| `get_regulation(name)` | Issuer, legal basis and status of a regulation |
| `regulations_by_issuer(institution, limit=50)` | Regulations issued by a body |
| `what_changed(act_or_provision, since, until=None, limit=100)` | Changes to an act or section within a date range |
| `transposition_gaps(directive=None, limit=50)` | Directives without a recorded transposition link |
| `kov_regulations_citing(law_or_provision, paragraph=None, limit=50)` | Municipal regulations citing a law or section |
| `explain_provision(iri, full_text=False)` | Text, history and related references by provision IRI |

`search_source_records` accepts `laws`, `riik`, `kov`, `resolutions`, `riigikohus`, `riigikogu`, `eis`, `eurlex`, `curia` and `oiguskantsler`. Request 1–50 results. Only the first three provide TIDs for `get_rt_provision`. Source index calls read stored observations.

Empty results can reflect incomplete coverage. Check `layers_available()` and the [source limitations](updates.md) before drawing conclusions.

---

Next → [Sources and coverage](../ANDMED.en.md)
