# Arhitektuur ja andmete asukohad

[English](../en/architecture.md) · [Avaleht](../../README.md) · [Käsiraamat](../README.md)

EstLeg töötab oma Coolify projektis ja Dockeri võrgus `estleg`. HTTPS-päringud jõuavad pöördproksi kaudu kolmele aadressile. Kasutaja avab kontoportaali, haldaja logib sisse eraldi haldusliidesesse ning MCP-klient saadab päringuga API-võtme.

## Konto ja päringu teekond

```mermaid
flowchart TB
    U["Kasutaja"] -->|"Google’i konto"| P["estleg.ee"]
    H["Lubatud haldaja"] -->|"Eraldi Google’i klient"| A["admin.estleg.ee"]
    P --> D[("Kontod ja taotlused")]
    A -->|"Otsus"| D
    P -->|"Võtme avamine"| G[("Võtmeregister")]
    A -->|"Piirid ja tühistamine"| G
    C["MCP-klient"] -->|"Bearer"| M["mcp.estleg.ee/mcp"]
    W["estleg.ee/otsing"] -->|"POST /api/search"| P
    P -->|"Kasutaja võti ja sätte päring"| M
    M -->|"Kontroll igal päringul"| G
    M --> B[("Kasutusloendurid")]
```

[Portaal](https://estleg.ee/) ja [haldusliides](https://admin.estleg.ee/) töötavad samas veebiprotsessis. Neil on eraldi Google’i kliendid, seansid ja küpsised. Ainult seadistuses lubatud kinnitatud konto saab taotlusi üle vaadata. Tavakasutaja konto ei anna haldusõigusi.

[Veebiotsing](https://estleg.ee/otsing) kasutab sama portaali. Veebiteenus edastab võtme HTTPS-i kaudu ainult EstLegi MCP-le. Nimeotsing kasutab tööriista `search_laws`, seosed tulevad tööriistast `explain_provision` ja tekst tööriistast `get_provision`. Portaal kontrollib, et kõik ühe otsingu tulemused pärineksid samast väljaandest. Küsimuse ja allikad ühendab brauser.

## Ühise väljaande ülesehitus

```mermaid
flowchart TB
    R["Kontrollitud väljaanne"] --> J["JSON-LD ja lisafailid"]
    R --> I[("SQLite’i allikaindeks")]
    R --> N["7 N-Quadsi faili"]
    J --> M["EstLeg MCP"]
    I --> M
    N --> T[("TDB2")] --> F["Jena Fuseki"]
    F --> S["Sisevõrgu SPARQL"]
    R -.->|"Võrdlusalus"| W["Prooviuuendaja"]
    X["Allikate uued seisud"] --> W
    W --> V["Eraldi indeks ja võrdlusaruanne"]
    R --> B["Kandidaat kell 07.30"]
    V --> B --> T["Eraldi MCP, uus TDB2 ja Fuseki"]
    T --> P["Eelmise väljaande proov ja arhiiv"]
    P --> D
    R --> Q["Serveri andmekontrollid"]
    V --> D["Koondseis iga 2 minuti järel"]
    Q --> D
    D --> H["admin.estleg.ee/#data"]
```

MCP loeb faile otse. Fuseki ei asu MCP-päringu teel. Graaf ja allikaindeks võivad sama väljaande sees kirjeldada eri kuupäeval kogutud andmeid. Kontrolli [allikate kuupäevi](tools.md) enne kahe vastuse kõrvutamist.

| Asukoht konteineris | Sisu ja ligipääs |
| --- | --- |
| `/corpus/krr_outputs/` | JSON-LD ja lisafailid. MCP-l on lugemisõigus. |
| `/corpus/krr_outputs/.cache/sources.sqlite3` | Kümne kogu otsinguindeks ja Riigi Teataja sätete tekstid. |
| `/graphs/` → `/db` | N-Quadsist ehitatud TDB2. Fuseki teenindab privaatseid SPARQL-päringuid. |
| `/accounts/accounts.db` ja `/config/google.json` | Profiilid, taotlused ja sisselogimise seadistus. Ligipääs ainult veebiteenusel. |
| `/grants/keys.db` | Võtme räsi, lühike vihje, olek, piir ja tähtaeg. Veebiteenus kirjutab, MCP loeb. |
| `/usage/usage.db` | MCP kirjutab kasutusloendurid, veebiteenus loeb. |
| `/state/` | Uuendaja eraldi prooviväljaanded ja aruanded. |

## Andmeseisu jälgimine

GitHubis hoitakse koodi, dokumentatsiooni ja teste. Serveri `systemd` loeb Coolify EstLegi teenuste tegelikke andmekatalooge. Kontrollide aruanded jäävad serverisse. [Haldusvaade](https://admin.estleg.ee/#data) saab ainult kahe minuti järel uueneva kokkuvõtte. Halduskonteiner ei vaja Dockerile ega andmekogule ligipääsu.

## Kandidaat ja tagasipöördumine

Tegelikud ühendused leiab [haldusvaatest](https://admin.estleg.ee/#data). Kui MCP kasutab andmekihist erinevat koopiat, jääb kandidaat ootele. 29. detsembril 2026 said MCP ja Fuseki ühise väljaande koos täiendatud ELi ja kohtute seostega. Varasema väljaande vastu tehtud hommikune proov ei kinnita uue väljaande kvaliteeti.

Server hoiab tööfaile ja kontrollitud arhiivi kataloogis `/srv/estleg/candidates/`. [Katsetus](updates.md) ei suuna päringuid ümber. Pärast eraldi kinnitatud väljalaset saab haldaja taastada selle vahetu eelkäija, kui varasemad teenused kasutasid ühist väljaannet. Kontod, võtmed ja kasutusloendurid jäävad muutmata.

[Teenuse lähtekood](../../mcp_server/README.md) · [Joonistega HTML-fail](../eesti-oigusontoloogia-arhitektuur.html) · [Põhiharu tehniline lisa inglise keeles](../ARCHITECTURE.md)

---

Edasi → [Andmeuuendus ja kvaliteedikontroll](updates.md)
