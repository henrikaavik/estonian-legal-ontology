# Service operations and recovery

[Eesti keeles](../et/operations.md) · [Home](../../README.en.md) · [Handbook](../README.en.md)

## Reviewing a request

1. Sign in to the [admin console](https://admin.estleg.ee/) using the authorized identity. Open **Taotlused** (requests) and approve or reject the request. Approval permits the applicant to claim the key.
2. Choose 1–10,000 requests per minute. The suggested value is 60. Optionally select the last valid day, inclusive, in the Europe/Tallinn time zone.
3. Under **API-võtmed** (API keys), inspect usage, change expiry, pause or revoke a key. Rotating a manually issued key displays its replacement once.

MCP checks each request. An accepted request can finish after revocation. The per-key allowance refills continuously up to the configured minute rate. Registry errors deny access.

## Deployment checklist

- Use the [service source tree](https://github.com/henrikaavik/estonian-legal-ontology/tree/estleg/code-only-20261228). The web service requires `mcp_server[admin]` and static assets. Static key settings on `main` belong to the local server.
- Run one web process. Restarting clears in-memory sessions. Preserve the original `Host` through the proxy and redirect HTTP to HTTPS.
- Match each Google web client to its own origin. Configuration uses `client_id`, `portal_client` and `email`. Keep actual values outside Git.
- Set `ESTLEG_KEYS_DB=/grants/keys.db` and `ESTLEG_USAGE_DB=/usage/usage.db`. Remove static tokens and anonymous access settings in this mode. Check [mount permissions](architecture.md).
- Expect `200` from `/healthz` and `401` from `/mcp` without a key. Verify `source_status()` and a section query through an authorized client.

## Trial updater

The worker runs `python -Bu -m estleg.trial_updater serve`. Use a separate service with read-only `/baseline` and `/graphs` and writable `/state`. The worker schedules itself. Keep inbound ports closed. It requires 15 GiB free to start and 12 GiB between sources. The two most recent completed trials are retained.

Place the authorized full EIS export at `/state/inbox/eis/YYYY-MM-DD.json` using the actual observation date. Check `source`, `as_of`, `totals` and all three stages in `rows`. Copy to a temporary file first and rename on the same filesystem. See [incomplete sources](updates.md).

## Backup and recovery

Stop writers and back up accounts, grants, counters and configuration together to protected storage. Reconcile revocations since the backup before reopening traffic. When restoring legal data, pair the release files with the matching TDB2. Preserve current grants across application rollbacks.

[Key deployment details](../../mcp_server/KEYS.md) · [Local corpus build runbook](../OPERATOR_RUNBOOK.md)

---

Next → [Privacy, rights and citation](privacy.md)
