"""Read the actual EstLeg mounts. Publish only bounded metrics to the admin app.

Runs on the Docker host. Never mount Docker or the legal corpus into the web app.
"""

from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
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


def summary():
    page = mount(instance("admin"), "/app", "admin/builds") / "data-status.json"
    try:
        release = layout()
        info = active(release)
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


def command(release, name, args):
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
        "estleg-verify-" + name,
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
    mounts = [
        (WORK / "code", "/work"),
        (WORK / "deps", "/deps"),
        (WORK / "checks-deps", "/test-deps"),
        (src / "krr_outputs", "/work/krr_outputs"),
        (src / "metadata.jsonld", "/work/metadata.jsonld"),
        (src / "data", "/work/data"),
    ]
    for path, target in mounts:
        cmd.extend(["--mount", f"type=bind,src={path},dst={target},readonly"])
    return cmd + [image, "python", "-Bu", *args]


def overdue(log):
    """Extract only fixed-format freshness metrics, never filenames or arbitrary logs."""
    items = []
    limit = re.search(r"laws .budget (\d+)d", log)
    if limit:
        for name, day, age in re.findall(
            r"^    (\w{1,12}): kehtiv=([0-9-]{10}), (\d+)d", log, re.M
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
                    rc = sp.run(
                        command(release, name, args), stdout=out, stderr=sp.STDOUT, timeout=5400
                    ).returncode
                except sp.TimeoutExpired:
                    sp.run(["docker", "stop", "-t", "5", "estleg-verify-" + name], timeout=30)
                    raise
        state["status"] = "pass" if rc == 0 else "failed"
        if name in ("schema", "fidelity", "freshness") and (
            rc == 2 or b"WARNING" in log.read_bytes().upper()
        ):
            state["status"] = "unverified" if rc != 1 else "failed"
        if rc in (125, 126, 127, 137):
            state["status"] = "resource" if rc == 137 else "error"
        if name == "freshness":
            state["overdue"] = overdue(log.read_text())
        if name == "json":
            state.update(validation_metrics(log))
            if rc == 0 and not state.get("files"):
                state["status"] = "error"
    except (OSError, ValueError, sp.SubprocessError, RuntimeError) as exc:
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
            "-m",
            "corpus",
        ],
    }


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
                "freshness": ["scripts/check_rt_staleness.py", "--fetch"],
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
        results = []
        for name, args in jobs.items():
            if layout() != release:
                raise RuntimeError("Release changed during checks")
            results.append(validate(release, name, args))
        if not all(results):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
