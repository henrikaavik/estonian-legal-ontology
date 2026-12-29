"""Read the actual EstLeg mounts. Publish only bounded metrics to the admin app.

Runs on the Docker host. Never mount Docker or the legal corpus into the web app.
"""

from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess as sp
import tempfile
from zoneinfo import ZoneInfo

ROOT = Path("/srv/estleg")
WORK = ROOT / "quality"
TALLINN = ZoneInfo("Europe/Tallinn")
SOURCES = (
    "laws",
    "riik",
    "kov",
    "resolutions",
    "riigikogu",
    "eis",
    "oiguskantsler",
    "riigikohus",
    "eurlex",
    "curia",
)
INDEX = {
    "laws": ("INDEX.json", "generated"),
    "riik": ("regulations/riik/REGULATIONS_RIIK_INDEX.json", "kehtiv"),
    "kov": ("regulations/kov/REGULATIONS_KOV_INDEX.json", "kehtiv"),
    "eis": ("eelnoud/EELNOUD_INDEX.json", "generated"),
    "riigikohus": ("riigikohus/RIIGIKOHUS_INDEX.json", "generated"),
    "eurlex": ("eurlex/EURLEX_INDEX.json", "generated"),
    "curia": ("curia/CURIA_INDEX.json", "generated"),
    "resolutions": ("resolutions/RESOLUTIONS_INDEX.json", "generated"),
}
BUCKETS = ("curia", "riigikohus", "drafts", "eurlex", "sidecars", "laws", "kov")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read(path):
    return json.loads(path.read_bytes())


def save(path, data, *, web=False):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        out.write(json.dumps(data, ensure_ascii=False).encode())
        out.flush()
        os.fsync(out.fileno())
        if web:
            os.fchown(out.fileno(), 0, 10001)
            os.fchmod(out.fileno(), 0o640)
    os.replace(out.name, path)


def docker(*args):
    return sp.check_output(["docker", *args], text=True, timeout=20).strip()


def instance(service):
    names = docker("ps", "-a", "--filter", f"name=estleg-{service}-", "--format", "{{.Names}}")
    names = [
        name
        for name in names.splitlines()
        if re.fullmatch("estleg-" + service + "-[a-z0-9]+", name)
    ]
    if len(names) != 1:
        raise RuntimeError(f"Expected one EstLeg {service} instance")
    return names[0]


def mount(container, target, parent):
    paths = json.loads(docker("inspect", "-f", "{{json .Mounts}}", container))
    raw = next(x["Source"] for x in paths if x["Destination"] == target)
    p = Path(raw).resolve(strict=True)
    if not p.is_relative_to(ROOT / parent):
        raise ValueError(f"Unexpected {target} mount")
    return p


def layout():
    data = instance("data")
    root = mount(data, "/corpus", "releases")
    release = root.parent
    if root.name != "snapshot" or not re.fullmatch(r"[0-9]{8}(?:-[a-zA-Z0-9_-]+)?", release.name):
        raise ValueError("Unexpected release directory")
    if mount(data, "/graphs", "releases") != release / "graphs":
        raise RuntimeError("Graph inputs differ from release")
    return release


def date_field(value):
    return datetime.fromisoformat(value).isoformat() if value else None


def trial_info(state, baseline):
    result = {"status": "unavailable", "history": [], "sources": {}}
    try:
        attempt = read(state / "attempt.json")
        result["attempt"] = {
            "started": date_field(attempt["started"]),
            "status": attempt["status"]
            if attempt["status"] in ("running", "partial", "complete", "ok", "failed", "success")
            else "unknown",
        }
        latest = read(state / "latest.json")
        if (
            latest["baseline"] != baseline
            or latest["mode"] != "trial"
            or latest["published"] is not False
        ):
            result["status"] = "unmatched"
            return result
        result.update(
            status=latest["status"]
            if latest["status"] in ("partial", "complete", "ok", "success")
            else "unknown",
            started=date_field(latest["started"]),
            completed=date_field(latest["completed"]),
            records=int(latest["records"]),
            sections=int(latest["sections"]),
            gaps=sum(int(n) for n in latest["candidate_graph_gaps"].values()),
        )
        if re.fullmatch(r"trial-[0-9]{8}T[0-9]{12}", str(latest.get("run_id", ""))):
            result["run_id"] = latest["run_id"]
        for name in SOURCES:
            row = latest["sources"][name]
            state_name = row["status"]
            result["sources"][name] = {
                "status": state_name
                if state_name in ("fetched", "staged", "weekly_cache", "fallback")
                else "unknown",
                "waiting": row.get("error") == "awaiting_authorized_export",
                "as_of": datetime.fromisoformat(row["as_of"]).date().isoformat(),
                **{k: int(row.get(k, 0)) for k in ("records", "added", "changed", "missing")},
            }
            if name == "oiguskantsler" and state_name == "fetched":
                rotated = row.get("rotated", 0)
                if type(rotated) is int and 0 < rotated < 20:
                    result["sources"][name]["rotated"] = rotated
            if name == "riigikohus":
                # The dashboard counts changed documents, not file deletions.
                result["sources"][name]["changed"] += int(row.get("replaced", 0))
        for f in sorted(state.glob("trial-*/report.json"), reverse=True)[:2]:
            history = read(f)
            if history["baseline"] == baseline:
                result["history"].append(
                    {
                        "completed": date_field(history["completed"]),
                        "fallback": len(history["fallback"]),
                        "records": int(history["records"]),
                    }
                )
        previous = latest.get("previous_summary")
        if (
            previous
            and len(result["history"]) == 1
            and result["history"][0]["completed"] == result["completed"]
        ):
            result["history"].append(
                {
                    "completed": date_field(previous["completed"]),
                    "fallback": int(previous["fallback"]),
                    "records": int(previous["records"]),
                }
            )
    except (OSError, KeyError, TypeError, ValueError):
        result["status"] = "unavailable"
    return result


def active(release):
    corpus = release / "snapshot" / "krr_outputs"
    path = corpus / ".cache/sources.sqlite3"
    rows = {}
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("pragma trusted_schema=off")
        for name, day, count in db.execute("SELECT source,as_of,records FROM inventory"):
            if name in SOURCES:
                rows[name] = dict(
                    as_of=datetime.fromisoformat(day).date().isoformat(),
                    records=int(count),
                    graph=None,
                )
        sections = db.execute("SELECT COUNT(*) FROM sections").fetchone()[0]
    for name, (file, field) in INDEX.items():
        if name in rows and (corpus / file).is_file():
            rows[name]["graph"] = (
                datetime.fromisoformat(read(corpus / file)[field]).date().isoformat()
            )
    counts = read(release / "graphs/counts.json")
    return dict(
        release=release.name,
        sources=rows,
        records=sum(r["records"] for r in rows.values()),
        sections=sections,
        graphs=len(counts),
        quads=sum(counts.values()),
    )


def candidate_info(release, trial):
    """Expose counters and fixed flags only, never container logs or files."""
    path = ROOT / "candidates/status.json"
    if not path.is_file():
        return None
    try:
        job = read(path)
        phase = job["stage"]
        if phase not in {
            "building",
            "checking",
            "probing",
            "archiving",
            "held",
            "review",
            "failed",
        }:
            raise ValueError("Invalid phase")
        output = dict(stage=phase, updated=date_field(job["updated"]))
        name = job.get("candidate")
        if name:
            if not re.fullmatch(r"[0-9]{8}-[0-9a-f]{12}", name) or not re.fullmatch(
                r"[0-9]{8}(?:-[a-zA-Z0-9_-]{1,70})?", job["base"]
            ):
                return None
            if (
                job["base"] != release.name
                or job.get("trial") != trial.get("run_id")
                or trial.get("attempt", {}).get("started") != trial.get("started")
            ):
                output["stage"] = "stale"
            results = ROOT / "candidates/runtime" / name / "reports" / name
            output.update(
                candidate=name,
                base=job["base"],
                total=18,
                passed=int(job.get("passed", 0)),
                tests=int(job.get("tests", 0)),
                rollback=job.get("rollback") is True,
            )
            if phase in ("checking", "probing", "archiving") and results.is_dir():
                keys = {**validation_jobs("daily"), **validation_jobs("gates")}
                checks = {
                    k: read(results / (k + ".json"))
                    for k in keys
                    if (results / (k + ".json")).is_file()
                }
                output["passed"] = sum(c.get("status") == "pass" for c in checks.values())
                output["tests"] = int(checks.get("invariants", {}).get("passed", 0))
        allowed = {
            "partial_trial",
            "eis_fallback",
            "eis_missing",
            "oiguskantsler_fallback",
            "oiguskantsler_missing",
            "mcp_split",
            "json_review",
            "xml_review",
            "eurlex_titles",
            "checks_incomplete",
            "tests_incomplete",
            "rollback_unverified",
            "low_space",
            "catalogue",
            "new_graphs_required",
            "build_failed",
            "old_observation",
            "stale_trial",
            "expired_cache",
            "superseded_trial",
            "missing_rt_inventory",
            "baseline_changed",
        }
        output["reasons"] = sorted(allowed.intersection(job.get("reasons", [])))
        if name and job["base"] != release.name and "baseline_changed" not in output["reasons"]:
            output["reasons"].append("baseline_changed")
        return output
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {"stage": "failed", "reasons": ["build_failed"]}


def summary():
    page = mount(instance("admin"), "/app", "admin/builds") / "data-status.json"
    try:
        release = layout()
        info = active(release)
        info["mcp_aligned"] = (
            mount(instance("mcp-http"), "/corpus", "releases") == release / "snapshot"
        )
        info["fuseki_aligned"] = (
            mount(instance("fuseki"), "/db", "tdb2") == ROOT / "tdb2" / release.name
        )
        services = {}
        for role in ("data", "fuseki", "mcp-http", "updater"):
            value = docker(
                "inspect",
                "-f",
                "{{if .State.Running}}{{.State.Health.Status}}{{else}}stopped{{end}}",
                instance(role),
            )
            services[role] = (
                value if value in ("healthy", "starting", "unhealthy", "stopped") else "unknown"
            )
        state = mount(instance("updater"), "/state", "updater")
        trial = trial_info(state, read(release / "baseline.json"))
        report = candidate_info(release, trial)
        if report:
            trial["candidate"] = report
        checks = {}
        for f in (WORK / "reports" / release.name).glob("*.json"):
            checks[f.stem] = read(f)
        free = os.statvfs(release)
        data = dict(
            generated=now(),
            active=info,
            services=services,
            trial=trial,
            checks=checks,
            free_gib=round(free.f_bavail * free.f_frsize / 2**30, 1),
        )
        save(page, data, web=True)
    except Exception:
        save(page, dict(generated=now(), error=True), web=True)
        raise


def parity(release):
    if (
        mount(instance("mcp-http"), "/corpus", "releases") != release / "snapshot"
        or mount(instance("fuseki"), "/db", "tdb2") != ROOT / "tdb2" / release.name
    ):
        raise ValueError("MCP and TDB2 mounts do not match the data release")
    info = active(release)
    if set(info["sources"]) != set(SOURCES) or info["graphs"] != 7:
        raise ValueError("Incomplete source inventory")
    day = info["sources"]["laws"]["as_of"]
    script = WORK / "code/src/estleg/check_rt_release.py"
    sp.run(
        [
            "docker",
            "exec",
            "-i",
            instance("data"),
            "python",
            "-",
            "--as-of",
            day,
            "--krr-dir",
            "/corpus/krr_outputs",
            "--fuseki-host",
            instance("fuseki"),
        ],
        input=script.read_bytes(),
        check=True,
        timeout=300,
    )


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_inputs(release, *, directory=None):
    """Bind supplemental registries, catalog and frozen samples to one release."""
    root = directory if directory is not None else WORK / "inputs" / release.name
    if not root.is_dir():
        return None
    src = release / "snapshot"
    manifest = read(root / "checks.json")
    if manifest["snapshot"] != digest(src / "SHA256SUMS"):
        raise ValueError("Check inputs were built for another dataset")
    files = {
        f.relative_to(root).as_posix(): digest(f)
        for f in root.rglob("*")
        if f.is_file() and f != root / "checks.json"
    }
    if files != manifest["files"]:
        raise ValueError("Changed check input")
    # Additional reference tables are allowed, replacing any released data is not.
    for path in (src / "data").rglob("*"):
        if path.is_file() and files.get(path.relative_to(src).as_posix()) != digest(path):
            raise ValueError("Reference data differs from active release")
    if digest(src / "metadata.jsonld") != manifest["original_catalogue"]:
        raise ValueError("Changed release catalog")
    # The server catalogue may only repair the two file counts, which
    # validate_all then recomputes independently against the active tree.
    embedded = read(src / "metadata.jsonld")
    current = read(root / "metadata.jsonld")

    def counts(doc):
        (dist,) = [
            d
            for d in doc["dcat:distribution"]
            if d.get("dcterms:title") == "JSON-LD ontology files (complete dataset)"
        ]
        return doc["estleg:statistics"].pop("estleg:totalFiles"), dist.pop("estleg:fileCount")

    counts(embedded)
    counts(current)
    if embedded != current:
        raise ValueError("Unexpected change to catalog metadata")
    return root


def container_name(name):
    prefix = "estleg-verify-" if WORK == ROOT / "quality" else "estleg-check-release-"
    return prefix + name


def reference_date(inputs):
    """Reproduce frozen samples with the date used when they were built."""
    benchmark = read(inputs / "eval/benchmark/sample/manifest.json")["evaluation_date"]
    similarity = read(inputs / "krr_outputs/similarity/kov_state_similarity_index.json")["generated"]
    if (
        not isinstance(benchmark, str)
        or benchmark != similarity
        or datetime.fromisoformat(benchmark).date().isoformat() != benchmark
        or benchmark > datetime.now(TALLINN).date().isoformat()
    ):
        raise ValueError("Invalid or conflicting reference build dates")
    return benchmark


def command(release, name, args, *, scratch=None):
    src = release / "snapshot"
    image = (WORK / "python-image").read_text().strip()
    if not re.fullmatch(r"python:[\w.-]+@sha256:[0-9a-f]{64}", image):
        raise ValueError("Expected the pinned image of the data service")
    net = "bridge" if name in ("schema", "fidelity", "freshness") else "none"
    cmd = [
        "docker",
        "run",
        "--rm",
        "--name",
        container_name(name),
        "--network",
        net,
        "--read-only",
        "--security-opt=no-new-privileges",
        "--cap-drop=ALL",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,size=384m",
        "--memory=5g",
        "--memory-swap=5g",
        "--cpus=1.25",
        "--pids-limit=100",
        "--user=10001:10001",
        "-e",
        "PYTHONPATH=/work:/work/src:/deps:/test-deps",
        "-e",
        "HOME=/tmp",
        "-w",
        "/work",
    ]
    inputs = check_inputs(release)
    reference = inputs or src
    mounts = [
        (WORK / "code", "/work"),
        (WORK / "deps", "/deps"),
        (WORK / "checks-deps", "/test-deps"),
        (src / "krr_outputs", "/work/krr_outputs"),
        (reference / "metadata.jsonld", "/work/metadata.jsonld"),
        (reference / "data", "/work/data"),
    ]
    if inputs and name == "invariants":
        # check_inputs has verified the reference digests. The release observation
        # and network freshness gates keep their own dates.
        cmd.extend(["-e", "ESTLEG_CHECK_INPUTS=/inputs"])
        cmd.extend(["-e", "ESTLEG_BUILD_EVALUATION_DATE=" + reference_date(inputs)])
        mounts.append((inputs, "/inputs"))
    if scratch is not None:
        cmd.extend(["--mount", f"type=bind,src={scratch},dst=/job"])
    for path, target in mounts:
        cmd.extend(["--mount", f"type=bind,src={path},dst={target},readonly"])
    return cmd + [image, "python", "-Bu", *args]


LARGE_GRAPHS = {"shacl-laws", "shacl-sidecars", "shacl-kov", "combined"}


def jena_command(name, scratch, *, inference=False):
    """Use the host's pinned Jena distribution in a networkless, bounded JVM."""
    image = (WORK / "java-image").read_text().strip()
    if not re.fullmatch(r"eclipse-temurin:[\w.-]+@sha256:[0-9a-f]{64}", image):
        raise ValueError("Expected the pinned Java image")
    jena = ROOT / "packages" / "apache-jena-6.4.0"
    # Keep temporary RDFS output outside the validator JVM's memory group.
    # Both processes have their own 5 GiB ceiling even on a tmpfs work volume.
    task = (
        'JVM_ARGS="-Xmx700m" /jena/bin/riot --rdfs=schema.nt --output=nt data.nt > inferred.nt\n'
        "test -s inferred.nt"
        if inference
        else """export JVM_ARGS="-Xmx3800m -XX:ActiveProcessorCount=2 -XX:+UseParallelGC"
f=data.nt
if test -s schema.nt; then
    test -s inferred.nt
    f=inferred.nt
fi
/jena/bin/shacl validate --shapes=/shapes/estonian_legal_shapes.ttl --data="$f" > results.ttl
"""
    )
    return [
        "docker",
        "run",
        "--rm",
        "--name",
        container_name(name),
        "--hostname",
        "localhost",
        "--network",
        "none",
        "--read-only",
        "--security-opt=no-new-privileges",
        "--cap-drop=ALL",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,size=128m",
        "--memory=5g",
        "--memory-swap=5g",
        "--cpus=1.25",
        "--pids-limit=100",
        "--user=10001:10001",
        "-e",
        "HOME=/tmp",
        "-e",
        "JENA_HOME=/jena",
        "--mount",
        f"type=bind,src={jena},dst=/jena,readonly",
        "--mount",
        f"type=bind,src={WORK / 'code/shacl'},dst=/shapes,readonly",
        "--mount",
        f"type=bind,src={scratch},dst=/job",
        "-w",
        "/job",
        image,
        "bash",
        "-ec",
        task,
    ]


def run_job(release, name, args, out):
    def execute(cmd):
        return sp.run(cmd, stdout=out, stderr=sp.STDOUT, timeout=5400).returncode

    if name not in LARGE_GRAPHS:
        return execute(command(release, name, args))
    scratch = WORK
    if shutil.disk_usage(WORK).free < 8 * 2**30:
        if WORK.parent != ROOT / "candidates/runtime":
            raise OSError("Insufficient scratch capacity for a complete graph")
        from ops.candidate_services import memory_available

        scratch = Path("/dev/shm")
        if memory_available() < 8 * 2**30 or shutil.disk_usage(scratch).free < 6 * 2**30:
            raise OSError("Insufficient scratch capacity for a complete graph")
    # The source and shapes stay read-only. Only ephemeral N-Triples and
    # the Turtle report cross container boundaries, one full bucket at a time.
    with tempfile.TemporaryDirectory(dir=scratch, prefix="shacl-") as tmp:
        os.chown(tmp, 10001, 10001)
        script = "ops/shacl_stream.py"
        job = [name.removeprefix("shacl-"), "/job"]
        rc = execute(command(release, name, [script, *job], scratch=tmp))
        if rc:
            return rc
        if (Path(tmp) / "schema.nt").stat().st_size:
            rc = execute(jena_command(name, tmp, inference=True))
            if rc:
                return rc
            if scratch != WORK:
                (Path(tmp) / "data.nt").unlink()
        rc = execute(jena_command(name, tmp))
        # Jena returns 1 for a complete negative report. The standalone
        # policy still has to inspect every result and enforce class floors.
        if rc not in (0, 1):
            return rc
        check = [script, "--check", "--jena-exit", str(rc), *job]
        return execute(command(release, name, check, scratch=tmp))


def overdue(log):
    """Extract only fixed-format freshness metrics, never filenames or arbitrary logs."""
    items = []
    limit = re.search(r"laws .budget (\d+)d", log)
    if limit:
        for name, day, age in re.findall(
            r"^    (\w{1,12}): (?:kehtiv|verified)=([0-9-]{10}), (\d+)d", log, re.M
        ):
            if int(age) > int(limit[1]):
                items.append(dict(name=name, day=day, age=int(age), limit=int(limit[1])))
    pattern = r"^  ([a-z-]+) \(budget (\d+)d\): [\w:]+?=([0-9-]{10}), (\d+)d"
    for name, budget, day, age in re.findall(pattern, log, re.M):
        if int(age) > int(budget):
            items.append(dict(name=name, day=day, age=int(age), limit=int(budget)))
    return items[:20]


def validation_metrics(log):
    """Emit only counts and recognised diagnostic categories, never record IDs."""
    metrics = {}
    patterns = {
        "unresolved": r"ERROR: (\d+) internal estleg: object references do not resolve",
        "extra": r"ERROR: combined_ontology.jsonld: (\d+) stale extra IDs",
        "catalogue": r"ERROR: metadata.jsonld: estleg:totalFiles=(\d+), expected (\d+)",
    }
    with log.open(errors="replace") as stream:
        for line in stream:
            if match := re.match(r"^(Files validated|Errors|Warnings): (\d+)", line):
                metrics[match[1].split()[0].lower()] = int(match[2])
            for key, pattern in patterns.items():
                if match := re.search(pattern, line):
                    metrics[key] = int(match[1])
                    if key == "catalogue":
                        metrics["expected"] = int(match[2])
    return metrics


def accuracy_gaps(log):
    """Only report recognised layers with insufficient adjudicated examples."""
    layers = (
        "altLabelFolds|competence|courtLinks|crossReferences|deontic|eurovoc|sanctions|targetGroup"
    )
    pattern = (
        rf"^- `({layers})`: .*? — insufficient "
        r"\(not enough adjudicated items \((\d+) < (\d+)\)\)$"
    )
    return [
        dict(layer=name, count=int(count), needed=int(needed))
        for name, count, needed in re.findall(pattern, log, re.M)
    ]


def corpus_metrics(log):
    """Read the pytest summary only. An incomplete run cannot certify a release."""
    last = log.strip().split("\n")[-1]
    return {
        key: int(value)
        for value, key in re.findall(r"(?:^|, )(\d+) (passed|skipped|failed)\b", last)
    }


def validate(release, name, args):
    dest = WORK / "reports" / release.name
    dest.mkdir(parents=True, mode=0o700, exist_ok=True)
    report = dest / (name + ".json")
    log = dest / (name + ".log")
    state = dict(started=now(), status="running")
    if report.is_file():
        last = read(report)
        if "completed" in last:
            state["previous"] = {k: last[k] for k in ("completed", "status")}
    save(report, state)
    try:
        if name == "parity":
            parity(release)
            rc = 0
        else:
            with log.open("wb") as out:
                try:
                    rc = run_job(release, name, args, out)
                except sp.TimeoutExpired:
                    sp.run(["docker", "stop", "-t", "5", container_name(name)], timeout=30)
                    raise
        state["status"] = "pass" if rc == 0 else "failed"
        if name in ("schema", "fidelity", "freshness") and (
            rc == 2 or b"WARNING" in log.read_bytes().upper()
        ):
            state["status"] = "unverified" if rc != 1 else "failed"
        if rc in (125, 126, 127, 137):
            state["status"] = "resource" if rc == 137 else "error"
        if name == "accuracy":
            state["insufficient"] = accuracy_gaps(log.read_text(errors="replace"))
        if name == "invariants":
            state.update(corpus_metrics(log.read_text(errors="replace")))
            if rc == 0 and (not state.get("passed") or state.get("skipped") or state.get("failed")):
                state["status"] = "unverified"
        if name == "freshness":
            details = log.read_text()
            state["fixture"] = "kohtud: offline fixture verified" in details
            state["overdue"] = overdue(details)
            state["changed_xml"] = re.findall(
                r"^  (PKS|KarS|PS): xml_bytes_changed$", details, re.M
            )
            state["matched_sections"] = sum(
                int(value)
                for value in re.findall(
                    r"^  (?:PKS|KarS|PS): matched_sections=(\d+)$", details, re.M
                )
            )
        if name == "json":
            state.update(validation_metrics(log))
            inputs = check_inputs(release)
            if inputs:
                state["release_catalogue"] = read(inputs / "metadata.jsonld")["estleg:statistics"][
                    "estleg:totalFiles"
                ]
                state["embedded_catalogue"] = read(release / "snapshot/metadata.jsonld")[
                    "estleg:statistics"
                ]["estleg:totalFiles"]
            if rc == 0 and not state.get("files"):
                state["status"] = "error"
    except (OSError, ValueError, KeyError, TypeError, sp.SubprocessError, RuntimeError) as exc:
        print(name, type(exc).__name__, flush=True)
        state["status"] = "error"
    state["completed"] = now()
    save(report, state)
    print(name, state["status"], flush=True)
    return state["status"] == "pass"


def reference_checks():
    # Versioned test inputs are kept on the host. Always score the mounted release.
    return {
        "coverage": [
            "scripts/check_text_fidelity.py",
            "--coverage",
            "--baseline",
            "reference/text_fidelity_baseline.json",
        ],
        "accuracy": [
            "scripts/eval_harness.py",
            "--gold-set",
            "eval/gold_sets",
            "--floors",
            "eval/accuracy_floors.json",
            "--current-corpus",
            "--gate",
        ],
        "typing": ["scripts/check_phantom_typing.py", "--all"],
        "invariants": [
            "-m",
            "pytest",
            "-p",
            "no:cacheprovider",
            "-q",
            "--tb=short",
            "-rs",
            "-m",
            "corpus",
        ],
    }


def validation_jobs(task):
    if task == "gates":
        jobs = {
            "json": ["scripts/validate_all.py"],
            "versions": ["scripts/link_amendment_versions.py", "--check"],
        }
        for bucket in BUCKETS:
            jobs["shacl-" + bucket] = ["scripts/shacl_validate_all.py", "--bucket", bucket]
        jobs["combined"] = ["scripts/validate_combined_standalone.py"]
        jobs.update(reference_checks())
    elif task == "daily":
        jobs = {
            "parity": [],
            "freshness": ["scripts/check_rt_staleness.py", "--fetch", "--release-inventory"],
            "schema": ["scripts/check_rt_staleness.py", "--schema-canary"],
            "fidelity": [
                "scripts/check_text_fidelity.py",
                "--sample",
                "25",
                "--seed",
                datetime.now(TALLINN).strftime("%G%V"),
            ],
        }
    else:
        jobs = {"parity": []}
    return jobs


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("task", choices=["summary", "daily", "gates", "parity"])
    task = parser.parse_args().task
    os.umask(0o077)
    if task == "summary":
        summary()
        return
    release = layout()
    group = "gates" if task == "gates" else "daily"
    with (WORK / (group + ".lock")).open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        jobs = validation_jobs(task)
        results = []
        for name, args in jobs.items():
            if layout() != release:
                raise RuntimeError("Release changed during checks")
            results.append(validate(release, name, args))
        if not all(results):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
