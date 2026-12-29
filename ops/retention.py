"""Remove superseded generated data only after validating both deployed generations."""

import argparse
from contextlib import ExitStack
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import shutil

from ops import candidate as c, quality as q, release_switch as switch


def release_ticket(name):
    c.require(c.ID.fullmatch(name), "invalid release ID")
    path = c.HOME / "tickets" / (name + ".json")
    c.require(path.is_file() and not path.is_symlink(), "missing transition ticket")
    ticket = q.read(path)
    c.require(
        ticket["child"] == name and not ticket["split"] and not ticket.get("detached"),
        "no verified rollback mapping",
    )
    return ticket


def predecessor(child):
    """Follow a sealed ticket by full baseline, never by date or directory order."""
    ticket = release_ticket(child["release"])
    parent = ticket["base"]
    c.require(
        ticket["child_baseline"] == child
        and ticket["parent"]["name"] == parent["release"]
        and c.ID.fullmatch(parent["release"])
        and parent["release"] != child["release"],
        "invalid transition ticket",
    )
    return parent


def links_pair(child, parent):
    """Check the direction of a recorded edge, even if the reverse ticket is absent."""
    name = child["release"]
    c.require(c.ID.fullmatch(name), "invalid release ID")
    path = c.HOME / "tickets" / (name + ".json")
    if not path.is_file() or path.is_symlink() or q.read(path).get("base") != parent:
        return False
    return predecessor(child) == parent


def parent_available(live, pending):
    """Prefer B's normal rollback target A while its snapshot is intact."""
    ticket = c.HOME / "tickets" / (live["release"] + ".json")
    c.require(not ticket.is_symlink(), "invalid transition ticket")
    if not ticket.is_file():
        return False
    ancestor = predecessor(live)
    snapshot = q.ROOT / "releases" / ancestor["release"] / "snapshot"
    c.require(not snapshot.is_symlink(), "unsafe rollback snapshot")
    if not snapshot.exists():
        return False
    if not pending or str(snapshot.relative_to(q.ROOT)) not in pending["targets"]:
        return True
    # The snapshot is the first retirement target for A. An interruption
    # can leave it partly removed. Normal bindings verify all its checksums
    # if intact. Resuming a deletion still requires identity and mount checks.
    try:
        c.manifest(snapshot, ancestor["snapshot"])
    except FileNotFoundError:
        return False
    except ValueError as exc:
        if str(exc) != "file_inventory":
            raise
        return False
    return True


def rolled_back(live):
    """After C -> B, A may already be gone. Protect B and the known C.

    Verify the same B bindings that the rollback command requires. Do not
    manufacture a B -> C rollback ticket or try to restore a removed A.
    """
    journal = c.HOME / "retention.json"
    if not journal.is_file():
        return None
    record = q.read(journal)
    prior = (record.get("pending") or {}).get("pair") or record["protected"]
    if not prior or live.name not in {x["release"] for x in prior}:
        return None
    # In a reversed pair the live parent is already listed first.
    child, parent = prior
    if live.name == child["release"]:
        child, parent = parent, child
    if not links_pair(child, parent):
        return None
    if prior[1] == parent and parent_available(parent, record.get("pending")):
        return None
    ticket = release_ticket(child["release"])
    observed = switch.parent_ticket(live, child["release"])
    c.require(all(ticket[k] == v for k, v in observed.items()), "rollback binding mismatch")
    c.require(switch.verify_parent(ticket) == live, "unexpected rollback parent")
    other = q.ROOT / "releases" / child["release"]
    c.require(
        q.read(other / "baseline.json") == child
        and any((q.ROOT / "tdb2" / other.name).glob("Data-*"))
        and (q.ROOT / "updater" / ("state-" + other.name)).is_dir(),
        "missing previous deployment",
    )
    c.verify(other, child)
    c.require(q.check_inputs(other) and q.check_inputs(live), "missing quality baseline")
    return [parent, child]


def bindings():
    live = q.layout()
    rollback = rolled_back(live)
    if rollback:
        return rollback
    ticket = release_ticket(live.name)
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
        service = q.instance(role)
        health = q.docker("inspect", "-f", "{{.State.Health.Status}}", service)
        if role == "updater" and health == "unhealthy":
            # A failed attempt makes the scheduler unhealthy, including when
            # free space is below the trial threshold. Its bindings and lock
            # still matter. The serving containers must always be healthy.
            attempt = q.ROOT / "updater" / ("state-" + active) / "attempt.json"
            if (
                not attempt.is_symlink()
                and attempt.is_file()
                and q.read(attempt)["status"] == "failed"
                and q.docker("inspect", "-f", "{{.State.Running}}", service) == "true"
            ):
                continue
        c.require(health == "healthy", "service unhealthy")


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


def checked_latest(state, baseline, *, inactive=False):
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
        (attempt["status"] == latest["status"] and attempt.get("run_id") == latest["run_id"])
        or attempt["status"] == "failed"
        or (inactive and attempt["status"] == "running"),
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


def trial_paths(state, baseline, *, inactive=False, retired=False):
    c.require(not state.is_symlink(), "invalid trial root")
    if not state.exists():
        return []
    c.require(state.resolve() == state and state.is_dir(), "invalid trial root")
    pointer = state / "latest.json"
    attempt = state / "attempt.json"
    c.require(not pointer.is_symlink() and not attempt.is_symlink(), "unsafe observation pointer")
    if pointer.is_file():
        latest = checked_latest(state, baseline, inactive=inactive or retired)
    elif not pointer.exists() and not attempt.exists():
        c.require(not list(state.glob("trial-*")), "unknown latest observation")
        return []
    else:
        latest = None
    last_attempt = q.read(attempt)
    stopped = last_attempt["status"] == "failed" or (
        (inactive or retired) and last_attempt["status"] == "running"
    )
    c.require(latest or (not pointer.exists() and stopped), "unknown latest observation")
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
            and (info == latest or q.digest(path / "sources.sqlite3") == info["index_sha256"]),
            "unverified observation",
        )
        if not latest or path.name > latest["run_id"]:
            # The worker may stop after the atomic directory rename but
            # before saving latest.json. Preserve that attempt until the
            # release retires or a later completed trial supersedes it.
            c.require(
                stopped
                and last_attempt.get("started")
                and info.get("started") == last_attempt["started"]
                and datetime.fromisoformat(info["started"]).strftime("trial-%Y%m%dT%H%M%S%f")
                == path.name,
                "unverified observation",
            )
        if retired or (latest and path.name < latest["run_id"]):
            result.append(path)
    if retired:
        result.append(attempt)
        if latest:
            result.append(pointer)
    return result


def superseded(pair, previous):
    """Walk verified deployments back to the last protected pair, oldest first."""

    def names(items):
        ids = {x["release"] for x in items}
        c.require(
            len(items) == len(ids) == 2 and all(c.ID.fullmatch(i) for i in ids), "invalid pair"
        )
        return ids

    protected = names(pair)
    if previous is None or previous == pair:
        return []
    known = names(previous)
    for entry in pair:
        if entry["release"] in known:
            c.require(entry in previous, "baseline changed")
    if pair == previous[::-1]:
        # A reversal retains both, but still needs a ticket proving the edge.
        c.require(
            links_pair(*previous) or links_pair(*pair),
            "unverified reversal",
        )
        return []

    c.require(pair[0] != previous[0], "changed rollback target")
    skipped = []
    cursor = pair[1]
    if pair[0] == previous[1]:
        # Reverting one step while the earlier parent is still available.
        cursor = pair[0]
    seen = set(protected)
    while cursor["release"] not in known:
        parent = predecessor(cursor)
        c.require(parent["release"] not in seen, "cyclic transition")
        seen.add(parent["release"])
        if parent["release"] not in known:
            skipped.append(parent)
        cursor = parent
    c.require(cursor in previous, "baseline changed")
    if cursor == previous[1]:
        # A branch off the inactive member requires a verified edge, which
        # can point either way after a rollback followed by redeployment.
        c.require(links_pair(*previous) or links_pair(*previous[::-1]), "unverified rollback")
    return [x for x in reversed(previous) if x["release"] not in protected] + skipped[::-1]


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
        targets.extend(trial_paths(state, baseline, inactive=baseline != pair[0]))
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
    recorded = pending["pair"]
    superseded(pair, recorded)  # Reject unrelated deployments before any unlink.
    stale = {item["release"] for item in superseded(recorded, previous)}
    protected = {item["release"] for item in pair}
    if pending.get("legacy"):
        c.require(
            previous is None and all(x["release"] != "20261227" for x in recorded), "legacy in use"
        )
        stale.add("20261227")
    allowed = set()
    retired_states = set()
    reactivated = set()
    for name in stale:
        data, archive, receipt, state = release_paths(name)
        retired_states.add(state)
        targets = {*data, archive, receipt, state / "latest.json", state / "attempt.json"}
        if name == "20261227":
            targets.add(state / "bootstrap")
        allowed.update(targets)
        if name in protected:
            reactivated.update(targets | {state})
    active_states = {q.ROOT / "updater" / ("state-" + x["release"]): x for x in recorded}
    paths = []
    for key, expected in pending["targets"].items():
        path = q.ROOT / key
        # A reverted release may now depend on these files. Cancel only its
        # previously journalled removals, never its active data or pointers.
        if path in reactivated or (path.parent in reactivated and c.RUN.fullmatch(path.name)):
            continue
        if c.RUN.fullmatch(path.name) and path.parent in active_states:
            base = active_states[path.parent]
            latest = checked_latest(path.parent, base, inactive=base != pair[0])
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
        live_check(pair)
        if pending:
            paths = remaining(pending, pair, previous)
            retire(journal, pair, previous, paths, apply, pending=pending)
            if not apply or pending["pair"] == pair:
                return
            # Finish the old transaction first. A crash here leaves a complete
            # journal from which a normal verified forward step can resume.
            previous = pending["pair"]
        paths = plan(pair, previous, old)
        retire(journal, pair, previous, paths, apply, legacy=legacy and old is not None)


def retire(journal, pair, previous, paths, apply, *, pending=None, legacy=False):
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
    q.save(
        journal,
        dict(protected=pending["pair"] if pending else pair, completed=q.now(), retired=len(paths)),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument(
        "--legacy", action="store_true", help="Verify and retire the original pre-ticket dataset"
    )
    args = parser.parse_args()
    os.umask(0o077)
    cleanup(apply=args.apply, legacy=args.legacy)
