# EstLeg · Estonian Legal Ontology

[Eesti keeles](README.md) · [Handbook](docs/README.en.md)

EstLeg connects Estonian and EU legislation, drafts and court decisions in a knowledge graph. You can look up a section of the Estonian Family Law Act as it stood on a particular date and find decisions that cite it.

| I want to | Start here |
| --- | --- |
| Look up a section and copy it to a web chat | [Open legal search](https://estleg.ee/otsing) · [Five modes and how to use your key](docs/en/access.md) |
| Use EstLeg in an AI application | [Request an API key](https://estleg.ee/) · [Connect](docs/en/access.md) · [27 tools and examples](docs/en/tools.md) |
| Check a legal source | [Data and coverage](docs/ANDMED.en.md) · [Freshness](docs/en/updates.md) · [Interpreting links](docs/en/model.md) |
| Explore or operate the system | [Architecture](docs/en/architecture.md) · [Python and SPARQL](docs/en/local.md) · [Operations](docs/en/operations.md) |
| Reuse or correct data | [Privacy and licensing](docs/en/privacy.md) · [Contributing and security](docs/en/project.md) |

## Connect to EstLeg

1. Sign in with Google at [estleg.ee](https://estleg.ee/), describe your intended use and choose **Esita taotlus** (submit).
2. Check the decision in your account. Once approved, choose **Ava võti** (reveal key) and save it in a password manager. It is shown only once.
3. Add `https://mcp.estleg.ee/mcp` as a **Streamable HTTP** server in your MCP client. Use the client's secure Bearer token field.
4. Refresh the tool list and run `source_status()`. Check the date and wording against the official source before relying on an answer.

## Where does the answer come from?

```mermaid
flowchart LR
    S["Active data release"] --> J["JSON-LD and SQLite"]
    J --> M["EstLeg MCP"]
    C["MCP client"] -->|"HTTPS and API key"| M
    W["Web search"] -->|"EstLeg portal and API key"| M
    M --> K["Key registry"]
    S --> N["N-Quads"] --> F["Jena Fuseki · private SPARQL"]
    V["Server data checks"] --> H["Admin data overview"]
    R --> H
    U["Trial at 04:15"] --> B["Candidate at 07:30"]
    B --> T["Isolated MCP, Fuseki and rollback test"] --> R["Check report"]
```

## Refreshing Data

The host builds a [release candidate](docs/en/updates.md), tests it with isolated MCP and Fuseki instances and rehearses rollback. The dashboard flags different live releases and incomplete source updates. Publication requires a separate decision.

**GitHub** contains the 27-tool MCP server, admin web app, updater, tests and documentation. The server stores the data and checks freshness and integrity. See [sources and coverage](docs/ANDMED.en.md) or, as an administrator, [data health and trial updates](https://admin.estleg.ee/#data).

The [MIT software license](LICENSE) does not license the JSON-LD data. [Reuse and citation](docs/en/privacy.md) · [Past work](docs/en/archive.md)

[HTML overview in Estonian](docs/eesti-oigusontoloogia-ulevaade.html) · [Data rights statement](docs/DATA_RIGHTS.md)
