"""Tap Race API. State lives in MongoDB and S3, so any number of workers can run."""
import base64
import hashlib
import io
import json
import logging
import os
import re
import secrets
import time
from datetime import datetime, timedelta, timezone

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from flask import Flask, jsonify, request
from kyber_py.ml_kem import ML_KEM_768
from PIL import Image, ImageOps
from pymongo import DESCENDING, MongoClient, ReturnDocument
from pymongo.errors import DuplicateKeyError, PyMongoError
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

MONGO_URI = os.environ.get("MONGO_URI", "mongodb://localhost:27017")
MONGO_DB = os.environ.get("MONGO_DB", "cloudracer")
COUNTDOWN_SECONDS = float(os.environ.get("COUNTDOWN_SECONDS", "3"))
ROUND_SECONDS = float(os.environ.get("ROUND_SECONDS", "10"))
GRACE_SECONDS = float(os.environ.get("GRACE_SECONDS", "5"))  # time to submit after the round
SESSION_DAYS = float(os.environ.get("SESSION_DAYS", "7"))
AVATAR_MAX_MB = float(os.environ.get("AVATAR_MAX_MB", "10"))
S3_BUCKET = os.environ.get("S3_BUCKET", "")
S3_REGION = os.environ.get("S3_REGION", "us-east-1")
S3_ENDPOINT_URL = os.environ.get("S3_ENDPOINT_URL") or None  # empty means real AWS S3
WAITING_TTL_SECONDS = 10  # a waiting player who stops polling is dropped

MAX_TAPS = int(ROUND_SECONDS * 30)  # nobody taps faster than 30/s
TAPS_PER_SECOND = MAX_TAPS / ROUND_SECONDS
TAP_BURST = 10  # small slack for a slow first report or network jitter
POINTS_PER_TAP = 100
WIN_COINS = 50
DEFAULT_SKIN = "rookie-red"  # everyone owns it
SKINS = {DEFAULT_SKIN: 0, "neon-green": 100, "midnight-blue": 300, "solid-gold": 1000}  # prices
AVATAR_SIZE = 256
AVATAR_MAX_PIXELS = 25_000_000  # a tiny file can unpack into gigabytes of pixels
PLAYER_RE = re.compile(r"[A-Za-z0-9_-]{1,20}")
PQC_KEY_ID = "ml-kem-768"
PQC_INFO = b"tap-race receipt v1"
RECEIPT_ALG = "ML-KEM-768 + AES-256-GCM"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("cloud-racer")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024
# connect=False: gunicorn forks after import, and the API must boot even if the DB is down.
db = MongoClient(MONGO_URI, serverSelectionTimeoutMS=2000, connect=False)[MONGO_DB]
_indexes_ready = False
# No credentials here: boto3 reads AWS_ACCESS_KEY_ID/AWS_SECRET_ACCESS_KEY, or the EC2 IAM role.
s3 = boto3.client("s3", region_name=S3_REGION, endpoint_url=S3_ENDPOINT_URL, config=Config(
    connect_timeout=2, read_timeout=5, retries={"total_max_attempts": 2}))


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


@app.errorhandler(BotoCoreError)
@app.errorhandler(ClientError)
def on_storage_error(err):
    log.error("storage_unavailable %s", err)
    return jsonify(error="storage_unavailable"), 503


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
    db.sessions.create_index("expires_at", expireAfterSeconds=0)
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


def token_hash(token):
    """Sessions are stored hashed, so a database leak does not hand out logins."""
    return hashlib.sha256(token.encode()).hexdigest()


def bearer_token():
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    return token if scheme == "Bearer" else ""


def current_user():
    session = db.sessions.find_one(
        {"_id": token_hash(bearer_token()), "expires_at": {"$gt": datetime.now(timezone.utc)}})
    user = session and db.users.find_one({"_id": session["user"]})
    if not user:
        raise ApiError(401, "login_required")
    return user


def credentials():
    data = body()
    name, password = player_name(data.get("username")), data.get("password")
    if not isinstance(password, str) or not 8 <= len(password) <= 128:
        raise ApiError(400, "invalid_password")
    return name, password


def new_session(user):
    token = secrets.token_urlsafe(32)
    db.sessions.insert_one({
        "_id": token_hash(token), "user": user["_id"],
        "expires_at": datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS),
    })
    return {"token": token, "user": profile(user)}


def avatar_url(user):
    # The version changes on every upload, so browsers can cache each picture forever.
    version = user and user.get("avatar")
    return f"/players/{user['name']}/avatar?v={version}" if version else None


def profile(user):
    return {"id": user["name"], "avatar": avatar_url(user), **inventory(user["name"])}


def clean_image(stream):
    """Decode and re-encode, so only pixels are stored: no GPS metadata, no disguised files."""
    try:
        with Image.open(stream, formats=("JPEG", "PNG", "WEBP")) as image:
            if image.width * image.height > AVATAR_MAX_PIXELS:
                raise ApiError(413, "image_too_large")
            image.draft("RGB", (AVATAR_SIZE * 2, AVATAR_SIZE * 2))  # decode big JPEGs cheaply
            image = ImageOps.exif_transpose(image).convert("RGBA")
            image = ImageOps.fit(image, (AVATAR_SIZE, AVATAR_SIZE))
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise ApiError(400, "invalid_image") from None
    out = io.BytesIO()
    image.save(out, "WEBP", quality=85)
    return out.getvalue()


def cheat(player, field, value, reason):
    log.warning("cheat_suspected player=%s %s=%s ip=%s reason=%s", player, field, value,
                request.headers.get("CF-Connecting-IP", request.remote_addr), reason)


def checked_int(value, limit, player, field):
    """Malformed values are a 400; well-formed but impossible ones are cheating."""
    if type(value) is not int:  # bool is an int subclass, so isinstance is not enough
        raise ApiError(400, f"invalid_{field}")
    if not 0 <= value <= limit:
        cheat(player, field, value, "over_limit")
        raise ApiError(403, "cheat_suspected")
    return value


def tap_cap(match, now):
    """Most taps a player could have made since the round started."""
    elapsed = max(0.0, min(now, match["ends_at"]) - match["starts_at"])
    return int(elapsed * TAPS_PER_SECOND) + TAP_BURST


def add_coins(player, coins):
    db.players.update_one({"_id": player}, {"$inc": {"coins": coins}}, upsert=True)


def inventory(player):
    doc = db.players.find_one({"_id": player}) or {}
    owned = {DEFAULT_SKIN, *doc.get("skins", [])}
    return {"coins": doc.get("coins", 0), "skins": [s for s in SKINS if s in owned],
            "skin": doc.get("skin", DEFAULT_SKIN)}


def skin_choice():
    skin = body().get("skin")
    if not isinstance(skin, str) or skin not in SKINS:
        raise ApiError(400, "unknown_skin")
    return skin


def record_score(player, score):
    """Keep only the player's best score; the timestamp breaks ties (first one wins)."""
    better = {"$gt": [score, {"$ifNull": ["$score", -1]}]}
    db.leaderboard.update_one({"_id": player}, [{"$set": {
        "score": {"$cond": [better, score, "$score"]},
        "updated_at": {"$cond": [better, time.time(), "$updated_at"]},
    }}], upsert=True)


def pqc_keypair():
    """One ML-KEM-768 keypair per deployment, shared by all workers through MongoDB."""
    doc = db.keys.find_one({"_id": PQC_KEY_ID})
    if not doc:
        ek, dk = ML_KEM_768.keygen()
        try:
            db.keys.insert_one({"_id": PQC_KEY_ID, "ek": base64.b64encode(ek).decode(),
                                "dk": base64.b64encode(dk).decode()})
        except DuplicateKeyError:
            pass  # another worker made the key first
        doc = db.keys.find_one({"_id": PQC_KEY_ID})
    return base64.b64decode(doc["ek"]), base64.b64decode(doc["dk"])


def receipt_key(secret):
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=PQC_INFO).derive(secret)


def seal_receipt(match):
    """Encrypt the finished match receipt with a key wrapped by ML-KEM-768."""
    ek, _ = pqc_keypair()
    secret, kem_ct = ML_KEM_768.encaps(ek)
    receipt = {
        "match_id": match["_id"],
        "players": match["players"],
        "scores": {slot: match["taps"].get(slot, 0) for slot in ("p1", "p2")},
        "winner": match["winner"],
    }
    nonce = os.urandom(12)
    data = AESGCM(receipt_key(secret)).encrypt(
        nonce, json.dumps(receipt, separators=(",", ":")).encode(), None)
    db.matches.update_one({"_id": match["_id"], "receipt": {"$exists": False}}, {"$set": {"receipt": {
        "alg": RECEIPT_ALG,
        "ct": base64.b64encode(kem_ct).decode(),
        "nonce": base64.b64encode(nonce).decode(),
        "data": base64.b64encode(data).decode(),
    }}})


def open_receipt(match):
    blob = match["receipt"]
    _, dk = pqc_keypair()
    secret = ML_KEM_768.decaps(dk, base64.b64decode(blob["ct"]))
    plain = AESGCM(receipt_key(secret)).decrypt(
        base64.b64decode(blob["nonce"]), base64.b64decode(blob["data"]), None)
    return json.loads(plain)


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
        if done:
            try:
                seal_receipt(done)
            except Exception as err:  # a receipt problem must not break the result
                log.error("receipt_failed match=%s %s", done["_id"], err)
        match = done or db.matches.find_one({"_id": match["_id"]})
    return match


def public(match):
    """Match state for clients: relative times (no clock sync needed) and no tokens."""
    now = time.time()
    out = {
        "id": match["_id"],
        "status": match["status"],
        "players": match["players"],
        "avatars": match["avatars"],
        "skins": match.get("skins", {}),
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


@app.post("/auth/register")
def register():
    name, password = credentials()
    user = {"_id": name.lower(), "name": name, "password": generate_password_hash(password)}
    try:
        db.users.insert_one(user)
    except DuplicateKeyError:
        raise ApiError(409, "username_taken") from None
    return jsonify(new_session(user)), 201


@app.post("/auth/login")
def login():
    name, password = credentials()
    user = db.users.find_one({"_id": name.lower()})
    if not user or not check_password_hash(user["password"], password):
        log.warning("login_failed player=%s", name)
        raise ApiError(401, "wrong_login")
    return jsonify(new_session(user))


@app.post("/auth/logout")
def logout():
    db.sessions.delete_one({"_id": token_hash(bearer_token())})
    return "", 204


@app.get("/me")
def me():
    return jsonify(profile(current_user()))


@app.put("/me/avatar")
def upload_avatar():
    user = current_user()
    request.max_content_length = int(AVATAR_MAX_MB * 1024 * 1024)
    upload = request.files.get("file")
    if not upload:
        raise ApiError(400, "file_required")
    s3.put_object(Bucket=S3_BUCKET, Key=f"avatars/{user['_id']}.webp",
                  Body=clean_image(upload.stream), ContentType="image/webp")
    user["avatar"] = secrets.token_hex(4)
    db.users.update_one({"_id": user["_id"]}, {"$set": {"avatar": user["avatar"]}})
    log.info("avatar_uploaded player=%s", user["name"])
    return jsonify(profile(user))


@app.get("/skins")
def list_skins():
    return jsonify(skins=[{"id": skin, "price": price} for skin, price in SKINS.items()])


@app.post("/me/skins")
def buy_skin():
    user, skin = current_user(), skin_choice()
    # One atomic update checks the balance, takes the coins and hands over the skin, so
    # a double click can't pay twice and two purchases can't spend the same coins.
    bought = skin != DEFAULT_SKIN and db.players.update_one(
        {"_id": user["name"], "coins": {"$gte": SKINS[skin]}, "skins": {"$ne": skin}},
        {"$inc": {"coins": -SKINS[skin]}, "$push": {"skins": skin}, "$set": {"skin": skin}},
    ).modified_count
    if not bought:
        owned = skin in inventory(user["name"])["skins"]
        raise ApiError(409, "already_owned" if owned else "not_enough_coins")
    log.info("skin_bought player=%s skin=%s", user["name"], skin)
    return jsonify(profile(user)), 201


@app.put("/me/skin")
def use_skin():
    user, skin = current_user(), skin_choice()
    if skin not in inventory(user["name"])["skins"]:
        raise ApiError(403, "skin_not_owned")
    db.players.update_one({"_id": user["name"]}, {"$set": {"skin": skin}}, upsert=True)
    return jsonify(profile(user))


@app.get("/players/<player_id>/avatar")
def get_avatar(player_id):
    """The bucket stays private: pictures are only reachable through the API."""
    user = db.users.find_one({"_id": player_name(player_id).lower()})
    if not user or not user.get("avatar"):
        raise ApiError(404, "avatar_not_found")
    data = s3.get_object(Bucket=S3_BUCKET, Key=f"avatars/{user['_id']}.webp")["Body"].read()
    current = request.args.get("v") == user["avatar"]
    return data, {
        "Content-Type": "image/webp", "X-Content-Type-Options": "nosniff",
        "Cache-Control": "public, max-age=31536000, immutable" if current else "no-cache",
    }


@app.get("/leaderboard")
def leaderboard():
    rows = list(db.leaderboard.find().sort([("score", DESCENDING), ("updated_at", 1)]).limit(10))
    users = {u["name"]: u for u in db.users.find({"_id": {"$in": [r["_id"].lower() for r in rows]}})}
    return jsonify(leaderboard=[
        {"rank": i, "player": r["_id"], "score": r["score"],
         "avatar": avatar_url(users.get(r["_id"]))} for i, r in enumerate(rows, 1)
    ])


@app.get("/players/<player_id>")
def get_player(player_id):
    if not db.players.find_one({"_id": player_name(player_id)}):
        raise ApiError(404, "player_not_found")
    return jsonify(id=player_id, **inventory(player_id))


@app.post("/match")
def join_match():
    user = current_user()
    player = user["name"]
    skin = inventory(player)["skin"]
    token = secrets.token_urlsafe(16)
    for _ in range(5):
        now = time.time()
        match = db.matches.find_one_and_update(
            {"status": "waiting", "last_seen": {"$gt": now - WAITING_TTL_SECONDS},
             "players.p1": {"$ne": player}},  # racing yourself would be free coins
            {"$set": {
                "status": "active", "players.p2": player, "tokens.p2": token,
                "avatars.p2": avatar_url(user), "skins.p2": skin,
                "starts_at": now + COUNTDOWN_SECONDS,
                "ends_at": now + COUNTDOWN_SECONDS + ROUND_SECONDS,
            }},
            return_document=ReturnDocument.AFTER,
        )
        if match:
            return jsonify(public(match) | {"slot": "p2", "token": token})
        # Close abandoned lobbies, and this player's own from a reload or another tab.
        db.matches.update_many(
            {"status": "waiting", "$or": [
                {"last_seen": {"$lte": now - WAITING_TTL_SECONDS}}, {"players.p1": player}]},
            {"$set": {"status": "expired"}},
        )
        match = {
            "_id": secrets.token_hex(6), "status": "waiting", "last_seen": now,
            "players": {"p1": player}, "tokens": {"p1": token}, "taps": {},
            "avatars": {"p1": avatar_url(user)}, "skins": {"p1": skin},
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


@app.get("/match/<match_id>/receipt")
def get_receipt(match_id):
    """Decrypt the finished match receipt with the server's ML-KEM private key."""
    match = db.matches.find_one({"_id": match_id})
    if not match:
        raise ApiError(404, "match_not_found")
    match = settle(match)
    if match["status"] != "finished":
        raise ApiError(409, "receipt_not_ready")
    if "receipt" not in match:
        try:
            seal_receipt(match)
        except Exception as err:
            log.error("receipt_failed match=%s %s", match_id, err)
            raise ApiError(500, "receipt_unreadable") from None
        match = db.matches.find_one({"_id": match_id})
    try:
        receipt = open_receipt(match)
    except Exception as err:
        log.error("receipt_unreadable match=%s %s", match_id, err)
        raise ApiError(500, "receipt_unreadable") from None
    blob = match["receipt"]
    return jsonify(receipt=receipt, protection={
        "algorithm": blob["alg"],
        "kem_ciphertext_bytes": len(base64.b64decode(blob["ct"])),
        "receipt_ciphertext_bytes": len(base64.b64decode(blob["data"])),
    })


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
    player = match["players"][slot]
    taps = checked_int(data.get("taps"), MAX_TAPS, player, "taps")
    now = time.time()
    if match["status"] != "active" or now < match["starts_at"]:
        raise ApiError(409, "round_not_running")
    if match.get("cheating", {}).get(slot):
        raise ApiError(403, "cheat_suspected")
    if taps > tap_cap(match, now):
        db.matches.update_one({"_id": match_id}, {"$set": {f"cheating.{slot}": True}})
        cheat(player, "taps", taps, "burst")
        raise ApiError(403, "cheat_suspected")
    updated = db.matches.find_one_and_update(
        {"_id": match_id, "status": "active", "starts_at": {"$lte": now},
         f"cheating.{slot}": {"$ne": True}},
        {"$max": {f"progress.{slot}": taps}},  # $max: late requests can't move a car back
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        fresh = db.matches.find_one({"_id": match_id}) or {}
        if fresh.get("cheating", {}).get(slot):
            raise ApiError(403, "cheat_suspected")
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
    if match.get("cheating", {}).get(slot):
        cheat(player, "taps", taps, "burst")
        raise ApiError(403, "cheat_suspected")
    updated = db.matches.find_one_and_update(
        {"_id": match_id, "status": "active", f"taps.{slot}": {"$exists": False},
         f"cheating.{slot}": {"$ne": True}},
        {"$set": {f"taps.{slot}": taps}},
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        fresh = db.matches.find_one({"_id": match_id}) or {}
        if fresh.get("cheating", {}).get(slot):
            cheat(player, "taps", taps, "burst")
            raise ApiError(403, "cheat_suspected")
        raise ApiError(409, "already_submitted")
    record_score(player, taps * POINTS_PER_TAP)
    add_coins(player, taps)
    return jsonify(public(settle(updated)))


if __name__ == "__main__":
    app.run(port=5000)
