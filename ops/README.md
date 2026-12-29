# EstLegi andmekontrollid / EstLeg data checks

[Eestikeelne juhend](../docs/et/updates.md) · [English guide](../docs/en/updates.md)

## Server ja haldusvaade

GitHub Actions kontrollib koodi ning käitab andmeteta teste. Coolify haldab EstLegi teenuseid. Serveri `systemd` loeb tegelikke ühendatud katalooge, mitte GitHubi haru. `quality.py` katkestab töö, kui aktiivne väljaanne vahetub. Ükski kontroll ei avalda prooviuuendust.

| Eesti aeg | Toiming |
| --- | --- |
| 04.15 | Coolify prooviuuendaja koostab võrdlusindeksi ja aruande. |
| 05.00 | Server võrdleb Riigi Teataja tunnuseid ja tekstiräsisid. Järgnevad vanuse, XML-skeemi ning 25 teksti kontrollid. |
| 06.00 | Server valideerib JSON-LD, versiooniseosed, seitse SHACL-i rühma, koondgraafi, katvuse, kontrollkogumi, tüübid ja andmestiku testid järjest. |
| 07.30 | Server koostab eraldi kandidaadi, kontrollib seda ja proovib eelmist väljaannet. |
| Iga 2 min järel | Haldusvaade saab kontrollide, proovide ja kandidaadi kokkuvõtte. |

Ava [Andmed](https://admin.estleg.ee/#data) administraatorina. Tühi kuupäev tähendab, et kogul puudub vastav indeksi aeg. Proovirea muutused käivad aktiivse väljaande kohta. Aegunud või puuduv aruanne vajab kontrolli. Viga ei vaheta väljaannet. Allikate ja graafide aega tuleb hinnata eraldi.

## Paigaldus ja taastamine

Paigalda alltoodud failid ainult EstLegi serverisse. Juurõigused on vajalikud Dockerile ja ajastajale. Kasuta üle vaadatud koodi. Ära anna haldusveebile Dockerit, aruannete kataloogi, lähteandmeid ega uuendaja faile. Haldusvaate fail peab asuma väljaspool staatilist veebikausta. Hoia serveri võrdlusandmed eraldi ja kontrolli nende päritolu enne kasutamist.

## Host and administration

GitHub Actions checks code and runs offline tests. Coolify manages the EstLeg services. Host timers resolve their mounted release and stop if it changes. The trial updater runs at 04:15 Tallinn time. The 05:00 job checks RT identity and text parity, age limits, XML structure and a 25-item text sample. At 06:00 a serial job checks JSON-LD, version links, seven SHACL buckets, closure, coverage, reference accuracy, types and release invariants.

The [admin dashboard](https://admin.estleg.ee/#data) refreshes every two minutes. Source dates and graph dates can differ. The trial compares against the active release. A failed or incomplete check requires operator review. No job in this directory publishes a candidate.

## Installation and recovery

Use a reviewed code export on the EstLeg Docker host. The host runner needs Docker access. The web service receives only a summary through an existing read-only application mount. Never mount the Docker socket, check logs or raw updater state into the web application.

| Serveri tee / Host path | Sisu / Contents |
| --- | --- |
| `/srv/estleg/releases/<id>/` | `snapshot/`, `graphs/`, `baseline.json` |
| `/srv/estleg/tdb2/<id>/` | Fuseki TDB2 |
| `/srv/estleg/quality/code/` | Reviewed source including tests, schemas and documentation. Pre-create empty `krr_outputs/` and `data/` directories and a `metadata.jsonld` placeholder for nested read-only mounts. |
| `/srv/estleg/quality/code/reference/` | Approved `text_fidelity_baseline.json`. Supply `eval/gold_sets`, `eval/accuracy_floors.json` and regression inputs separately on the host. |
| `/srv/estleg/quality/python-image` | One approved digest-pinned Python image, matching the data service. |
| `/srv/estleg/quality/deps`, `checks-deps` | Read-only Python dependencies installed against `constraints.txt` in the same image. The test target contains pytest, pytest-timeout, pytest-socket, jsonschema and PyYAML. |
| `/srv/estleg/quality/inputs/<id>/` | Read-only supplemental registries, server catalogue, regression inputs and evidence bound to the snapshot in `checks.json`. |
| `/srv/estleg/quality/java-image` | Digest-pinned Temurin 21 JRE. Mount the verified Apache Jena 6.4.0 distribution from `/srv/estleg/packages/apache-jena-6.4.0`. |
| `/srv/estleg/quality/reports/<id>/` | Private logs and per-check JSON results. |
| `/app/data-status.json` | Atomic summary in the admin container, outside `static/`. Owner UID 0, group 10001, mode 0640. |
| `/srv/estleg/archive/` | Local archives and checksum files. Keep an independent backup as well. |

```bash
install -m 0644 ops/quality.py /srv/estleg/quality/quality.py
install -m 0644 ops/estleg-quality@* /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now estleg-quality@summary.timer estleg-quality@daily.timer estleg-quality@gates.timer
systemctl start estleg-quality@summary.service
systemctl list-timers 'estleg-quality*'
```

Kontrolli vea korral vastava väljaande aruannet. Käsitsi kordamiseks vali ainult vajalik töö. Taastamisel kontrolli arhiivi räsi, paki eraldi kataloogi, ehita sama väljaande graafidest uus TDB2 ning kontrolli sama koopiaga MCP-d ja Fusekit enne ühenduste vahetamist.

Inspect the release-specific log before retrying. To restore, verify the archive digest, extract to a separate directory and build a fresh TDB2 from the corresponding graphs. Verify both readers against the same snapshot before switching them together.

```bash
journalctl -u estleg-quality@daily.service -u estleg-quality@gates.service
systemctl start --no-block estleg-quality@daily.service
systemctl start --no-block estleg-quality@gates.service
```

`tests/server_cases.txt` loetleb failipõhised regressioonitestid. Käivita need eraldi serveri töökaustas, kus on versioonile vastavad sisendid ja testiväljavõtted. Ära sega vana väljalaske kontrollarve töötava väljaandega.

`tests/server_cases.txt` lists regression tests with real inputs. Run these separately in a server workspace with matching registries, fixture extracts and release data. Keep historical expected counts out of live monitoring.

```bash
python3 -m pytest -q --server-data -m committed
```

## Väljaande kontrollifailid / Release check inputs

Kasuta eraldi töökausta ja kirjuta tulemused tühja kausta. Ühenda `krr_outputs` ning registrid kirjutuskaitstult. Lisa kaustadesse `data/ehak` ja `data/annotations` sama väljaande kontrollitud registrid ja säilita Riigikohtu tunnuste register `data/rk_iri_collisions.json`. Võrdle varasemaid tunnuseid ning võta ainult kontrollitud lisafailid. Käivita aasta võrdlus juhul, kui mõne tunnuse algne omanik allikast puudub. Võrdlus loeb avaliku aasta kõik lehed. Kui Riigikohtu loendi vaatluskuupäev muutub, kontrolli puuduva omanikuga aasta tunnuseid uuesti ka siis, kui nende arv on sama. Väljaande kinnitamise järel jäta võrdlusfailid muutmata.

Use an isolated workspace with read-only release inputs at `krr_outputs` and approved registries at `data`. Include the municipal and annotation registries plus `data/rk_iri_collisions.json`. Build frozen derivatives once in an empty directory. Verify the entire affected public court year only when the original holder of an ID is absent. Repeat this verification when the court inventory observation date changes, even if the number of records stays the same. Inspect the result before sealing. Set `SNAPSHOT` to the immutable source directory, `CHECKS` to a new private output path and `YEAR` only for an affected year.

```bash
export PYTHONPATH=.:src
python3 ops/build_check_inputs.py "$CHECKS"
if test -n "${YEAR:-}"; then
    python3 ops/verify_court_holders.py "$YEAR" "$CHECKS"
fi
python3 ops/build_check_inputs.py "$CHECKS" --seal "$SNAPSHOT"
```

Andmestiku testides peavad hindamisvalimi manifesti `evaluation_date` ja KOV-i sarnasusindeksi `generated` kattuma. Kontroll loeb kuupäeva pärast failiräside võrdlemist. See kehtib ainult võrdlusfailide taasesitamise ajal. Allikate värskust hinnatakse endiselt tegeliku vaatluspäeva järgi.

The offline dataset suite reads the build date from the sealed benchmark manifest and the municipal similarity index. Their `evaluation_date` and `generated` fields must agree. Reference files stay unchanged. The separate freshness check uses the real observation date.

Paiguta tulemus õige väljaande kontrollikausta. Failid kuuluvad administraatorile ja konteineri kasutajal 10001 on lugemisõigus. Igapäevane kontroll kasutab ainult lugemisõigust. Muudatus lähtefailides või võrdlusfailides peatab vastava kontrolli. Uue väljaande kataloog arvuta enne avaldamist. Seaduste, lisakihtide ja KOV-i SHACL-i kontroll kasutab terve rühma RDFS-seoseid. Koondgraafi kontroll ei lisa järeldusi. Korraga töötab üks kuni 5 GiB mäluga graafikontroll, mis vajab alustamiseks vähemalt 8 GiB vaba kettaruumi.

Install the sealed output under `quality/inputs/<id>`, owned by root and readable by container UID 10001. The daily job validates the snapshot binding and file digests and mounts the actual release corpus read-only. Rebuild the catalogue before publishing a new release. For laws, sidecars and municipalities, Jena applies the full bucket's subclass, subproperty, domain and range declarations before SHACL validation. The combined graph uses no inference and retains the class floor and narrow missing-classifier exception. Each graph runs separately with a 5 GiB memory cap and requires 8 GiB free scratch space to start.

## Kandidaadi teenus / Candidate service

**ET.** Kell 07.30 käivituv töö ootab varasema kontrolliringi lõppu. Paigalda üle vaadatud lähtekood koos serveris hoitavate võrdlusfailidega eraldi kausta `/srv/estleg/candidates/code`. Kasuta sama paigutust kui `quality/code`. Faili `revision` läheb paigaldatud Git-versiooni tunnus. Juurkasutajale kuuluva kausta õigused on `0700`. Tee neli alltoodud linki ainult esmapaigaldusel. Ära anna koostajale Coolify võtit. Vajalikud on GNU tar, zstd, Docker ja kontrollitud Jena, Fuseki ning MCP paigaldus.

**EN.** The 07:30 Tallinn job waits for live validation to finish. Install a reviewed export and the private reference files in `/srv/estleg/candidates/code` with the layout of `quality/code`. Record the deployed Git commit in `revision`. The parent is root-owned, mode `0700`. Create the four links on first installation only. The builder needs GNU tar, zstd, Docker and verified Jena, Fuseki and MCP installations. Keep Coolify credentials out of the service.

```bash
root=/srv/estleg/candidates
install -d -m 0700 "$root"
for name in deps checks-deps java-image python-image; do
    ln -s "/srv/estleg/quality/$name" "$root/$name"
done
install -m 0644 "$root"/code/ops/estleg-candidate.{timer,service} /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now estleg-candidate.timer
systemctl list-timers estleg-candidate.timer
journalctl -u estleg-candidate.service
```

**ET.** Töö vajab alustamisel vähemalt 15 GiB vaba ruumi. Uus TDB2 vajab 11 GiB vaba kettaruumi või ajutiste indeksite puhul vähemalt 5 GiB kettal, 6 GiB vaba ruumi failisüsteemis `/dev/shm` ja 9 GiB saadaolevat mälu. Mahupiiri ületamisel kontroll peatub. Käivita pärast põhjuse kõrvaldamist `systemctl start --no-block estleg-candidate.service`. Sama päeva lõpetatud proovi korduskäivitus kontrollib arhiivi. Töö jätab alles viimase kontrollitud kandidaadi arhiivi, eelmised avaldatud väljaanded ja tagasipöördumise kirjed.

**EN.** The job requires 15 GiB free to start. A new TDB2 needs 11 GiB free disk space or, with temporary indexes in memory, at least 5 GiB disk, 6 GiB free in `/dev/shm` and 9 GiB available memory. Resolve insufficient capacity before running `systemctl start --no-block estleg-candidate.service`. Repeating a completed trial verifies its archive. Retention covers the latest verified candidate archive, previous deployed releases and rollback records.

### Muutunud graafisisendid / Changed graph inputs

**ET.** Muutunud redaktsiooni või graafitunnuse korral koosta esmalt sama päeva allikatest [JSON-LD väljaanne](../docs/et/updates.md) koos täieliku allikaindeksi ja sõltumatute kontrollifailidega. Paiguta see ajutise nime all kataloogi `inbox/` ning nimeta ümber alles pärast sisendite kontrolli. Sihtkausta nimi on prooviindeksi täielik SHA-256. Koostaja kontrollib paketti ja loob JSON-LD põhjal kõik seitse N-Quadsi faili. Vana ja uus TDB2 ehitatakse järjest. Kui vajalikku paketti pole, peatub töö. Uuendaja loenditest üksi ei saa tuletada uusi õiguslikke seoseid.

**EN.** Changed revisions or graph identities require a [JSON-LD release](../docs/en/updates.md) prepared from the matching source observations, with a complete rich index and independent reference files. Stage it under a temporary name in `inbox/` and rename it after review to the full trial index SHA-256. The builder verifies the package and regenerates all seven N-Quads files from JSON-LD. It builds the two test databases sequentially. Missing input blocks the job. Listings alone cannot establish new legal links.

| Fail / File | Sisu / Contents |
| --- | --- |
| `snapshot/` | JSON-LD, SQLite, `metadata.jsonld`, `SHA256SUMS` |
| `checks/` | Väljaande kontrollifailid koos `checks.json`-iga / Sealed release references and `checks.json` |
| `ready.json` | `baseline` and `run_id` from the trial, `trial` = index SHA-256, `snapshot` = SHA-256 of `snapshot/SHA256SUMS`, `checks` = SHA-256 of `checks/checks.json` |

### RIK-i failivahetus ja uued ELi aktid / RIK replacements and new EU acts

**ET.** Käivita allolevad käsud serveris eraldi konteinerites. Alusväljaanne asub kirjutuskaitstult kaustas `/parent`, valminud proov kaustas `/trial/$RUN`. Esimene käsk kontrollib RIK-i faile ning küsib kuni 50 uue ELi akti andmed ja EuroVoci märksõnad. Ühenda esimese käigu väljund teisele kirjutuskaitstult kausta `/evidence`. Teine käsk töötab võrguta. Anna kummalegi uus kirjutatav kaust `/job`. Kui lahendi tekst või akti pealkiri muutub, on vaja põhjalikumat ülevaatust.

**EN.** Run each command in its own server container with the sealed release at `/parent` and the completed trial at `/trial/$RUN`, both read-only. The first rechecks RIK and fetches metadata and EuroVoc subjects for up to 50 new primary EU acts. Mount its output read-only at `/evidence` for the second command. Run the second container offline. Give each container a fresh writable `/job`. Changed decision text or act titles need a separate review.

```bash
python3 -B -m ops.source_delta capture "/trial/$RUN"
python3 -B -m ops.source_delta build "/trial/$RUN"
```

**ET.** Võrdle väljundit `/job/snapshot` alusväljaandega. Kontrolli seoseid, uute direktiivide ülevõtmist ja indeksi vastavust graafidele. Koosta sõltumatud kontrollifailid ning seo pakett ülal kirjeldatud prooviga. Käsud ei loo faili `ready.json` ega avalda andmeid.

**EN.** Compare `/job/snapshot` with the parent. Check links, transposition of new directives and index-to-graph agreement. Prepare independent reference inputs and bind the package to the trial as described above. Neither command creates `ready.json` or publishes data.

### RT lähtefailide parandamine / Repairing RT source files

**ET.** Käivita `ops.repair_rt` ainult siis, kui ülevaatus kinnitas mõlemad allpool kirjeldatud vead. Kasuta võrguühenduseta kontrollikonteinerit. Ühenda arhiivist taastatud kandidaadi `krr_outputs` ja sama väljaande kontrollitud `data` kaust kirjutuskaitstult vastavalt teedele `/work/krr_outputs` ja `/work/data`. Pane tabelis loetletud ametlikud XML-failid kirjutuskaitstud kausta `/evidence`. Luba kirjutada ainult tühja kausta `/job`. Kasuta analüüsikihi päise `owl:versionInfo` kuupäeva.

**EN.** Run `ops.repair_rt` only after review confirms both cases below. Use an offline validation container. Mount the archived candidate's `krr_outputs` and the matching verified reference `data` directory read-only at `/work/krr_outputs` and `/work/data`. Supply the official XML documents below read-only at `/evidence`. Only the empty `/job` directory needs write access. Use the date in the analytical overlay header's `owl:versionInfo`.

| Fail / File | Eesti | English |
| --- | --- | --- |
| `old.xml` | Seaduse XML, mille räsi vastab arhiivile | Archived law XML matching the stored digest |
| `law.xml` | Sama redaktsioon uuema metaandmete versiooni ja kuupäevaga ning parandatud teise lõike tunnusega | Same revision with newer metadata version and date and a corrected duplicate second subsection ID |
| `regulation.xml` | KOV-i määruse terviktekst, mille ühe muudatuse korduvad märked on tekitanud puuduliku avaldamisviitega sündmusi | Consolidated municipal regulation with repeated markers for one event and incomplete generated citations |
| `amending.xml` | Muutev määrus, mille tunnus, avaldamisviide ja jõustumine kinnitavad märked | Amending regulation confirming the identifiers, publication reference and effective date |

```bash
ESTLEG_BUILD_EVALUATION_DATE="$OVERLAY_DATE" python3 -B -m ops.repair_rt
```

**ET.** Väljundid on kaustas `/job/patch` ja vastavustabel failis `/job/repair.json`. Võrdle paragrahve, sündmuste tunnuseid, sätteviiteid ja koondgraafi. Lisa parandused eraldi kandidaati, ekspordi muutunud graafid uuesti, seo kontrollifailid uue manifestiga ning korda kõiki 18 kontrolli ja tagasipöördumise proovi. Säilita algne arhiiv. Käsk ei avalda andmeid ega anna avaldamisluba.

**EN.** Review the replacement files in `/job/patch` and the ID mapping in `/job/repair.json`. Compare sections, event IDs, provision links and the combined graph. Apply the files to a separate candidate, re-export changed graphs, bind the check inputs to the new manifest and rerun all 18 checks and the rollback rehearsal. Retain the original archive. The command cannot approve or publish data.

**ET.** Kanna kausta `/job/patch` sisu kandidaadi `krr_outputs` alla koos määruse pöördviitega `estleg:amendedBy`. XML-vahemäluga töökoopias kopeeri ka `/job/cache` sisu töökoopia juurkausta. Kontrolli faili `law.cache_file` asukohas enne XML-arhiivi koostamist. Uuenda ka faili `graphs/counts.json` kontrollsummat teenuse kontrollskriptis. Enne avaldamist lisa `amendment.replaced` vanad ja uued tunnused [väljalaskemärkmetesse](../docs/RELEASE_NOTES.md) jaotise **Action** alla. Ülevaatuse siseandmed jäävad privaatseks.

**EN.** Apply `/job/patch` under the candidate's `krr_outputs`, including the regulation's inverse `estleg:amendedBy` link. For workspaces with an XML cache, also copy the contents of `/job/cache` to the workspace root. Verify the file at `law.cache_file` against the new digest before building the XML archive. Refresh the service checker's digest of `graphs/counts.json` too. Before publishing, list the old and new IDs from `amendment.replaced` as an **Action** in the [release notes](../docs/RELEASE_NOTES.md). Keep the rest of the audit private.

### Taastamine / Recovery

**ET.** Esimene käsk avab terviklikkuse kontrolli läbinud arhiivi ainult uues kaustas `restored/<id>/`. Teine kontrollib eelmise väljaande faile ja ühenduste kirjet. Kumbki käsk ei peata teenuseid. Muutunud või lahknev alusväljaanne keelab päris tagasipöördumise.

**EN.** The first command extracts a verified archive only into a new `restored/<id>/` directory. The second verifies previous files and recorded bindings. Both leave live services running. A detached or split baseline disables live rollback.

```bash
cd /srv/estleg/candidates/code
python3 -B -m ops.candidate restore --id "$CHILD"
python3 -B -m ops.release_switch --from-id "$CHILD"
```

**ET.** Päris tagasipöördumine on eraldi hooldustoiming ja põhjustab lühikese katkestuse. Kasuta seda ainult kinnitatud vahetuseks, kui `CHILD` on kasutusel ja `PARENT` selle salvestatud vahetu eelkäija. Lisa teisele käsule `--confirm "$CHILD:$PARENT"` ja sisesta Coolify API-võti peidetud küsimisel. Töö kontrollib mõlema teenuse seadistust, peatab uuendaja ning põhiteenuse, taastab viited ja kontrollib teenuseid enne uuendaja käivitamist. Vea korral püüab ta lähteoleku taastada. Konflikti korral kontrolli käsitsi mõlema teenuse seadistusi ja hoia uuendaja peatatud, kuni andmekiht, Fuseki ja MCP ühtivad.

**EN.** Live rollback is a separate approved maintenance action with brief downtime. Only use it when `CHILD` is live and `PARENT` is its recorded immediate predecessor. Append `--confirm "$CHILD:$PARENT"` to the second command and enter the Coolify API token at the hidden prompt. The command checks both configurations, stops the updater and platform, restores bindings and verifies readers before restarting the updater. On error it attempts to restore the initial configuration. If configurations conflict, check both manually and keep the updater stopped until the data layer, Fuseki and MCP agree.

[Coolify GET](https://coolify.io/docs/api/endpoints/services/get-service-by-uuid) · [PATCH](https://coolify.io/docs/api/endpoints/services/update-service-by-uuid) · [Stop](https://coolify.io/docs/api/endpoints/services/stop-service-by-uuid) · [Start](https://coolify.io/docs/api/endpoints/services/start-service-by-uuid)

## Kontrollitud kohtulahendite viited ja andmeringide säilitamine

Uuendaja, MCP, Fuseki ja andmekontroll peavad kasutama sama andmekoopiat ja graafimanifesti. Kontrolli töökorras teenuste tegelikke köiteid ning proovi aruande välja `baseline`. Proovikataloog on võrdluseks, avalik teenus vahetub endiselt ainult eraldi kinnitatud paigaldusega.

- Paigalda uuendaja, kandidaadi koostaja ja puhastusteenus koos. Säilita iga väljaande juures rakenduse täpne kood ja kontrollsummad. Kasuta asjakohast Riigi Teataja tunnistuste faili ning NTM-i viiteid. Puuduvad ingliskeelsed direktiivid kontrollitakse iga uue EUR-Lexi vaatluse ajal CELLARist.
- `reviewed_links.py` kirjeldab 84 kontrollitud paari ja 19 tagasilükatud paari. Muuda kontrollandmeid üksnes allikate sõltumatu ülevaatuse järel. Varasemad tõendid peavad säilima. Lisanduda võivad tsiteerimise, pealkirja ja täisteksti tõendid. Uus tõlgendusseos vajab eraldi kinnitust. Prooviindeksisse kantakse kinnitatud seosed koos tunnustega. Värskuse kuupäev pärineb allikavaatlusest. Lõplik indeks säilitab lisaks graafi metaandmed.
- Kandidaadi otsinguindeksisse jõuavad kontrollitud tõlgendused ainult juhul, kui vastavate kohtufailide tõendiindeks kinnitab seost meetodiga `cellar-interprets`. Lihtsat mainimist ei märgita tõlgenduseks. Kandidaat ja tema eelmine versioon peavad läbima eraldatud MCP ning Fuseki kontrolli. Väljad `reviewed_links` ja `rollback_reviewed_links` peavad mõlemad näitama 84. Proovi puudulik andmestik jääb läbivaatusele.
- Paigalda `estleg-retention.service`, `estleg-retention.timer` ja `estleg-candidate.service` kataloogi `/etc/systemd/system/`. Käivita `systemctl daemon-reload` ja `systemctl enable --now estleg-retention.timer`. Kandidaaditöö õnnestumisel ja iga päev Eesti aja järgi kell 17.30 kontrollib server andmekoopiate säilitamist. Esimese kasutuselevõtu eel vaata samas paigalduses tulemust käsuga `python3 -B -m ops.retention`. Tegelik puhastus nõuab lippu `--apply`.
- Alles jäävad aktiivne ja selle kinnitatud vahetu eelkäija ning kummagi viimane lõpetatud prooviindeks. Fail `candidates/retention.json` seob kaks viimati kontrollitud versiooni. Kui paigaldusi oli mitu, kontrollib puhastus ka vahepealsete väljaannete taastamiskirjeid. Tagasipöördumise järel säilib taastatud versiooni kinnitatud eelkäija. Kui selle eemaldamine on juba alanud, kaitseb puhastus viimast kontrollitud paari vastupidises järjekorras. Kontroll eeldab korras taastamiskirjet, teenuseid ja kontrollsummasid. Lahknevad versioonid, pooleliolevad tööd, tundmatud andmed või kasutuses olevad köited peatavad puhastuse. Tarkvara, käsitsi lisatud sisendid, ligipääsuandmed ja haldusandmed jäävad alles. Lipp `--legacy` oli mõeldud ainult algse 27.12 paigalduse ühekordseks üleviimiseks.

Lõppenud ebaõnnestunud katse, sealhulgas kettaruumi nappus, lubab puhastust, kui uuendaja protsess töötab ja proovilukk on vaba. Eelmise versiooni pooleli jäänud katse ei takista puhastust vaba luku korral. Kui töö katkes pärast proovikausta salvestamist, kuid enne faili `latest.json` uuendamist, jääb katsega kattuv kaust alles kuni järgmise lõpetatud proovi või väljaande eemaldamiseni. Viimane kinnitatud aruanne ja indeks peavad endiselt vastama kontrollsummadele. Võrdluseks jääb uude aruandesse eelmise proovi lõpuaeg, kirjete arv ja varuandmeid kasutanud allikate arv.

Uuendaja ise vanu proovikaustu ei kustuta. Katkestatud puhastuse korral jääb faili `candidates/retention.json` kirje `pending`. Järgmine käivitus kontrollib kaitstud versioone, köiteid ja varem kontrollitud failide ning kaustade identiteeti. Uue paigalduse korral näitab proovikäivitus pooleli jäänud tööd. Lipp `--apply` lõpetab selle, jätab uuesti kasutusele võetud väljaannete andmed alles ning koostab samade lukkude all uue plaani. Vastuolu korral uuri teenuse logi enne jätkamist. Ära kustuta poolelioleva töö kirjet.

## Reviewed references and retention

The trial, the published source index and both isolated service probes check the same 84 independently reviewed links and 19 exclusions. Retain the release-specific worker code, verified source inputs and reviewed evidence table when building a new deployment. A partial observation blocks publication. The release builder reuses sealed graphs or projects documented evidence from matching CURIA sources on rebuild. Both versions must retain the reviewed evidence. Additional citations, title matches and full-text evidence are allowed. A new interpretation on a reviewed pair still requires review.

Deploy the updater, candidate code, retention service and timer together. Run `python3 -B -m ops.retention` for a dry run. The job runs after successful qualification jobs and daily at 17:30 Tallinn time. After multiple deployments the job follows the intervening tickets, checking the full baselines. Unrelated or cyclic histories stop cleanup. After rollback, cleanup protects the restored release and its verified parent. If removal of that parent has already begun, cleanup keeps the last verified pair in reverse order. This does not authorize or create another rollback. Rollback metadata, application runtimes and manually managed inputs remain separate. The active and immediately preceding release each retain their most recent finished trial directory, including trials that retain a previous source observation.

A failed trial can leave the updater unhealthy when disk space runs low. Cleanup still requires a running updater with the correct mounts, healthy readers, exclusive trial locks and a verified last completed index when present. An abandoned running attempt is allowed only on an inactive release. If a stop occurs after saving the trial directory but before updating `latest.json`, cleanup keeps the matching attempt until a later trial completes or the release retires. Each new report keeps the previous completion time, record count and number of fallback sources without retaining another index.

Only the retention service removes completed trial directories. After an interruption, leave the `pending` entry in `candidates/retention.json` intact. The next run checks the deployment, mounts and recorded filesystem identities before resuming. If the deployment changed, a dry run shows the interrupted batch. With `--apply`, cleanup finishes that batch, omits reactivated release data, then checks the current pair and plans the next batch under the same locks. Investigate any mismatch before proceeding.
