# Õigusgraaf ja seoste tõlgendamine

[English](../en/model.md) · [Avaleht](../../README.md) · [Käsiraamat](../README.md)

## Kuidas lugeda sätte tunnust?

Nimeruum on `https://w3id.org/estleg/`. Eesliide `estleg:` lühendab seda päringutes. Näiteks `estleg:PKS_Par_101` tähistab perekonnaseaduse § 101. Konkreetse kuupäeva teksti saamiseks tuleb valida redaktsioon.

```mermaid
flowchart LR
    L["Seadus · PKS"] --> P["Säte · PKS_Par_101"]
    P --> V["Redaktsioon ja ajavahemik"]
    V --> R["Riigi Teataja"]
    J["Kohtulahend"] -->|"viitab"| P
    D["Eelnõu"] -->|"kavandab muudatust"| L
```

`@id` tuvastab graafi sõlme, `@type` annab liigi ja `rdfs:label` loetava nime. Algallika tunnus võib olla eraldi omadusel või seotud `owl:sameAs` abil. Kasuta allikaviiteks `dcterms:source` või tööriista tagastatud ametlikku URL-i. Talleta ka `owl:versionIRI` ja väljavõtte tunnus.

## Milliseid seoseid saab kontrollida?

| Küsimus | Mida graafist vaadata |
| --- | --- |
| Mis muutus? | `provision_versions/` sisaldab redaktsioone. `amendments/` kirjeldab muudatusi. Kontrolli, kas muutus puudutas just otsitud sätet. |
| Kas eelnõust sai seadus? | `estleg:hasProcessStep` seob menetlusetapid. `estleg:legislativePhase` lähtub viimasest vaatlusest. Kontrolli vastuvõtmist ja jõustumist ametlikust allikast. |
| Mida kohus käsitles? | Erista viidet seadusele (`estleg:referencedLaw`) seosest kindla sättega. Kohtuasja number võib katta mitu dokumenti. |
| Kuidas on direktiiv üle võetud? | `estleg:transposedBy` viitab ülevõtumeetmele. Naaberriikide võrdlusseosed ei tõenda Eesti artiklipõhist vastavust. |
| Kellele norm kohaldub? | `estleg:normativeType`, `estleg:dutyHolder` ja `estleg:competentAuthority` on tuletatud tunnused. Loe ka sätte teksti ja erandeid. |

## Puuduvad või parandatud andmed

- `estleg:isStubNode` tähistab viite jaoks loodud minimaalset sõlme. Täisteksti otsi vastavast alamkogust.
- `estleg:noTranspositionEdgeInCorpus` ja `estleg:competentAuthorityNotExtracted` märgivad puuduvaid seoseid. Õiguslik järeldus vajab eraldi kontrolli.
- `estleg:assertionConfidence` näitab klassifikaatori hinnangut. Kontrollitud paranduse päritolu näitab `prov:wasAttributedTo`. Paranduse säilitamiseks kasuta [paranduste registri juhendit](../HEURISTIC_OVERRIDES.md).

### Tehnilised lisad inglise keeles

[Andmeskeem](../SCHEMA_REFERENCE.md) · [Püsivus](../STABILITY.md) · [Redaktsioonid](../AMENDMENT_HISTORY.md) · [Eelnõud](../DRAFT_LIFECYCLE.md) · [Ülevõtmine](../TRANSPOSITION.md) · [EuroVoc](../EUROVOC_OVERLAY.md) · [DCAT](../DCAT_CATALOGUE.md)

---

Edasi → [Kohalik kasutamine, Python ja SPARQL](local.md)
