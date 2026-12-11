"""Admin mode with a passkey, end to end: the real app and the real filehub store over HTTP, and a
software authenticator that signs like a browser would."""
import hashlib
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

import cbor2
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url as b64

import app
import filehub
import passkey_store
import passkeys

RP, ORIGIN = "home.dev.example.com", "https://home.dev.example.com"
UP, UV, AT = 0x01, 0x04, 0x40


class Authenticator:
    def __init__(self):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.id = os.urandom(32)

    def client_data(self, kind, options, origin):
        return json.dumps({"type": kind, "challenge": options["challenge"], "origin": origin}).encode()

    def auth_data(self, rp, flags, count):
        return hashlib.sha256(rp.encode()).digest() + bytes([flags]) + count.to_bytes(4, "big")

    def create(self, options, origin=ORIGIN, rp=RP, flags=UP | UV):
        n = self.key.public_key().public_numbers()
        cose = cbor2.dumps({1: 2, 3: -7, -1: 1, -2: n.x.to_bytes(32, "big"), -3: n.y.to_bytes(32, "big")})
        data = self.auth_data(rp, flags | AT, 0) + bytes(16) + len(self.id).to_bytes(2, "big") + self.id + cose
        return {"id": b64(self.id), "rawId": b64(self.id), "type": "public-key",
                "response": {"clientDataJSON": b64(self.client_data("webauthn.create", options, origin)),
                             "attestationObject": b64(cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": data}))}}

    def get(self, options, origin=ORIGIN, rp=RP, flags=UP | UV, count=0):
        client, data = self.client_data("webauthn.get", options, origin), self.auth_data(rp, flags, count)
        sig = self.key.sign(data + hashlib.sha256(client).digest(), ec.ECDSA(hashes.SHA256()))
        return {"id": b64(self.id), "rawId": b64(self.id), "type": "public-key",
                "response": {"clientDataJSON": b64(client), "authenticatorData": b64(data), "signature": b64(sig)}}


class Passkeys(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.saved_db = filehub.DB
        filehub.open_db(os.path.join(cls.tmp, "fh.db"))
        cls.servers = [filehub.Server(("127.0.0.1", 0), filehub.Handler), app.Server(("127.0.0.1", 0), app.Handler)]
        for s in cls.servers:
            threading.Thread(target=s.serve_forever, daemon=True).start()
        cls.store, cls.port = (s.server_address[1] for s in cls.servers)

    @classmethod
    def tearDownClass(cls):
        for s in cls.servers:
            s.shutdown()
            s.server_close()
        filehub.DB.close()
        filehub.DB = cls.saved_db
        shutil.rmtree(cls.tmp)

    def setUp(self):
        for p in (mock.patch.object(app, "ADMIN_PASSWORD", "pw-for-tests"), mock.patch.object(app, "ADMIN_GATE", True),
                  mock.patch.object(app, "ADMIN_SESSION_KEY", b"k" * 32), mock.patch.object(app, "DEV_NO_AUTH", False),
                  mock.patch.object(passkeys, "STORE", f"http://127.0.0.1:{self.store}"),
                  mock.patch.object(passkeys, "RP_ID", RP), mock.patch.object(passkeys, "ORIGIN", ORIGIN)):
            p.start()
            self.addCleanup(p.stop)
        app._ADMIN_FAILS.clear()
        filehub.DB.execute("DELETE FROM passkeys")
        filehub.DB.execute("DELETE FROM passkey_challenges")

    def post(self, step, body=None, user="alice", groups="homelab-admins", raw=None, cookie=None):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/admin/{step}", method="POST",
            data=raw if raw is not None else json.dumps(body or {}).encode(),
            headers={"X-Authentik-Username": user, "X-Authentik-Groups": groups, "X-Requested-With": "dashboard",
                     "Content-Type": "application/json", **({"Cookie": cookie} if cookie else {})})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read()), r.headers.get("Set-Cookie")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read()), e.headers.get("Set-Cookie")

    def unlocked(self, user="alice"):
        """The cookie the password dialog has by the time it asks to add a passkey."""
        code, _, cookie = self.post("unlock", {"password": "pw-for-tests"}, user=user)
        self.assertEqual(code, 200)
        return cookie.split(";")[0]

    def register(self, credential, user="alice"):
        return self.post("passkey/register", {"credential": credential}, user=user, cookie=self.unlocked(user))

    def enroll(self, user="alice"):
        auth = Authenticator()
        options = self.post("passkey/register-options", {"password": "pw-for-tests"}, user=user)[1]["options"]
        self.assertEqual(self.register(auth.create(options), user)[0], 200)
        return auth

    def login_options(self, **kw):
        return self.post("passkey/options", **kw)[1]["options"]

    def assert_refused(self, credential, **kw):
        code, _, cookie = self.post("passkey/unlock", {"credential": credential}, **kw)
        self.assertEqual((code, cookie), (401, None))

    def test_register_then_unlock(self):
        self.assertIsNone(self.login_options())
        auth = self.enroll()
        options = self.login_options()
        self.assertEqual((options["rpId"], options["userVerification"]), (RP, "required"))
        self.assertEqual([c["id"] for c in options["allowCredentials"]], [b64(auth.id)])
        code, out, cookie = self.post("passkey/unlock", {"credential": auth.get(options)})
        self.assertEqual((code, out["unlocked"]), (200, True))
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        self.assertGreater(app.admin_until("alice", cookie.split(";")[0]), time.time())

    def test_a_signature_works_once(self):
        auth = self.enroll()
        credential = auth.get(self.login_options())
        self.assertEqual(self.post("passkey/unlock", {"credential": credential})[0], 200)
        self.assert_refused(credential)

    def test_wrong_origin_site_or_unverified_user(self):
        auth = self.enroll()
        for wrong in ({"origin": "https://evil.example.com"}, {"rp": "evil.example.com"}, {"flags": UP}, {"flags": UV}):
            self.assert_refused(auth.get(self.login_options(), **wrong))

    def test_unknown_key_forged_challenge_and_garbage(self):
        auth = self.enroll()
        self.assert_refused(Authenticator().get(self.login_options()))
        stranger = Authenticator()
        stranger.id = auth.id  # right id, wrong private key
        self.assert_refused(stranger.get(self.login_options()))
        self.assert_refused(auth.get({"challenge": b64(os.urandom(32))}))
        for junk in (None, 5, "x", [], {}, {"id": b64(auth.id)}, {"id": b64(auth.id), "response": 5},
                     {"id": b64(auth.id), "response": {"clientDataJSON": "!!"}},
                     {"id": b64(auth.id), "response": {"clientDataJSON": b64(b"[1]")}}):
            self.assert_refused(junk)
        self.assertEqual(self.post("passkey/unlock", raw=b"[1]")[0], 400)
        self.assertEqual(self.post("passkey/nothing")[0], 404)

    def test_expired_challenge(self):
        auth = self.enroll()
        options = self.login_options()
        filehub.DB.execute("UPDATE passkey_challenges SET expires=?", (int(time.time()) - 1,))
        self.assert_refused(auth.get(options))

    def test_adding_a_passkey_needs_the_password(self):
        auth = Authenticator()
        self.assertEqual(self.post("passkey/register-options", {"password": "nope"})[0], 401)
        self.assertEqual(self.post("passkey/register-options", {})[0], 400)
        self.assertEqual(self.register(auth.create({"challenge": b64(os.urandom(32))}))[0], 400)
        self.enroll()
        # a login challenge (issued without the password) cannot register anything
        self.assertEqual(self.register(auth.create(self.login_options()))[0], 400)
        self.assertEqual(len(self.login_options()["allowCredentials"]), 1)

    def test_a_live_registration_challenge_is_not_enough_without_the_unlock(self):
        mine = Authenticator()
        options = self.post("passkey/register-options", {"password": "pw-for-tests"})[1]["options"]
        code, _, cookie = self.post("passkey/register", {"credential": mine.create(options)})  # no cookie
        self.assertEqual((code, cookie), (401, None))
        self.assertIsNone(self.login_options())
        credential = mine.create(options)
        self.assertEqual(self.register(credential)[0], 200)  # the same challenge still works for the dialog, once
        self.assertEqual(self.register(credential)[0], 400)

    def test_a_new_password_retires_the_passkeys(self):
        auth = self.enroll()
        credential = auth.get(self.login_options())
        with mock.patch.object(app, "ADMIN_PASSWORD", "another"):
            self.assertIsNone(self.login_options())
            self.assert_refused(credential)

    def test_a_password_change_in_the_middle_of_a_rollout_erases_nothing(self):
        auth = self.enroll()
        with mock.patch.object(app, "ADMIN_PASSWORD", "another"):  # a replica that already has the new secrets
            self.assertIsNone(self.login_options())
        self.assertEqual(filehub.DB.execute("SELECT count(*) FROM passkeys").fetchone()[0], 1)
        self.assertEqual(self.post("passkey/unlock", {"credential": auth.get(self.login_options())})[0], 200)

    def test_a_new_password_ends_a_registration_under_way(self):
        cookie = self.unlocked()
        options = self.post("passkey/register-options", {"password": "pw-for-tests"})[1]["options"]
        with mock.patch.object(app, "ADMIN_PASSWORD", "another"):
            code = self.post("passkey/register", {"credential": Authenticator().create(options)}, cookie=cookie)[0]
            self.assertEqual(code, 400)
            self.assertIsNone(self.login_options())

    def test_writing_the_database_gives_no_way_in(self):
        self.enroll()
        mine, db = Authenticator(), filehub.DB
        mac = db.execute("SELECT mac FROM passkeys").fetchone()[0]
        options = self.login_options()
        n = mine.key.public_key().public_numbers()
        cose = cbor2.dumps({1: 2, 3: -7, -1: 1, -2: n.x.to_bytes(32, "big"), -3: n.y.to_bytes(32, "big")})
        db.execute("INSERT INTO passkeys VALUES(?,?,?,0,?,0,NULL)", (b64(mine.id), "alice", b64(cose), mac))
        self.assert_refused(mine.get(options))  # a key put there with a copied MAC
        forged = b64(int(time.time()).to_bytes(8, "big") + os.urandom(56))
        hashed = hashlib.sha256(forged.encode()).hexdigest()
        db.execute("INSERT INTO passkey_challenges VALUES(?,?,?,?)", (hashed, "alice", "register", int(time.time()) + 300))
        self.assertEqual(self.register(mine.create({"challenge": forged}))[0], 400)
        self.assertNotIn(b64(mine.id), [c["id"] for c in self.login_options()["allowCredentials"]])

    def test_challenges_are_kept_hashed(self):
        options = self.login_options() or self.enroll() and self.login_options()
        stored = [r[0] for r in filehub.DB.execute("SELECT challenge FROM passkey_challenges")]
        self.assertNotIn(options["challenge"], stored)
        self.assertIn(hashlib.sha256(options["challenge"].encode()).hexdigest(), stored)

    def test_a_challenge_cannot_be_relabelled(self):
        auth = self.enroll()
        for column, value in (("purpose", "register"), ("user", "bob")):
            filehub.DB.execute("DELETE FROM passkey_challenges")
            options = self.login_options()
            filehub.DB.execute(f"UPDATE passkey_challenges SET {column}=?", (value,))
            if column == "purpose":
                self.assertEqual(self.register(auth.create(options))[0], 400)
            else:
                bob = Authenticator()
                self.assertEqual(self.register(bob.create(options), user="bob")[0], 400)
            self.assert_refused(auth.get(options))

    def test_the_dashboard_checks_a_challenge_s_age_itself(self):
        auth = self.enroll()
        credential = auth.get(self.login_options())
        later = mock.Mock(time=lambda: time.time() + passkeys.CHALLENGE_TTL + 5)  # filehub's own expiry stays real
        with mock.patch.object(passkeys, "time", later):
            self.assert_refused(credential)

    def test_huge_or_deeply_nested_input_is_refused_not_fatal(self):
        auth = self.enroll()
        self.assertEqual(self.post("passkey/unlock", raw=b"[" * 16_000)[0], 400)  # past the recursion limit
        self.assertEqual(self.post("passkey/unlock", raw=b" " * 20_000)[0], 413)
        for deep in (b"[" * 6500, b" " * 3000 + b"{}"):  # nested; and valid but over the 4096-character cap
            self.assert_refused({"id": b64(auth.id), "response": {"clientDataJSON": b64(deep)}})
        with mock.patch.object(passkeys, "base64url_to_bytes", side_effect=AssertionError("decoded")):  # refused before decoding
            self.assert_refused({"id": b64(auth.id), "response": {"clientDataJSON": "A" * 4097}})
        self.assertEqual(self.post("passkey/options")[0], 200)

    def test_a_failed_counter_write_does_not_refuse_a_good_touch(self):
        auth = self.enroll()
        credential = auth.get(self.login_options())
        real = passkeys._store

        def flaky(op, user, **fields):
            if op == "used":
                raise passkeys.Unavailable("filehub went away")
            return real(op, user, **fields)

        with mock.patch.object(passkeys, "_store", flaky):
            self.assertEqual(self.post("passkey/unlock", {"credential": credential})[0], 200)
        self.assert_refused(credential)  # and the challenge was spent
        self.assert_refused(Authenticator().get(self.login_options()))  # a bad signature still fails first

    def test_not_while_the_gate_is_off(self):
        with mock.patch.object(app, "ADMIN_GATE", False):
            self.assertEqual(self.post("passkey/options")[0], 503)

    def test_registering_without_the_library_says_so(self):
        with mock.patch.object(passkeys, "webauthn", None):
            self.assertEqual(self.post("passkey/register-options", {"password": "pw-for-tests"})[0], 503)
            self.assertEqual(self.register({})[0], 503)

    def test_only_admins(self):
        auth = self.enroll()
        credential = auth.get(self.login_options())
        for step, body in (("options", {}), ("unlock", {"credential": credential}),
                           ("register-options", {"password": "pw-for-tests"}), ("register", {})):
            code, _, cookie = self.post(f"passkey/{step}", body, groups="users")
            self.assertEqual((code, cookie), (403, None), step)

    def test_without_filehub_or_the_library_it_stays_locked(self):
        auth = self.enroll()
        credential = auth.get(self.login_options())
        for broken in (mock.patch.object(passkeys, "STORE", "http://127.0.0.1:1"),
                       mock.patch.object(passkeys, "webauthn", None)):
            with broken:
                code, _, cookie = self.post("passkey/unlock", {"credential": credential})
                self.assertEqual((code, cookie), (503, None))
                self.assertEqual(self.post("passkey/options")[0], 503)

    def test_not_configured(self):
        with mock.patch.object(app, "ADMIN_SESSION_KEY", b""):
            self.assertEqual(self.post("passkey/options")[0], 503)

    def test_the_file_page_has_no_way_to_the_store(self):
        self.assertNotIn("/passkeys/add", app.Handler.FILES_WRITES)
        for path in ("/api/files/passkeys/add", "/api/files/passkeys/list"):
            req = urllib.request.Request(
                f"http://127.0.0.1:{self.port}{path}", data=b"{}", method="POST",
                headers={"X-Authentik-Username": "alice", "X-Authentik-Groups": "homelab-admins",
                         "X-Requested-With": "dashboard", "Content-Type": "application/json"})
            with self.assertRaises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(req, timeout=5)
            self.assertEqual(e.exception.code, 404)

    def test_store_keeps_its_limits(self):
        lock, db = filehub.DB_LOCK, filehub.DB
        for i in range(passkey_store.MAX_CHALLENGES + 3):
            passkey_store.handle(db, lock, "challenge", {"user": "u", "purpose": "login", "challenge": f"c{i}"})
        self.assertEqual(db.execute("SELECT count(*) FROM passkey_challenges").fetchone()[0], passkey_store.MAX_CHALLENGES)
        for i in range(passkey_store.MAX_KEYS + 3):
            passkey_store.handle(db, lock, "add", {"user": "u", "id": f"k{i}", "public_key": "p", "sign_count": 0, "mac": "f"})
        keys = passkey_store.handle(db, lock, "list", {"user": "u"})[1]["keys"]
        self.assertEqual(len(keys), passkey_store.MAX_KEYS)
        self.assertNotIn("k0", [k["id"] for k in keys])
        used = lambda n: passkey_store.handle(db, lock, "used", {"user": "u", "id": "k12", "sign_count": n})
        used(9)
        used(3)  # the counter never goes back
        counts = {k["id"]: k["sign_count"] for k in passkey_store.handle(db, lock, "list", {"user": "u"})[1]["keys"]}
        self.assertEqual(counts["k12"], 9)


if __name__ == "__main__":
    unittest.main()
