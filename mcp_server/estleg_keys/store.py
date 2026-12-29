"""Key metadata and per-consumer usage. Only the admin process may change grants."""

from contextlib import contextmanager
from datetime import date, datetime, time as wall_time, timedelta
import hashlib
from pathlib import Path
import re
import secrets
import sqlite3
import time
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Tallinn")
PUBLIC = "id,name,owner,hint,created,expires,rpm,state,revision,rotated"
KEYS = """
CREATE TABLE IF NOT EXISTS keys(
 id TEXT PRIMARY KEY, digest BLOB UNIQUE, name TEXT UNIQUE COLLATE NOCASE NOT NULL,
 owner TEXT NOT NULL, hint TEXT NOT NULL, created INTEGER, expires INTEGER,
 rpm INTEGER NOT NULL CHECK(rpm BETWEEN 1 AND 10000),
 state TEXT NOT NULL CHECK(state IN ('active','paused','revoked')),
 revision INTEGER NOT NULL DEFAULT 1, rotated INTEGER);
CREATE TABLE IF NOT EXISTS history(
 seq INTEGER PRIMARY KEY, at INTEGER NOT NULL, actor TEXT NOT NULL,
 key_id TEXT NOT NULL, action TEXT NOT NULL);
"""
USAGE = """
CREATE TABLE IF NOT EXISTS counters(
 id TEXT PRIMARY KEY, hits INTEGER NOT NULL, limited INTEGER NOT NULL, last INTEGER,
 balance REAL NOT NULL, tick REAL NOT NULL, rpm INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS daily(
 id TEXT NOT NULL, day TEXT NOT NULL, hits INTEGER NOT NULL, limited INTEGER NOT NULL,
 PRIMARY KEY (id,day));
"""
NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}")


class Invalid(ValueError):
    pass


@contextmanager
def connect(path, mode):
    db = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=" + mode, uri=True, timeout=1.5)
    try:
        db.execute("PRAGMA trusted_schema = OFF")
        db.row_factory = sqlite3.Row
        with db:
            yield db
    finally:
        db.close()


def digest(secret):
    return hashlib.sha256(secret.encode("utf-8")).digest()


def issue():
    return "estleg_" + secrets.token_urlsafe(32)


def initialize(keys, usage, tokens, actor="import"):
    """Run once, offline. Never reimport from the legacy file on startup."""
    if Path(keys).exists() or Path(usage).exists():
        raise FileExistsError("Already initialized")
    with connect(usage, "rwc") as stats:
        stats.executescript(USAGE)
    with connect(keys, "rwc") as db:
        db.executescript(KEYS)
        for name, token in tokens.items():
            if not NAME.fullmatch(name) or not token or token.strip() != token:
                raise Invalid("Sobimatu algvõti")
            kid = secrets.token_hex(12)
            db.execute(
                """INSERT INTO keys(id,digest,name,owner,hint,rpm,state)
                       VALUES(?,?,?,'','',60,'active')""",
                (kid, digest(token), name),
            )
            record(db, kid, "import", actor)


def record(db, kid, action, actor):
    db.execute(
        "INSERT INTO history(at,actor,key_id,action) VALUES(?,?,?,?)",
        (int(time.time()), actor, kid, action),
    )


def attributes(data):
    name, owner, rpm, until = (data.get(k) for k in ("name", "owner", "rpm", "until"))
    if (
        not isinstance(name, str)
        or not NAME.fullmatch(name)
        or name.lower() in ("anonymous", "anonymous-resolver", "local")
    ):
        raise Invalid("Kasuta nimes 1–64 ladina tähte, numbrit või märki . _ -")
    if not isinstance(owner, str) or not 1 <= len(owner.strip()) <= 100 or not owner.isprintable():
        raise Invalid("Sisesta võtme kasutaja või organisatsioon.")
    if type(rpm) is not int or not 1 <= rpm <= 10000:
        raise Invalid("Päringupiir peab olema 1–10 000 päringut minutis.")
    expires = None
    if until not in (None, ""):
        try:
            day = date.fromisoformat(until)
            if day.isoformat() != until or day < datetime.now(TZ).date():
                raise ValueError
            expires = int(datetime.combine(day + timedelta(days=1), wall_time(), TZ).timestamp())
        except (ValueError, TypeError, OverflowError):
            raise Invalid("Vali tänane või hilisem kuupäev.") from None
    return name, owner.strip(), rpm, expires


def change(path, data, actor):
    action = data.get("action")
    kid = data.get("id")
    now = int(time.time())
    token = None
    with connect(path, "rw") as db:
        db.execute("BEGIN IMMEDIATE")
        if action == "create":
            name, owner, rpm, expires = attributes(data)
            token = issue()
            kid = secrets.token_hex(12)
            try:
                db.execute(
                    """INSERT INTO keys(id,digest,name,owner,hint,created,expires,rpm,state)
                              VALUES(?,?,?,?,?,?,?,?,'active')""",
                    (kid, digest(token), name, owner, token[-5:], now, expires, rpm),
                )
            except sqlite3.IntegrityError:
                raise Invalid("Sellise nimega võti on juba olemas.") from None
        else:
            if not isinstance(kid, str) or type(data.get("revision")) is not int:
                raise Invalid("Vali muudetav võti.")
            row = db.execute("SELECT * FROM keys WHERE id=?", (kid,)).fetchone()
            if not row or row["revision"] != data["revision"]:
                raise Invalid("Andmed on muutunud. Värskenda loendit.")
            if row["state"] == "revoked":
                raise Invalid("Tühistatud võtit ei saa muuta.")
            if action == "edit":
                _, owner, rpm, expires = attributes({**data, "name": row["name"]})
                db.execute(
                    "UPDATE keys SET owner=?,rpm=?,expires=? WHERE id=?", (owner, rpm, expires, kid)
                )
            elif action == "rotate":
                if row["expires"] is not None and row["expires"] <= now:
                    raise Invalid("Pikenda esmalt kehtivust.")
                token = issue()
                db.execute(
                    "UPDATE keys SET digest=?,hint=?,rotated=? WHERE id=?",
                    (digest(token), token[-5:], now, kid),
                )
            elif action == "revoke":
                db.execute("UPDATE keys SET state='revoked',digest=NULL WHERE id=?", (kid,))
            elif action == "pause" and row["state"] == "active":
                db.execute("UPDATE keys SET state='paused' WHERE id=?", (kid,))
            elif action == "resume" and row["state"] == "paused":
                db.execute("UPDATE keys SET state='active' WHERE id=?", (kid,))
            else:
                raise Invalid("Tundmatu tegevus.")
            db.execute("UPDATE keys SET revision=revision+1 WHERE id=?", (kid,))
        record(db, kid, action, actor)
    return {"id": kid, **({"token": token} if token else {})}


def overview(keys, usage):
    now = int(time.time())
    today = datetime.now(TZ).date()
    days = [(today - timedelta(days=i)).isoformat() for i in reversed(range(7))]
    with connect(keys, "ro") as db:
        rows = [
            dict(r) for r in db.execute(f"SELECT {PUBLIC} FROM keys ORDER BY created DESC,name")
        ]
        events = [
            dict(r)
            for r in db.execute("""SELECT h.at,h.actor,coalesce(k.name,'Taotlus ' || substr(h.key_id,1,6)) AS name,h.action FROM history h
              LEFT JOIN keys k ON k.id=h.key_id ORDER BY h.seq DESC LIMIT 100""")
        ]
    with connect(usage, "ro") as db:
        totals = {r["id"]: dict(r) for r in db.execute("SELECT id,hits,limited,last FROM counters")}
        weekly = {
            (r["id"], r["day"]): r["hits"]
            for r in db.execute("SELECT id,day,hits FROM daily WHERE day>=?", (days[0],))
        }
    for row in rows:
        kid = row["id"]
        row.update(totals.get(kid, {"hits": 0, "limited": 0, "last": None}))
        row["daily"] = [weekly.get((kid, d), 0) for d in days]
        row["until"] = (
            datetime.fromtimestamp(row["expires"] - 1, TZ).date().isoformat()
            if row["expires"]
            else ""
        )
        row["status"] = (
            "expired"
            if row["expires"] and row["expires"] <= now and row["state"] != "revoked"
            else row["state"]
        )
    return {"keys": rows, "history": events, "days": days}


def active_grant(keys, header):
    """Read the current grant without charging a request. Only MCP consumes quota."""
    scheme, _, token = (header or "").strip().partition(" ")
    if scheme.lower() != "bearer" or not token.strip() or len(token) > 4096:
        return None
    with connect(keys, "ro") as db:
        return db.execute(
            """SELECT id,name,rpm FROM keys WHERE digest=? AND state='active'
            AND (expires IS NULL OR expires>?)""",
            (digest(token.strip()), int(time.time())),
        ).fetchone()


class ManagedRegistry:
    """MCP opens the grant database read-only for each request. No fallback."""

    def __init__(self, keys, usage):
        self.keys = keys
        self.usage = usage
        with connect(keys, "ro") as db:
            db.execute("SELECT id,digest,rpm,state,expires FROM keys LIMIT 0")
        with connect(usage, "rw") as db:
            db.execute("SELECT id FROM counters LIMIT 0")

    def __len__(self):
        # The HTTP gate must remain installed even when there are no grants.
        with connect(self.keys, "ro") as db:
            return db.execute("SELECT count(*) FROM keys").fetchone()[0]

    def authorize(self, header):
        row = active_grant(self.keys, header)
        if not row:
            return None, 0
        return row["name"], self.consume(row["id"], row["rpm"])

    def consume(self, kid, rpm):
        with connect(self.usage, "rw") as db:
            db.execute("BEGIN IMMEDIATE")
            now = time.time()
            row = db.execute("SELECT * FROM counters WHERE id=?", (kid,)).fetchone()
            tokens = rpm
            if row:
                tokens = min(
                    rpm, row["balance"] + max(0, now - row["tick"]) * min(rpm, row["rpm"]) / 60
                )
            allowed = int(tokens >= 1)
            blocked = 1 - allowed
            day = datetime.fromtimestamp(now, TZ).date()
            db.execute(
                """INSERT INTO counters VALUES(?,?,?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET hits=hits+excluded.hits,limited=limited+excluded.limited,
                last=coalesce(excluded.last,last),balance=excluded.balance,tick=excluded.tick,rpm=excluded.rpm""",
                (kid, allowed, blocked, int(now) if allowed else None, tokens - allowed, now, rpm),
            )
            db.execute(
                """INSERT INTO daily VALUES(?,?,?,?)
                 ON CONFLICT(id,day) DO UPDATE SET hits=hits+excluded.hits,limited=limited+excluded.limited""",
                (kid, day.isoformat(), allowed, blocked),
            )
            if not row or datetime.fromtimestamp(row["tick"], TZ).date() != day:
                db.execute(
                    "DELETE FROM daily WHERE day<?", ((day - timedelta(days=90)).isoformat(),)
                )
            return 0 if allowed else (1 - tokens) * 60 / rpm
