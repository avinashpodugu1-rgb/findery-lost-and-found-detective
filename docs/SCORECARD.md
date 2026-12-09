# Submission scorecard

**Estimated internal score: 85/100.** This evidence-based self-assessment uses the six judging criteria from the upgrade request. Contest judges assign the official score.

| Criterion | Score | Evidence | Remaining weakness |
|---|---:|---|---|
| Creativity & Innovation | 17 / 20 | The app combines pretrained semantic and visual signals, explicit physical details, explainable ranking and guided report drafting. | The assistant uses a constrained dialogue. General-purpose encoders can confuse visually similar belongings. |
| Problem-Solving | 18 / 20 | Intake, duplicate warnings, expiry, renewal, ranked matches, private claims, dispute approval and reassignment, staff pickup, and campus analytics work through the same flow. | The demo uses one campus layout, in-app notifications, and short-lived hosted state. |
| Output Quality | 17 / 20 | Polished responsive interface, screenshots, accessible labels and dialogs, 25 browser layout checks, and 11 end-to-end browser flows. | Screen-reader testing and a full accessibility conformance audit remain open. |
| Prompt Clarity | 14 / 15 | The original brief, actual upgrade request and genuine prompt excerpts are mapped to constraints, expected outcomes, iterations, and verification. | The archive covers the available conversation and artifacts. There is no separate external development transcript. |
| Accuracy & Relevance | 11 / 15 | Twenty-seven tests passed. The 273 labeled pairs include a separate 105-pair holdout. Pretrained holdout recall was 80%, with 0.706 F1 and a 7.78% false-positive rate. | The dataset is synthetic. The pretrained profile adds some false positives and produces slightly lower holdout F1 than the offline profile. |
| Presentation | 8 / 10 | README, public GitHub repository, [verified Vercel demo](https://findery-lost-and-found-detective.vercel.app), architecture and workflow diagrams, benchmark results, security review, prompt record, screenshots, and a timed 90-second script. | The demo uses fictional cases and time-limited workspaces. |

The first-result accuracy on the pretrained holdout was 10 of 15 queries. It is included because a judge reviewing the application experiences the ranked shortlist, even when a pair passes the threshold. [Benchmark details](BENCHMARK.md)
