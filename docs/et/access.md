# API-võtme taotlemine ja ühendamine

[English](../en/access.md) · [Avaleht](../../README.md) · [Käsiraamat](../README.md)

## Taotlusest võtmeni

1. Ava [estleg.ee](https://estleg.ee/). Esimesel Google’iga sisselogimisel luuakse EstLegi konto. Logi edaspidi sisse sama kontoga.
2. Kirjelda kasutuseesmärki 3–500 tähemärgiga. Piisab näiteks lausest „Soovin uurida, millised määrused viitavad minu valitud seadusele.“ Väldi nimesid ja juhtumi üksikasju. Vali **Esita taotlus**.
3. Haldaja vaatab taotluse läbi, määrab päringupiiri ja vajaduse korral tähtaja. Otsus ilmub sinu kontole. E-kirja ei saadeta.
4. Pärast heakskiitu vali **Ava võti**. Võti luuakse sellel hetkel ja seda näidatakse ainult üks kord. Salvesta see kohe paroolihaldurisse.

Korraga võib kontol olla üks ootel või kinnitatud taotlus või üks aktiivne või peatatud portaalivõti. Viimase 24 tunni jooksul saab esitada kuni viis taotlust. Kuni võtme avamiseni saad taotluse tagasi võtta.

## Otsing veebibrauseris

1. Ava [õigusteabe otsing](https://estleg.ee/otsing). Vali **Selgita** ja proovi näidet **PKS § 101**. Kui tead vaid osa seaduse nimest, jäta paragrahv esialgu tühjaks.
2. **Analüüsi** lisab sätteviited. **Võrdle** näitab sõnastust kahel kuupäeval. **Kohtupraktika** lisab kuni kümme seotud Riigikohtu lahendi viidet. **Vaba küsimus** lisab sinu küsimuse valitud sätte juurde.
3. Sisesta võti ainult API-võtme väljale ja vajuta **Otsi**. Väli tühjeneb. Üks otsing kasutab mitut MCP-päringut, mis lähevad arvesse sinu päringupiiris.
4. Kontrolli kuupäeva, allikaviiteid ja eelvaadet. Vali **Kopeeri tehisaru jaoks** ja kleebi tekst ise näiteks tasuta ChatGPT, Claude’i, Gemini või Copiloti veebivestlusse. Kui kopeerimine on piiratud, kasuta brauseris valitud teksti kopeerimise käsku.

Selgituse või analüüsi koostab sinu valitud tehisaru. Kontrolli väiteid algallikatest. Sätte seosed võivad puudutada muud redaktsiooni ja kohtuotsuste täistekste väljavõte ei sisalda.

Õigusakti redaktsiooni kuupäevad ja sätte sõnastuse ajalugu võivad erineda. Kui allikaindeks on graafist ees, saad kasutada graafi kuupäeva või varasemat päeva. Vaatluskuupäevata akti puhul vali kuupäev ise ja kontrolli kehtivust Riigi Teatajast. Ka kopeeritud tekstis on hoiatus.

Sama võtmega saab teha korraga ühe otsingu. Lehe sulgemisel katkestab portaal päringu, kui ühendus sulgub.

## Ühenduse seaded

| Seade | Väärtus |
| --- | --- |
| Ühendusviis | MCP · Streamable HTTP |
| Server | `https://mcp.estleg.ee/mcp` |
| Bearer-võtme väli | Sisesta ainult võti |
| Kui kasutad selle asemel HTTP-päist | `Authorization: Bearer <võti>` |

Kasuta üht autentimisviisi. Asenda kohatäide rakenduse turvalistes seadetes. Hoia võti eemal URL-idest, vestlustest, ekraanipiltidest ja lähtekoodist. Google’i sisselogimine avab konto. MCP-päring vajab eraldi võtit. Ainult OAuthi toetavas kliendis ei saa seda otse sisestada.

## Kontroll ja tõrked

Värskenda kliendis tööriistu. Palu rakendusel käivitada `source_status()` ja näidata iga allika kuupäeva. [Tervisekontroll](https://mcp.estleg.ee/healthz) näitab ainult teenuse kättesaadavust.

| Sümptom | Mida teha |
| --- | --- |
| `401` | Kontrolli võtme olekut ja tähtaega kontol ning veendu, et `Bearer` ei kordu päises. |
| `429` | Oota päises `Retry-After` näidatud aeg ja vähenda päringusagedust. |
| `503` | Kontrolli teenuse seisundit ja proovi hiljem uuesti. |
| `source_status` puudub | Kontrolli MCP aadressi, ühenda klient uuesti ja värskenda tööriistade loendit. |
| Võti jäi salvestamata, kadus või lekkis | Tühista võti kohe [oma kontol](https://estleg.ee/), esita uus taotlus ja asenda võti kõigis klientides. |

[Veebijuhend](https://estleg.ee/kasutamine) · [Konto kustutamine ja privaatsus](privacy.md) · [Haldaja juhend](operations.md)

---

Edasi → [MCP tööriistad ja näidispäringud](tools.md)
