# EstLeg · lähtekood

## EstLeg MCP · ühendamine ja API-võti

EstLeg aitab otsida Eesti ja Euroopa Liidu õigusakte, sätteid, eelnõusid ja kohtulahendeid. Ühendamiseks vali MCP-klient, mis toetab Streamable HTTP ühendust ja Bearer-autentimist.

1. **Taotle võtit [estleg.ee avalehel](https://estleg.ee/).** Logi Google’iga sisse. Esimesel sisselogimisel luuakse konto. Kirjelda lühidalt kasutuseesmärki ja vali **Esita taotlus**.
2. **Vaata otsust oma kontolt.** Haldaja vaatab taotluse läbi ning määrab päringupiiri ja vajadusel tähtaja. Otsust näed samal lehel. E-kirja ei saadeta.
3. **Salvesta võti.** Pärast heakskiitu vali **Ava võti**. Võtit näidatakse ainult üks kord. Salvesta see paroolihaldurisse.
4. **Ühenda rakendus.** Lisa MCP-serveri aadressiks `https://mcp.estleg.ee/mcp`. Kui rakendusel on Bearer-võtme väli, sisesta sinna ainult võti. Kohandatud HTTP-päise korral on kuju `Authorization: Bearer <võti>`. Ära jaga võtit vestluses, veebiaadressis ega lähtekoodis.

Kontrolli ühendust tööriistaga `source_status()`, mis näitab ka allikate värskust. Kui võti kaob, tühista see oma kontol ja esita uus taotlus. [Ühendamise juhend](https://estleg.ee/kasutamine) · [Privaatsus](https://estleg.ee/privaatsus)

## Kuidas EstLeg töötab?

```mermaid
flowchart LR
    U["Kasutaja"] -->|"Google’i konto ja taotlus"| P["estleg.ee"]
    H["Haldaja"] -->|"Otsus ja piirangud"| A["admin.estleg.ee"]
    P --> T[("Kontod ja taotlused")]
    A --> T
    P -->|"Võtme avamine pärast kinnitust"| K[("Võtmeregister")]
    C["MCP-klient"] -->|"HTTPS ja API-võti"| M["mcp.estleg.ee/mcp"]
    M -->|"Kontroll igal päringul"| K
    R["Aktiivne väljaanne"] --> J["JSON-LD ja SQLite’i allikaindeks"]
    J --> M
    R --> N["N-Quads ja TDB2"]
    N --> F["Jena Fuseki · sisemine SPARQL"]
```

MCP loeb õigusandmeid JSON-LD failidest ja SQLite’i allikaindeksist. Fuseki kasutab sama väljaande põhjal koostatud graafe. Uuendaja töötab proovirežiimis ja koostab eraldi kontrollaruande. Aktiivne väljaanne jääb proovikäigu ajal muutmata.

## Lähtekood ja juhendid

See haru sisaldab EstLegi 28. detsembril 2026 fikseeritud koodi ja arhitektuuri kirjeldust. Lähteversiooni kohalik Git-tunnus on `398daa5a8e24e5e05a183e4ae44e5f04056ae0bb`. Harul on iseseisev ajalugu.

- [Eesti õigusontoloogia arhitektuur](docs/eesti-oigusontoloogia-arhitektuur.html) kirjeldab andmete asukohti, teenuseid ja ligipääsu. Skeemide vaatamiseks laadi HTML-fail alla ja ava see brauseris.
- [MCP-serveri juhend](mcp_server/README.md) ja [API-võtmete haldus](mcp_server/KEYS.md)
- [Automaatne andmeuuendaja proovirežiimis](docs/UPDATER_TRIAL.md)
- [Andmetöötluse lähtekood](src/estleg/) ja [valideerimisreeglid](shacl/)

Õigusandmestik, registrid, genereeritud väljundid, välised testiandmed, kasutajakontod, võtmed ja serveri privaatne seadistus jäävad sellest harust välja. Andmestikku kasutavad testid ja täielik valideerimine vajavad eraldi andmekoopiat. Tootmiskeskkonna paigaldamiseks tuleb lisaks seadistada teenused ja püsisalvestus.
