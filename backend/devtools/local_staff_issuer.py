"""A pretend company identity provider, so that the platform console can be used locally.

It speaks the part of OpenID Connect that a browser app needs: discovery, the authorisation code
flow with PKCE, and public keys. It asks nobody for a password. The console reaches it through its
own development server, so the issuer has the console's address.
"""

import base64
import hashlib
import html
import json
import secrets
import time
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode

import jwt
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

CONSOLE = "http://localhost:5174"
ISSUER = f"{CONSOLE}/local/staff-sign-in"
CLIENT_ID = "platform-console"
# Invented people: subject, name, role.
STAFF = [("local-meera", "Meera", "super_admin"), ("local-nikhil", "Nikhil", "operations")]


@dataclass(frozen=True)
class SignIn:
    subject: str
    challenge: str
    nonce: str | None


def staff_issuer() -> APIRouter:
    key, codes = ec.generate_private_key(ec.SECP256R1()), dict[str, SignIn]()
    public = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(key.public_key()))
    router = APIRouter(prefix="/local/staff-sign-in", include_in_schema=False)

    @router.get("/.well-known/openid-configuration")
    def discovery() -> dict[str, object]:
        return {
            "issuer": ISSUER,
            "authorization_endpoint": f"{ISSUER}/authorize",
            "token_endpoint": f"{ISSUER}/token",
            "jwks_uri": f"{ISSUER}/keys",
            "response_types_supported": ["code"],
            "subject_types_supported": ["public"],
            "id_token_signing_alg_values_supported": ["ES256"],
        }

    @router.get("/keys")
    def keys() -> dict[str, object]:
        return {"keys": [{**public, "kid": "local", "use": "sig", "alg": "ES256"}]}

    @router.get("/authorize", response_model=None)
    def authorize(
        client_id: str,
        redirect_uri: str,
        code_challenge: str,
        state: str = "",
        nonce: str | None = None,
        person: str | None = None,
    ) -> HTMLResponse | RedirectResponse:
        if client_id != CLIENT_ID or redirect_uri != f"{CONSOLE}/signed-in":
            raise HTTPException(400, "Unknown client")
        if person is None:
            fields = {
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "code_challenge": code_challenge,
                "state": state,
                **({"nonce": nonce} if nonce else {}),
            }
            return HTMLResponse(_page(fields))
        code = secrets.token_urlsafe(16)
        codes[code] = SignIn(person, code_challenge, nonce)
        query = urlencode({"code": code, "state": state})
        return RedirectResponse(f"{redirect_uri}?{query}", 303)

    @router.post("/token")
    async def token(http: Request) -> dict[str, object]:
        form = dict(parse_qsl((await http.body()).decode()))
        request = codes.pop(form.get("code", ""), None)
        digest = hashlib.sha256(form.get("code_verifier", "").encode()).digest()
        proof = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
        if request is None or proof != request.challenge:
            raise HTTPException(400, "invalid_grant")
        now = int(time.time())
        claims = {
            "iss": ISSUER,
            "aud": CLIENT_ID,
            "sub": request.subject,
            "iat": now,
            "exp": now + 3600,
            **({"nonce": request.nonce} if request.nonce else {}),
        }
        identity = jwt.encode(claims, key, algorithm="ES256", headers={"kid": "local"})
        return {
            "access_token": secrets.token_urlsafe(16),
            "token_type": "Bearer",
            "expires_in": 3600,
            "id_token": identity,
        }

    return router


def _page(fields: dict[str, str]) -> str:
    hidden = "".join(
        f'<input type="hidden" name="{html.escape(name)}" value="{html.escape(value)}">'
        for name, value in fields.items()
    )
    people = "".join(
        f'<p><button name="person" value="{subject}">{name}, {role.replace("_", " ")}</button></p>'
        for subject, name, role in STAFF
    )
    return (
        "<!doctype html><html lang=en><meta charset=utf-8><title>Local staff sign-in</title>"
        "<body style='font:16px system-ui;max-width:26rem;margin:4rem auto'>"
        "<h1>Local staff sign-in</h1><p>For development only. Nobody here is real.</p>"
        f"<form>{hidden}{people}</form>"
    )
