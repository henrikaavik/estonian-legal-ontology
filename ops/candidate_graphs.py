"""Stream all seven graphs from a separately prepared JSON-LD input tree."""

import json
from pathlib import Path

from estleg import serialize_named_graphs as exporter
from ops import curia_projection


def export(root, dest):
    if any(dest.iterdir()):
        raise ValueError("Graph destination must be empty")
    counts = {}
    # Do not let an old combined .nq sidecar supersede the reviewed JSON-LD.
    overrides = {"combined_ontology.nq": root / "combined_ontology.jsonld"}
    for slot in exporter.SLOTS:
        files = exporter.resolve_slot_files(slot, root, overrides)
        if not files or any(path.suffix not in (".jsonld", ".json") for path in files):
            raise ValueError("Missing JSON-LD input for " + slot.name)
        rows = exporter.iter_slot_nquads(slot, root, overrides)
        if slot.name == "curia" and (root / "curia/curia_eu_evidence.json").exists():
            rows = curia_projection.project(rows, *curia_projection.load_evidence(root))
        n = exporter.write_nquads_gz(dest / (slot.name + ".nq.gz"), rows)
        if n <= 0:
            raise ValueError("Empty graph " + slot.name)
        counts[slot.graph_iri] = n
    (dest / "counts.json").write_text(json.dumps(counts, sort_keys=True))
    return counts


if __name__ == "__main__":
    root = Path("/work/krr_outputs")
    if not (root / "curia/curia_eu_evidence.json").is_file():
        raise ValueError("Missing reviewed CURIA evidence")
    export(root, Path("/job"))
