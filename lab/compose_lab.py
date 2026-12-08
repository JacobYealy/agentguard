"""Initialize local volumes and manage throwaway Compose demo identities."""
import argparse
import json
import os
from pathlib import Path
from secrets import token_urlsafe
from tempfile import NamedTemporaryFile

from agentguard.compose import POLICY_FILE
from lab.init_lab import build_lab, write_private

REALM_FILE = Path("/var/lib/agentguard/realm/agentguard-realm.json")
USERS = ("reader", "reviewer")


def initialize() -> None:
    if REALM_FILE.is_file() and POLICY_FILE.is_file():
        return
    if REALM_FILE.exists() or POLICY_FILE.exists():
        raise SystemExit("Lab volumes are incomplete. See the README for a clean reset.")
    realm, policy = build_lab({username: token_urlsafe(24) for username in USERS})
    write_private(REALM_FILE, realm)
    write_private(POLICY_FILE, policy)


def get_user(username: str) -> dict:
    realm = json.loads(REALM_FILE.read_text(encoding="utf-8"))
    return next(user for user in realm["users"] if user["username"] == username)


def set_report_access(allowed: bool) -> None:
    subject = get_user("reviewer")["id"]
    policy = json.loads(POLICY_FILE.read_text(encoding="utf-8"))
    policy[subject] = ["handbook", "restricted_report"] if allowed else ["handbook"]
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
