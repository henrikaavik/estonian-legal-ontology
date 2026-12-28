# Andmeuuendus ja kvaliteedikontroll

[English](../en/updates.md) · [Avaleht](../../README.md) · [Käsiraamat](../README.md)

## Kuidas hinnata vastuse värskust?

1. Käivita `source_status()` ja vali otsitav allikas. Kontrolli kuupäeva `inventory.as_of`, katvust ja võimalikke puudusi.
2. Vaata graafi indeksit ning vastuse välja `snapshot`. Võrdle redaktsiooni algus- ja lõppkuupäeva otsitava päevaga.
3. Kui päringu päev on kontrollitud ajavahemikust hilisem, ava ametlik allikas. Kui `available=false`, puudub vastav indeks. Tühi tulemus ei tõenda kehtetuks tunnistamist.

## Mida uuendaja teeb?

[Prooviuuendaja](https://github.com/henrikaavik/estonian-legal-ontology/blob/estleg/code-only-20261228/docs/UPDATER_TRIAL.md) teeb esimese kontrolli käivitamisel ja järgmised iga päev kell **04.15 Eesti aja järgi** (`Europe/Tallinn`). Katkestuse järel teeb ta vahele jäänud kontrolli. Riigikohtu ja ELi loendid on seitsmepäevase tsükliga. Tõrke järel proovitakse neid järgmisel käigul uuesti.

| Allikas | Kontroll ja piirang |
| --- | --- |
| Riigi Teataja | Muutmata sätteid kasutatakse uuesti ainult samade tunnuste ja kontrollitud XML-räsi korral. Uus redaktsioon vajab kehtivat XML-i. |
| EIS | Vajalik on sama päeva lubatud täisväljavõte kolmest menetlusetapist. Puudumisel on olek `awaiting_authorized_export`. Uuendaja säilitab eelmise seisu. RSS-i lühiloendist ei piisa. |
| Õiguskantsler | Kontrollitakse loendi esimest lehte, kuni 20 kirjet. Lehelt kadumine ei tõenda kustutamist. |
| CURIA | CELLARi kaks loendit lähtuvad dokumendi klassist ja liigist. Kontrollitakse eestikeelset pealkirja. Kui varasema kirje kadumist ei saa kinnitada, säilib eelmine loend. Vaata `curia-missing.json`. |

## Kuidas aruannet lugeda?

- `attempt.json` näitab viimast katset. `latest.json` osutab viimasele lõpetatud kontrollile. Ebaõnnestunud katse järel võivad need kirjeldada eri käike.
- `partial` nõuab ülevaatust ka siis, kui protsessi tervisekontroll õnnestus. `fallback` tähendab, et selle allika eelmine seis säilis.
- Vaata `report.json`, `changes.json` ja `graph-diff.json` koos. Võrdlus kasutab Fuseki laadimisfaile. Töötavat SPARQL-teenust kontrolli sisevõrgust eraldi.

## Põhiharu andmeväljaande koostamine

Kohaliku koopia koostamine ja teenuse prooviuuendus on eraldi tööd. Näed sõltuvuste järgi järjestatud 36 sammu käsuga `python3 scripts/run_all_integration.py --dry-run`. [Sammude tabelis](../RELEASE.md#steps-dependencies-and-outputs) on iga sammu sisendid ja väljundid.

| Sammud | Tulemus |
| --- | --- |
| 1–5 | Sätete redaktsioonid, õiguskantsleri seisukohad, EIS-i ja Riigikogu menetlused. Ilma liputa `--with-ingest` kasutatakse olemasolevaid sisendeid. |
| 6–32 | KOV väljaandjad, ristviited, ülevõtt, liigitus, muudatused ja sarnasusseosed. |
| 33 | Koondgraaf `combined_ontology.jsonld` ja register `INDEX.json`. |
| 34–36 | Analüüsikiht, muudatuste loend, jaotusfailid ja kontrollsummad. |

## Enne avaldamist

Kontrolli lähtefailide päritolu ja kuupäevi, loo ühest sisendist JSON-LD, SQLite ja N-Quads ning ehita eraldi TDB2. Kontrolli failide vastavust, SHACL-i piiranguid ja samu näidispäringuid mõlema teenuse proovikoopias. Üksiku SQLite’i faili vahetamine tekitaks versioonierinevuse.

Põhiharu ajalist seisu kontrollib `python3 scripts/check_rt_staleness.py`. [Indeksite kuupäevad](../ANDMED.et.md), JSON-i terviklus, SHACL ja töötava teenuse valmisolek vajavad eraldi hinnangut.

---

Edasi → [Õigusgraaf ja seoste tõlgendamine](model.md)
