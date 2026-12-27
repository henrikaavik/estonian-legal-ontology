# EstLeg · lähtekood

See haru sisaldab EstLegi 28. detsembril 2026 fikseeritud koodi ja arhitektuuri kirjeldust. Lähteversiooni kohalik Git-tunnus on `398daa5a8e24e5e05a183e4ae44e5f04056ae0bb`. Harul on iseseisev ajalugu.

- [Eesti õigusontoloogia arhitektuur](docs/eesti-oigusontoloogia-arhitektuur.html) kirjeldab andmete asukohti, teenuseid ja ligipääsu. Skeemide vaatamiseks laadi HTML-fail alla ja ava see brauseris.
- [MCP-serveri juhend](mcp_server/README.md) ja [API-võtmete haldus](mcp_server/KEYS.md)
- [Automaatne andmeuuendaja proovirežiimis](docs/UPDATER_TRIAL.md)
- [Andmetöötluse lähtekood](src/estleg/) ja [valideerimisreeglid](shacl/)

Õigusandmestik, registrid, genereeritud väljundid, välised testiandmed, kasutajakontod, võtmed ja serveri privaatne seadistus jäävad sellest harust välja. Andmestikku kasutavad testid ja täielik valideerimine vajavad eraldi andmekoopiat. Tootmiskeskkonna paigaldamiseks tuleb lisaks seadistada teenused ja püsisalvestus.
