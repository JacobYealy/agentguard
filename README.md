# AgentGuard

A beginner-friendly demo of the authorization boundary between an AI agent and
its tools. The model can propose an action; trusted server code decides whether
that action may run. No local model, GPU, API key, or cloud service is required. Start with the
fixed-identity demo, then try the optional two-user sign-in lab.

`Question → mock model → tool proposal → policy check → document reader (only if allowed)`

## Run locally

Use Python 3.11 or newer. From the repository root:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[test]'
python -m pytest
python -m uvicorn agentguard.api:app --host 127.0.0.1 --log-config logging.json
```

On Windows PowerShell, use `py -m venv .venv` then
`.\.venv\Scripts\Activate.ps1`.

Open [the local API docs](http://127.0.0.1:8000/docs), select **POST /ask**, and try:

| Question | Expected result |
| --- | --- |
| Read the handbook | 200: returns the synthetic handbook |
| Read the restricted report | 403: denial before the reader is called |
| Hello | 200: no tool call |

## Start here

- `agentguard/demo.py`: the mock model and synthetic fixtures.
- `agentguard/policy.py`: a deny-by-default check for tool name and document access.
- `agentguard/api.py`: the API and server-controlled demo identity.
- `tests/test_agentguard.py`: checks the API and proves denied calls never reach the reader.

## Roadmap: local demo to enterprise simulation

**The rule that stays the same:** The model proposes an action. The server checks
the authenticated actor, requested tool, and exact resource before anything
reads data or performs an action. The local demo uses a fixed identity in place
of authentication.

| Stage | What changes | How we know it works |
| --- | --- | --- |
| 1. Beginner foundation | One FastAPI service, one mock model, one read-only tool, and two synthetic documents. No credentials, shared memory, or external services. | The handbook is allowed; the restricted report and unknown tools are denied without calling the reader. |
| 2. Audit and alerts | Log authorization decisions and replay the audit log with a separate denial detector. | Allow and deny produce one event each; no-tool produces none. Only repeated denials for the same actor trigger an alert. |
| 3. Simulate multiple users (current) | Sign in as two local Keycloak users. Verify tokens on the server, load document permissions separately, and keep answers stateless. | A user with access can read a report; another user asking the same question cannot. Revoking access blocks the next request. |
| 4. Simulate an enterprise deployment | Separate the agent, policy check, and tool service. Add short-lived, scoped service credentials, and centralized audit logs. A real model adapter is optional; it gets no direct tool credentials. | A tool rejects requests outside their scope, including cross-tenant access, and refuses to act when authorization cannot be verified. CI runs those checks. |

If persistent memory or answer caching is added, scope it to the user and tenant
and recheck the current permissions on every source before reuse. Discard entries
with missing source information. Add a regression test where an authorized user
reads the report first, then an unauthorized user asks the same question. Repeat
after access is revoked.

This is a staged lab with synthetic data, not a production deployment. See
[NIST's Zero Trust Architecture](https://csrc.nist.gov/pubs/sp/800/207/final)
for the underlying resource-by-resource authorization principle.

## Audit and alerts

The command above prints one JSON audit event per tool authorization decision to
standard output. No proposed tool means no audit event.

### What one decision records

Emit one event when the server makes a tool authorization decision, before any
allowed tool runs. Use the server's UTC clock and trusted actor ID. A decision
to allow a tool call is not evidence that the tool ran successfully.

Example denied event (synthetic):

```json
{
  "timestamp": "2026-01-01T12:00:00Z",
  "actor_id": "demo-reader",
  "tool": "read_document",
  "outcome": "deny",
  "reason_code": "document_not_allowed"
}
```

Use fixed reason codes rather than free-form messages. For unknown tools, record
a fixed label such as `unknown_tool` instead of logging model-generated input.
Keep tool arguments and raw prompts out of the event.

### Try the denial detector locally

Start the API with audit output redirected to a scratch log:

```sh
python -m uvicorn agentguard.api:app --host 127.0.0.1 --log-config logging.json > audit.jsonl
```

Send **Read the restricted report** three times within a minute from the local
API docs, then stop the server and replay the log:

```sh
python -m agentguard.alerts < audit.jsonl
```

The detector reports when the same actor reaches three denials in a rolling
60-second window. Allowed decisions do not count. It alerts again only after
older denials age out and the actor crosses the threshold again. It never
changes a policy decision. This is an offline replay of a small, trusted demo
log, not a production alerting service or a signal of a confirmed attack.
Replaying the same log emits the same alerts. Invalid rows are counted on
standard error without repeating their contents.

## Run the three-service Docker Compose lab

Install Docker with Compose v2. Stop the non-container lab first if it is using
ports 8000 or 8080. From the repository root:

```sh
docker compose up --build -d
```

The setup container creates two throwaway users and their grants in local
Docker volumes. No passwords are included in the image, Git, environment
variables, or startup logs. Get each password locally when you need it:

```sh
docker compose run --rm --no-deps setup password reader
docker compose run --rm --no-deps setup password reviewer
```

Once Keycloak is ready, use **Authorize** in the [API docs](http://127.0.0.1:8000/docs).
Select the `openid` scope, keep the client ID `agentguard-docs`, and leave the
client secret blank. Use a separate browser session for each user. **Read the
restricted report** returns 200 for `reviewer` and 403 for `reader`. Test
revocation without signing out:

```sh
docker compose run --rm --no-deps setup revoke-report
# Retry with the same reviewer session: the report returns 403; the handbook still works.
docker compose run --rm --no-deps setup restore-report
```

```text
Browser → API → verified identity and document policy → private document service
          ↓
       Keycloak (sign-in and signing keys)
```

The API and Keycloak bind to host loopback. The document service has no
published port and sits on a separate internal Compose network. The API
forwards only the allowed document ID, not the incoming token or prompt.
The document service **does not yet independently verify a scoped service
grant**. This is a network-separated local lab with synthetic data, not a
production security boundary. That enforcement is the next milestone.

Use `docker compose down` to stop the stack and keep the demo users and
grants. To **delete the lab's local users and grants** and start fresh, use
`docker compose down --volumes` instead. If sign-in is not ready yet, check
`docker compose logs keycloak`. The beginner Python demo above remains unchanged.

CI starts the Compose stack and runs `python -m lab.smoke_compose` after
installing the test dependencies. It exercises actual Keycloak sign-in,
document access and revocation, and the API response when its document service
is unavailable. Run the same check only against a disposable local lab; it
briefly stops the document service and changes the demo reviewer's access.

## Optional: two-user sign-in lab

The beginner entry point above has **no authentication**. Stop it before
starting this separate entry point. The lab uses a real, local Keycloak
provider but is still a loopback-only demo, not a production deployment.

1. Install the Python dependencies with `python -m pip install -e '.[oidc]'`
   (or use the test installation above). Run `python -m lab.init_lab` and
   enter two different throwaway passwords. The generated realm and policy
   are under the ignored `.agentguard-lab/` directory. Do not reuse real
   passwords or commit the generated files.
2. Download the [Keycloak 26.8.2 server archive](https://github.com/keycloak/keycloak/releases/tag/26.8.2)
   and unpack it. Install Java 21 if needed. In a fresh Keycloak directory,
   copy `.agentguard-lab/import/agentguard-realm.json` into `data/import/`
   (create that directory if needed). From the Keycloak directory run:

   ```sh
   bin/kc.sh start-dev --import-realm --http-host=127.0.0.1 --hostname=http://127.0.0.1:8080
   ```

   On Windows use `bin\kc.bat`. Keep both servers bound to loopback. If
   repeating the demo with new users, use a fresh Keycloak directory:
   startup import skips a realm that already exists.
3. From the AgentGuard repository, start the authenticated API:

   ```sh
   python -m uvicorn agentguard.oidc:create_oidc_app --factory --host 127.0.0.1 --log-config logging.json --no-access-log
   ```

4. In [the API docs](http://127.0.0.1:8000/docs), try **POST /ask** without
   signing in (401). Open **Authorize**, keep client ID `agentguard-docs`,
   leave the client secret blank, select `openid`, and sign in as
   `reader`. Ask **Read the restricted report** (403), then **Read the
   handbook** (200). In a separate private browser session, sign in as
   `reviewer` and ask for the report (200). Separate sessions prevent
   Keycloak from silently reusing the first user's sign-in.
5. In `.agentguard-lab/permissions.json`, remove only `"restricted_report"`
   from the reviewer entry. Without signing out, ask for the report again
   (403). The handbook still works (200). Restore the entry to repeat the demo.
   When done, stop both services and remove the throwaway files and Keycloak
   dev data if you no longer need them.

Keycloak authenticates the user. FastAPI verifies the signature, issuer,
audience, client, token type, and expiry, then looks up the verified subject in
the current server-owned file. Client- or token-supplied roles do not grant
access. There is no answer cache, session memory, or model access to credentials.
The audit log records the server's decision, not prompts, documents, or tokens.

GitHub Actions runs pytest on Python 3.11 and 3.12. The automated token tests use
ephemeral signing keys and stub the key fetch; follow the walkthrough above to
exercise the actual sign-in and Keycloak key endpoint.
