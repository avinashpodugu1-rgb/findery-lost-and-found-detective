# Findery · Original prototype submission

This page records the original demo. For the upgraded release and its measured results, see the [project README](../README.md).

Students often report lost belongings to different people or channels. Findery gives the campus one place to file and track reports. A background matcher connects reports, and a private ownership check gives the campus desk a clear basis for handing over the item.

## What the judge can verify

| Criterion | Evidence in the submission |
|---|---|
| Problem Statement Alignment | File either report type first. The same workflow compares the item description, photo, location, and time, sends a notification, asks category-specific proof questions, and records the physical return. |
| Code Quality | Separate evidence, storage, workflow, HTTP, and presentation layers. Each state change has one implementation, and related writes use a transaction. |
| Security | Passwords use salted scrypt. Session tokens are random and stored as hashes. Local origin checks protect mutations. Private proofs are keyed digests, failed claims are capped, and pickup requires both a staff session and the claimant’s code. Photos are served as sanitized PNGs and require permission. |
| Efficiency | Each report computes its image features once. SQLite selects candidates with a category, type, status, and time index. The ranker streams the candidate rows and keeps at most eight results per job. |
| Testing | The supplied suite covers signal scoring, lost-first and found-first entry, resumed jobs, account-scoped notifications, authorization, duplicate claims, SQLite integrity, and competing reservations. The HTTP integration check uses the real background matcher. |
| Accessibility | The interface includes labeled forms, keyboard-reachable controls, a skip link, focus-visible outlines, native modal dialogs with focus restoration, live success and error messages, photo alternatives, and textual status labels. A compact layout supports narrow screens. |

## Example output

The supplied bottle case ranks at **96%** on a local run. Description similarity is 95%, photo similarity is 94%, and both location and time round to 100%. The demo then verifies two private answers, creates one reservation, and records a return after the desk confirms the code. The seeded case uses generated photos. The alternate capture is derived from the first using a small shift and lighting change. These scores describe one fictional case.

See the [desktop dashboard](screenshots/dashboard.png), [mobile dashboard](screenshots/mobile.png), and [return notification](screenshots/returned-item.png) captured from the running app.

All 16 automated tests passed on Python 3.14. Chrome verification covered the desktop view, a 390-pixel mobile viewport, keyboard dialog focus, incorrect and correct ownership answers, code-confirmed pickup, the owner’s return notice, and photo upload followed by automatic matching.

## Implementation notes

- The matching worker consumes a durable SQLite queue. Reprocessing an item uses the unique lost/found pair to avoid duplicate notices.
- When both reports include photos, the ranking weights are 44% description, 34% photo, 14% location, and 8% time. For reports without a photo pair, the weights are 68% description, 20% location, and 12% time.
- Candidate scoring uses a 30-day window, a six-hour clock tolerance, a 0.63 combined-score threshold, and a minimum description or photo signal. Staff retain the final handoff.
- Campus zones are fixed for the demo. Matching runs while the local process is open. Notices live in the app, and the staff queue covers verified and completed handoffs.

## Demo photo source

Generated using the built-in ImageGen tool and prepared as 160 × 160 RGB fixtures in `findery/demo_photos/`. The app uses `bottle.rgb`, `earbuds.rgb`, `wallet.rgb`, and `umbrella.rgb`.

> Create one landscape 3:2 contact sheet with exactly 3 columns by 2 rows, six edge-to-edge equally sized square photographs, no frames, no gaps, no separators, no typography. Six isolated single-object product photos center each object in its own cell on matte light gray warm studio backgrounds, soft side lighting, authentic campus lost-and-found listing photography. Top left: a dark forest green metal reusable water bottle with gray loop lid and small white mountain sticker, diagonal pointing upper right. Top center: a pair of white wireless earbuds tucked into open white case, unobtrusive. Top right: a warm brown leather bifold wallet, closed. Bottom left: a folded navy umbrella with wooden handle. Bottom center: lavender spiral notebook with blank cover. Bottom right: charcoal gray zippered pencil case. Each object completely within middle 70% of its cell and unobstructed. Natural textures, no logos, no visible text, no humans. These six individually crop into reference photos for an app.
