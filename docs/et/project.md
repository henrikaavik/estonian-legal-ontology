# Kaastöö, versioonid ja turvateated

[English](../en/project.md) · [Avaleht](../../README.md) · [Käsiraamat](../README.md)

## Parandusettepanek

1. Otsi [GitHubi teemadest](https://github.com/henrikaavik/estonian-legal-ontology/issues) sama probleemi. Lisa avaliku vea juurde tunnus, kuupäev, ametlik allikaviide ning oodatud ja tegelik tulemus.
2. Tee muudatus eraldi harus. Paranda generaatorit või kontrollitud reeglit. Käsitsi muudetud koondfail kirjutatakse järgmisel koostamisel üle. Lisa veaparandusele test.
3. Kirjelda muudatustaotluses mõju päringutele ja kontrollide tulemusi. Haldaja vaatab muudatuse üle. Andmemudeli avaliku lepingu muutus vajab eelnevat arutelu ning väljalaskemärget.

## Dokumendi muutmine

Eestikeelne avaleht on `README.md` ja ingliskeelne `README.en.md`. Sama põhimõte kehtib kausta `docs/` sisukordadele. Lisa uus teema sama failinimega kaustadesse `docs/et/` ja `docs/en/`. Andmekirjelduste püsilingid on `docs/ANDMED.et.md` ja `docs/ANDMED.en.md`.

Lisa mõlemasse sisukorda link ja iga lehe algusse vastaskeelse lehe, avalehe ning käsiraamatu link. Muuda mõlemat keelt samas muudatustaotluses. Kontrolli käske, aadresse ja arve algallikast. Märgi mõõtmise kuupäev ning erista töötavat teenust, hoidlat ja tulevikuplaane.

```bash
python3 -m pip install -e ".[dev]" -c constraints.txt
python3 -m pytest -q tests/test_handbook.py tests/test_public_surface_docs.py
```

Koodimuudatuse korral käivita ka `make lint` ja `python3 -m pytest -q`. Andmeväljaande jaoks kontrolli lisaks värskust, failide vastavust ja SHACL-i. Hoia andmeväljavõtted, võtmed ja kohaliku keskkonna seaded dokumentatsioonimuudatustest väljas.

## Versioonid ja tugi

Stabiilse termini eemaldamisele eelneb asendaja avaldamine ja vähemalt üks väiksem väljalase ning kuus kuud üleminekuaega. Eemaldamine toimub põhiversiooni vahetumisel. Tuletatud väärtused võivad iga koostamisega muutuda. Viimase põhiversiooni uusim väiksem väljalase saab parandusi. Eelmine põhiversioon saab turvaparandusi kuue kuu jooksul.

## Turvateated ja isikuandmed

Kasuta GitHubis valikut **Security → Report a vulnerability**, kui see on saadaval. Kui valikut pole, esita ainult pealkirjaga **Security contact request** teema, jättes üksikasjad välja. Jätka privaatses kanalis [turvajuhendi](../../SECURITY.md) järgi. Ära avalda võtit, isikuandmeid ega tundlikku päringut.

### Tehnilised lisad ja põhimõtted inglise keeles

[Kaastöö](../../CONTRIBUTING.md) · [Juhtimine](../../GOVERNANCE.md) · [Väljalaskemärkmed](../RELEASE_NOTES.md) · [Koostamine](../RELEASE.md) · [Testid](../../tests/README.md) · [SHACL](../../shacl/README.md)

---

Edasi → [Varasemad analüüsid ja plaanid](archive.md)
