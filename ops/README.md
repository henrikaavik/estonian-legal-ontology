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
