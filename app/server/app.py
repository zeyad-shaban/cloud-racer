"""Tap Race API. All state lives in MongoDB, so any number of workers can run."""
import logging
import os
import re
import secrets
import time

from flask import Flask, jsonify, request
from pymongo import DESCENDING, MongoClient, ReturnDocument
from pymongo.errors import DuplicateKeyError, PyMongoError
from werkzeug.exceptions import HTTPException

MONGO_URI = os.environ.get("MONGO_URI", "mongodb://localhost:27017")
MONGO_DB = os.environ.get("MONGO_DB", "cloudracer")
COUNTDOWN_SECONDS = float(os.environ.get("COUNTDOWN_SECONDS", "3"))
ROUND_SECONDS = float(os.environ.get("ROUND_SECONDS", "10"))
GRACE_SECONDS = float(os.environ.get("GRACE_SECONDS", "5"))  # time to submit after the round
WAITING_TTL_SECONDS = 10  # a waiting player who stops polling is dropped

MAX_SCORE = 100_000
MAX_TAPS = int(ROUND_SECONDS * 30)  # nobody taps faster than 30/s
POINTS_PER_TAP = 100
WIN_COINS = 50
SKINS = [(0, "rookie-red"), (100, "neon-green"), (300, "midnight-blue"), (1000, "solid-gold")]
PLAYER_RE = re.compile(r"[A-Za-z0-9_-]{1,20}")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("cloud-racer")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024
# connect=False: gunicorn forks after import, and the API must boot even if the DB is down.
db = MongoClient(MONGO_URI, serverSelectionTimeoutMS=2000, connect=False)[MONGO_DB]
_indexes_ready = False


class ApiError(Exception):
    def __init__(self, status, code):
        self.status, self.code = status, code


@app.errorhandler(ApiError)
def on_api_error(err):
    return jsonify(error=err.code), err.status


@app.errorhandler(HTTPException)
def on_http_error(err):
    return jsonify(error=err.name.lower().replace(" ", "_")), err.code


@app.errorhandler(PyMongoError)
def on_db_error(err):
    log.error("database_unavailable %s", err)
    return jsonify(error="database_unavailable"), 503


@app.before_request
def ensure_indexes():
    global _indexes_ready
    if _indexes_ready or request.endpoint in (None, "health"):
        return
    db.leaderboard.create_index([("score", DESCENDING), ("updated_at", 1)])
    # At most one open lobby, so two simultaneous joins always end up together.
    db.matches.create_index(
        "status", unique=True, name="one_waiting", partialFilterExpression={"status": "waiting"}
    )
    _indexes_ready = True


# --- helpers ---------------------------------------------------------------

def body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError(400, "invalid_json")
    return data


def player_name(value):
    if not isinstance(value, str) or not PLAYER_RE.fullmatch(value):
        raise ApiError(400, "invalid_player")
    return value


def checked_int(value, limit, player, field):
    """Malformed values are a 400; well-formed but impossible ones are cheating."""
    if type(value) is not int:  # bool is an int subclass, so isinstance is not enough
        raise ApiError(400, f"invalid_{field}")
    if not 0 <= value <= limit:
        log.warning("cheat_suspected player=%s %s=%s ip=%s", player, field, value,
                    request.headers.get("CF-Connecting-IP", request.remote_addr))
        raise ApiError(403, "cheat_suspected")
    return value


def add_coins(player, coins):
    doc = db.players.find_one_and_update(
        {"_id": player}, {"$inc": {"coins": coins}},
        upsert=True, return_document=ReturnDocument.AFTER,
    )
    unlocked = [name for price, name in SKINS if doc["coins"] >= price]
    db.players.update_one({"_id": player}, {"$addToSet": {"skins": {"$each": unlocked}}})


def record_score(player, score):
    """Keep only the player's best score; the timestamp breaks ties (first one wins)."""
    better = {"$gt": [score, {"$ifNull": ["$score", -1]}]}
    db.leaderboard.update_one({"_id": player}, [{"$set": {
        "score": {"$cond": [better, score, "$score"]},
        "updated_at": {"$cond": [better, time.time(), "$updated_at"]},
    }}], upsert=True)
    add_coins(player, score // POINTS_PER_TAP)


def settle(match):
    """Finish the match once both scores are in or the deadline has passed."""
    while match["status"] == "active":
        taps = match["taps"]
        if len(taps) < 2 and time.time() <= match["ends_at"] + GRACE_SECONDS:
            break
        p1, p2 = taps.get("p1", 0), taps.get("p2", 0)
        winner = "draw" if p1 == p2 else "p1" if p1 > p2 else "p2"
        # Matching on taps means a submit landing right now forces a re-read, and only
        # one request can win this update, so the prize is paid once.
        done = db.matches.find_one_and_update(
            {"_id": match["_id"], "status": "active", "taps": taps},
            {"$set": {"status": "finished", "winner": winner}},
            return_document=ReturnDocument.AFTER,
        )
        if done and winner != "draw":
            add_coins(done["players"][winner], WIN_COINS)
        match = done or db.matches.find_one({"_id": match["_id"]})
    return match


def public(match):
    """Match state for clients: relative times (no clock sync needed) and no tokens."""
    now = time.time()
    out = {
        "id": match["_id"],
        "status": match["status"],
        "players": match["players"],
        "submitted": sorted(match["taps"]),
        "progress": match.get("progress", {}),  # live positions, display only
        "round_ms": int(ROUND_SECONDS * 1000),
    }
    if "starts_at" in match:
        out["starts_in_ms"] = int((match["starts_at"] - now) * 1000)
        out["ends_in_ms"] = int((match["ends_at"] - now) * 1000)
    if match["status"] == "finished":
        out["scores"] = {slot: match["taps"].get(slot, 0) for slot in ("p1", "p2")}
        out["winner"] = match["winner"]
    return out


# --- routes ----------------------------------------------------------------

@app.get("/health")
def health():
    # Liveness only: a database outage must not get healthy API containers killed.
    return jsonify(status="ok")


@app.post("/score")
def post_score():
    data = body()
    player = player_name(data.get("player"))
    score = checked_int(data.get("score"), MAX_SCORE, player, "score")
    record_score(player, score)
    return jsonify(player=player, score=score), 201


@app.get("/leaderboard")
def leaderboard():
    rows = db.leaderboard.find().sort([("score", DESCENDING), ("updated_at", 1)]).limit(10)
    return jsonify(leaderboard=[
        {"rank": i, "player": r["_id"], "score": r["score"]} for i, r in enumerate(rows, 1)
    ])


@app.get("/players/<player_id>")
def get_player(player_id):
    doc = db.players.find_one({"_id": player_name(player_id)})
    if not doc:
        raise ApiError(404, "player_not_found")
    return jsonify(id=doc["_id"], coins=doc["coins"], skins=doc.get("skins", []))


@app.post("/match")
def join_match():
    player = player_name(body().get("player"))
    token = secrets.token_urlsafe(16)
    for _ in range(5):
        now = time.time()
        match = db.matches.find_one_and_update(
            {"status": "waiting", "last_seen": {"$gt": now - WAITING_TTL_SECONDS}},
            {"$set": {
                "status": "active", "players.p2": player, "tokens.p2": token,
                "starts_at": now + COUNTDOWN_SECONDS,
                "ends_at": now + COUNTDOWN_SECONDS + ROUND_SECONDS,
            }},
            return_document=ReturnDocument.AFTER,
        )
        if match:
            return jsonify(public(match) | {"slot": "p2", "token": token})
        db.matches.update_many(
            {"status": "waiting", "last_seen": {"$lte": now - WAITING_TTL_SECONDS}},
            {"$set": {"status": "expired"}},
        )
        match = {
            "_id": secrets.token_hex(6), "status": "waiting", "last_seen": now,
            "players": {"p1": player}, "tokens": {"p1": token}, "taps": {},
        }
        try:
            db.matches.insert_one(match)
        except DuplicateKeyError:
            continue  # someone opened a lobby in between: go join it
        return jsonify(public(match) | {"slot": "p1", "token": token}), 201
    raise ApiError(503, "matchmaking_busy")


@app.get("/match/<match_id>")
def get_match(match_id):
    # Polling doubles as the waiting player's heartbeat.
    match = db.matches.find_one_and_update(
        {"_id": match_id, "status": "waiting"}, {"$set": {"last_seen": time.time()}},
        return_document=ReturnDocument.AFTER,
    ) or db.matches.find_one({"_id": match_id})
    if not match:
        raise ApiError(404, "match_not_found")
    return jsonify(public(settle(match)))


def match_and_slot(match_id, data):
    """Find the match and which player the token belongs to."""
    match = db.matches.find_one({"_id": match_id})
    if not match:
        raise ApiError(404, "match_not_found")
    token = data.get("token")
    slot = next((s for s, t in match["tokens"].items() if t == token), None)
    if slot is None:
        raise ApiError(401, "invalid_token")
    return match, slot


@app.post("/match/<match_id>/progress")
def progress(match_id):
    """Share a live tap count and get the opponent's. Never affects the result."""
    data = body()
    match, slot = match_and_slot(match_id, data)
    taps = checked_int(data.get("taps"), MAX_TAPS, match["players"][slot], "taps")
    updated = db.matches.find_one_and_update(
        {"_id": match_id, "status": "active", "starts_at": {"$lte": time.time()}},
        {"$max": {f"progress.{slot}": taps}},  # $max: late requests can't move a car back
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        raise ApiError(409, "round_not_running")
    return jsonify(public(updated))


@app.post("/match/<match_id>/submit")
def submit(match_id):
    data = body()
    match, slot = match_and_slot(match_id, data)
    player = match["players"][slot]
    taps = checked_int(data.get("taps"), MAX_TAPS, player, "taps")
    if match["status"] == "waiting" or time.time() < match.get("ends_at", 0):
        raise ApiError(409, "round_not_over")
    if slot in match["taps"]:
        raise ApiError(409, "already_submitted")
    if time.time() > match.get("ends_at", 0) + GRACE_SECONDS:
        raise ApiError(409, "round_closed")
    updated = db.matches.find_one_and_update(
        {"_id": match_id, "status": "active", f"taps.{slot}": {"$exists": False}},
        {"$set": {f"taps.{slot}": taps}},
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        raise ApiError(409, "already_submitted")
    record_score(player, taps * POINTS_PER_TAP)
    return jsonify(public(settle(updated)))


if __name__ == "__main__":
    app.run(port=5000)
