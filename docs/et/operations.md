# Teenuse haldamine ja taastamine

[English](../en/operations.md) · [Avaleht](../../README.md) · [Käsiraamat](../README.md)

## Taotluse läbivaatamine

1. Logi lubatud haldajakontoga [haldusliidesesse](https://admin.estleg.ee/) ja ava **Taotlused**. Kinnita või lükka taotlus tagasi. Heakskiit annab õiguse võti avada.
2. Vali 1–10 000 päringut minutis. Liidese pakutud väärtus on 60. Soovi korral määra viimane kasutuspäev Eesti aja järgi.
3. Vaates **API-võtmed** saad kontrollida kasutust, muuta tähtaega, peatada võtme või selle tühistada. Käsitsi loodud võtme asendamisel näed uut võtit ühe korra.

MCP kontrollib võtit igal päringul. Juba lubatud päring võib pärast tühistamist lõpuni jõuda. Minutipõhine päringuvaru taastub pidevalt. Registri vea korral jääb ligipääs suletuks.

## Paigalduse kontroll

- Paigalda [teenuse lähtekood](../../mcp_server/README.md) koos paketiga `mcp_server[admin]` ja veebifailidega.
- Hoia veebiteenus ühe protsessina. Mälus olevad seansid lõpevad taaskäivitamisel. Pöördproksi peab säilitama algse `Host` päise ja suunama HTTP HTTPS-ile.
- Google’i eraldi veebikliendid peavad vastama oma päritolule. Seadistus sisaldab välju `client_id`, `portal_client` ja `email`. Hoia tegelikud väärtused väljaspool Giti.
- Sea `ESTLEG_KEYS_DB=/grants/keys.db` ja `ESTLEG_USAGE_DB=/usage/usage.db`. Eemalda selles režiimis staatilised võtmed ja anonüümse ligipääsu seaded. Kontrolli [köidete õigusi](architecture.md).
- Kontrolli, et `/healthz` vastab koodiga `200` ja võtmeta `/mcp` koodiga `401`. Lubatud kliendis kontrolli `source_status()` ja ühe sätte lugemist.

## Prooviuuendaja

Tööprotsessi käsk on `python -Bu -m estleg.trial_updater serve`. Kasuta eraldi teenust, lugemisõigusega `/baseline` ja `/graphs` köiteid ning kirjutatavat `/state` köidet. Ajastaja on juba protsessis. Jäta sisendpordid suletuks. Käivitamiseks vajab töö 15 GiB vaba ruumi, allikate vahel vähemalt 12 GiB. Alles jääb kaks viimast lõpetatud proovikäiku.

Pärast esimest lõpetatud proovikäiku kontrolli sama päeva lubatud EIS-i täisväljavõtet uuendaja konteineris. Anna fail käsule standardsisendina. Võrdle kolme etapi kirjete arvu, lisandusi, muudatusi ja kontrollsummat saatedokumendiga.

```bash
python -B -m estleg.stage_eis < export.json
python -B -m estleg.stage_eis --stage < export.json
```

Teine käsk kordab kontrolli ning paigutab faili asukohta `/state/inbox/eis/YYYY-MM-DD.json`. Sama päeva teistsugust faili üle ei kirjutata. Kui mõni varasem tunnus puudub või algatamise kuupäev on vaatluspäevast hilisem, jääb fail vastu võtmata. Käsk ei käivita uuendust. Pärast hommikust proovi saadud faili jaoks käivita samal päeval uus proov ja kontrolli kandidaadi sisendeid uuesti. Ilma kinnitatud väljavõtteta säilivad varasemad kirjed ja nende vaatluskuupäev ning avaldamine jääb ootele. Vaata [puudulike allikate käsitlust](updates.md).

## Varundamine ja taastamine

Peata kirjutajad ja varunda kontod, õigused, loendurid ja seadistus koos kaitstud asukohta. Taastamisel kontrolli pärast varundamist tehtud tühistamisi enne liikluse lubamist. Õigusandmete taastamisel vali ühe väljaande failid ja TDB2. Hoia võtmete kehtiv seis alles ka rakenduse eelmise versiooni taastamisel.

[Ingliskeelsed paigaldusandmed](../../mcp_server/KEYS.md) · [Kohaliku andmekoopia koostamine inglise keeles](../OPERATOR_RUNBOOK.md)

---

Edasi → [Privaatsus, õigused ja viitamine](privacy.md)
