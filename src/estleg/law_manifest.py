"""Round-trip RT law listings without conflating acts that share a title.

The manifest keeps the official title for readers. An optional lawKey
preserves the generator's separate slug and prefix owner across refreshes.
"""

from __future__ import annotations

import json
from pathlib import Path

from estleg.estleg_common import slugify
from estleg.riigiteataja_common import BASE_URL


def load_law_list_from_manifest(manifest_path: Path) -> dict[str, dict]:
    """Read a previously-emitted manifest and reconstruct an ``all_laws``-like dict.

    The returned shape matches what ``get_all_laws`` produces
    (``{title: {"gid", "tid", "url", "kehtivus", "lyhend"}}``) so the rest
    of ``main()`` can run unchanged. Only the act *list* is replayed —
    the per-act XML is still fetched live (keyed on the recorded
    ``terviktekstId`` so a snapshot edition that has since changed misses
    the cache). The ``outputsAll`` block is preferred; ``outputs`` /
    ``outputsGenerated`` are accepted as fallbacks for older manifests.

    Raises ``ValueError`` when the manifest is missing, unreadable, or
    carries no usable act list.
    """
    if not manifest_path.exists():
        raise ValueError(f"Manifest not found: {manifest_path}")
    try:
        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)
    except (json.JSONDecodeError, OSError) as exc:
        raise ValueError(f"Cannot read manifest {manifest_path}: {exc}") from exc
    if not isinstance(manifest, dict):
        raise ValueError(f"Manifest {manifest_path} is not a JSON object")

    entries = None
    for key in ("outputsAll", "outputsGenerated", "outputs"):
        candidate = manifest.get(key)
        if isinstance(candidate, list) and candidate:
            entries = candidate
            break
    if not entries:
        raise ValueError(
            f"Manifest {manifest_path} has no outputsAll/outputsGenerated/outputs list"
        )

    all_laws: dict[str, dict] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        title = entry.get("title")
        if not isinstance(title, str) or not title:
            continue
        url = entry.get("sourceUrl") or ""
        if isinstance(url, str) and url.startswith(BASE_URL):
            url = url[len(BASE_URL):]
        key = entry.get("lawKey", title)
        if not isinstance(key, str) or not key or key in all_laws:
            raise ValueError(f"Invalid or duplicate law key in {manifest_path}: {key!r}")
        all_laws[key] = {
            **({"sourceTitle": title} if key != title else {}),
            "gid": "" if entry.get("globaalId") is None else str(entry.get("globaalId")),
            "tid": "" if entry.get("terviktekstId") is None else str(entry.get("terviktekstId")),
            "url": url,
            "kehtivus": (
                {"algus": entry["kehtivuseAlgus"]} if entry.get("kehtivuseAlgus") else {}
            ),
            "kehtivusAlgus": entry.get("kehtivuseAlgus"),
            "lyhend": entry.get("lyhend", ""),
        }
    if not all_laws:
        raise ValueError(
            f"Manifest {manifest_path} produced an empty law list (no usable entries)"
        )
    return all_laws


def load_committed_slug_map(manifest_path: Path) -> dict[str, str]:
    """Return ``{title: slug}`` from a manifest's ``outputsAll`` block.

    Feeds the freeze map for ``build_law_slug_map`` (#238) so already-committed
    collision suffixes never drift across snapshots. Missing/unreadable/empty
    manifests yield an empty map (never raises) — a fresh checkout then gets a
    pure gid-ordered, forward-stable assignment.
    """
    if not manifest_path.exists():
        return {}
    try:
        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}
    if not isinstance(manifest, dict):
        return {}
    entries = manifest.get("outputsAll")
    if not isinstance(entries, list):
        return {}
    mapping: dict[str, str] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        title = entry.get("lawKey", entry.get("title"))
        slug = entry.get("slug")
        if isinstance(title, str) and title and isinstance(slug, str) and slug:
            mapping[title] = slug
    return mapping


def _manifest_entry(
    title: str,
    info: dict,
    *,
    slug_override: str | None = None,
    status: str = "full",
    reason: str | None = None,
) -> dict:
    """Build a per-act manifest entry from an ``all_laws`` row.

    Issue #119: ``status`` records whether the act was modeled with a
    structured body (``full``), as an act-level stub (``stub``), or could
    not be fetched/parsed (``failed``); ``skipped`` means the act was not
    selected for (re)generation this run (e.g. ``missing-only`` and the
    file is already up to date). ``reason`` carries a short human note for
    non-``full`` statuses.
    """
    slug = slug_override if slug_override is not None else slugify(title)
    url = info.get("url") or ""
    source_url = (
        BASE_URL + url if isinstance(url, str) and url.startswith("/") else url
    )
    entry: dict = {
        "title": info.get("sourceTitle", title),
        **({"lawKey": title} if "sourceTitle" in info else {}),
        "slug": slug,
        "terviktekstId": info.get("tid"),
        "globaalId": info.get("gid"),
        "sourceUrl": source_url,
        "status": status,
    }
    if info.get("kehtivusAlgus"):
        entry["kehtivuseAlgus"] = info["kehtivusAlgus"]
    if reason:
        entry["reason"] = reason
    return entry
