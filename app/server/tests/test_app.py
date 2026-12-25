"""Runs against a real MongoDB and S3 store, in a throwaway database."""
import base64
import io
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

os.environ.update(MONGO_DB="cloudracer_test", COUNTDOWN_SECONDS="0",
                  ROUND_SECONDS="1", GRACE_SECONDS="1")
sys.path.insert(0, str(Path(__file__).parents[1]))

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from kyber_py.ml_kem import ML_KEM_768
from PIL import Image
from pymongo import MongoClient

import app as api


@pytest.fixture
def client():
    api.db.client.drop_database("cloudracer_test")
    api._indexes_ready = False
    yield api.app.test_client()
    api.db.client.drop_database("cloudracer_test")


def envelope(client, username, password):
    """Encrypt credentials the same way the browser does."""
    key = client.get("/auth/pqc-key").get_json()
    assert key["algorithm"] == "ML-KEM-768"
    secret, ct = ML_KEM_768.encaps(base64.b64decode(key["public_key"]))
    aes = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"tap-race login v1").derive(secret)
    iv = os.urandom(12)
    data = AESGCM(aes).encrypt(iv, json.dumps({"username": username, "password": password}).encode(), None)
    return {"pqc": {"alg": "ML-KEM-768 + AES-256-GCM", "ct": base64.b64encode(ct).decode(),
                    "iv": base64.b64encode(iv).decode(), "data": base64.b64encode(data).decode()}}


def auth(client, name="ann"):
    """Register a player and return their login header."""
    r = client.post("/auth/register", json=envelope(client, name, "password1"))
    assert r.status_code == 201
    return {"Authorization": f"Bearer {r.get_json()['token']}"}


def give_coins(name, coins):
    api.db.players.update_one({"_id": name}, {"$inc": {"coins": coins}}, upsert=True)


def start(client):
    return [client.post("/match", headers=auth(client, n)).get_json() for n in ("ann", "bob")]


def picture(size=(600, 400), fmt="JPEG", **kw):
    out = io.BytesIO()
    Image.new("RGB", size, "red").save(out, fmt, **kw)
    return out.getvalue()


def upload(client, headers, data):
    return client.put("/me/avatar", headers=headers, data={"file": (io.BytesIO(data), "a.jpg")})


def submit(client, m, taps):
    return client.post(f"/match/{m['id']}/submit", json={"token": m["token"], "taps": taps})


def test_health(client):
    r = client.get("/health")
    assert (r.status_code, r.get_json()) == (200, {"status": "ok"})


def test_score_endpoint_is_gone(client):
    assert client.post("/score", headers=auth(client), json={"score": 5}).status_code == 404


@pytest.mark.parametrize("name", ["", "a b", "<b>", "x" * 21, {"$gt": ""}, None, "ann\n"])
def test_bad_player_names(client, name):
    r = client.post("/auth/register", json=envelope(client, name, "password1"))
    assert r.status_code == 400


def test_impossible_taps_are_logged_and_not_recorded(client, caplog):
    a, b = start(client)
    assert submit(client, a, 999_999).status_code == 403
    assert "cheat_suspected player=ann taps=999999" in caplog.text
    assert client.get("/leaderboard").get_json() == {"leaderboard": []}


def test_leaderboard_top_10_best_score_only(client):
    for i in range(12):
        auth(client, f"p{i}")
        api.record_score(f"p{i}", i * 10)
    api.record_score("p11", 1)
    rows = client.get("/leaderboard").get_json()["leaderboard"]
    assert [r["player"] for r in rows] == [f"p{i}" for i in range(11, 1, -1)]
    assert rows[0] == {"rank": 1, "player": "p11", "score": 110, "avatar": None}


def test_player_inventory(client):
    assert client.get("/players/ann").status_code == 404
    give_coins("ann", 30)
    assert client.get("/players/ann").get_json() == {
        "id": "ann", "coins": 30, "skins": ["rookie-red"], "skin": "rookie-red"}


def test_full_match(client):
    a, b = start(client)
    assert a["id"] == b["id"] and (a["slot"], b["slot"]) == ("p1", "p2")
    assert submit(client, a, 10).status_code == 409  # round still running
    time.sleep(1.05)
    assert submit(client, a, 9999).status_code == 403
    assert client.post(f"/match/{a['id']}/submit", json={"token": "x", "taps": 1}).status_code == 401
    assert submit(client, a, 10).status_code == 200
    assert submit(client, a, 20).status_code == 409
    state = client.get(f"/match/{a['id']}").get_json()
    assert "scores" not in state and "tokens" not in state
    done = submit(client, b, 12).get_json()
    assert (done["status"], done["winner"], done["scores"]) == ("finished", "p2", {"p1": 10, "p2": 12})
    client.get(f"/match/{a['id']}")
    assert client.get("/players/bob").get_json()["coins"] == 12 + 50  # prize paid once
    assert client.get("/leaderboard").get_json()["leaderboard"][0] == {
        "rank": 1, "player": "bob", "score": 1200, "avatar": None}


def test_live_progress(client):
    a, b = start(client)
    send = lambda m, taps, token=None: client.post(
        f"/match/{m['id']}/progress", json={"token": token or m["token"], "taps": taps})
    assert send(a, 5).get_json()["progress"] == {"p1": 5}
    assert send(b, 7).get_json()["progress"] == {"p1": 5, "p2": 7}
    assert send(a, 3).get_json()["progress"] == {"p1": 5, "p2": 7}  # late request
    assert send(a, 5, token="x").status_code == 401
    assert send(a, 9999).status_code == 403
    time.sleep(1.05)
    submit(client, a, 9)
    done = submit(client, b, 8).get_json()
    assert (done["winner"], done["scores"]) == ("p1", {"p1": 9, "p2": 8})
    assert send(a, 10).status_code == 409


def test_no_show_forfeits(client):
    a, b = start(client)
    time.sleep(1.05)
    submit(client, a, 5)
    time.sleep(1.05)
    assert client.get(f"/match/{a['id']}").get_json()["winner"] == "p1"
    assert submit(client, b, 25).get_json() == {"error": "round_closed"}


def test_abandoned_lobby_is_not_joined(client):
    a = client.post("/match", headers=auth(client)).get_json()
    api.db.matches.update_one({"_id": a["id"]}, {"$set": {"last_seen": 0}})
    b = client.post("/match", headers=auth(client, "bob")).get_json()
    assert b["slot"] == "p1" and b["id"] != a["id"]
    assert client.get(f"/match/{a['id']}").get_json()["status"] == "expired"


def test_simultaneous_joins_are_paired(client):
    logins = [auth(client, "p0"), auth(client, "p1")]
    join = lambda i: api.app.test_client().post("/match", headers=logins[i]).get_json()
    with ThreadPoolExecutor(2) as pool:
        for _ in range(10):
            a, b = pool.map(join, range(2))
            assert a["id"] == b["id"]


def test_database_down_is_503_but_alive(client, monkeypatch):
    down = MongoClient("mongodb://127.0.0.1:1", serverSelectionTimeoutMS=50, connect=False)
    monkeypatch.setattr(api, "db", down.x)
    assert client.get("/leaderboard").status_code == 503
    assert client.get("/health").status_code == 200


def test_login_and_logout(client):
    auth(client, "Ann")
    login = lambda name, pw: client.post("/auth/login", json=envelope(client, name, pw))
    assert client.post("/auth/register", json=envelope(client, "ANN", "password2")).status_code == 409
    assert client.post("/auth/register", json=envelope(client, "bob", "short")).status_code == 400
    assert login("Ann", "wrong-password").status_code == login("nobody", "password1").status_code == 401
    r = login("ann", "password1").get_json()
    assert r["user"] == {
        "id": "Ann", "coins": 0, "skins": ["rookie-red"], "skin": "rookie-red", "avatar": None}
    headers = {"Authorization": f"Bearer {r['token']}"}
    assert client.get("/me", headers=headers).get_json() == r["user"]
    assert client.post("/auth/logout", headers=headers).status_code == 204
    assert client.get("/me", headers=headers).status_code == 401
    stored = str(list(api.db.users.find()) + list(api.db.sessions.find()))
    assert "password1" not in stored and r["token"] not in stored


def test_expired_session(client):
    headers = auth(client)
    api.db.sessions.update_many({}, {"$set": {"expires_at": api.datetime(2020, 1, 1)}})
    assert client.get("/me", headers=headers).status_code == 401


@pytest.mark.parametrize("method,path", [
    ("post", "/match"), ("get", "/me"), ("put", "/me/avatar"),
    ("post", "/me/skins"), ("put", "/me/skin")])
def test_login_required(client, method, path):
    assert getattr(client, method)(path).status_code == 401


def test_avatar_upload(client):
    headers = auth(client)
    assert client.get("/players/ann/avatar").status_code == 404
    exif = Image.Exif()
    exif[0x010E] = "secret location"
    first = upload(client, headers, picture(exif=exif)).get_json()["avatar"]
    r = client.get(first)
    assert (r.status_code, r.content_type) == (200, "image/webp") and "immutable" in r.headers["Cache-Control"]
    assert Image.open(io.BytesIO(r.data)).size == (256, 256) and b"secret location" not in r.data
    second = upload(client, headers, picture(fmt="PNG")).get_json()["avatar"]
    assert second != first
    match = client.post("/match", headers=headers).get_json()
    assert match["avatars"] == {"p1": second}
    api.record_score("ann", 5)
    assert client.get("/leaderboard").get_json()["leaderboard"][0]["avatar"] == second


@pytest.mark.parametrize("data,status", [
    (b"<svg onload=alert(1)>", 400), (b"", 400), (picture()[:300], 400), (picture(fmt="GIF"), 400),
    (picture((6000, 5000), "PNG"), 413), (b"x" * (11 * 1024 * 1024), 413),
])
def test_bad_uploads(client, data, status):
    headers = auth(client)
    assert upload(client, headers, data).status_code == status
    assert client.get("/me", headers=headers).get_json()["avatar"] is None


def test_storage_down_is_503(client, monkeypatch):
    monkeypatch.setattr(api, "s3", api.boto3.client(
        "s3", region_name="us-east-1", endpoint_url="http://127.0.0.1:1",
        aws_access_key_id="x", aws_secret_access_key="x"))
    headers = auth(client)
    assert upload(client, headers, picture()).status_code == 503
    assert client.get("/me", headers=headers).get_json()["avatar"] is None


def test_pqc_key_and_login_envelope(client):
    first = client.get("/auth/pqc-key").get_json()
    assert first["algorithm"] == "ML-KEM-768"
    assert len(base64.b64decode(first["public_key"])) == 1184
    assert client.get("/auth/pqc-key").get_json()["public_key"] == first["public_key"]
    plain = client.post("/auth/register", json={"username": "ann", "password": "password1"})
    assert (plain.status_code, plain.get_json()) == (400, {"error": "pqc_required"})
    bad = client.post("/auth/register", json={"pqc": {"alg": "ML-KEM-768 + AES-256-GCM"}})
    assert (bad.status_code, bad.get_json()) == (400, {"error": "invalid_envelope"})
    good = envelope(client, "ann", "password1")
    assert "password1" not in json.dumps(good)
    r = client.post("/auth/register", json=good)
    assert r.status_code == 201
    assert client.post("/auth/login", json=envelope(client, "ann", "password1")).status_code == 200
    tampered = envelope(client, "ann", "password1")
    tampered["pqc"]["data"] = base64.b64encode(b"x" * 32).decode()
    assert client.post("/auth/login", json=tampered).status_code == 400


def test_burst_progress_is_rejected(client, caplog):
    a, b = start(client)
    r = client.post(f"/match/{a['id']}/progress", json={"token": a["token"], "taps": 25})
    assert (r.status_code, r.get_json()) == (403, {"error": "cheat_suspected"})
    assert "cheat_suspected player=ann taps=25" in caplog.text and "reason=burst" in caplog.text
    assert client.post(f"/match/{a['id']}/progress", json={"token": a["token"], "taps": 2}).status_code == 403
    time.sleep(1.05)
    assert submit(client, a, 5).status_code == 403
    assert client.get("/players/ann").status_code == 404  # no inventory, so no coins
    assert client.get("/leaderboard").get_json() == {"leaderboard": []}
    assert submit(client, b, 5).status_code == 200


def test_cannot_race_yourself(client):
    headers = auth(client)
    old, new = [client.post("/match", headers=headers).get_json() for _ in range(2)]
    assert (new["slot"], new["status"]) == ("p1", "waiting")
    assert client.get(f"/match/{old['id']}").get_json()["status"] == "expired"
    assert client.post("/match", headers=auth(client, "bob")).get_json()["id"] == new["id"]


def test_buy_and_use_skins(client):
    headers = auth(client)
    buy = lambda skin: client.post("/me/skins", headers=headers, json={"skin": skin})
    use = lambda skin: client.put("/me/skin", headers=headers, json={"skin": skin})
    assert buy("neon-green").get_json() == {"error": "not_enough_coins"}  # no player record yet
    give_coins("ann", 99)
    assert buy("neon-green").status_code == 409
    assert use("neon-green").status_code == 403
    give_coins("ann", 151)
    r = buy("neon-green")
    assert r.status_code == 201 and r.get_json() == {
        "id": "ann", "coins": 150, "skins": ["rookie-red", "neon-green"], "skin": "neon-green", "avatar": None}
    assert buy("neon-green").get_json() == buy("rookie-red").get_json() == {"error": "already_owned"}
    assert buy("nope").status_code == use(["x"]).status_code == 400
    assert client.post("/match", headers=headers).get_json()["skins"] == {"p1": "neon-green"}
    assert use("rookie-red").get_json()["skin"] == "rookie-red"
    assert client.get("/me", headers=headers).get_json()["coins"] == 150


def test_simultaneous_purchases_pay_once(client):
    headers = auth(client)
    give_coins("ann", 350)  # enough for either skin, not for both
    buy = lambda skin: api.app.test_client().post("/me/skins", headers=headers, json={"skin": skin}).status_code
    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(buy, ["neon-green", "midnight-blue"] * 3))
    assert results.count(201) == 1
    me = client.get("/me", headers=headers).get_json()
    assert me["coins"] == 350 - api.SKINS[me["skin"]] and len(me["skins"]) == 2
