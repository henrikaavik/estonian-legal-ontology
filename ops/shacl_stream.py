"""Convert a complete SHACL bucket into a flat graph, without a Python graph in RAM."""

import argparse
from itertools import islice
import json
from pathlib import Path

import pyoxigraph as ox
from rdflib import Graph, Literal, Namespace, RDF, SH, URIRef

from estleg.estleg_common import NS
from estleg.serialize_corpus import _peek_jsonld_context, iter_graph_nodes
from estleg.shacl_validate_all import KRR, SHAPES, collect_files
from estleg.validate_combined_standalone import EXPECTED_CLASS_FLOORS


def emit(stream, base, **source):
    quads = ox.parse(
        **source,
        format=ox.RdfFormat.JSON_LD,
        base_iri=base.as_uri(),
        without_named_graphs=True,
        rename_blank_nodes=True,
    )
    ox.serialize(quads, output=stream, format=ox.RdfFormat.N_TRIPLES)


def export(bucket, out):
    combined = bucket == "combined"
    files = [KRR / "combined_ontology.jsonld"] if combined else collect_files(bucket, krr=KRR)
    if (
        bucket == "kov"
        and not (KRR.parent / "data/ehak/historical_municipalities.jsonld").is_file()
    ):
        raise ValueError("Missing historical municipal register")
    if not any(path.name != "controlled_vocabulary.jsonld" for path in files):
        raise ValueError(f"No inputs for {bucket}")
    count = 0
    with (out / "data.nt").open("wb") as stream:
        for i, path in enumerate(files):
            if i % 1000 == 0:
                print(f"{bucket}: {i}/{len(files)}", flush=True)
            try:
                if combined:
                    context = _peek_jsonld_context(path)
                    if not context:
                        raise ValueError("Missing context")
                    nodes = iter_graph_nodes(path)
                    while batch := list(islice(nodes, 2000)):
                        payload = json.dumps(
                            {"@context": context, "@graph": batch}, ensure_ascii=False
                        ).encode()
                        emit(stream, path, input=payload)
                else:
                    emit(stream, path, path=path)
            except Exception as exc:
                raise ValueError(f"Unable to convert {path}") from exc
    schema = set()
    with (out / "data.nt").open("rb") as stream:
        for line in stream:
            count += 1
            if b" <http://www.w3.org/2000/01/rdf-schema#" in line:
                if line.split(b" ", 2)[1] in SCHEMA_PREDICATES:
                    schema.add(line)
    if not count:
        raise ValueError("Empty graph")
    (out / "schema.nt").write_bytes(b"" if combined else b"".join(sorted(schema)))
    print(f"{bucket}: {count} statements, {len(schema)} schema statements")


SCHEMA_PREDICATES = {
    f"<http://www.w3.org/2000/01/rdf-schema#{name}>".encode()
    for name in ("subClassOf", "subPropertyOf", "domain", "range")
}


def combined_evidence(path):
    # Materialise just the two predicates needed by the standalone policy.
    stub = ox.NamedNode(NS + "isStubNode")
    rdf_type = ox.NamedNode(str(RDF.type))
    classes = {ox.NamedNode(NS + key.split(":", 1)[1]): set() for key in EXPECTED_CLASS_FLOORS}
    stubs = set()
    for q in ox.parse(path=path, format=ox.RdfFormat.N_TRIPLES):
        if (
            q.predicate == stub
            and isinstance(q.object, ox.Literal)
            and q.object.value in ("true", "1")
        ):
            stubs.add(URIRef(q.subject.value))
        elif q.predicate == rdf_type and q.object in classes:
            classes[q.object].add(q.subject)
    for name, floor in EXPECTED_CLASS_FLOORS.items():
        count = len(classes[ox.NamedNode(NS + name.split(":", 1)[1])])
        print(f"{name}: {count} instances (minimum {floor})")
        if count < floor:
            raise ValueError(f"{name} below release floor")
    return stubs


def check(bucket, out, *, jena_exit=None):
    """Fail closed on missing reports, any warning, or any non-exempt result."""
    report = Graph().parse(out / "results.ttl", format="turtle")
    (root,) = report.subjects(RDF.type, SH.ValidationReport)
    (conforms,) = report.objects(root, SH.conforms)
    results = set(report.subjects(RDF.type, SH.ValidationResult))
    if set(report.objects(root, SH.result)) != results or conforms != Literal(not results):
        raise ValueError("Inconsistent SHACL report")
    if jena_exit is not None and jena_exit != int(bool(results)):
        raise ValueError("Jena exit disagrees with SHACL report")
    if bucket == "combined":
        stubs = combined_evidence(out / "data.nt")
        shapes = Graph().parse(SHAPES, format="turtle")
        exempt = {
            path
            for shape in shapes.subjects(Namespace(NS).graphClosureExempt, Literal(True))
            for path in shapes.objects(shape, SH.path)
        }
        # Exactly the existing standalone exception: missing enum on a closure stub.
        skipped = {
            r
            for r in results
            if report.value(r, SH.focusNode, any=False) in stubs
            and report.value(r, SH.resultPath, any=False) in exempt
            and report.value(r, SH.sourceConstraintComponent, any=False)
            == SH.MinCountConstraintComponent
        }
        print(f"Exempt stub classifiers: {len(skipped)}")
        results -= skipped
    if results:
        for result in list(results)[:5]:
            print(report.value(result, SH.resultPath), report.value(result, SH.resultMessage))
        raise ValueError(f"{len(results)} SHACL results")
    print("SHACL PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--jena-exit", type=int, choices=(0, 1))
    parser.add_argument("bucket")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    if args.check:
        check(args.bucket, args.out, jena_exit=args.jena_exit)
    else:
        export(args.bucket, args.out)
