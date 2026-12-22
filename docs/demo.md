# AgentGuard in 90 seconds

AgentGuard is a local AI security lab. The model proposes an action, but the
server authorizes the exact document read. An internal service validates the
short-lived grant, and Kubernetes controls which workloads can connect to it.

## Follow along without installing anything

### Results from the live checks

The [Kubernetes job on main](https://github.com/JacobYealy/agentguard/actions/runs/48558704116/job/149194861783)
passed at commit `a6a24bf`. The job used a temporary container registry and
cluster. GitHub requires sign-in for the full logs, so the relevant evidence
is here:

- **Allowed (HTTP 200):** The Coastal reviewer and Inland partner each got
  their own tenant's synthetic report. The test asserted the returned text.
- **Denied (HTTP 403):** The signed-in reader asked for the same report, but
  the API denied the request. This result was asserted in the sign-in check.
- **Connection blocked:** The unrelated pod could reach the service before
  applying network policy. Afterward it still resolved the service address,
  but could no longer connect.

Selected lines from the setup and live check logs (timestamps removed):

```text
Baseline: unrelated pod resolved the service and received HTTP 200.
Policy: unrelated pod resolved the same service, but TCP was blocked.
API path: HTTP 200 on health; document read without a grant returns 401.
Real Keycloak sign-in: reader denied; both reviewers read only their tenant's report.
```

The service's HTTP 401 is a separate result: even on an allowed network path,
a caller still needs a valid document grant.

| Time | What to show | What it proves |
| --- | --- | --- |
| 0:00–0:15 | Show the flow: mock model → tool proposal → server authorization → document service. | The model doesn't decide what it can read. |
| 0:15–0:35 | The Coastal reviewer gets HTTP 200 and the Coastal report. | A signed-in user with permission can read the requested resource. The Inland partner gets their own tenant's report with the same document ID. |
| 0:35–0:55 | A different signed-in user, the reader, asks for the same report and gets HTTP 403. | Authentication alone doesn't grant access. The API checks resource permission before minting a service grant. |
| 0:55–1:15 | An unrelated pod reaches the service before policy, then resolves the same address but can't connect after policy. The API can reach it, but a read without a valid grant still gets HTTP 401. | Network reachability and permission to read a record are separate checks. |
| 1:15–1:30 | Close with what the test doesn't prove. | The lab uses a mock model and synthetic data. It shows enforcement around a proposed action, not that a real model resists prompt injection or that every way to leak data is blocked. |

## Two more controls you can review without installing anything

| If this changes… | What the lab verifies |
| --- | --- |
| A reviewer loses access after the restricted answer is cached. | The same signed-in session gets HTTP 403, not the cached answer. The [Compose test](../lab/smoke_compose.py) also checks that a document-service outage returns HTTP 503 instead of stale text. [Permission-aware cache PR](https://github.com/JacobYealy/agentguard/pull/10). |
| A draft changes after a person approves it. | The old approval cannot write to the fake outbox. An unchanged, approved draft is queued once; replay adds nothing. See the [offline approval tests](../tests/test_approval_lab.py) and [mock write approval PR](https://github.com/JacobYealy/agentguard/pull/11). |

The cache cannot retract an answer someone already received. The approval lab is
separate from the Kubernetes demo above and never sends real email.

## Follow-up: multi-source retrieval

[Secure RAG walkthrough](secure-rag.md): the same planning question returns two
authorized Coastal documents for the reviewer, only one for the reader,
and distinct Inland evidence for the Inland partner. Revoke the reviewer's
report permission and the next result includes only the handbook. Each
citation is checked against the current policy and source version. The lab
uses synthetic data and deterministic retrieval/composition; it makes no
real-model security or hosted-RAG claim.

## Run it yourself before recording

Follow the [local lab prerequisites](../README.md#run-the-local-kubernetes-lab).
Stop the Compose lab first if it is using ports 8000 and 8080. Cluster setup is
not part of the 90 seconds: record after setup or use the logged evidence for
a short narrated walkthrough.

```sh
python -m pip install -e '.[test]'
python -m lab.kind_lab up
python -m lab.kind_lab check
python -m lab.kind_lab down
```

The CI sign-in summary verifies the HTTP statuses, role checks, and returned
report text with assertions; it does not print tokens or report contents.
If recording, show the synthetic results or the test output, not passwords,
tokens, or environment dumps.
