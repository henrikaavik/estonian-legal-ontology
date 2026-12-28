"""Build release-specific derivative files into an empty output volume.

Run once before signing a candidate, never in the daily read-only check.
The output contains the exact samples that the regression suite rebuilds.
"""

import argparse
import json
import shutil
from pathlib import Path

from estleg import build_legal_benchmark as benchmark
from estleg import generate_kov_state_similarity as similarity
from estleg import generate_similarity_index as municipal
from estleg import serialize_tabular
from estleg.validate_all import jsonld_file_count
from ops.quality import digest


def build(root: Path, dest: Path):
    dest.mkdir(exist_ok=False)
    krr = dest / "krr_outputs"
    krr.mkdir()
    source = root / "krr_outputs"
    if source.resolve() != municipal.KRR_DIR.resolve():
        raise ValueError("Municipal index must use this release's source mount")
    for rel in (
        "data/ehak/historical_municipalities.jsonld",
        "data/rk_iri_collisions.json",
        "data/ehak/municipalities.json",
        "data/ehak/counties.json",
        "data/annotations/seed_annotations.json",
    ):
        if not (root / rel).is_file():
            raise FileNotFoundError(rel)
    serialize_tabular.serialize(krr_dir=source, out_dir=krr / "exports", write_parquet=False)
    sample = dest / "eval/benchmark/sample"
    if benchmark.main(["--krr", str(source), "--out", str(sample), "--sample-per-task", "200"]):
        raise RuntimeError("Benchmark generation failed")
    municipal.run_kov_similarity_pass(index_only_dir=krr / "similarity")
    index = similarity.build_index(source)
    similarity.write_outputs(index, krr, update_report=False)
    report = krr / similarity.REPORT_RELPATH
    report.parent.mkdir(exist_ok=True)
    report.write_text(
        json.dumps(similarity.merge_into_report({}, index), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print("Release samples, similarity index and report ready")


def catalogue(doc, count):
    """Update only the two file counts in the independent server catalog."""
    if count <= 0:
        raise ValueError("Empty file inventory")
    (dist,) = [
        row
        for row in doc["dcat:distribution"]
        if row.get("dcterms:title") == "JSON-LD ontology files (complete dataset)"
    ]
    dist["estleg:fileCount"] = count
    doc["estleg:statistics"]["estleg:totalFiles"] = count
    return doc


def seal(src: Path, data: Path, dest: Path):
    """Seal once after review. The daily jobs never regenerate their own references."""
    manifest = dest / "checks.json"
    if manifest.exists():
        raise FileExistsError(manifest)
    for rel in (
        "krr_outputs/exports/laws.csv",
        "krr_outputs/similarity/kov_similarity_index.json",
        "eval/benchmark/sample/manifest.json",
        "krr_outputs/" + similarity.REPORT_RELPATH,
        "krr_outputs/" + similarity.INDEX_RELPATH,
    ):
        if not (dest / rel).stat().st_size:
            raise ValueError(f"Empty derivative: {rel}")
    for path in (src / "data").rglob("*"):
        if path.is_file() and digest(path) != digest(data / path.relative_to(src / "data")):
            raise ValueError("Cannot replace a released data file")
    shutil.copytree(data, dest / "data")
    metadata = src / "metadata.jsonld"
    doc = catalogue(json.loads(metadata.read_bytes()), jsonld_file_count(src / "krr_outputs"))
    (dest / "metadata.jsonld").write_text(
        json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    files = {f.relative_to(dest).as_posix(): digest(f) for f in dest.rglob("*") if f.is_file()}
    manifest.write_text(
        json.dumps(
            dict(
                snapshot=digest(src / "SHA256SUMS"),
                original_catalogue=digest(metadata),
                files=files,
            ),
            sort_keys=True,
            indent=2,
        ),
        encoding="utf-8",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("dest", type=Path)
    parser.add_argument("--seal", type=Path, help="Path to the read-only original snapshot")
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    if args.seal:
        seal(args.seal, args.data, args.dest)
    else:
        build(Path.cwd(), args.dest)
