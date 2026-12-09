"""Initialize local volumes and manage throwaway Compose demo identities."""
import argparse
import json
import os
from pathlib import Path
from secrets import token_urlsafe
from tempfile import NamedTemporaryFile

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from agentguard.compose import POLICY_FILE
from agentguard.grants import PRIVATE_KEY_FILE, PUBLIC_KEY_FILE
from lab.init_lab import build_lab, write_private

REALM_FILE = Path("/var/lib/agentguard/realm/agentguard-realm.json")
USERS = ("reader", "reviewer", "partner")


def generate_keys(private_path: Path | None = None, public_path: Path | None = None) -> None:
    private_path = private_path or PRIVATE_KEY_FILE
    public_path = public_path or PUBLIC_KEY_FILE
    key = Ed25519PrivateKey.generate()
    private = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    public = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    with os.fdopen(os.open(private_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
        out.write(private)
    with public_path.open("xb") as out:
        out.write(public)


def build_scoped_lab() -> tuple[dict, dict]:
    realm, _ = build_lab({username: token_urlsafe(24) for username in USERS})
    policy = {
        user["id"]: {
            "tenant": "inland" if user["username"] == "partner" else "coastal",
            "documents": ["handbook"] if user["username"] == "reader"
            else ["handbook", "restricted_report"],
        }
        for user in realm["users"]
    }
    return realm, policy


def initialize() -> None:
    files = (REALM_FILE, POLICY_FILE, PRIVATE_KEY_FILE, PUBLIC_KEY_FILE)
    if all(path.is_file() for path in files):
        return
    if any(path.exists() for path in files):
        raise SystemExit("Lab volumes are incomplete. See the README for a clean reset.")
    realm, policy = build_scoped_lab()
    generate_keys()
    write_private(REALM_FILE, realm)
    write_private(POLICY_FILE, policy)


def get_user(username: str) -> dict:
    realm = json.loads(REALM_FILE.read_text(encoding="utf-8"))
    return next(user for user in realm["users"] if user["username"] == username)


def set_report_access(allowed: bool) -> None:
    subject = get_user("reviewer")["id"]
    policy = json.loads(POLICY_FILE.read_text(encoding="utf-8"))
    policy[subject]["documents"] = ["handbook", "restricted_report"] if allowed else ["handbook"]
    with NamedTemporaryFile(mode="w", dir=POLICY_FILE.parent, encoding="utf-8", delete=False) as out:
        pending = Path(out.name)
        json.dump(policy, out)
    try:
        os.replace(pending, POLICY_FILE)
    finally:
        pending.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="command", required=True)
    subcommands.add_parser("init")
    password = subcommands.add_parser("password")
    password.add_argument("user", choices=USERS)
    subcommands.add_parser("revoke-report")
    subcommands.add_parser("restore-report")
    args = parser.parse_args()
    if args.command == "init":
        initialize()
    elif args.command == "password":
        print(get_user(args.user)["credentials"][0]["value"])
    else:
        set_report_access(args.command == "restore-report")


if __name__ == "__main__":
    main()
