"""Reject tracked runtime data, credentials and generated datasets, even if force-added."""

from pathlib import PurePosixPath
import subprocess
import sys


def prohibited(path: str) -> bool:
    p = PurePosixPath(path.lower())
    if str(p) in {
        ".markdownlint.json",
        "eval/benchmark/item.schema.json",
        "eval/gold_sets/item.schema.json",
        "tests/fixtures/text_fidelity_shapes.ttl",
    }:
        return False
    if p.parts[0] in {
        "krr_outputs",
        "data",
        "releases",
        "archive",
        "tdb2",
        "grants",
        "accounts",
        "usage",
        "updater",
        "backups",
        "snapshots",
        "reports",
    }:
        return True
    if p.parts[:2] in {("tests", "golden_facts"), ("tests", "fixtures")}:
        return True
    if p.name == ".env" or (p.name.startswith(".env.") and p.name != ".env.example"):
        return True
    if p.suffix in {
        ".json",
        ".jsonl",
        ".jsonld",
        ".rdf",
        ".csv",
        ".xml",
        ".parquet",
        ".tsv",
        ".nq",
        ".nt",
        ".trig",
        ".sqlite",
        ".sqlite3",
        ".db",
        ".gz",
        ".zip",
        ".zst",
        ".tar",
        ".bz2",
        ".xz",
        ".pem",
        ".key",
        ".p12",
        ".pfx",
        ".jks",
    }:
        return True
    return p.suffix == ".ttl" and p.parts[0] != "shacl"


def main() -> int:
    paths = subprocess.check_output(["git", "ls-files", "-z"]).decode().split("\0")
    blocked = [p for p in paths if p and prohibited(p)]
    if blocked:
        print(f"Found {len(blocked)} prohibited data or key files", file=sys.stderr)
        for path in blocked[:20]:
            print(repr(path), file=sys.stderr)
        return 1
    print("Source tree policy passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
