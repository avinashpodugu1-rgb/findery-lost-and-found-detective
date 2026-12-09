# Security review

## Boundaries and checks

| Boundary | Implementation and evidence |
|---|---|
| Credentials | Passwords use salted scrypt. The server performs a dummy scrypt verification for unknown users. Hosted demo roles have random local passwords and hosted signup and login are disabled. |
| Sessions | Random session tokens are hashed in storage, rotated on sign-in or role switch, cleared on logout, and checked for expiry. Hosted cookies also use Secure, HttpOnly, SameSite Strict and host-only names. Tests cover rotation, expiry, logout and hosted workspace isolation. |
| Authorization | The API enforces account ownership for claims and photos, and requires a staff role for desk views and decisions. The database prevents concurrent reservations for either report. A replaced reservation stops accepting its old code. |
| Ownership | Answers are normalized and stored as keyed digests. Both private answers are required, and three failures lock the account for that found item across duplicate reports. A staff override is recorded with its reason and reviewer. |
| Uploads and files | The browser decodes bounded JPG, PNG, or WebP files and sends a fixed-size pixel buffer. The API validates its exact decoded length and serves a generated PNG. User filenames, file offsets and metadata are excluded from storage. Authorization applies to every photo request. |
| SQL and browser content | Values are bound parameters. SQL fragments use fixed internal table names and clauses. User-facing HTML escapes report fields, notices and review text. CSP blocks inline scripts, cross-origin connections and embedding. |
| Request validation | Fixed request length, same-origin JSON mutations, expected Host, duplicate Origin rejection, bounded request body, field limits, normalized proof inputs, defensive text controls and workflow-specific rate limits. |
| Deployment and privacy | Loopback for local mode. Hosted mode uses HTTPS at the platform proxy and isolated demo workspaces with an expiry and a report cap. Source releases exclude databases, session tokens and instance keys. |

## Remaining exposure

- Use the public service for fictional data. A real campus deployment would need persistent storage, organization identity, retention policy, case-level access review, and operational monitoring.
- Report expiry stops matching. Retention and deletion are operational policies for a production rollout. Local administrators should back up the database with its adjacent instance key.
- Per-process rate limits and ephemeral storage are appropriate for the single-instance demo. Distributed production needs per-identity controls and durable storage. The same browser workspace can intentionally switch roles for judging.
- Pattern and embedding scores can associate different physical objects. A model score never issues a pickup code. Staff should inspect supporting evidence before approving a dispute or replacing an existing hold.

The automated suite exercises defensive behavior through direct workflow calls and real HTTP requests. It covers authorization, session expiry, malformed inputs, private photo access, duplicate and concurrent claims, encrypted transport cookie settings, reservation replacement, and database integrity. This review covers the supplied application and deployment configuration.
