"""Portal accounts, access requests and one-time delivery after administrator review."""

from datetime import datetime
import secrets
import time

from . import store
from .store import Invalid

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts(
 id TEXT PRIMARY KEY, subject BLOB UNIQUE NOT NULL, email TEXT NOT NULL, created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS requests(
 id TEXT PRIMARY KEY, uid TEXT NOT NULL, purpose TEXT NOT NULL, created INTEGER NOT NULL,
 state TEXT NOT NULL, decided INTEGER, rpm INTEGER, expires INTEGER, kid TEXT UNIQUE);
CREATE INDEX IF NOT EXISTS by_owner ON requests(uid,created);
"""


def setup(path):
    with store.connect(path, "rwc") as db:
        db.executescript(SCHEMA)


def register(path, sub, email):
    with store.connect(path, "rw") as db:
        subject = store.digest(sub)
        db.execute(
            """INSERT INTO accounts VALUES(?,?,?,?) ON CONFLICT(subject)
            DO UPDATE SET email=excluded.email""",
            (secrets.token_hex(16), subject, email, int(time.time())),
        )
        return db.execute("SELECT id FROM accounts WHERE subject=?", (subject,)).fetchone()[0]


def status(row):
    if row["state"] == "issued":
        if row["grant_state"] == "revoked":
            return "revoked"
        if row["grant_expires"] and row["grant_expires"] <= time.time():
            return "expired"
        return row["grant_state"]
    if row["state"] == "approved" and row["expires"] and row["expires"] <= time.time():
        return "expired"
    return row["state"]


def listing(db, uid=None):
    query = """SELECT r.*, a.email, k.name, k.hint, k.state AS grant_state,
    k.expires AS grant_expires, k.rpm AS grant_rpm, k.revision
    FROM portal.requests r JOIN portal.accounts a ON a.id=r.uid
    LEFT JOIN keys k ON k.id=r.kid"""
    if uid is not None:
        query += " WHERE r.uid=?"
    return db.execute(
        query + " ORDER BY r.created DESC, r.rowid DESC", (uid,) if uid is not None else ()
    ).fetchall()


def view(keys, accounts, uid=None):
    with store.connect(keys, "ro") as db:
        db.execute("ATTACH DATABASE ? AS portal", (accounts.resolve().as_uri() + "?mode=ro",))
        if (
            uid is not None
            and not db.execute("SELECT id FROM portal.accounts WHERE id=?", (uid,)).fetchone()
        ):
            raise Invalid("Konto on suletud. Logi uuesti sisse.")
        out = []
        for r in listing(db, uid):
            expires = r["grant_expires"] if r["kid"] else r["expires"]
            item = {k: r[k] for k in ("id", "purpose", "created", "decided", "name", "hint")}
            item.update(
                status=status(r),
                rpm=r["grant_rpm"] or r["rpm"],
                until=datetime.fromtimestamp(expires - 1, store.TZ).date().isoformat()
                if expires
                else "",
            )
            if uid is None:
                item["email"] = r["email"]
            out.append(item)
        return out


def review(keys, accounts, data, actor):
    action = data.get("action")
    rid = data.get("id")
    if not isinstance(rid, str):
        raise Invalid("Vali taotlus.")
    with store.connect(keys, "rw") as db:
        db.execute("ATTACH DATABASE ? AS portal", (str(accounts),))
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM portal.requests WHERE id=?", (rid,)).fetchone()
        if not row or row["state"] not in ("pending", "approved"):
            raise Invalid("Taotluse olek muutus. Värskenda loendit.")
        rpm, expires = None, None
        if action == "approve" and row["state"] == "pending":
            _, _, rpm, expires = store.attributes(
                dict(name="portal", owner="portal", rpm=data.get("rpm"), until=data.get("until"))
            )
            target = "approved"
        elif action == "reject":
            target = "rejected"
        else:
            raise Invalid("Tundmatu tegevus.")
        db.execute(
            "UPDATE portal.requests SET state=?,rpm=?,expires=?,decided=? WHERE id=?",
            (target, rpm, expires, int(time.time()), rid),
        )
        store.record(db, rid, action, actor)
    return {"ok": True}


def user_change(keys, accounts, uid, data):
    action = data.get("action")
    now = int(time.time())
    with store.connect(keys, "rw") as db:
        db.execute("ATTACH DATABASE ? AS portal", (str(accounts),))
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM portal.accounts WHERE id=?", (uid,)).fetchone():
            raise Invalid("Konto on suletud.")
        rows = listing(db, uid)
        if action == "apply":
            purpose = data.get("purpose")
            if not isinstance(purpose, str):
                raise Invalid("Kirjelda kasutuseesmärki.")
            purpose = " ".join(purpose.split())
            if not purpose.isprintable() or not 3 <= len(purpose) <= 500:
                raise Invalid("Kirjelda kasutuseesmärki 3–500 tähemärgiga.")
            if any(status(row) in ("pending", "approved", "active", "paused") for row in rows):
                raise Invalid("Sul on juba kehtiv võti või taotlus.")
            if sum(r["created"] > now - 86400 for r in rows) >= 5:
                raise Invalid("Saavutasid ööpäevase taotluste piiri.")
            rid = secrets.token_hex(12)
            db.execute(
                "INSERT INTO portal.requests(id,uid,purpose,created,state) VALUES(?,?,?,?,'pending')",
                (rid, uid, purpose, now),
            )
            return {"ok": True}
        if action == "delete_account":
            for row in rows:
                if row["kid"]:
                    db.execute(
                        "UPDATE keys SET state='revoked',owner='Suletud konto',digest=NULL,revision=revision+1 WHERE id=?",
                        (row["kid"],),
                    )
                    store.record(db, row["kid"], "revoke", "portal")
            db.execute("DELETE FROM portal.requests WHERE uid=?", (uid,))
            db.execute("DELETE FROM portal.accounts WHERE id=?", (uid,))
            return {"ok": True}
        row = next((r for r in rows if r["id"] == data.get("id")), None)
        if not row:
            raise Invalid("Taotlust ei leitud.")
        rid = row["id"]
        current = status(row)
        if action == "cancel" and current in ("pending", "approved"):
            db.execute("UPDATE portal.requests SET state='cancelled' WHERE id=?", (rid,))
            return {"ok": True}
        if action == "claim" and current == "approved":
            token = store.issue()
            kid = secrets.token_hex(12)
            db.execute(
                """INSERT INTO keys(id,digest,name,owner,hint,created,expires,rpm,state)
                          VALUES(?,?,?,?,?,?,?,?,'active')""",
                (
                    kid,
                    store.digest(token),
                    "web-" + secrets.token_hex(6),
                    "Veebikonto",
                    token[-5:],
                    now,
                    row["expires"],
                    row["rpm"],
                ),
            )
            db.execute("UPDATE portal.requests SET state='issued',kid=? WHERE id=?", (kid, rid))
            store.record(db, kid, "claim", "portal")
            return {"token": token}
        if action == "revoke" and current in ("active", "paused"):
            db.execute(
                "UPDATE keys SET state='revoked',digest=NULL,revision=revision+1 WHERE id=?",
                (row["kid"],),
            )
            store.record(db, row["kid"], "revoke", "portal")
            return {"ok": True}
        raise Invalid("Taotluse olek on muutunud. Värskenda lehte.")
