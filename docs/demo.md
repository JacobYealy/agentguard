# AgentGuard in 90 seconds

AgentGuard is a local AI security lab. The model proposes an action, but the
server authorizes the exact document read. An internal service validates the
short-lived grant, and Kubernetes controls which workloads can connect to it.

## Follow along without installing anything

Open the [passing Kubernetes job on main](https://github.com/JacobYealy/agentguard/actions/runs/48558704116/job/149194861783).
Under **Run python -m lab.kind_lab check**, look for the network and sign-in
results below. The job also exercises the before-policy connection in
**Load the exact candidate digest in kind**. These checks used a disposable
container registry and cluster; the job is not a hosted demo.

| Time | What to show | What it proves |
| --- | --- | --- |
| 0:00–0:15 | Show the flow: mock model → tool proposal → server authorization → document service. | The model doesn't decide what it can read. |
| 0:15–0:35 | The Coastal reviewer gets HTTP 200 and the Coastal report. | A signed-in user with permission can read the requested resource. The Inland partner gets their own tenant's report with the same document ID. |
| 0:35–0:55 | A different signed-in user, the reader, asks for the same report and gets HTTP 403. | Authentication alone doesn't grant access. The API checks resource permission before minting a service grant. |
| 0:55–1:15 | An unrelated pod reaches the service before policy, then resolves the same address but can't connect after policy. The API can reach it, but a read without a valid grant still gets HTTP 401. | Network reachability and permission to read a record are separate checks. |
| 1:15–1:30 | Close with what the test doesn't prove. | The lab uses a mock model and synthetic data. It shows enforcement around a proposed action, not that a real model resists prompt injection or that every way to leak data is blocked. |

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
