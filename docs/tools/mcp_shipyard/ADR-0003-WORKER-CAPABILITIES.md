# Scoped disposable-worker access

Agent API keys authorize issuing access, not executing arbitrary host programs.
Each issued worker capability is a random bearer secret with at least 256 bits of
entropy. Only its SHA-256 digest is retained in the private versioned SQLite
ledger. The returned secret is never logged and is separate from API keys and
invitation URIs. Capability expiry is bounded by the worker lease deadline.

The authenticated issuer selects an owned active worker. Shell access requires
that worker's shell grant. Published resource access is restricted to one
operator-allowlisted guest port. Every operation checks the capability's scope,
revocation and expiry and then rechecks the current lease and its policy.
Deleting or expiring a worker invalidates its capabilities independently of the
capability ledger. A capability never grants Internet, elevation or package
installation permissions that its approved worker profile lacks.

The threat boundary includes malicious agents, replayed or stolen links,
malformed headers and paths, cross-tenant worker IDs, hostile guest HTML,
resource-exhaustion requests and interrupted cleanup. Mitigations are bounded
input/output, finite deadlines and issuance quotas; exact tenant/worker/scope
binding; explicit revocation; private digest-only persistence; origin separation
and sandboxing for guest resource content; and destruction on terminal close.

Do not publish guest HTML on the authenticated control-plane origin. Do not
forward API credentials, host cookies, proxy headers or arbitrary destinations
into the guest. Download responses use no-store and no-referrer. Browser and
proxy access logs must omit capability query strings. Tokens authorize only
remote disposable-worker operations; URI handlers never interpret them as local
shell commands.

Expired ledger rows are deleted on issuance. Revoked rows remain until their
original expiry so replay stays refused. Schema upgrades reject unknown newer
formats without rewriting records. Rollback disables issuance, destroys active
workers and restores the prior private ledger backup; no implicit downgrade or
credential adoption is allowed.
