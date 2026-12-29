# Andmeuuendus ja kvaliteedikontroll

[English](../en/updates.md) · [Avaleht](../../README.md) · [Käsiraamat](../README.md)

## Kuidas hinnata vastuse värskust?

1. Käivita `source_status()` ja vali otsitav allikas. Kontrolli kuupäeva `inventory.as_of`, katvust ja võimalikke puudusi.
2. Vaata graafi indeksit ning vastuse välja `snapshot`. Võrdle redaktsiooni algus- ja lõppkuupäeva otsitava päevaga.
3. Kui päringu päev on kontrollitud ajavahemikust hilisem, ava ametlik allikas. Kui `available=false`, puudub vastav indeks. Tühi tulemus ei tõenda kehtetuks tunnistamist.

## Mida uuendaja teeb?

[Prooviuuendaja](../UPDATER_TRIAL.md) teeb esimese kontrolli käivitamisel ja järgmised iga päev kell **04.15 Eesti aja järgi** (`Europe/Tallinn`). Katkestuse järel teeb ta vahele jäänud kontrolli. Riigikohtu ja ELi loendid on seitsmepäevase tsükliga. Tõrke järel proovitakse neid järgmisel käigul uuesti.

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

## Mille põhjal kontroll otsustab?

- Andmestiku regressioonitestid peavad lõppema vahelejätmisteta. Mõlemad omavalitsuste sarnasusindeksid koostatakse kontrollifailide hulka samast väljaandest. Kui mõne valdkonna täpsuse hindamiseks on kinnitatud liiga vähe näiteid, näitab haldusvaade kinnitatud näidete arvu ja nõutavat miinimumi. Üldine kontrollitulemus ei kinnita sellise valdkonna täpsust.
- Seaduse allikakontrollis peab väljaande kuupäev kattuma Riigi Teataja allikaregistri kuupäevaga. Kui tervikteksti tunnus, redaktsiooni tunnus, lähteaadress ja XML-i kontrollsumma kattuvad, mõõdab server viimase kontrolli vanust. Varasem `estleg:kehtiv` säilib. Server võrdleb kolme näidisseaduse kõiki paragrahve Riigi Teataja XML-iga. Teksti, numbri, pealkirja või oleku erinevus peatab kontrolli. Kui paragrahvid kattuvad, aga XML-faili kontrollsumma erineb, kuvatakse haldusvaates hoiatus. Enne avaldamist kontrolli ka algfaili muutusi.
- Alamastme kohtute muutumatut testnäidist kontrollitakse täpse taasloomisega. See ei näita päris kohtulahendite katvust. Muu kohtute väljavõtte puhul kehtib 120 päeva piir. Tegelike andmete salvestamine eeldab dokumenteeritud nõusolekut.
- Riigikohtu püsitunnust ei anta teisele dokumendile. Kui varasem dokument puudub, peab aasta ametlik tunnuste loend kattuma serveri omaga. Tõend seotakse konkreetse väljaandega.
- Registrid, failide arvuga kataloog ning testide võrdlusfailid asuvad serveris. Juba avaldatud väljaandele saab lisada kontrollitud kataloogi, mille erinevused piirduvad kahe faililoenduriga. Haldusvaade näitab vana ja parandatud arvu. Järgmise väljaande kataloog peab olema õige enne kontrollsummade arvutamist.

## Serveri andmeväljaande koostamine

Kohaliku koopia koostamine ja teenuse prooviuuendus on eraldi tööd. Näed sõltuvuste järgi järjestatud 36 sammu käsuga `python3 scripts/run_all_integration.py --dry-run`. [Sammude tabelis](../RELEASE.md#steps-dependencies-and-outputs) on iga sammu sisendid ja väljundid.

| Sammud | Tulemus |
| --- | --- |
| 1–5 | Sätete redaktsioonid, õiguskantsleri seisukohad, EIS-i ja Riigikogu menetlused. Ilma liputa `--with-ingest` kasutatakse olemasolevaid sisendeid. |
| 6–32 | KOV väljaandjad, ristviited, ülevõtt, liigitus, muudatused ja sarnasusseosed. |
| 33 | Koondgraaf `combined_ontology.jsonld` ja register `INDEX.json`. |
| 34–36 | Analüüsikiht, muudatuste loend, jaotusfailid ja kontrollsummad. |

## Kuidas tekib järgmine kandidaat?

Server alustab kell **07.30 Eesti aja järgi** pärast aktiivse väljaande kontrolle.

1. Koostaja kontrollib tänase proovi tunnust, ajavahemikku, kümne allika loendit ja räsisid. Pooleli jäänud, vananenud või teise väljaande vastu tehtud proov ei sobi.
2. Ta loob eraldi JSON-LD koopia ja SQLite’i indeksi. Kohtute ning ELi loenditest puuduvad graafitunnused säilivad kontrollitud kirjetest. Muutmata graafisisendite korral kopeerib ta seitse kontrollitud N-Quadsi faili. Uus redaktsioon või muutunud seosed vajavad sama prooviga seotud, üle vaadatud JSON-LD sisendit ja kontrollifaile. Siis koostab ta kõik seitse graafi uuesti. Puuduva sisendi korral töö peatub.
3. Server kordab kandidaadi peal 18 kontrolli, sealhulgas andmestiku teste. Ta laadib graafid tühja TDB2 andmebaasi, kontrollib Fuseki vastuseid, MCP allikaid ja näidissätteid ning võrdleb Riigi Teataja tunnuseid. Prooviteenustel puuduvad avalikud pordid ja kasutajavõtmed.
4. Taastamisproov avab eelmise väljaande oma tunnusega. Ainult identsete graafide korral saab sama proovibaasi uuesti kasutada. Server tihendab kandidaadi, võrdleb arhiivi algfailidega ning säilitab viimase kontrollitud arhiivi ja tagasipöördumiseks vajalikud viited.

Olek `held` näitab avaldamist takistavaid asjaolusid. Ka kõigi tehniliste kontrollide läbimisel võivad näiteks EIS-i varasem koopia, XML-i muutus, JSON-LD hoiatus või teenuste erinevad väljaanded vajada lahendamist. Olek `review` tähendab valmisolekut ülevaatuseks. **Automaatavaldamine on väljas.** [Taastamisjuhend](../../ops/README.md) eristab arhiivi avamist ja teenuste käsitsi tagasiviimist.

## Enne avaldamist

Kontrolli lähtefailide päritolu ja kuupäevi, loo ühest sisendist JSON-LD, SQLite ja N-Quads ning ehita eraldi TDB2. Kontrolli failide vastavust, SHACL-i piiranguid ja samu näidispäringuid mõlema teenuse proovikoopias. Üksiku SQLite’i faili vahetamine tekitaks versioonierinevuse.

Server kontrollib kell 05.00 allikate [värskust](../ANDMED.et.md), Riigi Teataja skeemi ja tekste ning MCP, JSON-LD ja Fuseki vastavust. Kell 06.00 algavad JSON-LD, versiooniseoste, SHACL-i ja koondgraafi kontrollid. [Haldusvaade](https://admin.estleg.ee/#data) eristab aktiivset väljaannet, viimast katset ja lõpetatud proove. GitHub Actions käitab koodi- ja sünteetilisi teste. Vaata [serveri seadistust](../../ops/README.md).

---

Edasi → [Õigusgraaf ja seoste tõlgendamine](model.md)
