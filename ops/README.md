# EstLegi andmekontrollid / EstLeg data checks

[Eestikeelne juhend](../docs/et/updates.md) · [English guide](../docs/en/updates.md)

## Server ja haldusvaade

GitHub Actions kontrollib koodi ning käitab andmeteta teste. Coolify haldab EstLegi teenuseid. Serveri `systemd` loeb tegelikke ühendatud katalooge, mitte GitHubi haru. `quality.py` katkestab töö, kui aktiivne väljaanne vahetub. Ükski kontroll ei avalda prooviuuendust.

| Eesti aeg | Toiming |
| --- | --- |
| 04.15 | Coolify prooviuuendaja koostab kandidaadi. |
| 05.00 | Server võrdleb Riigi Teataja tunnuseid ja tekstiräsisid. Järgnevad vanuse, XML-skeemi ning 25 teksti kontrollid. |
| 06.00 | Server valideerib JSON-LD, versiooniseosed, seitse SHACL-i rühma, koondgraafi, katvuse, kontrollkogumi, tüübid ja andmestiku testid järjest. |
| Iga 2 min järel | Haldusvaade saab kontrollide ja proovide kokkuvõtte. |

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

Kasuta eraldi töökausta ja kirjuta tulemused tühja kausta. Ühenda `krr_outputs` ning registrid kirjutuskaitstult. Lisa kaustadesse `data/ehak` ja `data/annotations` sama väljaande kontrollitud registrid ja säilita Riigikohtu tunnuste register `data/rk_iri_collisions.json`. Võrdle varasemaid tunnuseid ning võta ainult kontrollitud lisafailid. Käivita aasta võrdlus juhul, kui mõne tunnuse algne omanik allikast puudub. Võrdlus loeb avaliku aasta kõik lehed. Väljaande kinnitamise järel jäta võrdlusfailid muutmata.

Use an isolated workspace with read-only release inputs at `krr_outputs` and approved registries at `data`. Include the municipal and annotation registries plus `data/rk_iri_collisions.json`. Build frozen derivatives once in an empty directory. Verify the entire affected public court year only when the original holder of an ID is absent. Inspect the result before sealing. Set `SNAPSHOT` to the immutable source directory, `CHECKS` to a new private output path and `YEAR` only for an affected year.

```bash
export PYTHONPATH=.:src
python3 ops/build_check_inputs.py "$CHECKS"
if test -n "${YEAR:-}"; then
    python3 ops/verify_court_holders.py "$YEAR" "$CHECKS"
fi
python3 ops/build_check_inputs.py "$CHECKS" --seal "$SNAPSHOT"
```

Paiguta tulemus õige väljaande kontrollikausta. Failid kuuluvad administraatorile ja konteineri kasutajal 10001 on lugemisõigus. Igapäevane kontroll kasutab ainult lugemisõigust. Muudatus lähtefailides või võrdlusfailides peatab vastava kontrolli. Uue väljaande kataloog arvuta enne avaldamist. Seaduste, lisakihtide ja KOV-i SHACL-i kontroll kasutab terve rühma RDFS-seoseid. Koondgraafi kontroll ei lisa järeldusi. Korraga töötab üks kuni 5 GiB mäluga graafikontroll, mis vajab alustamiseks vähemalt 8 GiB vaba kettaruumi.

Install the sealed output under `quality/inputs/<id>`, owned by root and readable by container UID 10001. The daily job validates the snapshot binding and file digests and mounts the actual release corpus read-only. Rebuild the catalogue before publishing a new release. For laws, sidecars and municipalities, Jena applies the full bucket's subclass, subproperty, domain and range declarations before SHACL validation. The combined graph uses no inference and retains the class floor and narrow missing-classifier exception. Each graph runs separately with a 5 GiB memory cap and requires 8 GiB free scratch space to start.
