#!/usr/bin/env sh
# Bind a verified release snapshot read-only. Never fetch data or modify the mount.
set -eu
export ESTLEG_CORPUS="${ESTLEG_CORPUS:-/corpus}"
for path in krr_outputs/INDEX.json krr_outputs/.cache/sources.sqlite3 SHA256SUMS; do
    if [ ! -s "$ESTLEG_CORPUS/$path" ]; then
        echo "EstLeg snapshot is missing $path" >&2
        exit 1
    fi
done
: "${ESTLEG_CORPUS_REF:?Set the release identifier}"
: "${ESTLEG_SNAPSHOT_SHA256:?Set the approved manifest digest}"
actual=$(sha256sum "$ESTLEG_CORPUS/SHA256SUMS")
if [ "${actual%% *}" != "$ESTLEG_SNAPSHOT_SHA256" ]; then
    echo "EstLeg snapshot manifest does not match the release" >&2
    exit 1
fi
(cd "$ESTLEG_CORPUS" && sha256sum --quiet -c SHA256SUMS)
exec estleg-mcp
