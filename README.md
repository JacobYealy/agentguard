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
python -m uvicorn agentguard.api:app --host 127.0.0.1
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

## Next milestone: audit and alert

Record authorization decisions with a timestamp, trusted actor ID, tool name,
outcome, and reason code. Do not log prompt text or document contents. Add a
test showing that repeat denials trigger an alert, and that allowed calls do not.

### First step: define the audit event

Emit one event when the server makes a tool authorization decision, before any
allowed tool runs. Use the server's UTC clock and trusted actor ID. A decision
to allow a tool call is not evidence that the tool ran successfully.

Example denied event (synthetic; logging is not implemented yet):

```json
{
  "timestamp": "2026-01-01T12:00:00Z",
  "actor_id": "demo-user",
  "tool": "read_document",
  "outcome": "deny",
  "reason_code": "document_not_allowed"
}
```

Use fixed reason codes rather than free-form messages. For unknown tools, record
a fixed label such as `unknown_tool` instead of logging model-generated input.
Keep tool arguments and raw prompts out of the event.

This starter uses a fixed demo identity, not real authentication. It is intended
for loopback use only, uses only synthetic data, and is not production-ready.
