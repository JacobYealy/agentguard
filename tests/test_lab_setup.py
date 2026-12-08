"""Check the generated demo realm and policy stay in sync."""
import json
from secrets import token_urlsafe

from lab import init_lab


def test_lab_bootstrap(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(init_lab, "getpass", lambda _: token_urlsafe(24))
    init_lab.main()
    realm = json.loads((init_lab.LAB / "import/agentguard-realm.json").read_text())
    grants = json.loads((init_lab.LAB / "permissions.json").read_text())
    subjects = {user["username"]: user["id"] for user in realm["users"]}
    assert grants == {
        subjects["reader"]: ["handbook"],
        subjects["reviewer"]: ["handbook", "restricted_report"],
    }
    client, = realm["clients"]
    assert client["defaultClientScopes"] == ["basic"]
    assert client["attributes"]["pkce.code.challenge.method"] == "S256"
    assert client["directAccessGrantsEnabled"] is False
    assert client["protocolMappers"][0]["config"]["id.token.claim"] == "false"
