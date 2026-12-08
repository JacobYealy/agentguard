"""Generate a private, throwaway Keycloak realm and local policy for the lab."""
import json
from getpass import getpass
from pathlib import Path
from uuid import uuid4

from agentguard.oidc import AUDIENCE, CLIENT_ID

LAB = Path(".agentguard-lab")
API_URL = "http://127.0.0.1:8000"


def write_private(path: Path, value: dict) -> None:
    with path.open("x", encoding="utf-8") as out:
        # All files sit under a private directory; set file mode as well.
        path.chmod(0o600)
        json.dump(value, out, indent=2)
        out.write("\n")


def build_lab(passwords: dict[str, str]) -> tuple[dict, dict]:
    users = [
        {
            "id": str(uuid4()), "username": username, "enabled": True,
            "firstName": "Demo", "lastName": username.title(),
            "email": f"{username}@example.invalid", "emailVerified": True,
            "credentials": [{"type": "password", "value": password, "temporary": False}],
        }
        for username, password in passwords.items()
    ]
    realm = {
        "realm": "agentguard", "enabled": True, "registrationAllowed": False,
        "accessTokenLifespan": 300, "defaultSignatureAlgorithm": "RS256",
        "users": users,
        "clients": [
            {
                "clientId": CLIENT_ID, "protocol": "openid-connect", "enabled": True,
                "publicClient": True, "standardFlowEnabled": True,
                "implicitFlowEnabled": False, "directAccessGrantsEnabled": False,
                "serviceAccountsEnabled": False,
                "redirectUris": [f"{API_URL}/docs/oauth2-redirect"],
                "webOrigins": [API_URL],
                "attributes": {"pkce.code.challenge.method": "S256"},
                "defaultClientScopes": ["basic"],  # Keycloak maps the subject here.
                "optionalClientScopes": [],
                "protocolMappers": [{
                    "name": "AgentGuard API audience", "protocol": "openid-connect",
                    "protocolMapper": "oidc-audience-mapper",
                    "config": {
                        "included.custom.audience": AUDIENCE,
                        "access.token.claim": "true",
                        "id.token.claim": "false",
                    },
                }],
            },
        ],
    }
    policy = {
        user["id"]: (
            ["handbook", "restricted_report"] if user["username"] == "reviewer"
            else ["handbook"]
        )
        for user in users
    }

    return realm, policy


def main() -> None:
    if LAB.exists():
        raise SystemExit("Lab already initialized; use the existing files.")
    passwords = {name: getpass(f"New lab-only password for {name}: ")
                 for name in ("reader", "reviewer")}
    if min(map(len, passwords.values())) < 12 or len(set(passwords.values())) < 2:
        raise SystemExit("Use two different throwaway passwords of at least 12 characters.")

    realm, policy = build_lab(passwords)
    LAB.mkdir(mode=0o700)
    (LAB / "import").mkdir(mode=0o700)
    write_private(LAB / "import" / "agentguard-realm.json", realm)
    write_private(LAB / "permissions.json", policy)
    print("Generated the local realm and permissions under .agentguard-lab/.")


if __name__ == "__main__":
    main()
