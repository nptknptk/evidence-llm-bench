"""Pair original runs by model, case and repeat without exporting private answers."""

from __future__ import annotations

from collections import Counter, defaultdict

from .core import percentile, ratio
from .records import replay_reports

_PASS = {"correct", "absent"}
_TRANSITIONS = {
    (False, True): "improved",
    (True, False): "regressed",
    (True, True): "both_pass",
    (False, False): "both_fail",
}


def _side(paths, cases, digest):
    rows, cfg, checks = replay_reports(paths, cases, digest, include_answers=True)
    grid = {(r["model"], r["case_id"], r["repeat"]): r for r in rows}
    settings = {
        key: cfg[key]
        for key in ("repeats", "temperature", "timeout_seconds", "max_chars", "max_tokens")
    }
    # Never carry through notes, source paths or arbitrary text from a source report.
    provenance = {
        "prompt_version": cfg["prompt_version"],
        "prompts_sha256": cfg["prompts_sha256"],
        "reasoning_effort": cfg.get("reasoning_effort"),
        "models_without_prompt_hash": sorted(m for m in checks if not checks[m]["recorded_hash"]),
        "report_sha256_by_model": {
            model: source["report_sha256"]
            for source in cfg["sources"]
            for model in source["models"]
        },
    }
    return grid, settings, provenance, {m: meta["revision"] for m, meta in checks.items()}


def _answer_change(left, right):
    if left["error"] or right["error"]:
        return "unavailable"
    a, b = left["answer"], right["answer"]
    if a["found"] != b["found"]:
        return "presence"
    if a["value"] != b["value"]:
        return "value_and_quotes" if a["quotes"] != b["quotes"] else "value"
    return "quotes" if a["quotes"] != b["quotes"] else "same"


def _outcome(row):
    # Use diagnostics recomputed from the source answers, not the original summary.
    return {
        "decision": row["decision"],
        "reasons": row["failure_reasons"],
        "schema_issue": row["schema_issue"],
        "length_stop": row["finish_reason"] == "length",
        "elapsed_ms": row["elapsed_ms"],
        "quote_supporting": row["quote_supporting"],
        "quote_unique": row["quote_unique"],
        "evidence_covered": row["evidence_covered"],
        "evidence_total": row["evidence_total"],
    }


def diff(args, cases, digest):
    before, settings, baseline, old = _side(args.baseline, cases, digest)
    after, other, candidate, new = _side(args.candidate, cases, digest)
    if settings != other:
        raise ValueError("Both runs need identical repeats, limits, timeout and temperature")
    if before.keys() != after.keys():
        raise ValueError("Both runs need identical model IDs, cases and repeats")
    models = sorted(baseline["report_sha256_by_model"])
    rows = []
    for case in cases:
        for model in models:
            for repeat in range(settings["repeats"]):
                key = model, case["id"], repeat
                a, b = before[key], after[key]
                state = a["decision"] in _PASS, b["decision"] in _PASS
                rows.append(
                    {
                        "model": model,
                        "case_id": case["id"],
                        "repeat": repeat,
                        "transition": _TRANSITIONS[state],
                        "answer_change": _answer_change(a, b),
                        "baseline": _outcome(a),
                        "candidate": _outcome(b),
                    }
                )
    return rows, {
        "mode": "diff",
        "models": models,
        "baseline": baseline,
        "candidate": candidate,
        "reported_revision_match": {
            m: (old[m] == new[m] if old[m] and new[m] else None) for m in models
        },
        **settings,
    }


def _metrics(outcomes):
    elapsed = [a["elapsed_ms"] for a in outcomes if a["decision"] != "error"]
    passed = sum(a["decision"] in _PASS for a in outcomes)
    return {
        "passed": passed,
        "accuracy": passed / len(outcomes),
        "errors": len(outcomes) - len(elapsed),
        "false_positives": sum("false_positive" in a["reasons"] for a in outcomes),
        "missed": sum(a["decision"] == "missed" for a in outcomes),
        "evidence_precision": ratio(
            sum(a["quote_supporting"] for a in outcomes), sum(a["quote_unique"] for a in outcomes)
        ),
        "evidence_recall": ratio(
            sum(a["evidence_covered"] for a in outcomes), sum(a["evidence_total"] for a in outcomes)
        ),
        "latency_samples": len(elapsed),
        "p50_ms_parsed": percentile(elapsed, 0.5),
        "p95_ms_parsed": percentile(elapsed, 0.95),
    }


def summarize_diff(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row["model"]].append(row)
    result = []
    for model, pairs in groups.items():
        counts = Counter(r["transition"] for r in pairs)
        gains = {r["case_id"] for r in pairs if r["transition"] == "improved"}
        losses = {r["case_id"] for r in pairs if r["transition"] == "regressed"}
        changes = Counter(r["answer_change"] for r in pairs)
        # A failed request on either side cannot yield a paired timing or answer match.
        deltas = [
            r["candidate"]["elapsed_ms"] - r["baseline"]["elapsed_ms"]
            for r in pairs
            if r["answer_change"] != "unavailable"
        ]
        result.append(
            {
                "model": model,
                "n": len(pairs),
                "baseline": _metrics([r["baseline"] for r in pairs]),
                "candidate": _metrics([r["candidate"] for r in pairs]),
                "accuracy_delta": (counts["improved"] - counts["regressed"]) / len(pairs),
                "transitions": {name: counts[name] for name in _TRANSITIONS.values()},
                "cases_with_improvements": len(gains),
                "cases_with_regressions": len(losses),
                "cases_with_both": len(gains & losses),
                "answer_changes": dict(sorted(changes.items())),
                "paired_latency_samples": len(deltas),
                "p50_ms_paired_delta": percentile(deltas, 0.5),
            }
        )
    return result
