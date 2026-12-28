# Reading the legal graph

[Eesti keeles](../et/model.md) · [Home](../../README.en.md) · [Handbook](../README.en.md)

## Reading a provision identifier

The namespace is `https://w3id.org/estleg/`. Queries abbreviate it as `estleg:`. For instance, `estleg:PKS_Par_101` denotes section 101 of the Family Law Act. Select a version to obtain its text on a particular date.

```mermaid
flowchart LR
    L["Law · PKS"] --> P["Section · PKS_Par_101"]
    P --> V["Version and validity interval"]
    V --> R["Riigi Teataja"]
    J["Court decision"] -->|"cites"| P
    D["Draft"] -->|"proposes a change"| L
```

`@id` identifies a graph node, `@type` gives its class and `rdfs:label` its readable name. Source identifiers may appear on separate properties or through `owl:sameAs`. Cite `dcterms:source` or the official URL returned by a tool. Retain the `owl:versionIRI` and snapshot identifier too.

## Which links can you verify?

| Question | What to inspect |
| --- | --- |
| What changed? | `provision_versions/` stores versions. `amendments/` describes amendments. Check whether the change affected the section at issue. |
| Was a draft enacted? | `estleg:hasProcessStep` links process steps. `estleg:legislativePhase` uses the last observation. Verify adoption and entry into force at the official source. |
| What did a court consider? | Distinguish an act reference (`estleg:referencedLaw`) from a section link. A case number can cover several documents. |
| How is a directive implemented? | `estleg:transposedBy` points to a measure. Harmonisation is comparative evidence from neighboring countries, not Estonian article-level compliance. |
| Who is affected? | `estleg:normativeType`, `estleg:dutyHolder` and `estleg:competentAuthority` are derived. Read the text and exceptions. |

## Missing or corrected data

- `estleg:isStubNode` marks a minimal reference node. Look in the relevant collection for the full text.
- `estleg:noTranspositionEdgeInCorpus` and `estleg:competentAuthorityNotExtracted` flag missing links. Assess their legal significance separately.
- `estleg:assertionConfidence` reflects a classifier's assessment. `prov:wasAttributedTo` identifies a reviewed correction. Follow the [override registry guide](../HEURISTIC_OVERRIDES.md) for persistent corrections.

### Technical references

[Schema](../SCHEMA_REFERENCE.md) · [Stability](../STABILITY.md) · [Versions](../AMENDMENT_HISTORY.md) · [Drafts](../DRAFT_LIFECYCLE.md) · [Transposition](../TRANSPOSITION.md) · [EuroVoc](../EUROVOC_OVERLAY.md) · [DCAT](../DCAT_CATALOGUE.md)

---

Next → [Local setup, Python and SPARQL](local.md)
