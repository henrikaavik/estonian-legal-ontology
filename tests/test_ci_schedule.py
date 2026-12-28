"""Production checks belong to the EstLeg host. CI has no access to the snapshot."""

from pathlib import Path

import pytest
import yaml

from scripts.check_source_tree import prohibited

ROOT = Path(__file__).resolve().parents[1]


def test_validate_yml_is_source_only():
    workflow = (ROOT / ".github/workflows/validate.yml").read_text()
    spec = yaml.load(workflow, Loader=yaml.BaseLoader)
    assert "schedule" not in spec["on"]
    assert spec["permissions"] == {"contents": "read"}
    assert "scripts/check_source_tree.py" in workflow
    for cmd in (
        "git lfs",
        "validate_all.py",
        "shacl_validate_all.py",
        "check_rt_staleness.py",
        "--current-corpus",
        "ESTLEG_CORPUS",
        "git push",
        "secrets.",
    ):
        assert cmd not in workflow
    for name in ("daily", "gates", "summary"):
        timer = (ROOT / f"ops/estleg-quality@{name}.timer").read_text()
        assert "timers.target" in timer


@pytest.mark.parametrize(
    "filename",
    [
        "data/evidence.json",
        "krr_outputs/new",
        "secrets/key.pem",
        "release.nq.gz",
        ".env.prod",
        "nested/keys.db",
        "metadata.jsonld",
        "eval/benchmark/sample/x.jsonl",
        "records.jsonld",
        "backup.tar.zst",
    ],
)
def test_blocks_accidental_data_upload(filename):
    assert prohibited(filename)


@pytest.mark.parametrize(
    "filename",
    [
        "tests/test_loader.py",
        "shacl/schema.ttl",
        "docs/en/tools.md",
        "mcp_server/estleg_keys/static/keys.js",
    ],
)
def test_allows_source(filename):
    assert not prohibited(filename)
