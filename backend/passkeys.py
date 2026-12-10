"""Admin mode with a passkey instead of the password (WebAuthn; Google Password Manager, iCloud Keychain,
Windows Hello, security keys). The checks are py_webauthn's; the public keys and one-time challenges are
kept by filehub (passkey_store.py). A passkey is added only after the admin password (app.py), and is
tagged with that password's fingerprint: changing the password (or the session key) retires them all.
Everything here fails closed; the password stays as the way in when a passkey or filehub does not work."""
import hashlib
import json
import os
import secrets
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


class Unavailable(Exception):
    """No passkeys right now: the library is missing or filehub did not answer."""


def _store(op, user, **fields):
    if webauthn is None:
        raise Unavailable("py_webauthn is not installed")
    req = urllib.request.Request(f"{STORE}/passkeys/{op}", data=json.dumps({"user": user, **fields}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read())
    except (OSError, ValueError) as e:
        raise Unavailable(str(e)) from e


def _keys(user, fingerprint):
    return [k for k in _store("list", user)["keys"] if k["pw"] == fingerprint]


def _descriptors(keys):
    return [PublicKeyCredentialDescriptor(id=base64url_to_bytes(k["id"])) for k in keys]


def _new_challenge(user, purpose):
    challenge = secrets.token_bytes(32)
    _store("challenge", user, purpose=purpose, challenge=bytes_to_base64url(challenge))
    return challenge


def _take_challenge(user, purpose, credential):
    """The challenge the browser signed, if we issued it to this user for this and nobody used it yet."""
    try:
        data = json.loads(base64url_to_bytes(credential["response"]["clientDataJSON"]))
        challenge = data["challenge"]
        raw = base64url_to_bytes(challenge)
    except (KeyError, TypeError, ValueError):
        return None
    if not isinstance(challenge, str) or not 0 < len(challenge) <= 128:
        return None
    return raw if _store("consume", user, purpose=purpose, challenge=challenge)["ok"] else None


def login_options(user, fingerprint):
    """Options for navigator.credentials.get, or None when this user has no passkey."""
    keys = _keys(user, fingerprint)
    if not keys:
        return None
    options = webauthn.generate_authentication_options(
        rp_id=RP_ID, challenge=_new_challenge(user, "login"), allow_credentials=_descriptors(keys),
        user_verification=UserVerificationRequirement.REQUIRED)
    return json.loads(webauthn.options_to_json(options))


def check_login(user, fingerprint, credential):
    """True only for a fresh, user-verified signature of one of this user's passkeys on our origin."""
    keys = _keys(user, fingerprint)
    key = next((k for k in keys if isinstance(credential, dict) and k["id"] == credential.get("id")), None)
    challenge = key and _take_challenge(user, "login", credential)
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
    _store("used", user, id=key["id"], sign_count=got.new_sign_count)
    return True


def register_options(user, fingerprint):
    """Options for navigator.credentials.create. The caller has just checked the admin password."""
    options = webauthn.generate_registration_options(
        rp_id=RP_ID, rp_name="homelab", user_id=hashlib.sha256(user.encode()).digest(), user_name=user,
        user_display_name=f"{user} · homelab 管理员", challenge=_new_challenge(user, "register"),
        exclude_credentials=_descriptors(_keys(user, fingerprint)),
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.PREFERRED, user_verification=UserVerificationRequirement.REQUIRED))
    return json.loads(webauthn.options_to_json(options))


def register(user, fingerprint, credential):
    """Store the new passkey. Its challenge exists only if register_options ran, after the password."""
    challenge = isinstance(credential, dict) and _take_challenge(user, "register", credential)
    if not challenge:
        return False
    try:
        got = webauthn.verify_registration_response(
            credential=credential, expected_challenge=challenge, expected_rp_id=RP_ID, expected_origin=ORIGIN,
            require_user_verification=True)
    except Exception as e:  # noqa: BLE001
        print(f"admin mode: passkey registration refused for {user!r}: {type(e).__name__}", flush=True)
        return False
    return _store("add", user, id=bytes_to_base64url(got.credential_id),
                  public_key=bytes_to_base64url(got.credential_public_key), sign_count=got.sign_count,
                  pw=fingerprint)["ok"]
