# ADR 0001: Separate MCP hosting from application tools

Status: implemented foundation; VM execution and generic interactive access
remain pending. Date: 2026-11-01.

Exactus previously owned protocol handling, environment client packaging and
invitation replay storage alongside its application tools. Reusing that code
would force every application to depend on Exactus.

The chosen design places envelope validation, responses, registry, stdio and
pipeline contracts in `tools/mcp_shipyard`. Applications supply tools and authorization.
District consumes redacted observation events. Conjure owns execution backends.
Bowman owns durable nonce consumption. District-lite builds its own deterministic
client archive and integrity-checking POSIX bootstrap. Alternatives were keeping
all infrastructure inside Exactus or making District the protocol core; both
couple unrelated applications to an application or monitoring implementation.

Existing Exactus tool names and permission checks remain in its adapter. Its
REST environment services have not all migrated. The shared host has no runtime
dependencies on these applications. Rollback can restore the previous adapter
without changing the additive invitation nonce table; retain that ledger to
avoid re-enabling previously consumed invitations.

Assets include host files, guest resources, scoped credentials, requests and
responses. Remote agents may submit arbitrary argv and malformed payloads.
Only trusted operators register providers, image templates, factories, identities
and policy profiles. Authentication occurs at the transport boundary and tool
authorization remains explicit in the registry. Agents cannot supply raw Docker
options or upgrade a profile. Digest-pinned images and private disposable scratch
avoid mutable template selection and implicit host mounts. Cleanup failure is
reported rather than producing a successful result; combined failures preserve
both causes. Command output and lifetimes are bounded.

Monitoring stores argument names and sizes rather than payload values. Scoped
bootstrap downloads require HTTPS except explicit loopback HTTP and verify
SHA-256 before execution when issued by the broker. HTTPS authenticates the
installer source; a checksum embedded in that installer does not independently
authenticate a compromised broker. Existing capability URLs remain sensitive
and must not enter access logs or shared history. Interactive URI revocation,
Windows installers, durable environment leases and hardened VM templates need
separate acceptance before public exposure. No new public exposure is enabled
by this refactor.
