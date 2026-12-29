"""One-way, operator-confirmed rollback of a qualified EstLeg release.

The candidate worker never calls a Coolify endpoint. The only write command
in this module accepts the immediate, pinned parent of the running release.
The Coolify token and compose documents are never written to disk.
"""

from __future__ import annotations

import argparse
import base64
import fcntl
import getpass
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import re
import subprocess as sp
import time

from ops import quality as q
from ops.candidate import HOME, ID, lock, require, verify


def project(role):
    value = q.docker(
        "inspect", "-f", '{{index .Config.Labels "com.docker.compose.project"}}', q.instance(role)
    )
    require(re.fullmatch("[a-z0-9]{12,48}", value), "Invalid EstLeg project")
    return value


def bindings(release, app):
    base = q.read(release / "baseline.json")
    require(base["release"] == release.name and ID.fullmatch(release.name), "Invalid release")
    ref = (release / "ref").read_text().strip()
    require(
        ref
        in {f"snapshot-{key}-{base['snapshot'][:12]}" for key in (release.name, release.name[:8])},
        "Unexpected corpus reference",
    )
    return dict(name=release.name, ref=ref, app=app.name)


def mcp_binding():
    service = q.instance("mcp-http")
    root = q.mount(service, "/corpus", "releases")
    env = json.loads(q.docker("inspect", "-f", "{{json .Config.Env}}", service))
    refs = [row.split("=", 1)[1] for row in env if row.startswith("ESTLEG_CORPUS_REF=")]
    ref = (root.parent / "ref").read_text().strip()
    digest = q.digest(root / "SHA256SUMS")
    venv = q.mount(service, "/opt/venv", "releases")
    require(
        root.name == "snapshot"
        and root.parent.parent == q.ROOT / "releases"
        and ID.fullmatch(root.parent.name)
        and refs == [ref]
        and re.fullmatch(r"snapshot-[0-9A-Za-z_-]+-" + digest[:12], ref)
        and venv.name == "venv"
        and ID.fullmatch(venv.parent.name)
        and venv.parent.parent == q.ROOT / "releases",
        "unexpected_mcp_mount",
    )
    return dict(name=root.parent.name, ref=ref, snapshot=digest, venv=venv.parent.name)


def parent_ticket(parent, child):
    require(q.layout() == parent and child != parent.name and ID.fullmatch(child), "Invalid parent")
    name = parent.name
    updater = q.instance("updater")
    app = q.mount(updater, "/app", "updater/builds")
    state = q.mount(updater, "/state", "updater")
    require(state == q.ROOT / "updater" / ("state-" + name), "Unexpected updater state")
    require(
        q.mount(updater, "/baseline", "releases") == parent / "snapshot"
        and q.mount(updater, "/graphs", "releases") == parent / "graphs"
        and q.mount(q.instance("fuseki"), "/db", "tdb2") == q.ROOT / "tdb2" / name,
        "Inconsistent live mounts",
    )
    stack = project("data")
    require(
        stack == project("mcp-http") == project("fuseki") and stack != project("updater"),
        "Unexpected stack",
    )
    mcp = mcp_binding()
    return dict(
        parent=bindings(parent, app),
        mcp=mcp,
        split=mcp["name"] != name,
        child=child,
        base=q.read(parent / "baseline.json"),
        checks=q.digest(q.ROOT / "quality/inputs" / name / "checks.json"),
        checker=q.digest(parent / "check-data.py"),
        stack=stack,
        updater=project("updater"),
    )


def verify_parent(ticket):
    item = ticket["parent"]
    name = item["name"]
    require(
        ID.fullmatch(name) and ID.fullmatch(ticket["child"]) and name != ticket["child"],
        "Invalid rollback identity",
    )
    require(re.fullmatch(r"[a-z0-9_-]+", item["app"]), "Invalid updater path")
    parent = q.ROOT / "releases" / name
    app = q.ROOT / "updater/builds" / item["app"]
    mcp = ticket["mcp"]
    require(
        ID.fullmatch(mcp["name"])
        and ID.fullmatch(mcp["venv"])
        and ticket["split"] == (mcp["name"] != name)
        and (q.ROOT / "releases" / mcp["venv"] / "venv").is_dir()
        and (
            ticket["split"]
            or (mcp["ref"] == item["ref"] and mcp["snapshot"] == ticket["base"]["snapshot"])
        ),
        "Invalid MCP binding",
    )
    require(
        bindings(parent, app) == item
        and q.read(parent / "baseline.json") == ticket["base"]
        and q.read(app / "baseline.json") == ticket["base"],
        "Previous baseline changed",
    )
    require(
        (q.ROOT / "updater" / ("state-" + name)).is_dir()
        and any((q.ROOT / "tdb2" / name).glob("Data-*")),
        "Missing previous volumes",
    )
    require(
        q.digest(parent / "check-data.py") == ticket["checker"]
        and q.digest(q.ROOT / "quality/inputs" / name / "checks.json") == ticket["checks"],
        "Previous checks changed",
    )
    verify(parent, ticket["base"])
    return parent


def rewrite(raw, role, old, new):
    """Edit a strict allowlist of EstLeg bind sources only. Preserve all other bytes."""
    require(
        isinstance(raw, str) and raw and "***" not in raw and "REDACTED" not in raw,
        "Missing or redacted Compose",
    )
    if role == "stack":
        files = {"snapshot": 2, "graphs": 1, "check-data.py": 1}
        swaps = [("tdb2/{}", 1)]
        require(raw.count(old["ref"]) == 1, "Missing or ambiguous MCP reference")
        raw = raw.replace(old["ref"], new["ref"])
    elif role == "updater":
        files = {"snapshot": 1, "graphs": 1}
        swaps = [("updater/state-{}", 1)]
        prefix = str(q.ROOT / "updater/builds") + "/"
        require(raw.count(prefix + old["app"] + ":") == 1, "Unexpected updater build")
        raw = raw.replace(prefix + old["app"] + ":", prefix + new["app"] + ":")
    else:
        raise ValueError("Unknown stack")
    for item, n in files.items():
        swaps.append(("releases/{}/" + item, n))
    for template, n in swaps:
        was = str(q.ROOT / template.format(old["name"])) + ":"
        now = str(q.ROOT / template.format(new["name"])) + ":"
        require(raw.count(was) == n and (now == was or now not in raw), "Missing or ambiguous bind")
        raw = raw.replace(was, now)
    return raw


def rehearsal(ticket, release):
    """Prove a byte-exact round trip on current rendered files, without saving them."""
    old = ticket["parent"]
    new = bindings(release, Path(old["app"] + "-" + release.name))
    for role in ("stack", "updater"):
        identifier = ticket[role]
        require(re.fullmatch("[a-z0-9]{12,48}", identifier), "Invalid stack ID")
        source = Path("/data/coolify/services") / identifier / "docker-compose.yml"
        raw = source.read_text()
        if role == "stack" and ticket["split"]:
            # Only rehearse a coherent parent. Never arm a return to mixed readers.
            mcp = ticket["mcp"]
            src = str(q.ROOT / "releases" / mcp["name"] / "snapshot") + ":/corpus:ro"
            dst = str(q.ROOT / "releases" / old["name"] / "snapshot") + ":/corpus:ro"
            require(raw.count(src) == raw.count(mcp["ref"]) == 1, "MCP drift")
            raw = raw.replace(src, dst).replace(mcp["ref"], old["ref"])
        updated = rewrite(raw, role, old, new)
        require(rewrite(updated, role, new, old) == raw, "Rollback round trip failed")


def request(identifier, action="", *, compose=None, token):
    require(
        re.fullmatch("[a-z0-9]{12,48}", identifier) and action in ("", "/start", "/stop"),
        "Wrong resource",
    )
    path = "/api/v1/services/" + identifier + action
    method = "POST" if action else "GET"
    body = None
    if compose is not None:
        method = "PATCH"
        body = json.dumps(dict(docker_compose_raw=base64.b64encode(compose.encode()).decode()))
    con = HTTPSConnection("app.coolify.io", timeout=60)
    try:
        con.request(
            method,
            path,
            body,
            {"Authorization": "Bearer " + token, "Content-Type": "application/json"},
        )
        response = con.getresponse()
        require(
            response.status in (200, 201, 202),
            "Coolify request failed: HTTP " + str(response.status),
        )
        data = response.read()
        if method == "GET":
            obj = json.loads(data)
            require(
                obj["uuid"] == identifier and obj.get("docker_compose_raw"), "Missing raw Compose"
            )
            return obj["docker_compose_raw"]
    finally:
        con.close()


def wait_stack(identifier, roles, *, stopped):
    for _ in range(120):
        found = q.docker(
            "ps",
            "--filter",
            "label=com.docker.compose.project=" + identifier,
            "--format",
            "{{.Names}}",
        ).splitlines()
        if stopped and not found:
            return
        if not stopped and len(found) == len(roles):
            try:
                if all(
                    q.instance(role) in found
                    and q.docker("inspect", "-f", "{{.State.Health.Status}}", q.instance(role))
                    == "healthy"
                    for role in roles
                ):
                    return
            except (RuntimeError, sp.SubprocessError):
                pass
        time.sleep(5)
    raise TimeoutError("Coolify did not reach expected state")


def mapping(ticket, old, initial):
    """Validate the complete rollback and its inverse before any stop."""
    origin = {"stack": old, "updater": old.get("updater_binding", old)}
    target = {}
    for k, item in origin.items():
        target[k] = rewrite(initial[k], k, item, ticket["parent"])
        require(
            rewrite(target[k], k, ticket["parent"], item) == initial[k], "Non-reversible mapping"
        )
    return target


def transaction(ticket, old, api, wait, check):
    """Preflight both documents before stopping services. Never start a mixed pair."""
    roles = {"updater": ("updater",), "stack": ("data", "mcp-http", "fuseki")}
    initial = {k: api(ticket[k]) for k in roles}
    target = mapping(ticket, old, initial)

    def stop_pair():
        for k in roles:
            api(ticket[k], "/stop")
            wait(ticket[k], roles[k], stopped=True)

    def start_pair(expected, verify_role):
        for k in roles:
            require(api(ticket[k]) == expected[k], "Coolify failed to retain exact bindings")
        for k in ("stack", "updater"):
            api(ticket[k], "/start")
            wait(ticket[k], roles[k], stopped=False)
            verify_role(k)

    try:
        stop_pair()
        for k in roles:
            require(api(ticket[k]) == initial[k], "Compose changed during rollback")
            if target[k] != initial[k]:
                api(ticket[k], compose=target[k])
        start_pair(target, check)
    except Exception:
        # A failed PATCH may have been accepted despite a timeout. Only unwind
        # a known intermediate state. Never overwrite another deployment.
        current = {k: api(ticket[k]) for k in roles}
        require(
            all(current[k] in (initial[k], target[k]) for k in roles),
            "Concurrent changes, operator review required",
        )
        stop_pair()
        for k in roles:
            require(api(ticket[k]) == current[k], "Concurrent rollback change")
            if current[k] != initial[k]:
                api(ticket[k], compose=initial[k])
        start_pair(initial, lambda _: None)
        raise


def current_pair(ticket):
    """A previously deployed platform may have left the trial worker on its parent."""
    name = ticket["child"]
    live = q.layout()
    require(
        live.name == name
        and project("data") == ticket["stack"] == project("mcp-http") == project("fuseki")
        and project("updater") == ticket["updater"]
        and q.mount(q.instance("fuseki"), "/db", "tdb2") == q.ROOT / "tdb2" / name,
        "Wrong live service",
    )
    worker = q.instance("updater")
    updated = q.mount(worker, "/app", "updater/builds")
    base = q.mount(worker, "/baseline", "releases").parent
    require(
        base.name in (name, ticket["parent"]["name"])
        and q.mount(worker, "/graphs", "releases") == base / "graphs"
        and q.mount(worker, "/state", "updater") == q.ROOT / "updater" / ("state-" + base.name)
        and q.read(updated / "baseline.json") == q.read(base / "baseline.json"),
        "Invalid updater bindings",
    )
    current = bindings(live, updated)
    current["updater_binding"] = bindings(base, updated)
    if base != live:
        require(current["updater_binding"] == ticket["parent"], "Unexpected updater version")
    mcp = mcp_binding()
    require(
        mcp["name"] == name
        and mcp["ref"] == current["ref"]
        and mcp["venv"] == ticket["mcp"]["venv"],
        "MCP deployment changed",
    )
    require(q.read(live / "baseline.json") == ticket["child_baseline"], "Changed child")
    verify(live, ticket["child_baseline"])
    docs = {
        key: (Path("/data/coolify/services") / ticket[key] / "docker-compose.yml").read_text()
        for key in ("stack", "updater")
    }
    mapping(ticket, current, docs)
    return current


def rollback(name, confirm):
    require(ID.fullmatch(name), "Invalid release")
    ticket = q.read(HOME / "tickets" / (name + ".json"))
    require(ticket["child"] == name, "Wrong rollback ticket")
    parent = verify_parent(ticket)
    if not confirm:
        if not ticket["split"] and not ticket.get("detached") and q.layout().name == name:
            current_pair(ticket)
            print("Verified live bindings and reversible mapping")
        print(
            "Verified parent",
            parent.name,
            "for",
            name,
            "(dry run)",
            "isolated only" if ticket["split"] or ticket.get("detached") else "",
        )
        return
    require(not ticket["split"] and not ticket.get("detached"), "Cannot revert to mixed readers")
    require(confirm == name + ":" + parent.name, "Expected CHILD:PARENT")
    require(q.check_inputs(parent), "Missing parent references")
    current = current_pair(ticket)
    token = getpass.getpass("Coolify API token: ")
    require(bool(token), "Missing token")

    def check(role):
        if role == "stack":
            require(q.layout() == parent, "Rollback selected wrong release")
            q.parity(parent)
        else:
            observed = parent_ticket(parent, name)
            require(all(ticket[k] == v for k, v in observed.items()), "Unexpected updater binding")

    def api(*args, **kwargs):
        return request(*args, token=token, **kwargs)

    transaction(ticket, current, api, wait_stack, check)
    print("Verified rollback to", parent.name)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--from-id", required=True)
    parser.add_argument("--confirm", help="CHILD:PARENT. Omit for read-only preflight.")
    args = parser.parse_args()
    os.umask(0o077)
    with (
        lock(),
        (q.WORK / "gates.lock").open("a") as gates,
        (q.WORK / "daily.lock").open("a") as daily,
    ):
        for f in (gates, daily):
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        rollback(args.from_id, args.confirm)


if __name__ == "__main__":
    main()
