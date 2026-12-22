# AgentGuard

A beginner-friendly demo of the authorization boundary between an AI agent and
its tools. The model can propose an action; trusted server code decides whether
that action may run. No local model, GPU, API key, or cloud service is required. Start with the
fixed-identity demo, then try the optional two-user sign-in lab.

`Question → mock model → tool proposal → policy check → document reader (only if allowed)`

## See the security boundary in 90 seconds

[Read the walkthrough](docs/demo.md) · [Open the passing Kubernetes job](https://github.com/JacobYealy/agentguard/actions/runs/48558704116/job/149194861783)

- **Allowed:** The Coastal reviewer can read the Coastal synthetic report.
- **Denied:** A signed-in reader asks for the same report and receives HTTP 403.
- **Blocked:** An unrelated Kubernetes workload resolves the document service
  but can't connect to it once network policy is applied.

No installation or account is needed to read the walkthrough. The lab runs
with a mock model and synthetic data; it tests the controls around the model.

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
| 2. Audit and alerts | Log authorization and read results; replay decisions with a separate denial detector. | An allow and its read result share a request ID; a denial has no read result. Only repeated denials for the same actor trigger an alert. |
| 3. Simulate multiple users | Sign in as two local Keycloak users. Verify tokens on the server, load document permissions separately, and keep answers stateless. | A user with access can read a report; another user asking the same question cannot. Revoking access blocks the next request. |
| 4. Simulate an enterprise deployment | Separate the agent, policy check, and tool service. Add short-lived, scoped service credentials, and centralized audit logs. A real model adapter is optional; it gets no direct tool credentials. | A tool rejects requests outside their scope, including cross-tenant access, and refuses to act when authorization cannot be verified. CI runs those checks. |

The container lab implements a [permission-aware answer cache](#permission-aware-memory).
It deliberately does not add conversation history, cross-user sharing, or
multi-source summaries. Those would need separate provenance and permission
checks for every original source.

## Try the approval lab

Run `python -m agentguard.approval_lab` to review a synthetic email draft,
including its recipient, subject, body, and attachment name and text. Type
`Approve` to queue exactly that draft in an in-memory fake outbox. Any other
response leaves the outbox empty. No email is sent, and no credentials or
services are needed.

Run `python -m agentguard.approval_lab --edit-after-approval` to see an
unreviewed edit blocked. Approval belongs to the server-staged revision and its
SHA-256 fingerprint, expires after 60 seconds, and can be used only once.
Changing the draft resets the approval, even if the original text is restored.
The write accepts a revision reference and uses the staged payload rather than
any replacement text from the caller. The approval check and fake write run
under the same lock, so concurrent attempts cannot enqueue twice.

This one-shot local demo uses a fixed requester and a separate same-tenant
reviewer for the terminal prompt. It does not add an API route, production
identity or approval service, durable storage, or an email integration. Run it
again for a fresh workflow.

## Try the read-only MCP lab

Use a real Model Context Protocol client to discover and call one tool over
standard input/output. From the repository root:

```sh
python -m pip install -e '.[mcp]'
python -m lab.mcp_demo
```

The client calls `read_document` with the same `restricted_report` ID for
three synthetic identities. The Coastal reviewer gets the Coastal report, the
Coastal reader is denied, and the Inland partner gets only the Inland report.
The demo then revokes the reviewer's access and retries in the **same MCP
session**. The next read is denied. There is no cache in this lab.

A trusted local launcher chooses the synthetic identity and policy file before
starting each process. The tool accepts only a document ID. It reloads the
same tenant-scoped policy format and uses the same server-side authorization
check as the existing lab; callers cannot pass their own role or tenant in tool
arguments. CI exercises discovery, tenant separation, denial, and revocation
through an actual MCP client and server subprocess.

This is a separate, opt-in local demo. It does not open a port, use Keycloak,
mint service grants, or require a model or API key. It is not remote multi-user
authentication: anyone who controls the local launcher or its policy file can
choose a fictional identity. A hosted version would need to bind each request
to independently verified identity before evaluating its document permissions.

## Try the secure RAG lab

Run `python -m agentguard.rag_lab` to ask the same planning question as three
synthetic actors across two tenants. The answer includes citations to authorized
source passages. A reviewer sees two documents, a lower-permission reader
sees only the handbook, and the other tenant sees its own records. Revoking a
permission changes the next answer on the same RAG instance.

This offline lab filters before reading or ranking, reuses exact-document
authorization, and rechecks every selected citation's current permission and
content version before composition. It uses deterministic lexical retrieval and
a mock extractive composer, not a vector database, real model or hosted API.
Read the [secure RAG walkthrough and limits](docs/secure-rag.md).

## Audit and alerts

The local FastAPI command in [Run locally](#run-locally), with
`--log-config logging.json`, prints JSON audit events to standard output.
The stdio MCP lab writes these events to standard error; its standard output
carries only MCP protocol messages.

### What the events prove

| Event | When it is written | What to look for |
| --- | --- | --- |
| `authorization_decision` | Before calling the reader | `outcome` is `allow` or `deny`; a fixed `reason_code` explains why. |
| `read_result` | After an authorized reader returns or raises an exception | `result` is `completed`, `unavailable` (known source error), or `failed` (unexpected reader error). |

Pair the two rows using their server-generated `request_id`. A denial has no
read result because the reader was never called. Requests that do not reach
tool authorization, including questions with no proposed tool, do not get a
pair. A missing result after an allow is not evidence of success. Even a
`completed` result means only that the reader returned on the server, not that
the client received the response.

Audit rows use a UTC timestamp, trusted actor ID, and a fixed tool label
(`unknown_tool` for unknown proposals). They do not contain prompts, document
IDs or contents, credentials, caller-supplied IDs, or exception messages.
The denial detector still accepts historical decision rows and ignores result
rows.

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

The setup container creates three throwaway accounts and a service signing key
in local Docker volumes. No passwords or keys are included in the image, Git,
environment variables, or startup logs. Get each password locally when you need it:

```sh
docker compose run --rm --no-deps setup password reader
docker compose run --rm --no-deps setup password reviewer
docker compose run --rm --no-deps setup password partner
```

Once Keycloak is ready, use **Authorize** in the [API docs](http://127.0.0.1:8000/docs).
Select the `openid` scope, keep the client ID `agentguard-docs`, and leave the
client secret blank. Use a separate browser session for each user. **Read the
restricted report** returns 200 for the Coastal `reviewer`, 403 for the Coastal
`reader`, and 200 for the Inland `partner` with a **different report**. Both
tenants use the same document ID; the server chooses the tenant from trusted
policy, not the prompt. Test revocation without signing out:

```sh
docker compose run --rm --no-deps setup revoke-report
# Retry with the same reviewer session: the report returns 403; the handbook still works.
docker compose run --rm --no-deps setup restore-report
```

```text
Browser → API (identity + current tenant policy) → signed grant → document service
              ↑                                                  ↓
         Keycloak sign-in                         verify grant → read tenant record
```

The API and Keycloak bind to host loopback. The document service has no
published port and sits on a separate internal Compose network. The API
mints an Ed25519-signed, 20-second bearer grant only after authorizing the
tool call. It passes only the tenant, document ID, and service grant, never
the incoming identity token or prompt. The document service has only the
verification key and checks type, signature, issuer, audience, actor, time,
tenant, tool, and exact document before storage access. It denies missing,
expired, or out-of-scope grants even on the private network.

Revocation stops new grants on the next API request. An already issued grant
can remain usable for its remaining lifetime (at most 20 seconds): the service
verifies offline and does not enforce single use. This doesn't undo completed
reads. The lab uses loopback and a private Docker network, not production
TLS, managed key rotation, or centralized replay detection.

Use `docker compose down` to stop the stack and keep the demo users and
grants and key pair. This version uses new scoped volumes; users and passwords
from the previous Compose lab are not carried over. To **delete this version's
local users, grants, and keys** and start fresh, use
`docker compose down --volumes` instead. If sign-in is not ready yet, check
`docker compose logs keycloak`. The beginner Python demo above remains unchanged.

CI starts the Compose stack and runs `python -m lab.smoke_compose` after
installing the test dependencies. It exercises actual Keycloak sign-in,
tenant-specific reads, key separation, revocation, and the API response when
its document service is unavailable. Unit tests check that wrong-scope, expired,
and unverifiable grants never reach the document reader. Run the same check only against a disposable local lab; it
briefly stops the document service and changes the demo reviewer's access.

## Permission-aware memory

The Compose and Kubernetes labs remember one-document answers in the API
process. The plain Python beginner demo and standalone sign-in demo remain
stateless. Each cache entry is tied to the **verified account, tenant, tool,
and exact document**. The lab does not store prompts, credentials, raw tokens,
or conversation history. It never loads memory into a model's context.

1. Every request verifies the access token and reloads
   the server's current permissions. A denial happens before cache access.
2. The API mints a fresh scoped grant and asks the document service whether the
   version it remembered is still current. The service checks the grant and
   the exact record before it can reply “not modified.”
3. The API may reuse the previous text only on an exact version match.
   Changed text is fetched fresh. A missing or unavailable source, or a
   failed grant check, never falls back to cached text.

Try the same restricted report twice as the allowed reviewer. A successful
response's `X-AgentGuard-Answer` header changes from `fresh` to
`revalidated` on reuse. A different account with no access still receives
403. Revoke access using the Compose command above and retry with the same
session; the next request receives 403 even with a warm cache. With an allowed
account, stopping the document service returns 503, not a saved answer.

This is an in-process lab cache, not an offline store or a distributed
memory system. It holds up to 128 entries eligible for reuse for 60 seconds
from insertion, drops expired entries on cache access, and clears all entries
on restart. Since an authorized source check still runs on every request, it
saves returning the same document body, not the underlying record lookup.
The public-facing API still sends `Cache-Control: no-store`. Revoking access
does not erase content a user already received; this lab is for synthetic data.

## Run the local Kubernetes lab

Install Docker, [kind v0.33.0](https://github.com/kubernetes-sigs/kind/releases/tag/v0.33.0),
and a `kubectl` compatible with Kubernetes 1.36. Stop the Compose lab first
so ports 8000 and 8080 are free for the local sign-in check.

```sh
python -m pip install -e '.[test]'
python -m lab.kind_lab up
python -m lab.kind_lab check
python -m lab.kind_lab down
```

`up` creates a dedicated local cluster with a pinned node image and an
isolated kubeconfig, builds and loads the app image, deploys the three services,
and measures the before/after network result. `check` reruns the policy test
and signs in to Keycloak through temporary loopback port forwards. `down`
deletes only this lab cluster and its synthetic credentials. The script
doesn't use your current Kubernetes context. No paid infrastructure is needed.

| Check | Expected |
| --- | --- |
| Unrelated pod before applying policy | Resolves the document service and receives HTTP 200 from its health endpoint |
| Same pod after applying policy | Resolves the same Service IP but the TCP connection times out |
| API pod on the allowed route | HTTP 200 for health; HTTP 401 when reading without a service grant |
| Real Keycloak sign-in | Reader gets 403; the two authorized users get their own tenant's report |

All services are ClusterIP only. The lab uses restricted Pod Security,
non-root workloads, no automatic service account tokens, readiness probes,
and default-deny ingress and egress with explicit DNS and API flows.
The document service has the verification key but not the signing key.
The positive and negative tests verify that kind's default networking
enforces these policies. Network reachability and document authorization are
separate controls.

For a manual demo, run the following port forwards in separate terminals
and visit [the API docs](http://127.0.0.1:8000/docs). Get the generated
lab-only password with `python -m lab.kind_lab password reviewer`.
Stop these forwards before running `check`.

```sh
kubectl --kubeconfig .agentguard-kind/kubeconfig -n agentguard-lab port-forward svc/api 8000:8000
kubectl --kubeconfig .agentguard-kind/kubeconfig -n agentguard-lab port-forward svc/keycloak 8080:8080
```

These are disposable, single-node examples, not a production deployment.
Kubernetes Secrets here are local lab storage, not a claim of encryption at
rest or managed secret rotation. CI repeats the cluster checks and removes
the cluster afterward; registry publishing and release deployment are separate.

## Release pipeline: build once, verify by digest

Pull requests have read-only GitHub permissions. CI builds one AgentGuard
image, scans it, and pushes it only to a temporary, loopback-only registry on
the GitHub runner. The Kubernetes job pulls by digest, runs the live sign-in,
tenant authorization, and network checks, and tests promotion in that same
temporary registry. No GitHub package or Git tag is created by PR checks.

After normal review and green checks on `main`, a maintainer can choose to push
a new `vMAJOR.MINOR.PATCH` Git tag from `main`. This is a separate release action:

1. Build one Linux AMD64 app image for both the API and document service. Keycloak
   stays a separate upstream image. Trivy blocks fixable high or critical
   vulnerabilities in the app image; it does not certify the image is safe.
2. Publish a candidate to `ghcr.io/jacobyealy/agentguard` using the built-in
   workflow token. Verify provenance for the exact image digest, source
   commit and tag, and this repository's release workflow.
3. Pull that exact digest into a disposable kind cluster without rebuilding.
   Run the same live authorization and network checks. Only after the checks
   and teardown pass, apply the version tag and confirm it resolves to that
   digest. The Actions summary records the tested reference.

No separate Docker Hub account, personal token, or hosted Kubernetes cluster
is needed. GHCR stores the image but does not run the app. A newly published
package starts private even though this repository is public. The workflow
does not change package visibility or claim anonymous access. A failed run
may leave a candidate in GHCR, but it will not promote a failed candidate.
Use a fresh version for a different digest; don't move existing tags.

### Re-run or roll back the disposable lab

On a compatible Linux AMD64 machine, copy the **verified SHA-256 reference**
from a successful release run, not just the version tag. You need read access
to the package and GitHub CLI authentication for provenance verification.
With one release, the following is a redeploy rehearsal. A rollback needs a
second, earlier known-good release. This recreates the lab and its synthetic
data; it does not change Git history or roll back a production deployment.

```sh
IMAGE='ghcr.io/jacobyealy/agentguard@sha256:REPLACE_WITH_VERIFIED_DIGEST'
RELEASE_REF='refs/tags/REPLACE_WITH_RELEASE_TAG'
gh attestation verify "oci://$IMAGE" --repo JacobYealy/agentguard \
  --signer-workflow JacobYealy/agentguard/.github/workflows/release.yml \
  --source-ref "$RELEASE_REF" --deny-self-hosted-runners
python -m lab.kind_lab down
python -m lab.kind_lab up --image "$IMAGE"
python -m lab.kind_lab check
python -m lab.kind_lab down
```

Stop if provenance verification fails. A digest identifies the image,
provenance identifies its build, and live checks show what that image did.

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
