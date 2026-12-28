# Andmeallikad ja katvus

[English](ANDMED.en.md) · [Avaleht](../README.md) · [Käsiraamat](README.md)

## 1. Millist andmestikku vaatad?

EstLegi teadmusgraaf ühendab Eesti ja ELi õigusallikad JSON-LD kujul. Ametliku sõnastuse ja kehtivuse kontrollimiseks ava viidatud õigusakt või lahend algallikas.

**Töötava teenuse** puhul küsi [MCP kaudu](et/access.md) `source_status()`. Võrdle `source_index` ja `graph_indexes` kuupäevi. Administraator näeb [andmeseisu](https://admin.estleg.ee/#data) lehel ka iga kontrolli tulemust ja viimaste katsete muutusi.

## 2. Katvus

Serveri allikaindeks katab seadusi, riigi ja kohalikke määrusi, otsuseid, Riigikogu ja EIS-i menetlusi, õiguskantsleri arvamusi, Riigikohtu lahendeid, EUR-Lexi ning CURIA dokumente. Indeksikirje võib sisaldada üksnes tunnust ja pealkirja. Alamastme kohtute andmed on näidis. Õigusakti redaktsiooni kontrolli algallikast.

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

| Serveri kontroll | Lubatud vanus |
| --- | --- |
| Seaduste kontrollvalim | 45 päeva |
| Määrused ja eelnõud | 60 päeva |
| Kohtulahendid ja ELi õigusaktid | 120 päeva |

Serveri [vanusepiiride kontroll](../src/estleg/check_rt_staleness.py) kasutab jooksva päeva kuupäeva. Vaata [uuendusprotsessi](et/updates.md) ja kontrolli ajakohasust ka algallikast.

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
