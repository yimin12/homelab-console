"""Passkeys of the dashboard's admin mode, kept in filehub's state database: the persistent, private
store both dashboard replicas reach (NetworkPolicy and AuthorizationPolicy `filehub` admit only the
dashboard pods). Only public keys and one-time challenges live here; the dashboard does every check
(passkeys.py). filehub serves these as POST /passkeys/<op>; the browser has no route to them."""
import hashlib
import time

CHALLENGE_TTL = 300
MAX_CHALLENGES = 20  # open ones per user and purpose (the flood limit; a dialog opened a few times must not push a live one out)
MAX_KEYS = 10  # per user; the oldest goes first


def init(db):
    db.execute("CREATE TABLE IF NOT EXISTS passkeys(id TEXT PRIMARY KEY, user TEXT, public_key TEXT, sign_count INTEGER,"
               " mac TEXT, created INTEGER, last_used INTEGER)")
    db.execute("CREATE TABLE IF NOT EXISTS passkey_challenges(challenge TEXT PRIMARY KEY, user TEXT, purpose TEXT,"
               " expires INTEGER)")


def handle(db, lock, op, body):
    """(status, answer) for one operation. A missing or mistyped field raises (filehub answers 400)."""
    def text(name):
        value = body[name]
        if not isinstance(value, str) or not 0 < len(value) <= 2048:
            raise ValueError("bad request")
        return value

    def count():
        value = body["sign_count"]
        if type(value) is not int or value < 0:
            raise ValueError("bad request")
        return value

    def digest(name):  # challenges are kept hashed: reading this table gives nothing to sign
        return hashlib.sha256(text(name).encode()).hexdigest()

    user, now = text("user"), int(time.time())
    with lock:
        if op == "list":
            rows = db.execute("SELECT id, public_key, sign_count, mac FROM passkeys WHERE user=?", (user,)).fetchall()
            return 200, {"ok": True, "keys": [dict(zip(("id", "public_key", "sign_count", "mac"), r)) for r in rows]}
        if op == "challenge":
            purpose = text("purpose")
            db.execute("DELETE FROM passkey_challenges WHERE expires<=?", (now,))
            db.execute("INSERT INTO passkey_challenges(challenge,user,purpose,expires) VALUES(?,?,?,?)",
                       (digest("challenge"), user, purpose, now + CHALLENGE_TTL))
            db.execute("DELETE FROM passkey_challenges WHERE user=? AND purpose=? AND rowid NOT IN (SELECT rowid FROM"
                       " passkey_challenges WHERE user=? AND purpose=? ORDER BY rowid DESC LIMIT ?)",
                       (user, purpose, user, purpose, MAX_CHALLENGES))
            return 200, {"ok": True}
        if op == "consume":  # one statement: of two requests with the same challenge only one gets it
            cur = db.execute("DELETE FROM passkey_challenges WHERE challenge=? AND user=? AND purpose=? AND expires>?",
                             (digest("challenge"), user, text("purpose"), now))
            return 200, {"ok": cur.rowcount == 1}
        if op == "add":
            key_id = text("id")
            owner = db.execute("SELECT user FROM passkeys WHERE id=?", (key_id,)).fetchone()
            if owner and owner[0] != user:
                return 200, {"ok": False}
            db.execute("INSERT OR REPLACE INTO passkeys(id,user,public_key,sign_count,mac,created,last_used)"
                       " VALUES(?,?,?,?,?,?,NULL)", (key_id, user, text("public_key"), count(), text("mac"), now))
            db.execute("DELETE FROM passkeys WHERE user=? AND rowid NOT IN"
                       " (SELECT rowid FROM passkeys WHERE user=? ORDER BY rowid DESC LIMIT ?)", (user, user, MAX_KEYS))
            return 200, {"ok": True}
        if op == "used":
            db.execute("UPDATE passkeys SET sign_count=MAX(sign_count, ?), last_used=? WHERE id=? AND user=?",  # never back
                       (count(), now, text("id"), user))
            return 200, {"ok": True}
    return 404, {"ok": False, "error": "not found"}
