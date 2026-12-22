# Secure RAG lab

RAG (retrieval-augmented generation) looks up relevant source passages before
forming an answer. This offline lab uses lexical ranking and an extractive mock
composer instead of embeddings or a generative model. It demonstrates the
authorization boundary around retrieval, without requiring an API key or GPU.

```text
Trusted launcher → current actor / tenant / allowed documents
                     ↓
Query → authorize exact documents → read tenant-scoped sources
      → rank authorized chunks → select up to four citations
      → reload identity and permissions → verify every selected source version
      → compose answer from verified passages
```

Run from the repository root:

```sh
python -m agentguard.rag_lab
python -m pytest tests/test_rag_lab.py -q
```

All documents and actors are fictional. Each tenant has a handbook and a
restricted report under the same logical IDs. The trusted launcher supplies
the actor and tenant; the query cannot select them. The demo asks the same
question, "planning calendar", as three actors:

| Actor | Expected output |
| --- | --- |
| Coastal reviewer | Tuesday orientation and Friday review |
| Coastal reader | Tuesday orientation only |
| Inland partner | Monday orientation and Thursday review |
| Coastal reviewer after revocation | Tuesday orientation only, on the same RAG instance |

The result includes a citation for each excerpt: tenant, exact document ID,
source content version (SHA-256-based ETag), chunk number and excerpt. The CLI
prints only the human-readable answer. The tests assert the structured source
metadata and that restricted documents are never read for an unauthorized
actor. A source that changes, becomes unavailable, or is no longer authorized
during the request causes an error instead of a partial or stale answer.
Every document implicated in the answer is authorized and reread before
composition. The lab reuses the server's exact-document policy and audit
functions; audit rows omit queries and source content.

## Guarantees and boundaries

- Search and ranking run only on authorized text from the launcher-selected
  context's tenant; forbidden candidates are not read or used to rank results.
- There is no shared vector index, cache, or cross-session conversation
  history. Reuse of the same lab object does not reuse answers.
- Every answer source is versioned and rechecked. The final read is not a
  distributed atomic snapshot: permissions or source content could still
  change after that read. It does not retract data already delivered.
- The launcher simulates identity; no new API endpoint, remote MCP deployment,
  real identity provider, vector database, external model, or provider call is
  added. It does not prove that a real generative model resists prompt
  injection. Retrieved content is evidence, not executable instructions.
- For a deployed RAG service, bind the identity to verified authentication,
  enforce authorization before candidate retrieval in the backing store,
  scope independent retrieval credentials, and revalidate provenance across
  the entire source set before reuse. A real model must see only authorized
  sources; its proposed actions still require independent authorization.

The design illustrates defensive controls described in
[OWASP's Securing Agentic Applications guide](https://genai.owasp.org/resource/securing-agentic-applications-v2/).
It is a learning simulation, not a certified production security boundary.
