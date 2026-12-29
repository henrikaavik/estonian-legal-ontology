# Service operations and recovery

[Eesti keeles](../et/operations.md) · [Home](../../README.en.md) · [Handbook](../README.en.md)

## Reviewing a request

1. Sign in to the [admin console](https://admin.estleg.ee/) using the authorized identity. Open **Taotlused** (requests) and approve or reject the request. Approval permits the applicant to claim the key.
2. Choose 1–10,000 requests per minute. The suggested value is 60. Optionally select the last valid day, inclusive, in the Europe/Tallinn time zone.
3. Under **API-võtmed** (API keys), inspect usage, change expiry, pause or revoke a key. Rotating a manually issued key displays its replacement once.

MCP checks each request. An accepted request can finish after revocation. The per-key allowance refills continuously up to the configured minute rate. Registry errors deny access.

## Deployment checklist

- Deploy the [service source](../../mcp_server/README.md) with `mcp_server[admin]` and static assets.
- Run one web process. Restarting clears in-memory sessions. Preserve the original `Host` through the proxy and redirect HTTP to HTTPS.
- Match each Google web client to its own origin. Configuration uses `client_id`, `portal_client` and `email`. Keep actual values outside Git.
- Set `ESTLEG_KEYS_DB=/grants/keys.db` and `ESTLEG_USAGE_DB=/usage/usage.db`. Remove static tokens and anonymous access settings in this mode. Check [mount permissions](architecture.md).
- Expect `200` from `/healthz` and `401` from `/mcp` without a key. Verify `source_status()` and a section query through an authorized client.

## Trial updater

The worker runs `python -Bu -m estleg.trial_updater serve`. Use a separate service with read-only `/baseline` and `/graphs` and writable `/state`. The worker schedules itself. Keep inbound ports closed. It requires 15 GiB free to start and 12 GiB between sources. The two most recent completed trials are retained.

After the first completed trial, validate an authorized same-day EIS export inside the updater container. Supply the file on standard input. Verify the three stage totals, additions, changes and digest against the delivery record.

```bash
python -B -m estleg.stage_eis < export.json
python -B -m estleg.stage_eis --stage < export.json
```

The second command repeats validation and installs the file at `/state/inbox/eis/YYYY-MM-DD.json`. It refuses to overwrite a different file for that day. Missing identifiers or initiation dates after the observation date stop intake. Staging does not start a trial. If delivery follows the morning run, run a new trial on the same day and recheck the candidate inputs. Without a verified export the worker retains the previous entries and observation date, and publication stays on hold. See [incomplete sources](updates.md).

## Backup and recovery

Stop writers and back up accounts, grants, counters and configuration together to protected storage. Reconcile revocations since the backup before reopening traffic. When restoring legal data, pair the release files with the matching TDB2. Preserve current grants across application rollbacks.

[Key deployment details](../../mcp_server/KEYS.md) · [Local corpus build runbook](../OPERATOR_RUNBOOK.md)

---

Next → [Privacy, rights and citation](privacy.md)
