# Requesting an API key and connecting

[Eesti keeles](../et/access.md) · [Home](../../README.en.md) · [Handbook](../README.en.md)

## From application to key

1. Open [estleg.ee](https://estleg.ee/). Signing in with Google creates an EstLeg account on your first visit. Use the same account on return visits.
2. Describe the purpose in 3–500 characters. For example, “I want to find regulations that cite a particular act.” Omit names and case details. Select **Esita taotlus** (submit application).
3. An administrator reviews the request, sets a rate limit and may set an expiry date. The decision appears in your account. No email is sent.
4. After approval, choose **Ava võti** (reveal key). The key is generated at that moment and displayed once. Save it immediately in a password manager.

An account can have one pending or approved request or one active or paused portal key at a time. You can apply up to five times in a rolling 24-hour window. You can withdraw a request before claiming the key.

## Connection settings

| Setting | Value |
| --- | --- |
| Transport | MCP · Streamable HTTP |
| Server | `https://mcp.estleg.ee/mcp` |
| Bearer token field | Enter just the key |
| If using a custom HTTP header instead | `Authorization: Bearer <key>` |

Choose one authentication method. Replace the placeholder in the client's secure settings. Keep the key out of URLs, conversations, screenshots and source control. Google sign-in opens the account. MCP calls require a separate key. An OAuth-only client cannot use this key directly.

## Test and troubleshoot

Refresh the client's tool list. Ask it to run `source_status()` and display each source date. The [health check](https://mcp.estleg.ee/healthz) only confirms service availability.

| Symptom | Action |
| --- | --- |
| `401` | Check status and expiry in your account. Make sure `Bearer` appears only once in the header. |
| `429` | Wait for the interval in `Retry-After` and reduce the request rate. |
| `503` | Check service health and retry later. |
| `source_status` is missing | Check the server URL. The local `main` server has a smaller tool set. |
| The key was lost, exposed or never saved | Revoke it immediately in [your account](https://estleg.ee/), reapply and replace it in every client. |

[Web guide in Estonian](https://estleg.ee/kasutamine) · [Account deletion and privacy](privacy.md) · [Administrator guide](operations.md)

---

Next → [MCP tools and worked examples](tools.md)
