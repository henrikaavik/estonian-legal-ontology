"""EstLeg key console. Single-process server with short-lived in-memory sessions."""

import asyncio
from collections import OrderedDict, deque
from contextlib import asynccontextmanager
import hmac
import json
from pathlib import Path
import re
import secrets
import sqlite3
import time

import jwt
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse
from starlette.routing import Route

from . import accounts, search, store

PUBLIC = "estleg.ee"
ACCOUNTS = Path("/accounts/accounts.db")

DATA_STATUS = Path(__file__).resolve().parent.parent / "data-status.json"
STATIC = Path(__file__).with_name("static")
HOST = "admin.estleg.ee"
ORIGIN = "https://" + HOST
LOGIN = "__Host-estleg-login"
SESSION = "__Host-estleg-session"
JWKS = "https://www.googleapis.com/oauth2/v3/certs"
CONFIG = Path("/config/google.json")
KEYS = Path("/grants/keys.db")
USAGE = Path("/usage/usage.db")
COOKIE = {"secure": True, "httponly": True, "samesite": "strict", "path": "/"}
SEARCH_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "img-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
)
CSP = (
    "default-src 'none'; script-src 'self' https://accounts.google.com/gsi/client; "
    "style-src 'self' https://accounts.google.com/gsi/style; "
    "frame-src https://accounts.google.com/gsi/; connect-src 'self' https://accounts.google.com/gsi/; "
    "img-src 'self' data:; base-uri 'none'; object-src 'none'; frame-ancestors 'none'; form-action 'self'"
)


def error(text, status):
    return JSONResponse({"error": text}, status_code=status)


def verify(credential, nonce, client_id, email, provider):
    key = provider.get_signing_key_from_jwt(credential)
    claims = jwt.decode(
        credential,
        key.key,
        algorithms=["RS256"],
        audience=client_id,
        issuer=["accounts.google.com", "https://accounts.google.com"],
        options={
            "require": ["sub", "iat", "exp", "iss", "aud", "nonce", "email", "email_verified"],
            "strict_aud": True,
        },
    )
    if (
        claims["email_verified"] is not True
        or not re.fullmatch(r"[^\s@]+@[^\s@]+", claims["email"])
        or len(claims["email"]) > 320
        or (email is not None and claims["email"].casefold() != email)
        or claims.get("azp", client_id) != client_id
        or not claims["sub"]
        or time.time() - claims["iat"] > 300
        or not hmac.compare_digest(claims["nonce"], nonce)
    ):
        raise ValueError("Access denied")
    return claims["sub"], claims["email"]


async def payload(req):
    if (
        req.headers.get("origin") != "https://" + req.state.host
        or req.headers.get("content-type", "").split(";")[0] != "application/json"
        or req.headers.get("sec-fetch-site", "same-origin") != "same-origin"
    ):
        return None
    content = bytearray()
    async for b in req.stream():
        if len(content) + len(b) > 16384:
            return None
        content.extend(b)
    try:
        value = json.loads(content)
    except (ValueError, TypeError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


class Guard:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        req = Request(scope)

        host = req.headers.get("host", "").lower().removesuffix(":443")
        req.state.host = host

        async def secured(event):
            if event["type"] == "http.response.start":
                policy = SEARCH_CSP if scope["path"] == "/otsing" else CSP
                event["headers"].extend(
                    [
                        (b"cache-control", b"no-store, private"),
                        (b"content-security-policy", policy.encode()),
                        (b"x-content-type-options", b"nosniff"),
                        (b"x-frame-options", b"DENY"),
                        (b"strict-transport-security", b"max-age=31536000"),
                        (b"cross-origin-opener-policy", b"same-origin-allow-popups"),
                        (b"referrer-policy", b"strict-origin-when-cross-origin"),
                        (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
                    ]
                )
                if (
                    host != PUBLIC
                    or scope["path"] not in ("/", "/privaatsus", "/kasutamine", "/otsing")
                    or SESSION in req.cookies
                ):
                    event["headers"].append((b"x-robots-tag", b"noindex, nofollow"))
            await send(event)

        if host == "www." + PUBLIC:
            path = scope["path"] if scope["path"] in ("/privaatsus", "/kasutamine", "/otsing") else "/"
            if req.method in ("HEAD", "GET"):
                return await RedirectResponse("https://" + PUBLIC + path, 308)(
                    scope, receive, secured
                )
        if scope["path"] != "/healthz" and (
            host not in (HOST, PUBLIC) or len(req.headers.getlist("host")) != 1
        ):
            return await PlainTextResponse("Unknown host", status_code=400)(scope, receive, secured)
        await self.app(scope, receive, secured)


async def search_response(req, data, header):
    """The body is exhausted. A subsequent ASGI disconnect cancels the MCP call."""
    async def disconnected():
        while (await req.receive())["type"] != "http.disconnect":
            pass

    upstream = asyncio.create_task(search.search(data, header))
    watcher = asyncio.create_task(disconnected())
    try:
        done, _ = await asyncio.wait((upstream, watcher), return_when=asyncio.FIRST_COMPLETED)
        if watcher in done:
            return PlainTextResponse("", 499)
        return JSONResponse(upstream.result())
    except search.SearchError as exc:
        return error(str(exc), exc.status)
    finally:
        for task in (upstream, watcher):
            task.cancel()
        await asyncio.gather(upstream, watcher, return_exceptions=True)


def create_app():
    config = json.loads(CONFIG.read_bytes())
    clients = {HOST: config["client_id"], PUBLIC: config.get("portal_client")}
    email = config["email"].casefold()
    if (
        any(
            cid is not None and not re.fullmatch(r"[a-z0-9-]+\.apps\.googleusercontent\.com", cid)
            for cid in clients.values()
        )
        or (clients[PUBLIC] is not None and clients[PUBLIC] == clients[HOST])
        or not re.fullmatch(r"[a-z0-9.+_-]+@gmail\.com", email)
    ):
        raise ValueError("Invalid Google login settings")
    jwks = jwt.PyJWKClient(JWKS, timeout=5)
    challenges = {host: OrderedDict() for host in clients}
    sessions = {host: OrderedDict() for host in clients}
    attempts = {host: deque() for host in clients}

    @asynccontextmanager
    async def lifespan(app):
        store.overview(KEYS, USAGE)
        if clients[PUBLIC]:
            accounts.setup(ACCOUNTS)
        yield
        for pool in (*sessions.values(), *challenges.values()):
            pool.clear()

    def get_session(req):
        pool = sessions[req.state.host]
        sid = req.cookies.get(SESSION, "")
        current = pool.get(sid)
        if current:
            now = time.monotonic()
            if now - current["used"] < 1800 and now - current["started"] < 28800:
                # Passive dashboard polling must never extend the idle timeout.
                if req.url.path != "/api/data":
                    current["used"] = now
                    pool.move_to_end(sid)
                return current
            pool.pop(sid, None)
        return None

    async def index(req):
        if req.state.host == PUBLIC:
            page = "account.html" if get_session(req) else "home.html"
        else:
            page = "keys.html" if get_session(req) else "login.html"
        return FileResponse(STATIC / page)

    async def info_page(req):
        if req.state.host != PUBLIC:
            return error("Ei leitud.", 404)
        if req.url.path == "/otsing":
            return FileResponse(STATIC / "search.html")
        return FileResponse(
            STATIC / ("privacy.html" if req.url.path == "/privaatsus" else "usage.html")
        )

    # One process, one event loop. There is no await between checking and reserving.
    active_searches = set()

    async def lookup(req):
        if req.state.host != PUBLIC:
            return error("Ei leitud.", 404)
        if req.url.query or len(req.headers.getlist("authorization")) != 1:
            return error(search.AUTH, 401)
        data = await payload(req)
        if data is None:
            return error("Vigane päring.", 400)
        header = req.headers["authorization"]
        if not re.fullmatch(r"Bearer [!-~]{1,4096}", header):
            return error(search.AUTH, 401)
        try:
            grant = await asyncio.to_thread(store.active_grant, KEYS, header)
        except (sqlite3.Error, OSError):
            return error("Võtme kontroll ebaõnnestus. Proovi hiljem uuesti.", 503)
        if grant is None:
            return error(search.AUTH, 401)
        kid = grant["id"]
        if kid in active_searches:
            return error("Selle võtmega otsing juba käib. Oota selle lõppu.", 429)
        if len(active_searches) >= 4:
            return error("Kõik otsingukohad on hõivatud. Proovi peagi uuesti.", 503)
        active_searches.add(kid)
        try:
            return await search_response(req, data, header)
        finally:
            active_searches.discard(kid)

    async def asset(req):
        name = req.path_params["name"]
        site_assets = (
            ("portal.css", "graph.svg", "account.js", "search.js", "search.css")
            if req.state.host == PUBLIC else ("keys.js",)
        )
        if name not in ("style.css", "login.js", "mark.svg", *site_assets):
            return error("Ei leitud.", 404)
        return FileResponse(STATIC / name)

    async def challenge(req):
        client_id = clients[req.state.host]
        if client_id is None:
            return error("Google’i sisselogimine on veel seadistamisel.", 503)
        if req.headers.get("sec-fetch-site", "same-origin") != "same-origin":
            return error("Juurdepääs puudub.", 403)
        nonce = secrets.token_urlsafe(32)
        sid = secrets.token_urlsafe(32)
        pool = challenges[req.state.host]
        pool[sid] = (time.monotonic(), nonce)
        while len(pool) > 1024:
            pool.popitem(last=False)
        resp = JSONResponse({"client": client_id, "nonce": nonce})
        resp.set_cookie(LOGIN, sid, max_age=300, **COOKIE)
        return resp

    async def login(req):
        host = req.state.host
        client_id = clients[host]
        if client_id is None:
            return error("Sisselogimine on suletud.", 503)
        data = await payload(req)
        if data is None or not isinstance(data.get("credential"), str):
            return error("Vigane päring.", 400)
        pending = challenges[host].pop(req.cookies.get(LOGIN, ""), None)
        now = time.monotonic()
        if not pending or now - pending[0] >= 300:
            return error("Sisselogimise aeg sai läbi. Värskenda lehte.", 401)
        recent = attempts[host]
        while recent and now - recent[0] > 60:
            recent.popleft()
        if len(recent) >= (100 if host == PUBLIC else 30):
            return error("Liiga palju katseid. Proovi minuti pärast uuesti.", 429)
        recent.append(now)
        try:
            sub, verified = await asyncio.to_thread(
                verify,
                data["credential"],
                pending[1],
                client_id,
                email if host == HOST else None,
                jwks,
            )
            uid = (
                await asyncio.to_thread(accounts.register, ACCOUNTS, sub, verified)
                if host == PUBLIC
                else None
            )
        except sqlite3.Error:
            return error("Konto salvestamine ebaõnnestus. Proovi hiljem uuesti.", 503)
        except (jwt.PyJWTError, ValueError, TypeError, AttributeError, OSError):
            return error("Sisselogimine ebaõnnestus. Kasuta lubatud Google’i kontot.", 403)
        pool = sessions[host]
        pool.pop(req.cookies.get(SESSION, ""), None)
        sid = secrets.token_urlsafe(32)
        pool[sid] = {
            "used": now,
            "started": now,
            "csrf": secrets.token_urlsafe(32),
            "uid": uid,
            "email": verified,
        }
        while len(pool) > (1000 if host == PUBLIC else 10):
            pool.popitem(last=False)
        resp = JSONResponse({"ok": True})
        resp.set_cookie(SESSION, sid, max_age=28800, **COOKIE)
        resp.delete_cookie(LOGIN, **COOKIE)
        return resp

    async def api(req):
        host = req.state.host
        public = host == PUBLIC
        if public != (req.url.path == "/api/account"):
            return error("Ei leitud.", 404)
        session = get_session(req)
        if not session:
            return error("Logi uuesti sisse.", 401)
        if req.url.path == "/api/data":
            try:
                # The host publishes only an atomic, sanitised summary outside static/.
                with DATA_STATUS.open("rb") as stream:
                    raw = stream.read(65537)
                if len(raw) > 65536:
                    raise ValueError
                report = json.loads(raw)
                fields = ("generated", "active", "services", "trial", "checks", "free_gib")
                return JSONResponse({key: report[key] for key in fields})
            except (OSError, KeyError, ValueError, TypeError, RecursionError):
                return error("Andmeseisu ei saa praegu lugeda.", 503)
        uid = session["uid"]
        try:
            if req.method in ("GET", "HEAD"):
                info = {} if public else await asyncio.to_thread(store.overview, KEYS, USAGE)
                requests = (
                    await asyncio.to_thread(accounts.view, KEYS, ACCOUNTS, uid)
                    if clients[PUBLIC]
                    else []
                )
                return JSONResponse(
                    {
                        **info,
                        "requests": requests,
                        "email": session["email"],
                        "csrf": session["csrf"],
                    }
                )
            data = await payload(req)
            if data is None or not hmac.compare_digest(
                req.headers.get("x-csrf-token", "").encode(), session["csrf"].encode()
            ):
                return error("Kinnitamine ebaõnnestus. Värskenda lehte.", 403)
            action = data.get("action")
            if action == "logout" or (public and action == "delete_account"):
                pool = sessions[host]
                if action == "delete_account":
                    await asyncio.to_thread(accounts.user_change, KEYS, ACCOUNTS, uid, data)
                    for key in [sid for sid, s in pool.items() if s["uid"] == uid]:
                        pool.pop(key, None)
                else:
                    pool.pop(req.cookies.get(SESSION, ""), None)
                resp = JSONResponse({"ok": True})
                resp.delete_cookie(SESSION, **COOKIE)
                return resp
            if public:
                result = await asyncio.to_thread(accounts.user_change, KEYS, ACCOUNTS, uid, data)
            elif action in ("approve", "reject") and clients[PUBLIC]:
                result = await asyncio.to_thread(accounts.review, KEYS, ACCOUNTS, data, email)
            else:
                result = await asyncio.to_thread(store.change, KEYS, data, email)
            return JSONResponse(result)
        except store.Invalid as exc:
            return error(str(exc), 409)
        except (sqlite3.Error, OSError):
            return error("Andmebaas pole praegu saadaval. Kontrolli toimingu tulemust.", 503)

    async def health(req):
        try:
            with store.connect(KEYS, "ro") as db:
                db.execute("SELECT id FROM keys LIMIT 0")
            with store.connect(USAGE, "ro") as db:
                db.execute("SELECT id FROM counters LIMIT 0")
            if clients[PUBLIC]:
                with store.connect(ACCOUNTS, "ro") as db:
                    db.execute("SELECT id FROM requests LIMIT 0")
        except (sqlite3.Error, OSError):
            return PlainTextResponse("unavailable", 503)
        return PlainTextResponse("ok")

    app = Starlette(
        lifespan=lifespan,
        routes=[
            Route("/", index),
            Route("/otsing", info_page),
            Route("/api/search", lookup, methods=["POST"]),
            Route("/privaatsus", info_page),
            Route("/kasutamine", info_page),
            Route("/api/account", api, methods=["GET", "POST"]),
            Route("/assets/{name}", asset),
            Route("/healthz", health),
            Route("/auth/challenge", challenge),
            Route("/auth/google", login, methods=["POST"]),
            Route("/api/data", api, methods=["GET"]),
            Route("/api/keys", api, methods=["GET", "POST"]),
        ],
    )
    app.add_middleware(Guard)
    return app
