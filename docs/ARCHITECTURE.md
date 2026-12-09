# Architecture and recovery workflow

Findery uses vanilla HTML, CSS, and JavaScript with a Python HTTP service and SQLite. A local judge can run the standard-library build or enable pretrained CPU inference. On Cloud Run and Render, an HTTPS proxy fronts the same service and each visitor gets a fictional workspace with its own database and instance key.

```mermaid
flowchart LR
    U["Owner · Finder · Desk staff"] --> B["Accessible browser interface"]
    B --> I["Role-checked HTTP API"]
    I --> D["Guided intake · Duplicate check"]
    I --> C["Claims · Desk reviews · Pickup"]
    I --> N["Notifications and analytics"]
    D --> S[("SQLite reports and job queue")]
    C --> S
    N --> S
    S --> W["Matching worker"]
    M["Optional MiniLM and MobileNet CPU encoders"] --> W
    W --> R["Indexed candidates and evidence ranking"]
    R --> S
```

The CLI initializes the local server and background worker. The portable HTTP layer validates request headers and dispatches public, signed-in, and staff operations for all deployments. Vercel uses those same HTTP handlers with an isolated, private Blob-backed workspace. The browser controller coordinates requests and view state. Report forms handle draft rendering and photo preparation, case dialogs show verification and pickup, and a shared dialog module manages focus.

The workflow validates submitted reports into a named record before opening the write transaction. The matching worker owns feature indexing, ranking, and publication. It ranks candidates from a read snapshot and rechecks that both reports are open before publishing in the same transaction that consumes the queued job.

The browser downsizes uploads to bounded RGB pixels. The server emits a sanitized PNG for authorized viewing and computes compact visual features from those same pixels. The optional encoder profile warms one pair of ONNX sessions per process and stores keyed vector versions in SQLite. Intake and job creation commit together. Candidate generation uses the category, report type, state, and time index. The ranker streams candidates and keeps eight results per job.

```mermaid
flowchart TD
    A["Lost or found report"] --> B{"Similar open report by this account?"}
    B -->|Yes| E{"File as a separate item?"}
    E -->|Cancel| X["Keep existing report"]
    E -->|Confirm| C["Save report and queue matching"]
    B -->|No| C
    C --> M["Compare available text, photo, zone and time evidence"]
    M --> N{"Candidate above threshold?"}
    N -->|No| O["Continue monitoring open reports"]
    O --> P["Expire after 30 days or renew"]
    P -->|Renew| C
    N -->|Yes| Q["Notify parties and show ranked evidence"]
    Q -->|Dismiss| R["Close candidate"]
    Q --> V{"Two private answers match?"}
    V -->|Yes| W["Reserve both reports and issue pickup code"]
    V -->|No| F["Retry within limit or request desk review"]
    Q -->|Conflict or review request| F
    F --> G{"Desk approves after checking evidence?"}
    G -->|Deny| R
    G -->|Approve| W
    W --> T{"Desk verifies pickup code?"}
    T -->|Valid| Y["Record return and notify both parties"]
    T -->|Invalid| W
```

A desk decision to replace an active hold updates the old and new reservations in one transaction. Each reservation issues a fresh code. Staff case decisions and completed handoffs record the responsible account and timestamp. Cloud execution processes queued work before replying to report intake so request-based CPU does not interrupt matching. Local execution uses a dedicated queue worker.
