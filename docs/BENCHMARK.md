# Matching benchmark

Two authored suites expand 39 items into 273 labeled report pairs. The development suite contains 168 pairs across eight categories. The holdout contains 105 pairs across five categories and was evaluated after the matching configuration and licensed model were fixed. There are 24 and 15 true pairs respectively. Each query also encounters two same-category alternatives, a lookalike with a contradictory feature, an implausibly early find, a late find, and an incompatible category.

The fixtures contain paraphrases, missing photos, different campus zones, informative visual pairs, and confusable items. The four demo photos are generated assets. Matching images use a shifted, slightly darkened fixture, which is an easier transformation than two independent phone captures. The results describe authored cases and show model trade-offs. They do not measure performance on real campus reports.

| Suite and profile | TP / TN / FP / FN | Precision | Recall | F1 | False-positive rate | Correct first |
|---|---:|---:|---:|---:|---:|---:|
| Development · Original | 3 / 133 / 11 / 21 | 21.43% | 12.50% | 0.158 | 7.64% | 2 / 24 |
| Development · Offline | 19 / 125 / 19 / 5 | 50.00% | 79.17% | 0.613 | 13.19% | 11 / 24 |
| Development · Pretrained | 20 / 124 / 20 / 4 | 50.00% | 83.33% | 0.625 | 13.89% | 9 / 24 |
| Holdout · Original | 2 / 88 / 2 / 13 | 50.00% | 13.33% | 0.211 | 2.22% | 2 / 15 |
| Holdout · Offline | 11 / 85 / 5 / 4 | 68.75% | 73.33% | 0.710 | 5.56% | 10 / 15 |
| Holdout · Pretrained | 12 / 83 / 7 / 3 | 63.16% | 80.00% | 0.706 | 7.78% | 10 / 15 |

On the holdout, pretrained inference recovered one additional true pair and surfaced two additional false positives compared with the offline profile. The harder same-category and lookalike cohort is reported separately in the JSON so easy time and category exclusions cannot conceal ambiguous candidates. Ties with a false candidate do not count as a correct first result. Report eligibility and ownership checks stay the same in both profiles.

## Reproduce

From the project directory, enable the optional model dependencies and run both suites. Drop `--models models` to reproduce just the original and offline profiles without dependencies.

```sh
python -m pip install -r requirements-models.txt
python -m benchmarks.run --models models --legacy-file benchmarks/original_evidence.py
python -m benchmarks.run --scenarios benchmarks/holdout.json --models models --legacy-file benchmarks/original_evidence.py
```

- [Development results with error cases](../benchmarks/development-results.json)
- [Holdout results with error cases](../benchmarks/holdout-results.json)

The scorer reports pair-level predictions. Precision is TP/(TP+FP), recall is TP/(TP+FN), F1 is their harmonic mean, and false-positive rate is FP/(FP+TN). The included timing measures scoring once the report features are available. It excludes model startup and photo processing.
