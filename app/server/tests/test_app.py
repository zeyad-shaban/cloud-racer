"""Runs against a real MongoDB (MONGO_URI), in a throwaway database."""
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

os.environ.update(MONGO_DB="cloudracer_test", COUNTDOWN_SECONDS="0",
                  ROUND_SECONDS="1", GRACE_SECONDS="1")
sys.path.insert(0, str(Path(__file__).parents[1]))

import pytest
from pymongo import MongoClient

import app as api


@pytest.fixture
def client():
    api.db.client.drop_database("cloudracer_test")
    api._indexes_ready = False
    yield api.app.test_client()
    api.db.client.drop_database("cloudracer_test")


def start(client):
    a = client.post("/match", json={"player": "ann"}).get_json()
    b = client.post("/match", json={"player": "bob"}).get_json()
    return a, b


def submit(client, m, taps):
    return client.post(f"/match/{m['id']}/submit", json={"token": m["token"], "taps": taps})


def test_health(client):
    r = client.get("/health")
    assert (r.status_code, r.get_json()) == (200, {"status": "ok"})


@pytest.mark.parametrize("score,status", [
    (0, 201), (100_000, 201), (100_001, 403), (-1, 403), ("5", 400), (1.5, 400), (True, 400), (None, 400),
])
def test_score_validation(client, score, status):
    assert client.post("/score", json={"player": "ann", "score": score}).status_code == status


@pytest.mark.parametrize("name", ["", "a b", "<b>", "x" * 21, {"$gt": ""}, None, "ann\n"])
def test_bad_player_names(client, name):
    assert client.post("/score", json={"player": name, "score": 1}).status_code == 400


def test_cheat_is_logged_and_not_recorded(client, caplog):
    client.post("/score", json={"player": "eve", "score": 999_999})
    assert "cheat_suspected player=eve" in caplog.text
    assert client.get("/leaderboard").get_json() == {"leaderboard": []}


def test_leaderboard_top_10_best_score_only(client):
    for i in range(12):
        client.post("/score", json={"player": f"p{i}", "score": i * 10})
    client.post("/score", json={"player": "p11", "score": 1})
    rows = client.get("/leaderboard").get_json()["leaderboard"]
    assert [r["player"] for r in rows] == [f"p{i}" for i in range(11, 1, -1)]
    assert rows[0] == {"rank": 1, "player": "p11", "score": 110}


def test_player_inventory(client):
    assert client.get("/players/ann").status_code == 404
    client.post("/score", json={"player": "ann", "score": 30_000})
    assert client.get("/players/ann").get_json() == {
        "id": "ann", "coins": 300, "skins": ["rookie-red", "neon-green", "midnight-blue"]}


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
        "rank": 1, "player": "bob", "score": 1200}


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
    a = client.post("/match", json={"player": "ann"}).get_json()
    api.db.matches.update_one({"_id": a["id"]}, {"$set": {"last_seen": 0}})
    b = client.post("/match", json={"player": "bob"}).get_json()
    assert b["slot"] == "p1" and b["id"] != a["id"]
    assert client.get(f"/match/{a['id']}").get_json()["status"] == "expired"


def test_simultaneous_joins_are_paired(client):
    client.get("/leaderboard")
    join = lambda i: api.app.test_client().post("/match", json={"player": f"p{i}"}).get_json()
    with ThreadPoolExecutor(2) as pool:
        for _ in range(10):
            a, b = pool.map(join, range(2))
            assert a["id"] == b["id"]


def test_database_down_is_503_but_alive(client, monkeypatch):
    down = MongoClient("mongodb://127.0.0.1:1", serverSelectionTimeoutMS=50, connect=False)
    monkeypatch.setattr(api, "db", down.x)
    assert client.get("/leaderboard").status_code == 503
    assert client.get("/health").status_code == 200
