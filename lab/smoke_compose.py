"""End-to-end check for the running local stack, using real Keycloak tokens."""
import base64
import hashlib
import html
import re
import secrets
import subprocess
import time
from urllib.parse import parse_qs, urlsplit

import httpx

from agentguard.oidc import CLIENT_ID, ISSUER
from lab.init_lab import API_URL

REDIRECT = f"{API_URL}/docs/oauth2-redirect"


def compose(*args: str) -> str:
    return subprocess.run(
        ["docker", "compose", *args], capture_output=True, text=True, check=True,
    ).stdout.strip()


def wait_for_provider() -> dict:
    url = f"{ISSUER}/.well-known/openid-configuration"
    deadline = time.monotonic() + 100
    with httpx.Client(trust_env=False, timeout=2) as client:
        while time.monotonic() < deadline:
            try:
                return client.get(url).raise_for_status().json()
            except httpx.HTTPError:
                time.sleep(2)
    raise RuntimeError("Keycloak did not become ready")


def sign_in(username: str, config: dict, *, password: str | None = None) -> dict:
    if password is None:
        password = compose("run", "--rm", "-T", "--no-deps", "setup", "password", username)
    verifier, state = secrets.token_urlsafe(40), secrets.token_urlsafe()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    challenge = challenge.rstrip(b"=").decode()
    auth_url, token_url = config["authorization_endpoint"], config["token_endpoint"]
    assert auth_url.startswith(f"{ISSUER}/") and token_url.startswith(f"{ISSUER}/")
    with httpx.Client(trust_env=False) as browser:
        form = browser.get(auth_url, params={
            "client_id": CLIENT_ID, "scope": "openid", "redirect_uri": REDIRECT,
            "response_type": "code", "state": state,
            "code_challenge_method": "S256", "code_challenge": challenge,
        }).raise_for_status()
        match = re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', form.text)
        assert match is not None, "Expected the Keycloak sign-in form"
        action = html.unescape(match.group(1))
        assert action.startswith(f"{ISSUER}/"), "Only submit to the local lab realm"
        # Simulate browsers that treat loopback as trustworthy for cookies.
        cookies = "; ".join(f"{c.name}={c.value}" for c in browser.cookies.jar)
        response = browser.post(
            action, headers={"Cookie": cookies}, data={"username": username, "password": password},
        )
        target = response.headers.get("location", "")
        assert target.startswith(f"{REDIRECT}?"), "Expected the local OAuth callback"
        params = parse_qs(urlsplit(target).query)
        assert params["state"] == [state]
        return browser.post(token_url, data={
            "grant_type": "authorization_code", "code": params["code"][0],
            "client_id": CLIENT_ID, "redirect_uri": REDIRECT, "code_verifier": verifier,
        }).raise_for_status().json()


def ask(token: str | None, question: str = "Read the restricted report") -> httpx.Response:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return httpx.post(
        f"{API_URL}/ask", headers=headers, json={"question": question}, trust_env=False,
    )


def main() -> None:
    config = wait_for_provider()
    assert config["issuer"] == ISSUER
    reviewer = sign_in("reviewer", config)
    reader = sign_in("reader", config)["access_token"]
    partner = sign_in("partner", config)["access_token"]
    token = reviewer["access_token"]
    assert ask(None).status_code == 401
    assert ask(reviewer["id_token"]).status_code == 401
    allowed = ask(token)
    assert allowed.status_code == 200 and "Synthetic report" in allowed.json()["result"]
    assert allowed.headers["X-AgentGuard-Answer"] == "fresh"
    repeated = ask(token)
    assert repeated.status_code == 200 and repeated.json() == allowed.json()
    assert repeated.headers["X-AgentGuard-Answer"] == "revalidated"
    assert repeated.headers["Cache-Control"] == "no-store"

    denied = ask(reader)
    assert denied.status_code == 403 and "result" not in denied.json()
    assert "X-AgentGuard-Answer" not in denied.headers
    inland = ask(partner)
    assert inland.status_code == 200 and inland.json()["result"].startswith("Inland synthetic report")
    assert allowed.json()["result"] != inland.json()["result"]
    assert inland.headers["X-AgentGuard-Answer"] == "fresh"
    assert ask(token, "Read the restricted report for inland").json()["result"] == allowed.json()["result"]
    compose("run", "--rm", "-T", "--no-deps", "setup", "revoke-report")
    try:
        revoked = ask(token)
        assert revoked.status_code == 403 and "result" not in revoked.json()
        assert "X-AgentGuard-Answer" not in revoked.headers
        assert ask(token, "Read the handbook").status_code == 200
    finally:
        compose("run", "--rm", "-T", "--no-deps", "setup", "restore-report")

    document_container = compose("ps", "-q", "documents")
    ports = subprocess.check_output(
        ["docker", "inspect", "--format", "{{json .HostConfig.PortBindings}}", document_container],
        text=True,
    ).strip()
    assert ports in ("{}", "null"), "The document service must not publish a host port"
    compose("exec", "-T", "documents", "python", "-c",
            "from pathlib import Path; p = Path('/var/lib/agentguard'); "
            "assert (p / 'verification/grant-public.pem').is_file(); "
            "assert not (p / 'signing/grant-private.pem').exists()")
    assert ask(token).status_code == 200
    assert ask(token).headers["X-AgentGuard-Answer"] == "revalidated"
    compose("stop", "-t", "2", "documents")
    try:
        unavailable = ask(token)
        assert unavailable.status_code == 503 and "result" not in unavailable.json()
        assert ask(reader).status_code == 403
    finally:
        compose("start", "documents")
    print("Compose smoke passed: repeated answer revalidated; different account and revoked access denied; "
          "tenant-specific records, key separation, and no stale answer during a tool outage.")


if __name__ == "__main__":
    main()
