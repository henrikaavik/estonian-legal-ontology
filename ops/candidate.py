"""Build, qualify and archive EstLeg candidates without production write access."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date, datetime
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import tempfile

from ops import quality as q

HOME = q.ROOT / "candidates"
INDEX = "krr_outputs/.cache/sources.sqlite3"
GRAPHS = ("laws", "regulations", "riigikohus", "drafts", "eurlex", "curia", "enrichment-layers")
GIB = 1 << 30
RUN = re.compile(r"trial-([0-9]{8})T[0-9]{12}")
ID = re.compile(r"[0-9]{8}(?:-[a-zA-Z0-9_-]+)?")
HASH = re.compile(r"[0-9a-f]{64}")
RT = ("laws", "riik", "kov")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check_trial(state, base, today):
    attempt = q.read(state / "attempt.json")
    report = q.read(state / "latest.json")
    name = report["run_id"]
    match = RUN.fullmatch(name)
    require(match and match[1] == today.strftime("%Y%m%d"), "stale_trial")
    folder = state / name
    require(not folder.is_symlink() and (folder / "report.json").is_file(), "missing_trial")
    for f in ("sources.sqlite3", "report.json"):
        require((folder / f).is_file() and not (folder / f).is_symlink(), "invalid_trial_file")
    require(
        report == q.read(folder / "report.json") and report["baseline"] == base, "baseline_changed"
    )
    require(
        all(attempt[k] == report[k] for k in ("run_id", "started", "status")), "superseded_trial"
    )
    require(
        report["mode"] == "trial"
        and report["published"] is False
        and report["status"] in ("partial", "complete"),
        "incomplete_trial",
    )
    start, end = (datetime.fromisoformat(report[k]) for k in ("started", "completed"))
    require(
        start.tzinfo
        and end.tzinfo
        and start.astimezone(q.TALLINN).date() == today
        and name == start.astimezone(q.TALLINN).strftime("trial-%Y%m%dT%H%M%S%f")
        and start <= end <= datetime.now(q.TALLINN),
        "invalid_trial_time",
    )
    require(
        set(report["sources"]) == set(q.SOURCES) and report["baseline_rt_parity"] is True,
        "incomplete_trial",
    )
    gaps = report["candidate_graph_gaps"]
    require(
        set(gaps) == {s + "/" + layer for s in RT for layer in ("jsonld", "nquads")}
        and all(type(n) is int and n >= 0 for n in gaps.values())
        and (
            not any(gaps.values())
            or (
                HASH.fullmatch(report["index_sha256"])
                and (HOME / "inbox" / report["index_sha256"] / "ready.json").is_file()
            )
        ),
        "new_graphs_required",
    )
    require(
        HASH.fullmatch(report["index_sha256"])
        and q.digest(folder / "sources.sqlite3") == report["index_sha256"],
        "wrong_trial_digest",
    )
    blockers = []
    for s, row in report["sources"].items():
        age = (today - date.fromisoformat(row["as_of"])).days
        status = row["status"]
        require(
            row["records"] > 0
            and age >= 0
            and status in ("staged", "weekly_cache", "fetched", "fallback"),
            "invalid_observation",
        )
        if status == "fallback":
            blockers.append(s + "_fallback")
        elif status == "weekly_cache":
            require(s in ("riigikohus", "eurlex", "curia") and age < 7, "expired_cache")
        else:
            require(age == 0, "old_observation")
        if row.get("missing"):
            blockers.append(s + "_missing")
    require(
        sorted(report["fallback"])
        == sorted(s for s, row in report["sources"].items() if row["status"] == "fallback"),
        "inconsistent_fallback",
    )
    if report["status"] == "partial" or report["fallback"]:
        blockers.append("partial_trial")
    require(
        all(report["sources"][s]["as_of"] == today.isoformat() for s in RT), "missing_rt_inventory"
    )
    return folder, report, blockers


def file_map(folder):
    require(not folder.is_symlink() and folder.is_dir(), "unsafe_artifact")
    files = {}
    for p in folder.rglob("*"):
        require(not p.is_symlink() and (p.is_dir() or p.is_file()), "unsafe_artifact")
        if p.is_file() and p != folder / "SHA256SUMS":
            files[p.relative_to(folder).as_posix()] = p
    return files


def manifest(folder, expected, graphs=False):
    listing = folder / "SHA256SUMS"
    require(not listing.is_symlink() and q.digest(listing) == expected, "wrong_manifest")
    entries = {}
    for line in listing.read_text().splitlines():
        sha, name = line.split("  ", 1)
        require(name not in entries and HASH.fullmatch(sha), "malformed_manifest")
        entries[name] = sha
    files = file_map(folder)
    if graphs:
        files.pop("counts.json")
        require(set(entries) == {g + ".nq.gz" for g in GRAPHS}, "graph_set")
    require(files.keys() == entries.keys() and entries, "file_inventory")
    return entries


def verify(release, base):
    require(base["release"] == release.name and ID.fullmatch(release.name), "release_id")
    for name in ("snapshot", "graphs"):
        folder = release / name
        entries = manifest(folder, base[name], name == "graphs")
        for path, sha in entries.items():
            require(q.digest(folder / path) == sha, "checksum_failure")
    counts = q.read(release / "graphs/counts.json")
    require(
        set(counts) == {"https://w3id.org/estleg/graph/" + s for s in GRAPHS}
        and all(isinstance(n, int) and n > 0 for n in counts.values()),
        "invalid_counts",
    )


def write_file(path, data):
    if isinstance(data, bytes):
        path.write_bytes(data)
    else:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    os.chown(path, 0, 10001)
    path.chmod(0o640)


def seal(folder, *, graphs=False):
    entries = file_map(folder)
    if graphs:
        entries.pop("counts.json")
    lines = [f"{q.digest(entries[name])}  {name}\n" for name in sorted(entries)]
    path = folder / "SHA256SUMS"
    write_file(path, "".join(lines).encode())
    return q.digest(path)


def clone(source, dest, skip=()):
    """Independent files, no hard links into any live volume."""

    def omit(directory, files):
        return [f for f in files if (Path(directory) / f).relative_to(source).as_posix() in skip]

    shutil.copytree(source, dest, ignore=omit, symlinks=True)
    file_map(dest)
    for p in [dest, *dest.rglob("*")]:
        os.chown(p, 0, 10001)
        p.chmod(0o750 if p.is_dir() else 0o640)


def reviewed_source(report):
    """Only accept prepared RDF inputs pinned to this trial and its exact parent."""
    digest = report["index_sha256"]
    require(HASH.fullmatch(digest), "wrong_trial_digest")
    root = HOME / "inbox" / digest
    if not root.exists():
        require(not any(report["candidate_graph_gaps"].values()), "new_graphs_required")
        # A confirmed RIK file move preserves the IRI but changes the
        # document URL. Never combine either delta with last week's RDF.
        for source in ("riigikohus", "eurlex", "curia"):
            row = report["sources"][source]
            require(
                not any(row.get(k, 0) for k in ("added", "missing", "replaced")),
                "new_graphs_required",
            )
        return None
    require(root.resolve() == root and not (root / "ready.json").is_symlink(), "unsafe_artifact")
    ready = q.read(root / "ready.json")
    refs = root / "checks"
    require(
        ready["baseline"] == report["baseline"]
        and ready["trial"] == digest
        and ready["run_id"] == report["run_id"]
        and q.digest(refs / "checks.json") == ready["checks"],
        "unbound_evidence",
    )
    files = manifest(root / "snapshot", ready["snapshot"])
    require(all(q.digest(root / "snapshot" / p) == v for p, v in files.items()), "checksum_failure")
    file_map(refs)
    require(q.check_inputs(root, directory=refs), "unsealed_references")
    return root, refs, ready


def export_graphs(release):
    graphs = release / "graphs"
    graphs.mkdir()
    os.chown(graphs, 10001, 10001)
    cmd = q.command(release, "export", ["ops/candidate_graphs.py"], scratch=graphs)
    sp.run(cmd, check=True, timeout=10800)
    require(set(file_map(graphs)) == {"counts.json", *(s + ".nq.gz" for s in GRAPHS)}, "graph_set")
    for path in (graphs, *graphs.iterdir()):
        os.chown(path, 0, 10001)
        path.chmod(0o750 if path.is_dir() else 0o640)
    return seal(graphs, graphs=True)


def prepare(base, inputs, release, trial, report):
    """Reuse only graph artifacts with identical, verified RDF source files."""
    path = release / "snapshot"
    work = release.parent
    config = q.read(base / "baseline.json")
    verify(base, config)
    stage = reviewed_source(report)
    source, inputs, source_info = stage or (base, inputs, config)
    output = work / "materialized"
    output.mkdir()
    os.chown(output, 10001, 10001)
    cmd = q.command(source, "build", ["ops/candidate_data.py"], scratch=output)
    cmd[3:3] = ["--mount", f"type=bind,src={trial},dst=/trial,readonly"]
    sp.run(cmd, check=True, timeout=1800)
    require(set(file_map(output)) == {"derivation.json", "sources.sqlite3"}, "invalid_build_output")
    evidence = q.read(output / "derivation.json")
    release.mkdir()
    old = source / "snapshot"
    clone(old, path, (INDEX, "SHA256SUMS", "metadata.jsonld"))
    db = path / INDEX
    (output / "sources.sqlite3").replace(db)
    os.chown(db, 0, 10001)
    db.chmod(0o640)
    # Only the observation header changes. Never edit combined ontology or
    # individual provision dates to make a source look more recent.
    index = path / "krr_outputs/INDEX.json"
    laws = q.read(index)
    laws["generated"] = report["sources"]["laws"]["as_of"]
    write_file(index, laws)
    write_file(path / "metadata.jsonld", (inputs / "metadata.jsonld").read_bytes())
    # All JSON-LD files used by the seven slots must be byte-identical.
    original = manifest(old, source_info["snapshot"])
    snap = seal(path)
    fresh = manifest(path, snap)
    require(fresh.keys() == original.keys(), "unexpected_files")
    changed = {k for k in fresh if fresh[k] != original[k]}
    require(changed <= {INDEX, "krr_outputs/INDEX.json", "metadata.jsonld"}, "rebuild_graphs")
    if stage:
        graph_digest = export_graphs(release)
    else:
        clone(base / "graphs", release / "graphs")
        graph_digest = config["graphs"]
    new = dict(release=release.name, snapshot=snap, graphs=graph_digest)
    verify(release, new)
    write_file(release / "baseline.json", new)
    ref = f"snapshot-{release.name}-{snap[:12]}"
    write_file(release / "ref", (ref + "\n").encode())
    checker = (base / "check-data.py").read_text()
    for k in ("snapshot", "graphs"):
        require(checker.count(config[k]) == 1, "unexpected_integrity_checker")
        checker = checker.replace(config[k], new[k])
    previous_counts = q.digest(base / "graphs/counts.json")
    if previous_counts in checker:
        require(checker.count(previous_counts) == 1, "unexpected_counts_checker")
        checker = checker.replace(previous_counts, q.digest(release / "graphs/counts.json"))
    write_file(release / "check-data.py", checker.encode())
    # Frozen reference derivatives are carried only across identical graph sources.
    # Do not regenerate regression expectations from the values under test.
    target = q.WORK / "inputs" / release.name
    clone(inputs, target)
    checks = q.read(target / "checks.json")
    checks.update(snapshot=snap, original_catalogue=q.digest(path / "metadata.jsonld"))
    write_file(target / "checks.json", checks)
    require(q.check_inputs(release) == target, "unsealed_references")
    q.save(
        work / "derivation.json",
        dict(
            metadata=evidence,
            changed=sorted(changed),
            trial=report["index_sha256"],
            baseline=config,
            graph_inputs_unchanged=not stage,
            source=source_info,
        ),
    )
    return evidence


def jobs():
    return {**q.validation_jobs("daily"), **q.validation_jobs("gates")}


def check_groups(release):
    # The live parity check always targets the active mounts. Here parity
    # runs in a separate network namespace with a new database (see probe).
    tasks = jobs()
    tasks.pop("parity")
    first = [
        "freshness",
        "schema",
        "fidelity",
        "json",
        "versions",
        "typing",
        "coverage",
        "accuracy",
        "invariants",
    ]
    second = [k for k in tasks if k not in first]
    require(set(first + second) == tasks.keys(), "unknown_check")

    def group(names):
        for name in names:
            print(q.now(), name, flush=True)
            q.validate(release, name, tasks[name])

    # Never overlap two SHACL jobs. Bound worker concurrency on the shared host.
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(group, (first, second)))


def initialise(work):
    work.mkdir(parents=True, exist_ok=False)
    for name in ("code", "deps", "checks-deps", "java-image", "python-image"):
        (work / name).symlink_to(HOME / name)
    q.WORK = work


def start(today):
    from ops import release_switch

    base = q.layout()
    baseline = q.read(base / "baseline.json")
    inputs = q.check_inputs(base)
    require(inputs and baseline["release"] == base.name, "missing_baseline")
    updater = q.instance("updater")
    state = q.mount(updater, "/state", "updater")
    app = q.mount(updater, "/app", "updater/builds")
    require(q.read(app / "baseline.json") == baseline, "updater_baseline_changed")
    trial, report, blocks = check_trial(state, baseline, today)
    name = today.strftime("%Y%m%d") + "-" + report["index_sha256"][:12]
    work = HOME / "runtime" / name
    require(shutil.disk_usage(HOME).free >= 15 * GIB, "low_space")
    initialise(work)
    release = work / name
    q.save(work / "trial.json", report)
    q.save(work / "context.json", dict(parent=base.name, trial=trial.name, blockers=blocks))
    ticket = release_switch.parent_ticket(base, name)
    require(
        not ticket["split"] and ticket["mcp"]["snapshot"] == baseline["snapshot"],
        "mcp_baseline_changed",
    )
    q.save(work / "observed.json", ticket)
    print(q.now(), "materialize", name, flush=True)
    evidence = prepare(base, inputs, release, trial, report)
    print(q.now(), "materialized", evidence, flush=True)
    return release


def check_results(release, names=None):
    results = {}
    for key in names if names is not None else jobs():
        path = release.parent / "reports" / release.name / (key + ".json")
        if path.is_file():
            results[key] = q.read(path)
    return results


def assess(report, results, flags, evidence):
    """A complete rehearsal and approval to publish are separate decisions."""
    blockers = set(flags)
    if report["status"] == "partial" or report["fallback"]:
        blockers.add("partial_trial")
    if results.keys() != jobs().keys():
        blockers.add("checks_incomplete")
    for item in results.values():
        try:
            start, end = (datetime.fromisoformat(item[k]) for k in ("started", "completed"))
            valid = item.get("status") == "pass" and datetime.fromisoformat(
                report["completed"]
            ) <= start <= end <= datetime.now(q.TALLINN)
        except (ValueError, KeyError, TypeError):
            valid = False
        if not valid:
            blockers.add("checks_incomplete")
    inv = results.get("invariants", {})
    if inv.get("passed", 0) < 95 or inv.get("failed") or inv.get("skipped"):
        blockers.add("tests_incomplete")
    data = results.get("json", {})
    if not data.get("files") or data.get("errors") != 0 or data.get("warnings") != 0:
        blockers.add("json_review")
    if not data.get("release_catalogue") or data.get("release_catalogue") != data.get(
        "embedded_catalogue"
    ):
        blockers.add("catalogue")
    if results.get("freshness", {}).get("changed_xml"):
        blockers.add("xml_review")
    if evidence.get("eurlex", {}).get("title_review"):
        blockers.add("eurlex_titles")
    parity = results.get("parity", {})
    if parity.get("reviewed_links") != 84 or parity.get("rollback_reviewed_links") != 84:
        blockers.add("checks_incomplete")
    if (
        parity.get("status") != "pass"
        or not parity.get("rollback_ref")
        or not parity.get("ref")
        or parity.get("rollback_ref") == parity["ref"]
    ):
        blockers.add("rollback_unverified")
    return sorted(blockers)


def status(stage, release=None, *, reasons=(), **kw):
    record = dict(stage=stage, updated=q.now(), published=False, reasons=list(reasons), **kw)
    if release:
        context = q.read(release.parent / "context.json")
        results = check_results(release)
        record.update(
            candidate=release.name,
            base=context["parent"],
            trial=context["trial"],
            passed=sum(v.get("status") == "pass" for v in results.values()),
            total=len(jobs()),
            tests=results.get("invariants", {}).get("passed", 0),
        )
    q.save(HOME / "status.json", record)
    print(record["updated"], stage, flush=True)
    return record


def archive(release, decision):
    """Keep immutable compressed inputs, not a mutable live TDB2 directory."""
    work = release.parent
    vault = HOME / "archives"
    vault.mkdir(exist_ok=True)
    dest = vault / release.name
    require(not dest.exists(), "already_archived")
    q.save(work / "decision.json", decision)
    names = [
        release.name,
        "context.json",
        "trial.json",
        "derivation.json",
        "inputs",
        "reports",
        "decision.json",
        "rollback.json",
    ]
    with tempfile.TemporaryDirectory(dir=vault) as tmp:
        target = Path(tmp) / "candidate.tar.zst"
        sp.run(
            ["tar", "-C", str(work), "--zstd", "-cf", str(target), *names], check=True, timeout=1500
        )
        sp.run(
            ["tar", "-C", str(work), "--zstd", "--compare", "-f", str(target)],
            check=True,
            timeout=1500,
        )
        receipt = dict(
            name=release.name,
            sha256=q.digest(target),
            size=target.stat().st_size,
            decision=decision,
            version=1,
        )
        q.save(Path(tmp) / "receipt.json", receipt)
        target.chmod(0o400)
        os.replace(tmp, dest)
    return receipt


def verified_archive(name):
    require(ID.fullmatch(name) and "-" in name, "bad_archive_id")
    folder = HOME / "archives" / name
    path = folder / "candidate.tar.zst"
    receipt = q.read(folder / "receipt.json")
    require(
        not folder.is_symlink()
        and not path.is_symlink()
        and receipt["version"] == 1
        and receipt["name"] == name
        and path.stat().st_size == receipt["size"]
        and q.digest(path) == receipt["sha256"],
        "bad_archive_digest",
    )
    return path, receipt


def restore(name, dest):
    """Recover a verified edition to a fresh, isolated directory only."""
    from ops import release_switch

    path, receipt = verified_archive(name)
    dest = Path(dest)
    require(
        dest == HOME / "restored" / name
        and dest.resolve() == dest
        and not dest.exists()
        and not dest.is_symlink(),
        "unsafe_restore_target",
    )
    require(shutil.disk_usage(HOME).free >= 9 * GIB, "low_space")
    dest.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        root = Path(tmp)
        sp.run(
            ["tar", "-C", str(root), "--zstd", "--no-same-owner", "-xf", str(path)],
            check=True,
            timeout=1500,
        )
        file_map(root)
        rel = root / name
        require(q.read(root / "decision.json") == receipt["decision"], "incorrect_decision")
        ticket = q.read(root / "rollback.json")
        require(
            ticket["child"] == name
            and ticket["child_baseline"]
            == receipt["decision"]["release"]
            == q.read(rel / "baseline.json"),
            "incorrect_decision",
        )
        verify(rel, ticket["child_baseline"])
        release_switch.verify_parent(ticket)
        for tree in (rel, root / "inputs" / name):
            for p in (tree, *tree.rglob("*")):
                os.chown(p, 0, 10001)
                p.chmod(0o750 if p.is_dir() else 0o640)
        require(q.check_inputs(rel, directory=root / "inputs" / name), "unsealed_references")
        os.replace(root, dest)
    print("Restored without activation", name, flush=True)


def retain(latest):
    """Only retire old scratch archives created here. No release or live backup is touched."""
    vault = HOME / "archives"
    verified_archive(latest)
    for folder in vault.iterdir():
        name = folder.name
        if not re.fullmatch(r"[0-9]{8}-[0-9a-f]{12}", name) or name == latest:
            continue
        data, receipt = verified_archive(name)
        if (
            receipt["decision"]["published"] is not False
            or receipt["decision"]["approved"] is not False
        ):
            continue
        if set(data.parent.iterdir()) == {data, data.parent / "receipt.json"}:
            data.unlink()
            (data.parent / "receipt.json").unlink()
            data.parent.rmdir()


@contextmanager
def lock():
    with (HOME / "candidate.lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def confirm_parent(release):
    info = q.read(release.parent / "context.json")
    require(ID.fullmatch(info["parent"]), "invalid_parent")
    parent = q.ROOT / "releases" / info["parent"]
    state = q.ROOT / "updater" / ("state-" + parent.name)
    _, report, _ = check_trial(
        state, q.read(parent / "baseline.json"), datetime.now(q.TALLINN).date()
    )
    require(report == q.read(release.parent / "trial.json"), "trial_changed")
    return parent


def finish(release):
    from ops import candidate_services, release_switch

    parent = confirm_parent(release)
    work = release.parent
    report = q.read(work / "trial.json")
    evidence = q.read(work / "derivation.json")
    require(
        evidence["trial"] == report["index_sha256"]
        and evidence["baseline"] == q.read(parent / "baseline.json"),
        "unbound_evidence",
    )
    verify(release, q.read(release / "baseline.json"))
    require(q.check_inputs(release), "unsealed_references")
    ticket = q.read(work / "observed.json")
    require(
        ticket["base"] == evidence["baseline"] and ticket["child"] == release.name,
        "unbound_evidence",
    )

    def unchanged():
        return q.layout() == parent and release_switch.parent_ticket(parent, release.name) == ticket

    aligned = unchanged()
    if aligned:
        release_switch.rehearsal(ticket, release)
    status("probing", release)
    candidate_services.qualify(release, parent)
    confirm_parent(release)
    release_switch.verify_parent(ticket)
    ticket["detached"] = not (aligned and unchanged())
    ticket["child_baseline"] = q.read(release / "baseline.json")
    q.save(work / "rollback.json", ticket)
    results = check_results(release)
    flags = q.read(work / "context.json")["blockers"]
    if ticket["split"]:
        flags.append("mcp_split")
    if ticket["detached"]:
        flags.append("baseline_changed")
    reasons = assess(report, results, flags, evidence["metadata"])
    state = "held" if reasons else "review"
    meta = dict(
        candidate=release.name,
        base=parent.name,
        code=(HOME / "revision").read_text().strip(),
        completed=q.now(),
        stage=state,
        blockers=reasons,
        approved=False,
        published=False,
        release=q.read(release / "baseline.json"),
        checks=len(results),
        rollback=results["parity"]["rollback_ref"],
    )
    status("archiving", release)
    archive(release, meta)
    verified_archive(release.name)
    confirm_parent(release)
    if not ticket["detached"]:
        require(
            q.layout() == parent and release_switch.mcp_binding() == ticket["mcp"],
            "baseline_changed",
        )
    vault = HOME / "tickets"
    vault.mkdir(exist_ok=True, mode=0o700)
    q.save(vault / (release.name + ".json"), ticket)
    status(
        state,
        release,
        reasons=reasons,
        rollback=True,
        titles=evidence["metadata"]["eurlex"].get("title_review", 0),
    )
    require(work == HOME / "runtime" / release.name and not work.is_symlink(), "unsafe_scratch")
    shutil.rmtree(work)
    retain(release.name)
    if "checks_incomplete" in reasons:
        raise SystemExit(1)


def run_daily():
    today = datetime.now(q.TALLINN).date()
    # Avoid a duplicate build or a second set of checks for the same attempt.
    prior = HOME / "status.json"
    if prior.is_file():
        last = q.read(prior)
        state = q.mount(q.instance("updater"), "/state", "updater")
        attempt = q.read(state / "attempt.json")
        if (
            last.get("stage") in ("held", "review")
            and last.get("trial") == attempt.get("run_id")
            and last.get("base") == q.layout().name
            and str(last.get("trial", "")).startswith("trial-" + today.strftime("%Y%m%d"))
        ):
            _, receipt = verified_archive(last["candidate"])
            require(
                receipt["decision"]["release"]
                == q.read(HOME / "tickets" / (last["candidate"] + ".json"))["child_baseline"],
                "incorrect_decision",
            )
            if "checks_incomplete" in last.get("reasons", []):
                raise SystemExit(1)
            return
    status("building")
    release = start(today)
    status("checking", release)
    check_groups(release)
    finish(release)


def failed_scratch():
    # q.WORK is assigned only after successfully creating a brand new workdir.
    # Never select an existing workdir by a path supplied in a report.
    work = q.WORK
    if work.parent != HOME / "runtime" or work.is_symlink() or not work.is_dir():
        return
    if not re.fullmatch(r"[0-9]{8}-[0-9a-f]{12}", work.name):
        return
    # A Docker timeout can leave a bind in use. Preserve it for an operator.
    if q.docker("ps", "-q", "--filter", "name=estleg-check-release-") or q.docker(
        "ps", "-q", "--filter", "name=estleg-qualification-"
    ):
        return
    failures = HOME / "failures"
    failures.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=failures) as tmp:
        for item in ("context.json", "trial.json", "derivation.json", "reports"):
            p = work / item
            if p.exists() and not p.is_symlink():
                p.replace(Path(tmp) / item)
        os.replace(tmp, failures / (work.name + "-" + Path(tmp).name))
    shutil.rmtree(work)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("task", choices=["build", "restore"])
    parser.add_argument("--id")
    args = parser.parse_args()
    os.umask(0o077)
    with lock():
        if args.task == "restore":
            require(args.id and ID.fullmatch(args.id), "bad_archive_id")
            restore(args.id, HOME / "restored" / args.id)
            return
        try:
            with (q.ROOT / "quality/gates.lock").open("a") as gates:
                fcntl.flock(gates, fcntl.LOCK_EX)
                run_daily()
        except Exception as exc:
            status(
                "failed",
                reasons=[
                    str(exc)
                    if isinstance(exc, ValueError) and re.fullmatch("[a-z_]{1,48}", str(exc))
                    else "build_failed"
                ],
            )
            failed_scratch()
            raise


if __name__ == "__main__":
    main()
