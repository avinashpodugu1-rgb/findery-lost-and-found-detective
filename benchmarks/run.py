"""Reproduce the curated pair benchmark and optionally compare the pre-upgrade scorer."""

import argparse
import base64
import json
import runpy
from functools import lru_cache
from pathlib import Path
from time import perf_counter

from findery import attributes, demo, evidence

SCENARIOS = Path(__file__).with_name("scenarios.json")
ZONES = tuple(evidence.ZONES)
REFERENCE = 1780000000


def build_cases(encoder=None, scorer=evidence, path=SCENARIOS):
    rows = json.loads(path.read_text(encoding="utf-8"))

    @lru_cache(maxsize=12)
    def photo(name, alternate):
        if not name:
            return None, None
        rgb = base64.b64decode(demo.load_photo(name, alternate))
        return evidence.photo_features(rgb), encoder.image(rgb) if encoder else None

    @lru_cache(maxsize=256)
    def text(words):
        return encoder.text(words) if encoder else None

    def report(category, words, zone, hours, name, alternate):
        visual, image = photo(name, alternate)
        return {"category": category, "zone": zone, "event_at": REFERENCE + hours * 3600,
                "terms": scorer.terms(words), "attributes": attributes.describe(words), "visual": visual,
                "text_embedding": text(words), "image_embedding": image}

    for index, (category, lost, found, lookalike, image) in enumerate(rows):
        zone = ZONES[index % len(ZONES)]
        nearby = ZONES[(index + 1) % (len(ZONES) - 1)]
        alternate_zone = zone if index % 4 else nearby
        neighbors = [row for other, row in enumerate(rows) if other != index and row[0] == category]
        query = report(category, lost, zone, 0, image, False)
        specs = [
            ("true", True, category, found, alternate_zone, 1 + index % 7, image),
            ("same-category", False, category, neighbors[0][2], zone, 2, neighbors[0][4]),
            ("same-category", False, category, neighbors[1][2], alternate_zone, 13, neighbors[1][4]),
            ("lookalike", False, category, lookalike, zone, 1, None),
            ("late", False, category, found, zone, 31 * 24, image),
            ("early", False, category, found, zone, -12, image),
            ("other-category", False, next(row[0] for row in rows[index:] + rows[:index] if row[0] != category),
             found, zone, 3, image),
        ]
        for scenario, truth, kind, words, target_zone, at, target_photo in specs:
            yield index, scenario, truth, query, report(kind, words, target_zone, at, target_photo, True)


def evaluate(compare, cases):
    started = perf_counter()
    counts = dict.fromkeys(("tp", "tn", "fp", "fn"), 0)
    hard = dict.fromkeys(("tp", "tn", "fp", "fn"), 0)
    ranks = {}
    errors = []
    for index, scenario, truth, lost, found in cases:
        candidate = compare(lost, found)
        key = ("tp" if candidate else "fn") if truth else ("fp" if candidate else "tn")
        counts[key] += 1
        if scenario in ("true", "same-category", "lookalike"):
            hard[key] += 1
        if key in ("fp", "fn"):
            errors.append({"case": index + 1, "cohort": scenario, "error": key})
        if candidate:
            ranks.setdefault(index, []).append((candidate[0], truth))
    latency = round((perf_counter() - started) * 1000, 2)
    correct_first = sum(bool(group) and all(truth for score, truth in group if score == max(group)[0])
                        for group in ranks.values())

    def metrics(values):
        tp, tn, fp, fn = (values[key] for key in ("tp", "tn", "fp", "fn"))
        precision = tp / (tp + fp) if tp + fp else 0
        recall = tp / (tp + fn)
        return {**values, "precision": round(precision, 4), "recall": round(recall, 4),
                "f1": round(2 * precision * recall / (precision + recall), 4) if precision + recall else 0,
                "false_positive_rate": round(fp / (fp + tn), 4)}

    return {"pairs": sum(counts.values()), "queries": counts["tp"] + counts["fn"], "correct_first": correct_first,
            "overall": metrics(counts), "hard_cohort": metrics(hard), "scoring_ms": latency, "errors": errors}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path)
    parser.add_argument("--legacy-file", type=Path)
    parser.add_argument("--scenarios", type=Path, default=SCENARIOS)
    parser.add_argument("--output", type=Path)
    options = parser.parse_args()
    result = {"offline": evaluate(evidence.compare, list(build_cases(path=options.scenarios)))}
    if options.models:
        from findery.encoders import Encoders

        encoder = Encoders(options.models)
        result["pretrained"] = evaluate(evidence.compare, list(build_cases(encoder, path=options.scenarios)))
    if options.legacy_file:
        from types import SimpleNamespace

        original = SimpleNamespace(**runpy.run_path(str(options.legacy_file)))
        result["initial"] = evaluate(original.compare, list(build_cases(scorer=original, path=options.scenarios)))
    output = json.dumps(result, indent=2)
    if options.output:
        options.output.write_text(output + "\n", encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
