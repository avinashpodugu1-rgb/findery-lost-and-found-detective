# Initial implementation audit

The inspected source includes the Python HTTP service, matching engine, SQLite schema, demo and hosted-workspace code, all frontend files, four generated photo fixtures, tests, and Windows and Cloud Run launch files. The extracted demo database and its instance key are runtime data and are excluded from release archives.

| Area | Existing implementation | Gap and priority |
|---|---|---|
| Recovery workflow | Reports, durable matching jobs, notifications, two ownership questions, atomic reservations, and staff-confirmed pickup | **High.** Add expiry, claim review, candidate dismissal, and measurable outcomes. |
| Matching | Normalized lexical overlap, centered color and edge descriptors, zone distance, incident time, eight ranked candidates | **High.** Add semantic and image embeddings, explain evidence and missing inputs, and surface likely duplicates before writing another report. |
| Validation | 17 existing tests across local and hosted modes | **High.** Add state transitions, session expiry, and a labeled benchmark with confusion counts. |
| Security | Password hashing, hashed session tokens, origin checks, restricted photos, private proof digests, and transactional handoff | **High.** Add safer retry behavior, stricter input checks, and tests for sensitive paths. Hosted sessions remain short-lived and browser-isolated. |
| Experience | Responsive dashboard, accessible dialogs, role switcher, reports and inbox | **Medium.** Add guided intake, search, case filters, analytics, and compact loading states. Verify all five requested viewport widths. |
| Presentation and prompts | Local runbook, Cloud Run container, demo screenshots, initial contest notes | **Medium.** Document genuine prompt evidence, architecture, trade-offs, evaluation, and a timed demonstration. The inspected source has no Git remote or verified live URL. |

Implementation proceeds through data and workflow changes, matching evaluation, interface validation, and release evidence. Retain the Python standard-library profile and existing SQLite data. Load pretrained models from a separate, local optional profile so the normal app remains runnable offline.
