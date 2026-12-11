"""Admin mode with a passkey instead of the password (WebAuthn; Google Password Manager, iCloud Keychain,
Windows Hello, security keys). The checks are py_webauthn's; the public keys and one-time challenges are
kept by filehub (passkey_store.py). A passkey is added only after the admin password (app.py).
filehub is only storage: every stored key and every challenge carries a MAC (`seal`, app.passkey_seal)
made from the session key and the password, so whoever can write that database cannot add a way in, and
changing the password (or the session key) retires every passkey.
Everything here fails closed; the password stays as the way in when a passkey or filehub does not work."""
import hashlib
import hmac
import http.client
import json
import os
import secrets
import time
import urllib.request

try:
    import webauthn
    from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
    from webauthn.helpers.structs import (AuthenticatorSelectionCriteria, PublicKeyCredentialDescriptor,
                                          ResidentKeyRequirement, UserVerificationRequirement)
except ImportError:  # a local run without backend/requirements.txt: password only (the image build checks it)
    webauthn = None

# The browser binds a passkey to this host name, and signs the origin it was used on.
RP_ID = os.environ.get("PASSKEY_RP_ID", "home.dev.example.com")
ORIGIN = os.environ.get("PASSKEY_ORIGIN", "https://" + RP_ID)
STORE = os.environ.get("FILEHUB_URL", "http://filehub.dashboard.svc:8090")
CHALLENGE_TTL = 300


class Unavailable(Exception):
    """No passkeys right now: the library is missing or filehub did not answer."""


def _need_library():
    if webauthn is None:
        raise Unavailable("py_webauthn is not installed")


def _store(op, user, **fields):
    _need_library()
    req = urllib.request.Request(f"{STORE}/passkeys/{op}", data=json.dumps({"user": user, **fields}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read())
    except (OSError, ValueError, http.client.HTTPException) as e:
        raise Unavailable(str(e)) from e


def _same(mac, expected):
    return hmac.compare_digest(str(mac).encode(), expected.encode())


def _keys(seal, user):
    """This user's passkeys whose MAC holds. The others (from an older password or session key, or not
    written by us) are skipped, not deleted: during a rollout the replicas hold different secrets for a
    moment, and one must not erase what another just added."""
    return [k for k in _store("list", user)["keys"] if _same(k["mac"], seal("key", user, k["id"], k["public_key"]))]


def _descriptors(keys):
    return [PublicKeyCredentialDescriptor(id=base64url_to_bytes(k["id"])) for k in keys]


def _new_challenge(seal, user, purpose):
    """Time and random bytes, then their MAC for this user and purpose."""
    head = int(time.time()).to_bytes(8, "big") + secrets.token_bytes(24)
    challenge = head + bytes.fromhex(seal(purpose, user, head.hex()))
    _store("challenge", user, purpose=purpose, challenge=bytes_to_base64url(challenge))
    return challenge


def _take_challenge(seal, user, purpose, credential):
    """The challenge the browser signed, if we made it for this user and purpose, it is recent, and nobody
    used it yet (the store's part)."""
    try:
        sent = credential["response"]["clientDataJSON"]
        if not isinstance(sent, str) or len(sent) > 4096:  # a real one is under 1 KiB
            return None
        challenge = json.loads(base64url_to_bytes(sent))["challenge"]
        if not isinstance(challenge, str) or not 0 < len(challenge) <= 128:
            return None
        raw = base64url_to_bytes(challenge)
    except (KeyError, TypeError, ValueError, RecursionError):
        return None
    head, mac = raw[:32], raw[32:]
    if not _same(mac.hex(), seal(purpose, user, head.hex())):
        return None
    if not -60 <= time.time() - int.from_bytes(head[:8], "big") <= CHALLENGE_TTL:  # 60: the replicas' clocks
        return None
    return raw if _store("consume", user, purpose=purpose, challenge=challenge)["ok"] else None


def login_options(seal, user):
    """Options for navigator.credentials.get, or None when this user has no passkey."""
    keys = _keys(seal, user)
    if not keys:
        return None
    options = webauthn.generate_authentication_options(
        rp_id=RP_ID, challenge=_new_challenge(seal, user, "login"), allow_credentials=_descriptors(keys),
        user_verification=UserVerificationRequirement.REQUIRED)
    return json.loads(webauthn.options_to_json(options))


def check_login(seal, user, credential):
    """True only for a fresh, user-verified signature of one of this user's passkeys on our origin."""
    keys = _keys(seal, user)
    key = next((k for k in keys if isinstance(credential, dict) and k["id"] == credential.get("id")), None)
    challenge = key and _take_challenge(seal, user, "login", credential)
    if not challenge:
        return False
    try:
        got = webauthn.verify_authentication_response(
            credential=credential, expected_challenge=challenge, expected_rp_id=RP_ID, expected_origin=ORIGIN,
            credential_public_key=base64url_to_bytes(key["public_key"]),
            credential_current_sign_count=key["sign_count"], require_user_verification=True)
    except Exception as e:  # noqa: BLE001 - any failure to verify means no
        print(f"admin mode: passkey refused for {user!r}: {type(e).__name__}", flush=True)
        return False
    try:
        _store("used", user, id=key["id"], sign_count=got.new_sign_count)
    except Unavailable as e:  # the touch was good; a stale counter only weakens clone detection
        print(f"admin mode: passkey counter not saved: {e}", flush=True)
    return True


def register_options(seal, user):
    """Options for navigator.credentials.create. The caller has just checked the admin password."""
    keys = _keys(seal, user)  # first: raises Unavailable before anything needs the library
    options = webauthn.generate_registration_options(
        rp_id=RP_ID, rp_name="homelab", user_id=hashlib.sha256(user.encode()).digest(), user_name=user,
        user_display_name=f"{user} · homelab 管理员", challenge=_new_challenge(seal, user, "register"),
        exclude_credentials=_descriptors(keys),
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.PREFERRED, user_verification=UserVerificationRequirement.REQUIRED))
    return json.loads(webauthn.options_to_json(options))


def register(seal, user, credential):
    """Store the new passkey. Its challenge exists only if register_options ran, after the password."""
    _need_library()
    challenge = isinstance(credential, dict) and _take_challenge(seal, user, "register", credential)
    if not challenge:
        return False
    try:
        got = webauthn.verify_registration_response(
            credential=credential, expected_challenge=challenge, expected_rp_id=RP_ID, expected_origin=ORIGIN,
            require_user_verification=True)
    except Exception as e:  # noqa: BLE001
        print(f"admin mode: passkey registration refused for {user!r}: {type(e).__name__}", flush=True)
        return False
    key_id, public_key = bytes_to_base64url(got.credential_id), bytes_to_base64url(got.credential_public_key)
    return _store("add", user, id=key_id, public_key=public_key, sign_count=got.sign_count,
                  mac=seal("key", user, key_id, public_key))["ok"]
