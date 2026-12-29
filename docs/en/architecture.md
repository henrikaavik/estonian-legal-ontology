# Architecture and storage

[Eesti keeles](../et/architecture.md) · [Home](../../README.en.md) · [Handbook](../README.en.md)

EstLeg runs in its own Coolify project on the `estleg` Docker network. An HTTPS reverse proxy routes three hostnames to the account portal, a restricted administrator sign-in and the key-protected MCP service.

## From sign-in to a query

```mermaid
flowchart TB
    U["Applicant"] -->|"Google account"| P["estleg.ee"]
    H["Authorized administrator"] -->|"Separate Google client"| A["admin.estleg.ee"]
    P --> D[("Accounts and requests")]
    A -->|"Decision"| D
    P -->|"Claim key"| G[("Key registry")]
    A -->|"Limits and revocation"| G
    C["MCP client"] -->|"Bearer"| M["mcp.estleg.ee/mcp"]
    W["estleg.ee/otsing"] -->|"POST /api/search"| P
    P -->|"User key and provision query"| M
    M -->|"Check on each request"| G
    M --> B[("Usage counters")]
```

The [portal](https://estleg.ee/) and [admin console](https://admin.estleg.ee/) run in one web process with separate Google clients, sessions and cookies. Only the configured verified identity can review applications. A portal account has no administrator access.

[Web search](https://estleg.ee/otsing) uses the same portal. The web service forwards the key over HTTPS only to EstLeg MCP. It uses `search_laws` for titles, `explain_provision` for links and `get_provision` for section text. The portal rejects results from mixed releases. The browser combines the question and the sources.

## A shared release

```mermaid
flowchart TB
    R["Verified release"] --> J["JSON-LD and sidecars"]
    R --> I[("SQLite source index")]
    R --> N["7 N-Quads files"]
    J --> M["EstLeg MCP"]
    I --> M
    N --> T[("TDB2")] --> F["Jena Fuseki"]
    F --> S["Internal SPARQL"]
    R -.->|"Read-only baseline"| W["Trial updater"]
    X["New observations"] --> W
    W --> V["Separate index and comparison report"]
    R --> B["Candidate at 07:30"]
    V --> B --> T["Isolated MCP, new TDB2 and Fuseki"]
    T --> P["Previous release rehearsal and archive"]
    P --> D
    R --> Q["Server data checks"]
    V --> D["Summary every 2 minutes"]
    Q --> D
    D --> H["admin.estleg.ee/#data"]
```

MCP reads files directly. Calls to MCP do not pass through Fuseki. The graph and source index in a single release can contain observations from different dates. Check [source dates](tools.md) before comparing answers.

| Container path | Contents and access |
| --- | --- |
| `/corpus/krr_outputs/` | JSON-LD and sidecars. MCP has read access. |
| `/corpus/krr_outputs/.cache/sources.sqlite3` | Search index for ten collections and Riigi Teataja section texts. |
| `/graphs/` → `/db` | TDB2 built from N-Quads. Fuseki serves private SPARQL queries. |
| `/accounts/accounts.db` and `/config/google.json` | Profiles, applications and identity configuration. Web service only. |
| `/grants/keys.db` | Key digest, short hint, status, limit and expiry. Web writes, MCP reads. |
| `/usage/usage.db` | MCP writes usage counters, the web service reads them. |
| `/state/` | Trial builds and reports in separate storage. |

## Monitoring data health

GitHub stores code, documentation and tests. The host uses `systemd` to identify mounts used by the EstLeg services in Coolify. Reports stay on the server. The [admin view](https://admin.estleg.ee/#data) receives only a summary updated every two minutes. The web container has no Docker or corpus access.

## Candidates and rollback

Check the [dashboard](https://admin.estleg.ee/#data) for actual mounts. A separate MCP snapshot holds publication. On 29 December 2026 MCP and Fuseki moved to a shared release with updated EU and court links. The morning trial used an older baseline and cannot certify the new release.

The host keeps working files and the verified archive in `/srv/estleg/candidates/`. The [rehearsal](updates.md) leaves traffic unchanged. After a separately approved release, an operator can restore its immediate predecessor if the previous services used a common release. Account, grant and usage databases stay independent.

[Service code](../../mcp_server/README.md) · [Illustrated HTML supplement in Estonian](../eesti-oigusontoloogia-arhitektuur.html) · [Default branch technical reference](../ARCHITECTURE.md)

---

Next → [Data updates and quality checks](updates.md)
