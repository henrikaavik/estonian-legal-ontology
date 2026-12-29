"""Private, bounded, short-lived test stack. No public ports or production keys."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import tempfile
import time
from uuid import uuid4

from ops import quality as q


def mount(path, dest, *, writable=False):
    return [
        "--mount",
        f"type=bind,src={path.resolve(strict=True)},dst={dest}" + ("" if writable else ",readonly"),
    ]


def container(name, memory, namespace=None):
    if not name.startswith("estleg-qualification-"):
        raise ValueError("Invalid test container name")
    network = "none" if not namespace else "container:" + namespace
    return [
        "docker",
        "run",
        "--rm",
        "--name",
        name,
        "--network",
        network,
        "--read-only",
        "--cap-drop",
        "ALL",
        "--security-opt=no-new-privileges",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,size=256m",
        "--user",
        "10001:10001",
        "--memory",
        memory,
        "--memory-swap",
        memory,
        "--cpus=1.5",
        "--pids-limit=170",
        "-e",
        "HOME=/tmp",
        "-w",
        "/tmp",
    ]


def image(kind):
    tag = (q.WORK / (kind + "-image")).read_text().strip()
    if not re.fullmatch(r"(?:python|eclipse-temurin):[\w.-]+@sha256:[0-9a-f]{64}", tag):
        raise ValueError("Unpinned container")
    return tag


def stop(name):
    if not re.fullmatch(r"estleg-qualification-[a-z]+-[0-9a-f]{12}", name):
        raise ValueError("Not a qualification container")
    if q.docker("ps", "-aq", "--filter", f"name=^/{name}$"):
        sp.run(["docker", "stop", "-t", "50", name], check=True, timeout=70, stdout=sp.DEVNULL)


def run(cmd, timeout, log):
    name = cmd[cmd.index("--name") + 1]
    try:
        sp.run(cmd, check=True, timeout=timeout, stdout=log, stderr=sp.STDOUT)
    finally:
        stop(name)


GIB = 1 << 30


def memory_available():
    fields = Path("/proc/meminfo").read_text().splitlines()
    return next(int(line.split()[1]) * 1024 for line in fields if line.startswith("MemAvailable:"))


@contextmanager
def trial_store():
    """Keep disposable indexes in private tmpfs only on an otherwise idle host."""
    free = shutil.disk_usage(q.WORK).free
    with tempfile.TemporaryDirectory(dir=q.WORK, prefix="probe-") as work:
        target = Path(work) / "test-tdb2"
        if free >= 11 * GIB:
            yield target
            return
        volatile = Path("/dev/shm")
        if (
            free < 5 * GIB
            or shutil.disk_usage(volatile).free < 6 * GIB
            or memory_available() < 9 * GIB
        ):
            raise ValueError("low_space")
        with tempfile.TemporaryDirectory(dir=volatile, prefix="estleg-jena-") as tmp:
            os.chown(tmp, 10001, 10001)
            (Path(work) / "volatile").symlink_to(tmp)
            yield target


def volatile_mount(db):
    p = db.parent / "volatile"
    if not p.is_symlink():
        return []
    root = p.resolve(strict=True)
    if root.parent != Path("/dev/shm") or not root.name.startswith("estleg-jena-"):
        raise ValueError("Bad scratch path")
    return mount(root, "/volatile", writable=True)


def load(graphs, target, log):
    """Use an empty, non-live directory for a new TDB2 import."""
    ram = volatile_mount(target)
    if (
        target.exists()
        or target.is_symlink()
        or shutil.disk_usage(target.parent).free < (5 if ram else 11) * GIB
    ):
        raise ValueError("low_space")
    target.mkdir(mode=0o700)
    os.chown(target, 10001, 10001)
    name = "estleg-qualification-load-" + uuid4().hex[:12]
    files = sorted(graphs.glob("*.nq.gz"))
    if len(files) != 7:
        raise ValueError("Expected seven graph files")
    if ram:
        # Only this throwaway store is split. The active TDB2 is never mounted.
        index = target / "Data-0001"
        index.mkdir()
        os.chown(index, 10001, 10001)
        for key in ("SPOG", "GOSP", "GPOS", "POSG", "OSPG"):
            (index / (key + ".dat")).symlink_to("/volatile/" + key + ".dat")
    cmd = container(name, "8000m" if ram else "4200m") + [
        "--hostname",
        "localhost",
        *mount(graphs, "/in"),
        *mount(target, "/db", writable=True),
        *ram,
        *mount(q.ROOT / "packages/apache-jena-6.4.0", "/jena"),
        "-e",
        "JVM_ARGS=-Xms256m -Xmx2100m -XX:ActiveProcessorCount=2",
        image("java"),
        "/jena/bin/tdb2.tdbloader",
        "--loc=/db",
        "--loader=phased",
        *("/in/" + p.name for p in files),
    ]
    with log.open("wb") as stream:
        run(cmd, 2400, stream)
    text = log.read_text(errors="replace").replace(",", "")
    count = sum(q.read(graphs / "counts.json").values())
    if not re.search(rf"Finished: 7 files: {count} tuples\b", text):
        raise ValueError("Incomplete Jena load")


SCAN_MS = 120_000


def scan_config(db):
    """Full-store checks need more time than public queries. Only edit a scratch copy."""
    original = (q.ROOT / "config/estleg.ttl").read_text()
    pattern = r'(ja:cxtName\s+"arq:queryTimeout"\s*;\s*ja:cxtValue\s+")\d+(")'
    config, matched = re.subn(pattern, rf"\g<1>{SCAN_MS}\g<2>", original)
    if matched != 1:
        raise ValueError("Unexpected Fuseki query timeout configuration")
    target = db.parent / "probe.ttl"
    with target.open("x") as stream:
        stream.write(config)
    # A private temporary parent isolates this read-only bind mount.
    target.chmod(0o444)
    return target


@contextmanager
def isolated_fuseki(db):
    name = "estleg-qualification-fuseki-" + uuid4().hex[:12]
    cmd = container(name, "2600m") + [
        "--hostname",
        "localhost",
        "-d",
        *mount(db, "/db", writable=True),
        *volatile_mount(db),
        *mount(scan_config(db), "/estleg.ttl"),
        *mount(q.ROOT / "config/fuseki-health.sh", "/check.sh"),
        *mount(q.ROOT / "packages/apache-jena-fuseki-6.4.0", "/fuseki"),
        image("java"),
        "java",
        "-Xmx1500m",
        "-XX:ActiveProcessorCount=2",
        "-jar",
        "/fuseki/fuseki-server.jar",
        "--config=/estleg.ttl",
        "--no-cors",
        f"--timeout={SCAN_MS}",
    ]
    try:
        sp.run(cmd, check=True, timeout=90, stdout=sp.DEVNULL)
        for _ in range(40):
            if (
                sp.run(
                    ["docker", "exec", name, "sh", "/check.sh"],
                    timeout=20,
                    stdout=sp.DEVNULL,
                    stderr=sp.DEVNULL,
                ).returncode
                == 0
            ):
                yield name
                return
            time.sleep(2)
        raise TimeoutError("Candidate Fuseki startup failed")
    finally:
        stop(name)


def probe(release, namespace, log, *, mcp_only=False):
    """Exercise the serving MCP installation over stdio without any credentials."""
    service = q.instance("mcp-http")
    venv = q.mount(service, "/opt/venv", "releases")
    ref = (release / "ref").read_text().strip()
    code = q.WORK / "code"
    name = "estleg-qualification-mcp-" + uuid4().hex[:12]
    cmd = container(name, "1350m", namespace) + [
        *mount(venv, "/opt/venv"),
        *mount(release / "snapshot", "/corpus"),
        *mount(release / "graphs", "/graphs"),
        *mount(code / "ops/candidate_probe.py", "/tmp/probe.py"),
        *mount(code / "src/estleg/reviewed_links.py", "/tmp/reviewed_links.py"),
        *mount(code / "src/estleg/check_rt_release.py", "/tmp/check_rt_release.py"),
        "-e",
        "ESTLEG_CORPUS=/corpus",
        "-e",
        "ESTLEG_CORPUS_REF=" + ref,
        "-e",
        "ESTLEG_AUDIT_LOG=/tmp/audit.jsonl",
        "-e",
        "ESTLEG_RESOLVER=offline",
        image("python"),
        "/opt/venv/bin/python",
        "-B",
    ]
    if mcp_only:
        cmd += [
            "-c",
            """import asyncio,runpy,sqlite3
f=runpy.run_path('/tmp/probe.py')
db=sqlite3.connect('file:/corpus/krr_outputs/.cache/sources.sqlite3?mode=ro&immutable=1',uri=True)
print(asyncio.run(f['check_mcp'](db)))""",
        ]
    else:
        cmd += ["/tmp/probe.py"]
    with log.open("wb") as stream:
        run(cmd, 900, stream)
    result = json.loads(log.read_bytes().splitlines()[-1])
    if not mcp_only and (result["ref"] != ref or result["sources"] != 10 or not result["rt"]["ok"]):
        raise ValueError("Mismatching services")
    if not mcp_only and result.get("reviewed_links") != 84:
        raise ValueError("Missing reviewed links")
    return result


def qualify(release, parent):
    dest = q.WORK / "reports" / release.name
    dest.mkdir(parents=True, exist_ok=True)
    state = dict(started=q.now(), status="running")
    report = dest / "parity.json"
    q.save(report, state)
    try:
        same = q.digest(release / "graphs/SHA256SUMS") == q.digest(parent / "graphs/SHA256SUMS")
        with trial_store() as db:
            load(release / "graphs", db, dest / "load.log")
            with isolated_fuseki(db) as namespace:
                tested = probe(release, namespace, dest / "parity.log")
                # Only identical immutable graph sets may share a test import.
                # A rollback rehearsal reopens the prior MCP with its own ref.
                if same:
                    before = probe(parent, namespace, dest / "rollback.log")
        if not same:
            # Keep only one temporary store on disk. Never attach the live TDB2.
            with trial_store() as db:
                load(parent / "graphs", db, dest / "rollback-load.log")
                with isolated_fuseki(db) as namespace:
                    before = probe(parent, namespace, dest / "rollback.log")
        if before["ref"] == tested["ref"] or (same and before["graphs"] != tested["graphs"]):
            raise ValueError("Rollback rehearsal failed")
        state.update(
            status="pass",
            graphs=tested["graphs"],
            ref=tested["ref"],
            rollback_ref=before["ref"],
            shared_import=same,
            reviewed_links=tested["reviewed_links"],
            rollback_reviewed_links=before["reviewed_links"],
        )
    except Exception:
        state["status"] = "failed"
        raise
    finally:
        state["completed"] = q.now()
        q.save(report, state)
    return state
