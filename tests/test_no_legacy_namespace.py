"""Check both the source tree and mounted server files for the retired namespace."""

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

# Files that legitimately retain the legacy string: historical records and this
# migration's own doc + state. Kept in lockstep with the migration excludes and
# the validate.yml guard step.
EXCLUDE = (
    "CHANGELOG.md",
    "docs/superpowers/plans",
    "docs/NAMESPACE_MIGRATION.md",
    "data/namespace_migration_state.json",
    # The migration machinery itself legitimately references the legacy host.
    # ``scripts/migrate_namespace.py`` is a runpy shim and holds no legacy
    # string; the REPLACEMENTS table lives in the src/ module (#687).
    "src/estleg/migrate_namespace.py",
    "tests/test_no_legacy_namespace.py",
    # The w3id/ redirect config exists to point the retired host at the new IRI.
    "w3id",
    ".github/workflows/validate.yml",
)


def _contains_host(path: Path) -> bool:
    needle = b"data.riik.ee"
    tail = b""
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            if needle in tail + chunk:
                return True
            tail = chunk[1 - len(needle) :]
    return False


def _scan(root: Path):
    # Fail on a missing or empty mount, even on a host with no Git metadata.
    if not (root / "krr_outputs/combined_ontology.jsonld").is_file():
        raise FileNotFoundError("combined_ontology.jsonld")
    for path in root.rglob("*"):
        rel = path.relative_to(root)
        if (
            rel.parts[0]
            in {
                ".git",
                ".venv",
                "venv",
                "node_modules",
                ".pytest_cache",
                ".ruff_cache",
                ".mypy_cache",
            }
            or "__pycache__" in rel.parts
        ):
            continue
        if any(rel == Path(ex) or Path(ex) in rel.parents for ex in EXCLUDE):
            continue
        if not path.is_symlink() and path.is_file() and _contains_host(path):
            yield rel.as_posix()


def test_namespace_mount_and_chunk_boundary(tmp_path):
    with pytest.raises(FileNotFoundError):
        list(_scan(tmp_path))
    (tmp_path / "krr_outputs").mkdir()
    name = "krr_outputs/combined_ontology.jsonld"
    (tmp_path / name).write_bytes(b"x" * (1024 * 1024 - 3) + b"data.riik.ee")
    (tmp_path / "CHANGELOG.md").write_text("data.riik.ee")
    assert list(_scan(tmp_path)) == [name]


@pytest.mark.corpus
def test_no_legacy_data_riik_ee_namespace():
    hits = list(_scan(REPO_ROOT))
    assert not hits, "Legacy data.riik.ee namespace still present in " + ", ".join(hits[:20])
