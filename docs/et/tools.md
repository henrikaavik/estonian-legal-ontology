# MCP tööriistad ja näidispäringud

[English](../en/tools.md) · [Avaleht](../../README.md) · [Käsiraamat](../README.md)

## Milline redaktsioon kehtis?

Palu [ühendatud kliendil](access.md) kontrollida perekonnaseaduse § 101 teksti 1. juunil 2022 ja näidata allikaviidet. Allpool on MCP tööriistakutsed lugemiseks. Klient saadab parameetrid serverile.

```text
source_status()
search_source_records("laws", "PKS")
get_provision("PKS", "101", as_of="2022-06-01")
provision_history("PKS", "101")
```

Kontrolli pealkirja, kehtivusvahemikku ja viidatud tervikteksti. Välja `snapshot` järgi saad tuvastada graafi versiooni. `inventory.as_of` kirjeldab allika vaatlemise aega. `rt_coverage` näitab, milline XML või säte jäi välja. Kui `truncated` on tõene, küsi toetatud tööriistas `full_text=True` või täpsusta otsingut.

MCP seob Riigi Teataja ametliku lühendi akti püsitunnusega. Esmalt otsitakse täpset vastet koos täpitähtedega. Mitme vaste korral kasuta tööriista `search_laws` tagastatud välja `name`. Vastuses `get_provision` tähistab `source_as_of` allika vaatluspäeva. Sel juhul käivad `valid_from` ja `valid_to` õigusakti redaktsiooni kohta. Ajalookirjel kirjeldavad need sätte sõnastuse perioodi. Kui vaatluskuupäev puudub, annab `validity_warning` sellest teada ning avatud lõpuga ajalookirje `currently_in_force` on `null`.

## Kuidas võrrelda allikat ja graafi?

```text
search_source_records("laws", "TuMS")
get_rt_provision("161969", "6", full_text=True)
get_provision("TuMS", "6")
```

Võta esimesest vastusest õige akti `identifier` (TID). Näites on see `161969`. `global_id` tähistab konkreetset redaktsiooni. Vaata välju `found`, `text_status`, `rt_url` ja võimaluse korral `source_comparison`. Eri redaktsioonides võib sama paragrahv olla muutmata. Puuduva teksti, lisa või tabeli korral ava algallikas.

## Avaliku teenuse 27 tööriista

Esimesed kolm kasutavad eraldi allikaindeksit. Kõik 27 tööriista on samas lähtekoodis. Keele valimiseks kasuta parameetrit `language="et"` (vaikimisi) või `language="en"`. Algteksti keel jääb samaks. Täpse parameetriskeemi annab ühendatud serveri `tools/list`.

| Tööriist | Milleks seda kasutada |
| --- | --- |
| `source_status()` | Allikate vanus, katvus ja graafiindeksite kuupäevad |
| `search_source_records(source, query, limit=10)` | Kirje otsing tunnuse, pealkirja või lühendi järgi |
| `get_rt_provision(tid, paragraph, full_text=False)` | Riigi Teataja XML-ist indekseeritud paragrahv |
| `search_laws(query, limit=10)` | Seaduse otsing pealkirja või lühendi järgi |
| `get_law(law, as_of=None)` | Seaduse ülevaade, olek ja EuroVoci teemad |
| `get_provision(law, paragraph, as_of=None, full_text=False)` | Paragrahv ja selle redaktsioon valitud kuupäeval |
| `provision_history(law, paragraph, full_text=False)` | Paragrahvi teadaolevad redaktsioonid |
| `who_references(law, paragraph=None, limit=50, offset=0)` | Sissetulevad viited |
| `references_of(law, paragraph=None)` | Väljuvad viited |
| `drafts_affecting_law(law, limit=20)` | Seadust puudutavad eelnõud |
| `court_decisions_for_law(law, limit=20)` | Seadusega seotud Riigikohtu lahendid |
| `sanctions_for_law(law, limit=50)` | Tuvastatud sanktsioonid |
| `competent_authority_for_law(law)` | Pädevate asutuste seosed |
| `transposition(query)` | ELi direktiivi ja Eesti seaduse ülevõtuseosed mõlemas suunas |
| `eu_case_law_for_directive(celex, limit=20, evidence="all", decision_type="all", offset=0)` | Direktiivile viitavad ELi kohtulahendid |
| `define_term(term, limit=10, law=None, full_text=False)` | Mõiste otsing |
| `laws_for_subject(subject, limit=20)` | Seadused EuroVoci teema järgi |
| `amendment_history(law, limit=50)` | Seaduse muudatused |
| `harmonisation_for_directive(celex, limit=20)` | Sama direktiivi rakendamise võrdlus riikide vahel |
| `layers_available()` | MCP-le kättesaadavad ja välja jäetud andmekihid |
| `regulations_for_law(law, limit=50)` | Seadusega seotud määrused |
| `get_regulation(name)` | Määruse väljaandja, alus ja olek |
| `regulations_by_issuer(institution, limit=50)` | Ühe asutuse määrused |
| `what_changed(act_or_provision, since, until=None, limit=100)` | Sätte või akti muudatused ajavahemikus |
| `transposition_gaps(directive=None, limit=50)` | Direktiivid, mille ülevõtuseos graafis puudub |
| `kov_regulations_citing(law_or_provision, paragraph=None, limit=50)` | Seadusele või sättele viitavad kohaliku omavalitsuse määrused |
| `explain_provision(iri, full_text=False)` | Sätte tekst, ajalugu ja seotud viited IRI järgi |

`search_source_records` kasutab allikatunnuseid `laws`, `riik`, `kov`, `resolutions`, `riigikohus`, `riigikogu`, `eis`, `eurlex`, `curia` ja `oiguskantsler`. Vali 1–50 tulemust. Ainult kolm esimest annavad `get_rt_provision` jaoks sobiva TID. Allikaindeksi päring loeb salvestatud seisu.

Tühi vastus võib tähendada puudulikku katvust. Enne järelduste tegemist vaata `layers_available()` ja [allikate piiranguid](updates.md).

---

Edasi → [Andmeallikad ja katvus](../ANDMED.et.md)
