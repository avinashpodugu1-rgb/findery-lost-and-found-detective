# Findery · Lost & Found Detective

Findery connects campus lost and found reports and helps the desk return belongings to the right owner. In one workflow a student files a report, reviews ranked matches, answers private questions, and collects the item using a staff-confirmed pickup code.

## The problem

Students, finders, and campus staff often use different channels to report misplaced belongings. A shared inventory helps, but a close match can still belong to another person. Findery compares descriptions, photos, locations and times, explains the evidence, and requires ownership verification before pickup.

![Findery owner dashboard](docs/screenshots/dashboard-1440.png)

## Demo in two minutes

Extract the ZIP and double-click **start-demo.cmd** on Windows, or run the following command with Python 3.10 or later.

```sh
python -m findery --demo --open
```

The free-standing local profile uses only Python’s standard library. The browser opens on the loopback address printed in the terminal. Add `--port 0` if the default port is busy.

1. As **Demo · Owner**, select **Ask the Detective**. Describe a lost or found item, then review the editable report draft.
2. Select **Review match** for the forest green bottle. Inspect the contributing evidence and select **Verify ownership**. The answers are **white mountain sticker** and **violet triangle**.
3. Switch to **Demo · Desk**. Confirm pickup with the code displayed to the owner, then open **Analytics**.
4. Switch back to **Demo · Owner** and check **Notifications** for the recorded return.

Demo changes persist in the local database. Replay from a fresh file with `python -m findery --demo --open --data data/replay.sqlite3`.

## Features

- Guided intake suggests a category and preserves the user’s answers in an editable draft. Both direct reporting and the Detective support photos and private proof questions.
- Account-scoped duplicate detection warns before filing a similar report. The member can confirm that it represents a separate item.
- Multiple ranked candidates show description, photo, location and time evidence. Owners can dismiss a candidate or send a disputed claim to the desk.
- A successful claim reserves both reports, and staff record a return with the pickup code. Staff can document ownership decisions and replace a conflicting reservation after checking the evidence.
- The dashboard totals lost, found, returned, pending, expired and unsuccessful cases. It reports category totals, recovery rate, and the time from loss to pickup. Campus totals require a desk account. Members see their own totals.
- Open reports expire after 30 days and owners can renew them. Report search and filters include category terms, location, and status.

## Technology and matching

The browser uses HTML, CSS and JavaScript. Python handles the API, structured reporting, scoring and state transitions. SQLite keeps users, sessions, reports, matching jobs, notifications and desk decisions in a single database. See the [architecture and complete workflow diagrams](docs/ARCHITECTURE.md).

The offline matcher combines normalized description terms, physical attributes, centered color and edge descriptors, campus zone distance, and time. The pretrained profile adds MiniLM semantic vectors and MobileNet photo vectors. In both profiles, the ranking redistributes weight when a photo pair or specific location is missing. Incompatible attributes such as color and fastener can lower the score even when the titles are similar. The displayed percentages are ranking signals. Ownership is established using private answers or a documented staff review.

### Enable the pretrained profile

Use Python 3.13 or 3.14 on a supported ONNX Runtime CPU platform. Installing these packages is a one-time network step. The models are bundled, checksum-verified, and run locally at inference time.

```sh
python -m pip install -r requirements-models.txt
python -m findery --demo --models models --open
```

[Model sources and licenses](models/README.md)

## Development checks

Run the static checks from the repository root. Ruff checks Python imports, common correctness issues, and cyclomatic complexity. ESLint checks the browser modules for common errors and excessive branching. The JavaScript tools live in the browser test package.

```sh
python -m pip install ruff==0.17.6
python -m ruff check findery api tests benchmarks
npm --prefix tests/browser ci
npm --prefix tests/browser run lint
```

## Testing and accuracy

```sh
python -m unittest discover -s tests -v
python -m benchmarks.run --models models --legacy-file benchmarks/original_evidence.py
python -m benchmarks.run --scenarios benchmarks/holdout.json --models models --legacy-file benchmarks/original_evidence.py
```

All **27 automated tests** passed, including the Vercel request and workspace adapter. Chrome checked Overview, My reports, Matches, Analytics and Notifications at **360, 390, 768, 1024 and 1440 pixels**. It also checked the guided draft, duplicate warning, photo upload, verification, return and desk review through the live local interface with the model profile enabled.

### Browser regression checks

Run the browser suite from the repository root with Node.js 22.13 or a newer supported LTS release and Python on your path.

```sh
cd tests/browser
npm ci
npx playwright install chromium
npm test
```

The suite starts a local demo with a fresh temporary database. It runs axe on the dashboard, reports, matches, evidence dialog, analytics, notifications, and pickup desk at 320px and 1280px. It checks keyboard focus, guided report filing, asynchronous navigation, dialog cancellation, and the complete owner-to-desk return. Set `FINDERY_CHROME` to an installed Chrome executable or `FINDERY_PYTHON` to a specific Python executable when needed.

The benchmark covers **273 labeled synthetic pairs**, including 105 holdout pairs. The pretrained profile reached **63.16% precision, 80.00% recall, 0.706 F1 and a 7.78% false-positive rate** on the holdout. The offline profile achieved **0.710 F1** with lower recall and fewer false positives. See the [full benchmark and limitations](docs/BENCHMARK.md) and [security review](docs/SECURITY.md).

## Standard use and deployment

Run `python -m findery --open` for standard local mode. Create separate member accounts for the owner and finder. Provision a desk account from a terminal with `python -m findery --create-staff pickupdesk`. Keep the SQLite database and its adjacent instance key private and back them up together.

For the judge-facing service, use the [Vercel Python deployment](docs/VERCEL.md) or deploy the included Dockerfile on a single [Cloud Run or Render instance](docs/CLOUD-RUN.md). Hosted demo workspaces contain fictional seeded reports and have a report limit.

| Submission link | Status |
|---|---|
| GitHub repository | [Findery · Lost & Found Detective](https://github.com/avinashpodugu1-rgb/findery-lost-and-found-detective) |
| Live demo | [Open Findery on Vercel](https://findery-lost-and-found-detective.vercel.app) |

## Submission material

- [Initial audit and implementation priorities](docs/INITIAL-AUDIT.md)
- [Actual prompts and improvement iterations](prompts/README.md)
- [90-second video script](docs/DEMO-SCRIPT.md)
- [Final evaluation scorecard](docs/SCORECARD.md)
- [Mobile dashboard](docs/screenshots/dashboard-390.png), [match evidence](docs/screenshots/evidence.png), [desk analytics](docs/screenshots/analytics.png), and [return notification](docs/screenshots/recovered.png)

## Limitations and future scope

The matcher uses general-purpose pretrained features and rules, with the strongest evidence coming from clear descriptions and comparable photos. Similar belongings can receive similar scores. The current benchmark uses authored scenarios and generated images. Future validation should use consented campus reports and independent photos under different lighting and viewpoints.

The demo has one campus configuration and sends in-app notifications. A real campus rollout would need centrally managed identities, durable storage and retention controls, configurable campus locations, and a broader accessibility assessment.
