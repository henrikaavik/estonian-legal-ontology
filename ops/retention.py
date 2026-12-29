"""Remove superseded generated data only after validating both deployed generations."""

import argparse
from contextlib import ExitStack
import fcntl
import json
import os
from pathlib import Path
import shutil

from ops import candidate as c, quality as q, release_switch as switch


def bindings():
    live = q.layout()
    ticket = q.read(c.HOME / "tickets" / (live.name + ".json"))
    c.require(
        ticket["child"] == live.name and not ticket["split"] and not ticket.get("detached"),
        "no verified rollback mapping",
    )
    parent = switch.verify_parent(ticket)
    current = switch.current_pair(ticket)
    c.require(current["updater_binding"]["name"] == live.name, "updater mismatch")
    c.require(q.check_inputs(live) and q.check_inputs(parent), "missing quality baseline")
    return [ticket["child_baseline"], ticket["base"]]


def live_check(pair):
    active = pair[0]["release"]
    release = q.ROOT / "releases" / active
    worker = q.instance("updater")
    mcp = switch.mcp_binding()
    c.require(
        q.layout() == release
        and mcp["name"] == active
        and mcp["snapshot"] == pair[0]["snapshot"]
        and q.mount(q.instance("fuseki"), "/db", "tdb2") == q.ROOT / "tdb2" / active
        and q.mount(worker, "/baseline", "releases") == release / "snapshot"
        and q.mount(worker, "/graphs", "releases") == release / "graphs"
        and q.mount(worker, "/state", "updater") == q.ROOT / "updater" / ("state-" + active)
        and q.read(q.mount(worker, "/app", "updater/builds") / "baseline.json") == pair[0],
        "live version changed",
    )
    for role in ("data", "mcp-http", "fuseki", "updater"):
        c.require(
            q.docker("inspect", "-f", "{{.State.Health.Status}}", q.instance(role)) == "healthy",
            "service unhealthy",
        )


def mounted():
    ids = q.docker("ps", "-aq").split()
    c.require(ids, "no containers")
    data = q.docker("inspect", "-f", "{{json .Mounts}}", *ids)
    mounts = {
        Path(m["Source"]).resolve()
        for line in data.splitlines()
        for m in json.loads(line)
        if m.get("Source")
    }
    # Include nested mounts, even if they are unrelated to Docker.
    # systemd's ReadWritePaths creates bind mounts at the storage roots.
    # Those are never a deletion target. Engine-provided binds stay protected.
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        mount = Path(line.split()[4])
        if mount.is_relative_to(q.ROOT) and len(mount.relative_to(q.ROOT).parts) > 1:
            mounts.add(mount)
    return mounts


def protect(path, mounts):
    c.require(
        path.is_relative_to(q.ROOT) and path != q.ROOT and path.resolve(strict=True) == path,
        "unsafe cleanup path",
    )
    c.require(not any(m.is_relative_to(path) for m in mounts), "mounted cleanup target")
    # /state is intentionally writable by the updater. Only remove completed,
    # non-current trial directories underneath it while holding its lock.
    for mount in mounts:
        if path.is_relative_to(mount):
            c.require(path.parent == mount and c.RUN.fullmatch(path.name), "mounted ancestor")
    if path.is_dir():
        c.require(not any(p.is_symlink() for p in path.rglob("*")), "link in cleanup tree")


def checked_latest(state, baseline):
    for name in ("latest.json", "attempt.json"):
        c.require(not (state / name).is_symlink(), "unsafe observation pointer")
    latest = q.read(state / "latest.json")
    c.require(
        c.RUN.fullmatch(latest["run_id"])
        and latest["mode"] == "trial"
        and latest["baseline"] == baseline
        and latest["status"] in ("partial", "complete")
        and latest["published"] is False,
        "unexpected latest observation",
    )
    attempt = q.read(state / "attempt.json")
    c.require(
        attempt["status"] == latest["status"] and attempt.get("run_id") == latest["run_id"],
        "unfinished observation",
    )
    last = state / latest["run_id"]
    c.require(
        last.resolve() == last
        and not (last / "report.json").is_symlink()
        and not (last / "sources.sqlite3").is_symlink()
        and q.read(last / "report.json") == latest
        and q.digest(last / "sources.sqlite3") == latest["index_sha256"],
        "latest observation integrity",
    )
    return latest


def trial_paths(state, baseline, *, retired=False):
    c.require(not state.is_symlink(), "invalid trial root")
    if not state.exists():
        return []
    c.require(state.resolve() == state and state.is_dir(), "invalid trial root")
    if not (state / "latest.json").is_file():
        c.require(not (state / "latest.json").is_symlink(), "unsafe observation pointer")
        c.require(
            not (state / "attempt.json").exists() and not list(state.glob("trial-*")),
            "unknown latest observation",
        )
        return []
    latest = checked_latest(state, baseline)
    result = []
    for path in state.glob("trial-*"):
        c.require(
            c.RUN.fullmatch(path.name)
            and path.resolve() == path
            and path.is_dir()
            and not (path / "report.json").is_symlink()
            and not (path / "sources.sqlite3").is_symlink(),
            "unsafe observation",
        )
        info = q.read(path / "report.json")
        c.require(
            info["mode"] == "trial"
            and info["published"] is False
            and info["status"] in ("partial", "complete")
            and info["baseline"] == baseline
            and info["run_id"] == path.name
            and path.name <= latest["run_id"]
            and (info == latest or q.digest(path / "sources.sqlite3") == info["index_sha256"]),
            "unverified observation",
        )
        if retired or path.name != latest["run_id"]:
            result.append(path)
    if retired:
        result.extend([state / "attempt.json", state / "latest.json"])
    return result


def superseded(pair, previous):
    """Only retire the previous known parent after a verified forward transition."""
    c.require(len(pair) == 2 and pair[0]["release"] != pair[1]["release"], "invalid pair")
    if previous is None or previous == pair:
        return []
    c.require(len(previous) == 2 and pair[1] == previous[0], "unexpected release transition")
    old = previous[1]
    c.require(
        c.ID.fullmatch(old["release"]) and old["release"] not in {x["release"] for x in pair},
        "protected release",
    )
    return [old]


def release_paths(name):
    """The same closed list is used for initial cleanup and crash recovery."""
    release = q.ROOT / "releases" / name
    data = (
        release / "snapshot",
        release / "graphs",
        q.ROOT / "tdb2" / name,
        q.ROOT / "quality/inputs" / name,
        q.ROOT / "quality/reports" / name,
    )
    archive = q.ROOT / "archive" / f"active-{name}.tar.zst"
    receipt = q.ROOT / "archive" / f"active-{name}.sha256"
    state = q.ROOT / "updater" / ("state" if name == "20261227" else "state-" + name)
    return data, archive, receipt, state


def plan(pair, previous, legacy=None):
    stale = superseded(pair, previous)
    if legacy:
        c.require(
            legacy["release"] == "20261227" and all(x["release"] != "20261227" for x in pair),
            "legacy in use",
        )
        stale.append(legacy)
    targets = []
    for baseline in pair:
        state = q.ROOT / "updater" / ("state-" + baseline["release"])
        targets.extend(trial_paths(state, baseline))
    for baseline in stale:
        name = baseline["release"]
        release = q.ROOT / "releases" / name
        c.require(release.resolve() == release, "unsafe release")
        c.verify(release, baseline)
        data, archive, receipt, state = release_paths(name)
        for folder in data:
            c.require(not folder.is_symlink(), "unsafe cleanup path")
            if folder.exists():
                targets.append(folder)
        if archive.exists() or receipt.exists() or archive.is_symlink() or receipt.is_symlink():
            c.require(
                archive.is_file()
                and receipt.is_file()
                and not archive.is_symlink()
                and not receipt.is_symlink()
                and receipt.read_text().split() == [q.digest(archive), archive.name],
                "unverified snapshot archive",
            )
            targets.extend([archive, receipt])
        targets.extend(trial_paths(state, baseline, retired=True))
        if name == "20261227" and (state / "bootstrap/ready.json").is_file():
            c.require(
                q.read(state / "bootstrap/ready.json")["as_of"] == "2026-12-27", "unknown bootstrap"
            )
            targets.append(state / "bootstrap")
    return targets


def identity(path):
    stat = path.lstat()
    return [stat.st_dev, stat.st_ino]


def remaining(pending, pair, previous):
    """Resume only the exact objects checked before an interrupted deletion.

    The first unlink invalidates the old release manifest. Revalidating that
    half-deleted manifest on every retry would block all future cleanup.
    """
    c.require(pending["pair"] == pair, "deployment changed during cleanup")
    stale = {item["release"] for item in superseded(pair, previous)}
    if pending.get("legacy"):
        c.require(
            previous is None and all(x["release"] != "20261227" for x in pair), "legacy in use"
        )
        stale.add("20261227")
    allowed = set()
    retired_states = set()
    for name in stale:
        data, archive, receipt, state = release_paths(name)
        retired_states.add(state)
        allowed.update((*data, archive, receipt, state / "latest.json", state / "attempt.json"))
        if name == "20261227":
            allowed.add(state / "bootstrap")
    active_states = {q.ROOT / "updater" / ("state-" + x["release"]): x for x in pair}
    paths = []
    for key, expected in pending["targets"].items():
        path = q.ROOT / key
        if c.RUN.fullmatch(path.name) and path.parent in active_states:
            latest = checked_latest(path.parent, active_states[path.parent])
            c.require(path.name < latest["run_id"], "observation changed during cleanup")
        else:
            c.require(
                path in allowed or (path.parent in retired_states and c.RUN.fullmatch(path.name)),
                "unexpected cleanup target",
            )
        if path.exists() or path.is_symlink():
            c.require(identity(path) == expected, "replaced cleanup target")
            paths.append(path)
    return paths


def cleanup(*, apply=False, legacy=False):
    journal = c.HOME / "retention.json"
    with c.lock(), ExitStack() as stack:
        c.require(not journal.is_symlink(), "invalid retention journal")
        record = q.read(journal) if journal.exists() else {}
        previous = record["protected"] if journal.exists() else None
        pending = record.get("pending")
        c.require(
            previous is not None or not journal.exists() or pending, "invalid retention journal"
        )

        def lock(path):
            stream = stack.enter_context(path.open("rb"))
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)

        for name in ("gates.lock", "daily.lock"):
            lock(q.ROOT / "quality" / name)
        pair = bindings()
        live_check(pair)
        old = None
        if legacy and not pending:
            # One-time migration of the pre-ticket layout. Bind it to the
            # recorded retirement of the original TDB2 and both manifests.
            c.require(previous is None, "migration already completed")
            old = q.read(q.ROOT / "updater/state/latest.json")["baseline"]
            receipt = q.read(c.HOME / "retired-tdb2-20261227.json")
            c.require(
                old["graphs"] == receipt["manifest"] and not (q.ROOT / "tdb2/20261227").exists(),
                "unverified legacy data",
            )
        for state in sorted((q.ROOT / "updater").glob("state*")):
            if (state / "latest.json").is_file() or (state / "attempt.json").is_file():
                c.require((state / "trial.lock").is_file(), "missing trial lock")
            if (state / "trial.lock").is_file():
                c.require(
                    state.resolve() == state and not (state / "trial.lock").is_symlink(),
                    "unsafe lock",
                )
                lock(state / "trial.lock")
        paths = remaining(pending, pair, previous) if pending else plan(pair, previous, old)
        mounts = mounted()
        for path in paths:
            protect(path, mounts)
        identities = (
            pending["targets"]
            if pending
            else {path.relative_to(q.ROOT).as_posix(): identity(path) for path in paths}
        )
        print("Protected", [r["release"] for r in pair], flush=True)
        for path in paths:
            print("Retire" if apply else "Would retire", path, flush=True)
        if not apply:
            return
        live_check(pair)
        c.require(shutil.rmtree.avoids_symlink_attacks, "unsafe recursive deletion")
        # Health checks can take time. Recheck mounts and identities after
        # the last probe and before the first destructive operation.
        if paths:
            mounts = mounted()
            for path in paths:
                protect(path, mounts)
                key = path.relative_to(q.ROOT).as_posix()
                c.require(identity(path) == identities[key], "replaced cleanup target")
        if paths and not pending:
            pending = dict(pair=pair, legacy=legacy, targets=identities)
            q.save(journal, dict(protected=previous, pending=pending))
        for path in paths:
            key = path.relative_to(q.ROOT).as_posix()
            c.require(identity(path) == identities[key], "replaced cleanup target")
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
        q.save(journal, dict(protected=pair, completed=q.now(), retired=len(paths)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument(
        "--legacy", action="store_true", help="Verify and retire the original pre-ticket dataset"
    )
    args = parser.parse_args()
    os.umask(0o077)
    cleanup(apply=args.apply, legacy=args.legacy)
