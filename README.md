# EstLeg · Eesti õigusontoloogia

[English](README.en.md) · [Käsiraamat](docs/README.md)

EstLeg seob Eesti ja Euroopa Liidu õigusaktid, eelnõud ja kohtulahendid ühte teadmusgraafi. Näiteks saad otsida, milline perekonnaseaduse säte kehtis kindlal kuupäeval ja millised lahendid sellele viitavad.

| Soovin | Alusta siit |
| --- | --- |
| Leida säte ja kopeerida see veebivestlusse | [Ava õigusteabe otsing](https://estleg.ee/otsing) · [Viis valikut ja võtme kasutamine](docs/et/access.md) |
| Kasutada EstLegi oma tehisarurakenduses | [Taotle API-võtit](https://estleg.ee/) · [Ühendamine](docs/et/access.md) · [27 tööriista ja näited](docs/et/tools.md) |
| Kontrollida õigusallikat | [Andmed ja katvus](docs/ANDMED.et.md) · [Värskus](docs/et/updates.md) · [Seoste tähendus](docs/et/model.md) |
| Uurida või käitada süsteemi | [Arhitektuur](docs/et/architecture.md) · [Python ja SPARQL](docs/et/local.md) · [Haldus](docs/et/operations.md) |
| Andmeid taaskasutada või parandada | [Privaatsus ja litsentsid](docs/et/privacy.md) · [Kaastöö ja turvateated](docs/et/project.md) |

## Kuidas ühendus luua?

1. Logi [EstLegi avalehel](https://estleg.ee/) Google’iga sisse, kirjelda kasutuseesmärki ja vali **Esita taotlus**.
2. Vaata otsust samal kontol. Pärast heakskiitu vali **Ava võti** ja salvesta võti kohe paroolihaldurisse. Seda näidatakse ainult üks kord.
3. Lisa MCP-kliendis **Streamable HTTP** server `https://mcp.estleg.ee/mcp`. Salvesta võti kliendi turvalisse Bearer-võtme välja.
4. Värskenda tööriistade loendit ja käivita `source_status()`. Enne vastuse kasutamist võrdle kuupäeva ja sätte teksti ametliku allikaga.

## Kust vastus tuleb?

```mermaid
flowchart LR
    S["Aktiivne andmeväljaanne"] --> J["JSON-LD ja SQLite"]
    J --> M["EstLeg MCP"]
    C["MCP-klient"] -->|"HTTPS ja API-võti"| M
    W["Veebiotsing"] -->|"EstLegi portaal ja API-võti"| M
    M --> K["Võtmeregister"]
    S --> N["N-Quads"] --> F["Jena Fuseki · privaatne SPARQL"]
    V["Serveri andmekontrollid"] --> H["Administraatori andmevaade"]
    R --> H
    U["Prooviuuendus kell 04.15"] --> B["Kandidaat kell 07.30"]
    B --> T["Eraldi MCP ja Fuseki ning taastamisproov"] --> R["Kontrollaruanne"]
```

<a id="refreshing-data"></a>

## Andmete uuendamine

Server koostab [andmeväljaande kandidaadi](docs/et/updates.md), katsetab seda eraldatud MCP ja Fusekiga ning kontrollib tagasipöördumist. Kui kasutusel olevad väljaanded erinevad või mõni allikas jäi uuendamata, näitab haldusvaade põhjust. Avaldamine vajab eraldi otsust.

**GitHubis** on 27 tööriistaga MCP lähtekood, administraatori veebirakendus, uuendaja, testid ja dokumentatsioon. Server hoiab andmeid ning kontrollib nende värskust ja terviklust. Vaata [andmeallikaid](docs/ANDMED.et.md) või administraatorina [andmete seisu ja prooviuuendusi](https://admin.estleg.ee/#data).

[Tarkvara MIT-litsents](LICENSE) ei laiene õigusandmetele. [Kasutustingimused ja viitamine](docs/et/privacy.md) · [Varasemad tööd](docs/et/archive.md)

[Ülevaade HTML-failina](docs/eesti-oigusontoloogia-ulevaade.html) · [Õiguste alusdokument inglise keeles](docs/DATA_RIGHTS.md)
