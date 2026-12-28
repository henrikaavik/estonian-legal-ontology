"""Only isolated, artificial accounts and generated keys are used here."""

from datetime import datetime, timedelta
from types import SimpleNamespace
import json
import time
from concurrent.futures import ThreadPoolExecutor

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
import pytest
from starlette.responses import JSONResponse
from starlette.testclient import TestClient

from estleg_keys import accounts, app, store
from estleg_mcp import security

ADMIN = "owner.test@gmail.com"
CLIENT = "test-123.apps.googleusercontent.com"
ORIGIN = {"Origin": app.ORIGIN}
SITE = "https://" + app.PUBLIC
WEB = "public-123.apps.googleusercontent.com"
NEW = dict(action="create", name="agent", owner="Example", rpm=60)
OLD = "fixture-only"


@pytest.fixture
def pair(tmp_path, monkeypatch):
    cfg = tmp_path / "google.json"
    cfg.write_text(json.dumps(dict(email=ADMIN, client_id=CLIENT, portal_client=WEB)))
    keys, usage = tmp_path / "keys.db", tmp_path / "usage.db"
    store.initialize(keys, usage, {"legacy": OLD})
    monkeypatch.setattr(app, "CONFIG", cfg)
    monkeypatch.setattr(app, "ACCOUNTS", tmp_path / "accounts.db")
    monkeypatch.setattr(app, "KEYS", keys)
    monkeypatch.setattr(app, "USAGE", usage)
    return keys, usage


@pytest.fixture(scope="module")
def signer():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def client(pair, signer, monkeypatch):
    monkeypatch.setattr(
        app.jwt.PyJWKClient,
        "get_signing_key_from_jwt",
        lambda self, token: SimpleNamespace(key=signer.public_key()),
    )
    with TestClient(app.create_app(), base_url=app.ORIGIN) as client:
        yield client


def login(client, signer, **updates):
    challenge = client.get("/auth/challenge").json()
    origin = str(client.base_url).rstrip("/")
    audience = WEB if origin == SITE else CLIENT
    assert challenge["client"] == audience
    claims = dict(
        email=ADMIN,
        email_verified=True,
        nonce=challenge["nonce"],
        sub="abc",
        iat=int(time.time()),
        exp=int(time.time()) + 600,
        iss="https://accounts.google.com",
        aud=audience,
    )
    claims.update(updates)
    token = jwt.encode(claims, signer, algorithm="RS256")
    return client.post("/auth/google", headers={"Origin": origin}, json={"credential": token})


@pytest.mark.parametrize(
    "changes",
    [
        {"email": "other@gmail.com"},
        {"email_verified": False},
        {"iss": "other"},
        {"aud": "other"},
        {"exp": 0},
        {"iat": 1},
        {"nonce": "other"},
        {"azp": "other"},
        {"sub": ""},
    ],
)
def test_bad_identity(client, signer, changes):
    assert login(client, signer, **changes).status_code == 403
    assert client.get("/api/keys").status_code == 401


def test_login_logout_csrf_and_replay(client, signer):
    assert "Logi sisse" in client.get("/").text
    assert client.get("/", headers={"host": "example.com"}).status_code == 400
    assert client.post("/api/keys", json=NEW, headers=ORIGIN).status_code == 401
    res = login(client, signer)
    assert res.status_code == 200
    assert all(
        v in res.headers["set-cookie"].lower()
        for v in ("secure", "httponly", "samesite=strict", "__host-")
    )
    assert (
        client.post(
            "/auth/google", headers=ORIGIN, json=json.loads(res.request.content)
        ).status_code
        == 401
    )
    assert "Tegevuslogi" in client.get("/").text
    state = client.get("/api/keys")
    assert (
        OLD not in state.text
        and "digest" not in state.text
        and "no-store" in state.headers["cache-control"]
    )
    headers = {**ORIGIN, "X-CSRF-Token": state.json()["csrf"]}
    for bad in (
        ORIGIN,
        {"X-CSRF-Token": headers["X-CSRF-Token"]},
        {**headers, "Origin": "https://other.example"},
    ):
        assert client.post("/api/keys", headers=bad, json=NEW).status_code == 403
    created = client.post("/api/keys", headers=headers, json=NEW).json()
    assert created["token"].startswith("estleg_")
    assert created["token"] not in client.get("/api/keys").text
    assert client.post("/api/keys", json=NEW, headers=headers).status_code == 409
    sid = client.cookies.get(app.SESSION)
    assert client.post("/api/keys", headers=headers, json={"action": "logout"}).status_code == 200
    assert client.get("/api/keys", headers={"Cookie": app.SESSION + "=" + sid}).status_code == 401


def test_live_mcp_without_restart(pair):
    keys, usage = pair

    async def handler(scope, receive, send):
        await JSONResponse(scope["state"])(scope, receive, send)

    registry = security.load_registry(dict(ESTLEG_KEYS_DB=str(keys), ESTLEG_USAGE_DB=str(usage)))
    gate = security.AccessMiddleware(handler, registry, security.RateLimiter(1, 1))
    c = TestClient(gate)
    try:

        def call(token):
            return c.post("/mcp", headers={"Authorization": "Bearer " + token})

        assert call(OLD).json()["estleg_consumer"] == "legacy"
        assert call("invalid").status_code == 401
        created = store.change(keys, NEW, ADMIN)
        kid = created["id"]
        token = created["token"]
        assert call(token).status_code == 200
        assert call(token).status_code == 200

        def act(verb, rev):
            return store.change(keys, dict(action=verb, id=kid, revision=rev), ADMIN)

        act("pause", 1)
        assert call(token).status_code == 401
        with pytest.raises(store.Invalid):
            act("resume", 1)
        act("resume", 2)
        assert call(token).status_code == 200
        new = act("rotate", 3)["token"]
        assert call(token).status_code == 401 and call(new).status_code == 200
        act("revoke", 4)
        assert call(new).status_code == 401
        with pytest.raises(store.Invalid):
            act("resume", 5)
        assert call(OLD).status_code == 200
        assert token.encode() not in keys.read_bytes() and OLD.encode() not in keys.read_bytes()
        keys.rename(keys.with_suffix(".offline"))
        assert call(OLD).status_code == 503
    finally:
        c.close()


def test_expiration_edit_and_rate(pair):
    keys, usage = pair
    today = datetime.now(store.TZ).date()
    obj = store.change(keys, dict(NEW, until=today.isoformat(), rpm=1), ADMIN)
    registry = store.ManagedRegistry(*pair)
    auth = "Bearer " + obj["token"]
    assert registry.authorize(auth) == ("agent", 0)
    assert registry.authorize(auth)[1] > 0
    data = store.overview(*pair)["keys"][0]
    assert data["hits"] == 1 and data["limited"] == 1 and data["daily"][-1] == 1
    assert data["until"] == today.isoformat()
    store.change(keys, dict(NEW, id=obj["id"], action="edit", revision=1, owner="Changed"), ADMIN)
    assert store.overview(*pair)["keys"][0]["owner"] == "Changed"
    with store.connect(keys, "rw") as db:
        db.execute("UPDATE keys SET expires=1 WHERE id=?", (obj["id"],))
    assert registry.authorize(auth) == (None, 0)
    assert store.overview(*pair)["keys"][0]["status"] == "expired"
    with pytest.raises(store.Invalid):
        store.change(
            keys, dict(NEW, name="bad", until=(today - timedelta(days=1)).isoformat()), ADMIN
        )


def test_concurrent_counter(pair):
    reg = store.ManagedRegistry(*pair)
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(reg.authorize, ["Bearer " + OLD] * 20))
    assert results == [("legacy", 0)] * 20
    assert store.overview(*pair)["keys"][0]["hits"] == 20


@pytest.mark.parametrize(
    "value",
    [
        dict(rpm=0),
        dict(rpm=True),
        dict(rpm=10001),
        dict(name="bad name"),
        dict(owner=" "),
        dict(until="not-a-date"),
    ],
)
def test_validation(pair, value):
    with pytest.raises(store.Invalid):
        store.change(pair[0], {**NEW, **value}, ADMIN)


def test_no_old_credentials_or_mixed_modes(pair):
    with pytest.raises(FileExistsError):
        store.initialize(*pair, {"new": "x"})
    for opts in (
        dict(ESTLEG_TOKEN="old"),
        dict(ESTLEG_TOKENS="old=x"),
        dict(ESTLEG_ALLOW_ANONYMOUS_HTTP="1"),
    ):
        with pytest.raises(security.TokenConfigError):
            security.load_registry(
                dict(ESTLEG_KEYS_DB=str(pair[0]), ESTLEG_USAGE_DB=str(pair[1]), **opts)
            )


def test_locked_before_oauth_configuration(pair):
    app.CONFIG.write_text(json.dumps({"email": ADMIN, "client_id": None}))
    with TestClient(app.create_app(), base_url=app.ORIGIN) as client:
        assert client.get("/healthz").status_code == 200
        assert client.get("/auth/challenge").status_code == 503
        assert (
            client.post("/auth/google", headers=ORIGIN, json={"credential": "x"}).status_code == 503
        )
        assert client.get("/api/keys").status_code == 401


def post(c, **values):
    origin = str(c.base_url).rstrip("/")
    path = "/api/account" if origin == SITE else "/api/keys"
    csrf = c.get(path).json()["csrf"]
    return c.post(path, headers={"Origin": origin, "X-CSRF-Token": csrf}, json=values)


def test_portal_separation(client, signer):
    with TestClient(client.app, base_url=SITE) as user:
        assert "Taotle API-võtit" in user.get("/").text
        assert user.get("/api/account").status_code == 401
        assert user.get("/api/keys").status_code == 404
        assert user.get("/assets/keys.js").status_code == 404
        assert client.get("/api/account").status_code == 404
        assert client.get("/assets/account.js").status_code == 404
        assert client.get("/privaatsus").status_code == 404
        for path in ("/privaatsus", "/kasutamine", "/assets/graph.svg", "/assets/account.js"):
            assert user.get(path).status_code == 200
        assert (
            user.get("https://www.estleg.ee/?q=test", follow_redirects=False).headers["location"]
            == SITE + "/"
        )
        assert login(user, signer, aud=CLIENT).status_code == 403
        assert login(user, signer, email_verified=False).status_code == 403
        assert login(client, signer, aud=WEB).status_code == 403
        assert login(user, signer).status_code == 200
        assert "Minu konto" in user.get("/").text
        copied = {"Cookie": app.SESSION + "=" + user.cookies.get(app.SESSION)}
        assert client.get("/api/keys", headers=copied).status_code == 401
        assert post(user, **NEW).status_code == 409
        profile = user.get("/api/account").json()
        assert "keys" not in profile and "history" not in profile
        assert (
            user.post(
                "/api/account",
                headers={**ORIGIN, "X-CSRF-Token": profile["csrf"]},
                json=dict(action="apply", purpose="project"),
            ).status_code
            == 403
        )


@pytest.mark.parametrize("final_action", ["revoke", "delete_account"])
def test_portal_approval_once_and_ownership(client, signer, pair, final_action):
    with (
        TestClient(client.app, base_url=SITE) as alice,
        TestClient(client.app, base_url=SITE) as bob,
    ):
        assert login(client, signer).status_code == 200
        assert login(alice, signer, sub="a", email="a@example.net").status_code == 200
        assert login(bob, signer, sub="b", email="b@example.net").status_code == 200
        assert post(alice, action="apply", purpose="a").status_code == 409
        assert post(alice, action="apply", purpose="Study", uid="b", rpm=200).status_code == 200
        assert post(alice, action="apply", purpose="again").status_code == 409
        assert bob.get("/api/account").json()["requests"] == []
        pending = client.get("/api/keys").json()["requests"][0]
        assert pending["email"] == "a@example.net" and pending["status"] == "pending"
        rid = pending["id"]
        assert post(alice, action="approve", id=rid, rpm=99).status_code == 409
        assert post(alice, action="claim", id=rid).status_code == 409
        assert post(bob, action="cancel", id=rid).status_code == 409
        assert post(client, action="approve", id=rid, rpm=0).status_code == 409
        assert post(client, action="approve", id=rid, rpm=5).json() == {"ok": True}
        assert post(bob, action="claim", id=rid).status_code == 409
        assert len(store.overview(*pair)["keys"]) == 1
        assert post(alice, action="logout").status_code == 200
        assert login(alice, signer, sub="a", email="a.new@example.net").status_code == 200
        token = post(alice, action="claim", id=rid, rpm=800).json()["token"]
        assert post(alice, action="claim", id=rid).status_code == 409
        assert post(client, action="reject", id=rid).status_code == 409
        assert post(bob, action="revoke", id=rid).status_code == 409
        assert token not in client.get("/api/keys").text
        assert token not in alice.get("/api/account").text
        assert token.encode() not in app.ACCOUNTS.read_bytes() + app.KEYS.read_bytes()
        issued = alice.get("/api/account").json()["requests"][0]
        assert issued["status"] == "active" and issued["rpm"] == 5
        check = store.ManagedRegistry(*pair).authorize
        assert check("Bearer " + token) == (issued["name"], 0)
        assert post(alice, action=final_action, id=rid).status_code == 200
        assert check("Bearer " + token) == (None, 0)
        assert check("Bearer " + OLD) == ("legacy", 0)
        if final_action == "delete_account":
            assert alice.get("/api/account").status_code == 401
            assert client.get("/api/keys").json()["requests"] == []
        else:
            assert alice.get("/api/account").json()["requests"][0]["status"] == "revoked"


def test_rejection_cancel_expiration_concurrent_delivery(client, pair):
    db = app.ACCOUNTS
    uid = accounts.register(db, "user", "user@example.net")

    def submit(action, **values):
        return accounts.user_change(app.KEYS, db, uid, dict(action=action, **values))

    for decision in ("reject", "cancel", "expire", "issue"):
        submit("apply", purpose="Study")
        rid = accounts.view(app.KEYS, db, uid)[0]["id"]
        if decision == "cancel":
            submit("cancel", id=rid)
        else:
            accounts.review(
                app.KEYS,
                db,
                dict(action="reject" if decision == "reject" else "approve", id=rid, rpm=1),
                ADMIN,
            )
        if decision == "expire":
            with store.connect(db, "rw") as conn:
                conn.execute("UPDATE requests SET expires=1 WHERE id=?", (rid,))
        if decision != "issue":
            with pytest.raises(store.Invalid):
                submit("claim", id=rid)

    def claim(_):
        try:
            return submit("claim", id=rid)["token"]
        except store.Invalid:
            return None

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(bool(t) for t in pool.map(claim, range(4))) == 1
    assert len(store.overview(*pair)["keys"]) == 2


def test_data_report_is_read_only_and_admin_only(client, signer, monkeypatch, tmp_path):
    report = tmp_path / "data-status.json"
    monkeypatch.setattr(app, "DATA_STATUS", report)
    assert client.get("/api/data").status_code == 401
    with TestClient(client.app, base_url=SITE) as user:
        assert login(user, signer).status_code == 200
        assert user.get("/api/data").status_code == 404
    assert login(client, signer).status_code == 200
    assert 'href="#data"' in client.get("/").text
    assert client.get("/api/data").status_code == 503
    report.write_text("invalid")
    assert client.get("/api/data").status_code == 503
    report.write_text(
        json.dumps(
            dict(
                generated="2026-01-01",
                active={"release": "test"},
                services={},
                trial={},
                checks={},
                free_gib=10,
                raw="private",
            )
        )
    )
    result = client.get("/api/data")
    assert result.status_code == 200
    assert result.json()["active"]["release"] == "test"
    assert "private" not in result.text
    assert "no-store" in result.headers["cache-control"]
    assert client.post("/api/data").status_code == 405
    assert client.get("/assets/data-status.json").status_code == 404
