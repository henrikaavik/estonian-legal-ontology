# Andmeallikad ja katvus

[English](ANDMED.en.md) · [Avaleht](../README.md) · [Käsiraamat](README.md)

## 1. Millist andmestikku vaatad?

EstLegi teadmusgraaf ühendab Eesti ja ELi õigusallikad JSON-LD kujul. Ametliku sõnastuse ja kehtivuse kontrollimiseks ava viidatud õigusakt või lahend algallikas.

**Töötava teenuse** puhul küsi [MCP kaudu](et/access.md) `source_status()`. Vaata eraldi `source_index` ja `graph_indexes` kuupäevi. **Allpool toodud arvud käivad GitHubi põhiharu kohta.** Teenuse andmeväljaanne, hoidlakoopia ja sildiga väljalase võivad erineda.

## 2. Katvus

Indeksid on kontrollitud 28.12.2026. Kuupäev näitab indeksi või väljavõtte seisu. Mõne kirje kohta on olemas üksnes pealkiri ja tunnus.

| Andmekogu | Kirjeid | Kuupäev | Katvuse piir |
| --- | ---: | --- | --- |
| Seadused | 1 127 | 2026-10-09 | 1 200 seadusefaili. Ühel seadusel võib olla mitu osa. |
| Riigi määrused | 3 893 | 2026-10-09 | Indeksi järgi kehtis 3 888. |
| Kohaliku omavalitsuse määrused | 11 845 | 2026-10-09 | Indeksi järgi kehtis 11 775. Laaditakse eraldi. |
| Riigikogu otsused | 253 | 2026-06-01 | Pealkirjaindeks ja valik tekste. |
| Presidendi seadlused | 123 | 2026-06-01 | Pealkirjaindeks ja valik tekste. |
| Eelnõud | 22 832 | 2026-03-07 | Menetlusandmed. Sama eelnõu võib läbida mitu etappi. |
| Riigikohtu lahendid | 12 104 | 2026-03-03 | Täistekst on 10 941 lahendil 26.05.2026 seisuga. |
| Alama astme kohtud | 1 | 2026-06-01 | Üks näidis (`estleg:isSampleData`). |
| ELi õigusaktid | 33 242 | 2026-03-03 | Kehtivaks märgitud 12 131. |
| ELi kohtulahendid | 22 290 | 2026-03-03 | Euroopa Kohus, Üldkohus ja Avaliku Teenistuse Kohus. |

[Kataloogis](../metadata.jsonld) on 28 624 JSON- ja JSON-LD faili. [Kontrolliaruandes](VALIDATION_REPORT.md) on 28 572 kontrollitud faili ning **0 viga ja 1 hoiatus**. Koondarv sisaldab ka indekseid, aruandeid ja muid kontrollist välja jäävaid faile.

### Riigikohtu lahendid liigiti

| Liik | Arv |
| --- | ---: |
| Tsiviilasi | 4 988 |
| Kriminaalasi | 3 686 |
| Haldusasi | 2 434 |
| Põhiseaduslikkuse järelevalve | 800 |
| Väärteoasi | 107 |
| Muu | 89 |

<details>
<summary>Indeksite kontrollarvud masinloetaval kujul</summary>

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

## 3. Allikad

| Allikas | Mida tähendab tulemus? |
| --- | --- |
| [Riigi Teataja](https://www.riigiteataja.ee/) | Akti otsing, redaktsiooni XML ja metaandmed. TID tähistab aktirühma, GID redaktsiooni. |
| [EIS](https://eelnoud.valitsus.ee/main) ja Riigikogu | EIS-i konsultatsioon, kooskõlastamine ja valitsusele esitamine ning Riigikogu eelnõude eraldi register. |
| Riigikohus ja RIK | Asja number, kuupäev, kokkuvõte ja olemasolu korral täistekst. |
| [EUR-Lex](https://eur-lex.europa.eu/) ja CURIA | Väljaannete Talituse CELLARi kaudu saadud õigusaktid ja kohtulahendid. Erista CELEX-tunnust täistekstist. |
| Õiguskantsler | Teenuse indeksis on seisukohtade loendi esimese lehe valim. |
| EHAK ja EuroVoc | Omavalitsuste ja nende õigusjärglaste seosed ning teemamõisted. |

## 4. Värskus

`estleg:kehtiv` näitab, mis kuupäeva seisuga tekst koguti. Indeksi koostamise aeg ja kataloogi muutmisaeg `dcterms:modified` võivad sellest erineda.

| Põhiharu kontroll | Lubatud vanus |
| --- | --- |
| Seaduste kontrollvalim | 45 päeva |
| Määrused ja eelnõud | 60 päeva |
| Kohtulahendid ja ELi õigusaktid | 120 päeva |

28.12.2026 ületasid kõik kontrollitud rühmad [lubatud vanuse](../src/estleg/check_rt_staleness.py). Kontrollvalimi seaduste ja määruste seis oli 09.10.2026. Vaata [uuendusprotsessi](et/updates.md) ning kontrolli värsket õigust otse allikast.

## 5. Ametlik tekst ja tuletatud kihid

Pealkiri, `estleg:legalText`, CELEX ja ECLI pärinevad algallikast. Teisendamisel võib säte või tabel puududa. Seosed kohtulahendite ja sätete vahel, EuroVoci teemad, sanktsioonid, pädevus ning ülevõtuviited on osalt masinlikult tuletatud. Kontrolli nende [tähendust ja päritolu](et/model.md).

## 6. Isikuandmed

Riigikohtu ja CURIA lahendid võivad sisaldada nimesid. Riigikohtu indeksi järgi asendati 21 lahendis 27 isikukoodi. Projekti [andmekaitseregistris](DATA_PROTECTION.md) käsitletakse eraldi süüteoandmeid (GDPR-i artikkel 10), nimede töötlemist, õiguslikku alust ja taasidentifitseerimise ohtu. Taasavaldaja võib muutuda iseseisvaks vastutavaks töötlejaks. Vaata [privaatsusjuhendit](et/privacy.md).

## 7. Õigused ja litsents

MIT-litsents hõlmab tarkvara. [Õiguste kirjelduses](DATA_RIGHTS.md) on projekti lisatud kihile pakutud CC BY 4.0. Algtekstidel ja andmebaasidel on eraldi tingimused.

## 8. Viitamine

Kasuta [viitekirjet](../CITATION.cff) ja lisa konkreetse väljavõtte tunnus. Versiooni IRI on <https://w3id.org/estleg/1.0.0>.

## 9. Versioon

Ontoloogia versioon on 1.0.0. [Väljalase v1.0.0](https://github.com/henrikaavik/estonian-legal-ontology/releases/tag/v1.0.0) ilmus 19.08.2026. Hilisemad muudatused on [hoidla ajaloos](et/archive.md).

## 10. Kontakt

Avalikust andmeveast teata [GitHubis](https://github.com/henrikaavik/estonian-legal-ontology/issues). Isikuandmete ja turvaprobleemide puhul kasuta [privaatset teavitusviisi](../SECURITY.md).

---

Edasi → [Arhitektuur ja andmete asukohad](et/architecture.md)
