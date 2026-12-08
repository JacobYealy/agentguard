# AgentGuard

A beginner-friendly demo of the authorization boundary between an AI agent and
its tools. The model can propose an action; trusted server code decides whether
that action may run. No local model, GPU, API key, or cloud service is required.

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
| 2. Audit and alerts (current) | Log authorization decisions and replay the audit log with a separate denial detector. | Allow and deny produce one event each; no-tool produces none. Only repeated denials for the same actor trigger an alert. |
| 3. Simulate multiple users | Use two test identities with different permissions, then connect a test identity provider and validate identity server-side. Keep answers stateless at first. | A user with access can read a report; another user asking the same question cannot. Revoking access blocks the next request. |
| 4. Simulate an enterprise deployment | Separate the agent, policy check, and tool service. Add short-lived, scoped service credentials, centralized audit logs, and PR checks. A real model adapter is optional; it gets no direct tool credentials. | A tool rejects requests outside their scope, including cross-tenant access, and refuses to act when authorization cannot be verified. CI runs those checks. |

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

This starter uses a fixed demo identity, not real authentication. It is intended
for loopback use only, uses only synthetic data, and is not production-ready.
