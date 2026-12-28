# syntax=docker/dockerfile:1
# estleg-mcp: remote (streamable-HTTP) MCP server over the Estonian Legal Ontology.
#
# The server reads one approved snapshot from a read-only /corpus bind mount.
FROM python:3.13-slim AS builder
COPY --from=ghcr.io/astral-sh/uv:0.11.5 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
WORKDIR /app
COPY pyproject.toml README.md ./
COPY estleg_mcp/ estleg_mcp/
COPY estleg_keys/ estleg_keys/
# Build a self-contained venv with the package + its HTTP extra (uvicorn).
RUN uv venv /app/.venv && \
    VIRTUAL_ENV=/app/.venv uv pip install --no-cache ".[http]"

FROM python:3.13-slim
RUN apt-get update && \
    apt-get install -y --no-install-recommends curl && \
    rm -rf /var/lib/apt/lists/*
RUN groupadd --system --gid 10001 estleg && \
    useradd --system --uid 10001 --gid estleg --home-dir /home/estleg \
      --create-home --shell /usr/sbin/nologin estleg
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod 0755 /usr/local/bin/entrypoint.sh
ENV PATH="/app/.venv/bin:$PATH" \
    HOME=/home/estleg \
    ESTLEG_TRANSPORT=http \
    ESTLEG_HOST=0.0.0.0 \
    ESTLEG_PORT=8000 \
    ESTLEG_CORPUS=/corpus
USER estleg:estleg
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD curl -fsS "http://127.0.0.1:${ESTLEG_PORT}/healthz" || exit 1
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
