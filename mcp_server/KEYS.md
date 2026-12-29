# EstLeg MCP access

[Eestikeelne juhend](../docs/et/operations.md) · [English guide](../docs/en/operations.md) · [Handbook](../docs/README.en.md)

The [hosted service](https://estleg.ee/) uses [managed keys](estleg_keys/). The administrator reviews requests and can open the [data overview](https://admin.estleg.ee/#data). The public account portal has no access to that endpoint.

## Requesting a key

1. Visit [estleg.ee](https://estleg.ee/) and sign in with Google. The first sign-in creates a profile. Describe the intended use in 3–500 characters. Keep personal or confidential details out of the request.
2. Check the same page for a decision. There is no email notification. A user can have one pending or approved request or one active or paused portal key at a time. The limit is five applications per account in a rolling 24-hour window.
3. After approval, choose **Ava võti**. Save the result immediately. A second request cannot retrieve it. If the response is lost, revoke the key from the account and reapply.
4. Use [web search](https://estleg.ee/otsing) with your key or configure a Streamable HTTP client for `https://mcp.estleg.ee/mcp` and supply `Authorization: Bearer <key>` through its secret settings. See [the connection guide](https://estleg.ee/kasutamine).

The user can withdraw a pending or approved request, revoke an issued key, or delete their account. Deletion revokes all associated keys, invalidates the account's live sessions and removes the profile and requests. Key activity records and counters remain.

## Administration

Sign in with the configured, verified Gmail identity on [admin.estleg.ee](https://admin.estleg.ee/). Select **Taotlused** to approve or reject requests. Set a rate from 1 to 10,000 requests per minute (the UI suggests 60) and optionally an inclusive end date in Europe/Tallinn. Approval records permission to claim. The key is generated only when claimed. Permission can be withdrawn before that point.

**API-võtmed** also supports individually managed keys, usage inspection, expiry changes, pausing and revocation. The operator can rotate a manually created key. The replacement is displayed once. New requests are checked against the live registry. An already authorized request can finish after revocation.

## Deployment

Install `mcp_server[admin]` into the web runtime and deploy the `estleg_keys` package including its static assets. Run one process with in-memory nonce and session stores. Restarting it signs users out. Proxy HTTPS to port 8080, preserve the original Host and redirect HTTP to HTTPS. Do not expose the container port directly.

```sh
python -Bu -m uvicorn estleg_keys.app:create_app --factory --host 0.0.0.0 --port 8080 --no-access-log --no-proxy-headers
```

The public search route needs outbound HTTPS to `https://mcp.estleg.ee/mcp`. Keep Authorization headers and request bodies out of logs. Search uses the caller’s key. Set the proxy timeout above the 105-second upstream deadline.

The two interfaces run in the same web process. Create two Google web clients, each allowing just its own JavaScript origin. Mount a private `/config/google.json` with these fields.

| Field | Meaning |
| --- | --- |
| `client_id` | Google web client for `https://admin.estleg.ee` |
| `portal_client` | Different Google web client for `https://estleg.ee` |
| `email` | Sole administrator's verified Gmail address |

Google Identity Services sends a signed ID token to the corresponding origin. The application checks Google's signing key, issuer, audience, freshness, email verification, nonce and administrator allowlist. It uses no OAuth client secret. The portal identifies the user by a digest of Google's subject identifier. Each origin has its own cookies, sessions and challenges. The www host redirects to the apex domain.

The Coolify service `estleg-admin` mounts these paths from the EstLeg server. Keep database directories private and outside release snapshots, source control and build contexts. Use persistent local storage with SQLite locking and rollback journals. The registry and account databases participate in the same transaction during a claim.

| Host path under `/srv/estleg/admin/` | Container path | Web | MCP |
| --- | --- | --- | --- |
| `config/` | `/config` | read | absent |
| `accounts/` | `/accounts` | read/write | absent |
| `grants/` | `/grants` | read/write | read |
| `usage/` | `/usage` | read | read/write |

The web service initializes `accounts.db` on first startup. Use `estleg_keys.store.initialize` once offline to create a fresh `keys.db` and `usage.db`. Initial tokens are supplied in memory, and only digests are written. Never reimport legacy credentials on startup. The original migration input is a sensitive recovery file and stays outside both services. New keys store a five-character hint alongside the digest.

The HTTP MCP runtime needs both `ESTLEG_KEYS_DB=/grants/keys.db` and `ESTLEG_USAGE_DB=/usage/usage.db`. Remove static token and anonymous access settings in this mode. Rate limits use a per-key token bucket with the configured minute rate as its capacity and continuous refill. A database error fails closed. Check for HTTP 401 on a request to `/mcp` without credentials and HTTP 200 on `/healthz`.

Back up accounts, grants, usage and configuration together to protected storage. For a consistent offline snapshot, stop writers first. Restore a matched set and confirm revocations made since the backup before reopening traffic. Rolling back application code must preserve current grants. Restoring an old token file can reactivate revoked keys.

## Tests

Run `python -m pytest -q mcp_server/tests/test_key_admin.py mcp_server/tests/test_web_search.py` with the development dependencies installed. These tests use separate temporary databases and locally signed test identities. They never require a production credential.
