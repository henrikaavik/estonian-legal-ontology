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
    M -->|"Check on each request"| G
    M --> B[("Usage counters")]
```

The [portal](https://estleg.ee/) and [admin console](https://admin.estleg.ee/) run in one web process with separate Google clients, sessions and cookies. Only the configured verified identity can review applications. A portal account has no administrator access.

## Two views of one release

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

## Planned publication process

Automation currently ends with a report. The planned publication process tests staged MCP and Fuseki copies from one frozen input before switching both to that version. Keeping the previous pair enables rollback. Account, grant and usage databases stay independent of dataset changes.

[Service code](https://github.com/henrikaavik/estonian-legal-ontology/tree/estleg/code-only-20261228) · [Illustrated HTML supplement in Estonian](../eesti-oigusontoloogia-arhitektuur.html) · [Default branch technical reference](../ARCHITECTURE.md)

---

Next → [Data updates and quality checks](updates.md)
