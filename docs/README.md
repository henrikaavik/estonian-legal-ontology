# EstLegi käsiraamat

[English](README.en.md) · [Avaleht](../README.md)

Vali teema. Iga lehe ülaservas saad jätkata sama teema lugemist teises keeles.

## Kasutamine

- [API-võtme taotlemine ja ühendamine](et/access.md)
- [MCP tööriistad ja näidispäringud](et/tools.md)
- [Andmeallikad ja katvus](ANDMED.et.md)

## Tehniline ülesehitus

- [Arhitektuur ja andmete asukohad](et/architecture.md)
- [Andmeuuendus ja kvaliteedikontroll](et/updates.md)
- [Õigusgraaf ja seoste tõlgendamine](et/model.md)
- [Kohalik kasutamine, Python ja SPARQL](et/local.md)

## Haldus ja vastutus

- [Teenuse haldamine ja taastamine](et/operations.md)
- [Privaatsus, õigused ja viitamine](et/privacy.md)
- [Kaastöö, versioonid ja turvateated](et/project.md)

## Ajalugu

- [Varasemad analüüsid ja plaanid](et/archive.md)

<a id="project-status"></a>

## Projekti seis 28.12.2026

| Millist seisu vaatan? | Kuidas kontrollida? |
| --- | --- |
| Töötav EstLeg | `source_status()` näitab allikate aega ja katvust. Päringu `snapshot` kirjeldab kasutatud väljaannet. |
| GitHubi `main` | Kood, dokumentatsioon ja testid. [Allikate kirjeldus](ANDMED.et.md) selgitab katvust. [Haldusvaade](https://admin.estleg.ee/#data) näitab serveri kontrollitulemusi. |
| Avalik andmeväljalase | [v1.0.0](https://github.com/henrikaavik/estonian-legal-ontology/releases/tag/v1.0.0) ilmus 19.08.2026. Hilisemate paranduste kordamiseks talleta ka Git-viide. |

[Eestikeelne ülevaade](eesti-oigusontoloogia-ulevaade.html) ja [arhitektuurijoonised](eesti-oigusontoloogia-arhitektuur.html) on allalaaditavad HTML-failid. Ava salvestatud fail veebibrauseris. GitHubis näed jooniseid ka [arhitektuuri lehel](et/architecture.md).
