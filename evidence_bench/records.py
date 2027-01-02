"""Score complete prediction grids and replay saved live reports without inference."""

from __future__ import annotations

import hashlib
import re

from . import selection
from .core import PROMPT_VERSIONS, prompt, prompt_digest, score
from .files import parse_json_strict
from .resources import join_resources
from .values import scoring_fields


def make_row(
    case,
    model,
    repeat,
    answer,
    elapsed=None,
    transport_error=None,
    usage=None,
    finish=None,
    *,
    fields=frozenset(),
    ranges=frozenset(),
):
    row = {
        "case_id": case["id"],
        "field": case["field"],
        "model": model,
        "repeat": repeat,
        "elapsed_ms": elapsed,
        "usage": usage,
        "finish_reason": finish,
        **score(case, answer, datetime_fields=fields, integer_range_fields=ranges),
    }
    if transport_error:
        row["error"] = transport_error
        row["schema_issue"] = None
        row["failure_reasons"] = [transport_error]
    return row


def _key(record, case_map, *, live=False):
    if not isinstance(record, dict) or "answer" not in record:
        hint = (
            "Use --include-answers on the original run"
            if live
            else "Use null for an explicit failure"
        )
        raise ValueError(f"Missing answer. {hint}")
    model = record.get("model")
    cid = record.get("case_id")
    repeat = record.get("repeat", None if live else 0)
    if (
        not isinstance(model, str)
        or not model.strip()
        or not isinstance(cid, str)
        or cid not in case_map
        or type(repeat) is not int
        or repeat < 0
    ):
        raise ValueError("Invalid prediction identifier")
    return model, cid, repeat


def offline(args, cases):
    fields, ranges = scoring_fields(args, cases)
    case_map = {c["id"]: c for c in cases}
    rows, seen, models, repeats = [], set(), set(), set()
    raw = args.predictions.read_bytes()
    for line in raw.decode("utf-8").split("\n"):
        if not line.strip():
            continue
        record = parse_json_strict(line)
        key = model, cid, repeat = _key(record, case_map)
        if key in seen:
            raise ValueError(f"Duplicate prediction: {key}")
        seen.add(key)
        models.add(model)
        repeats.add(repeat)
        row = make_row(case_map[cid], model, repeat, record["answer"], fields=fields, ranges=ranges)
        if args.include_answers:
            row["answer"] = record["answer"]
        rows.append(row)
    if not rows:
        raise ValueError("No predictions")
    # A missing entire repeat leaves a rectangular grid but shifts the attempt count.
    # _key already rejects negative indices. Do not allocate a range from user input.
    if max(repeats) != len(repeats) - 1:
        raise ValueError("Prediction repeats must be consecutive and start at zero")
    # Keys are unique and valid, so equal cardinality implies the full grid.
    missing = len(models) * len(repeats) * len(cases) - len(seen)
    if missing:
        raise ValueError(f"Missing {missing} predictions across models, cases and repeats")
    return rows, {
        "mode": "recorded_predictions",
        "predictions_note": "No live inference performed",
        "predictions_sha256": hashlib.sha256(raw).hexdigest(),
        "models": sorted(models),
        "repeats": len(repeats),
    }


def _live_settings(report, digest, cases):
    case_count = len(cases)
    if not isinstance(report, dict) or report.get("dataset_sha256") != digest:
        raise ValueError("Report dataset SHA-256 does not match the dataset")
    version = report.get("prompt_version")
    if version not in PROMPT_VERSIONS:
        raise ValueError("Incompatible prompt version")
    if type(report.get("case_count")) is not int or report["case_count"] != case_count:
        raise ValueError("Incompatible case count")
    cfg = report.get("config")
    if not isinstance(cfg, dict) or cfg.get("mode") != "live":
        raise ValueError("Only original live reports can be replayed")
    models = cfg.get("models")
    if (
        not isinstance(models, list)
        or not models
        or not all(isinstance(m, str) and m.strip() for m in models)
        or len(models) != len(set(models))
    ):
        raise ValueError("Expected distinct model IDs")
    actual = prompt_digest({c["id"]: prompt(c, version) for c in cases})
    recorded = cfg.get("prompts_sha256")
    if recorded != actual and not (version == "1" and "prompts_sha256" not in cfg):
        raise ValueError("Source prompt hash does not match the rendered requests")
    settings = {"prompt_version": version, "prompts_sha256": actual}
    if "reasoning_effort" in cfg:
        if cfg["reasoning_effort"] != "none":
            raise ValueError("Invalid source reasoning effort")
        settings["reasoning_effort"] = "none"
    if version == selection.VERSION and cfg.get("response_format") != selection.FORMAT:
        raise ValueError("Source selection format does not match the recorded version")
    for key in ("repeats", "max_tokens", "max_chars"):
        if type(cfg.get(key)) is not int or cfg[key] < 1:
            raise ValueError(f"Invalid source setting: {key}")
        settings[key] = cfg[key]
    for key in ("temperature", "timeout_seconds"):
        if type(cfg.get(key)) not in (int, float) or cfg[key] < 0:
            raise ValueError(f"Invalid source setting: {key}")
        settings[key] = cfg[key]
    if settings["timeout_seconds"] == 0:
        raise ValueError("Invalid timeout")
    rows = report.get("rows")
    if not isinstance(rows, list) or len(rows) != len(models) * settings["repeats"] * case_count:
        raise ValueError("Incomplete or oversized live report")
    return models, settings


def _replay_row(record, case, model, repeat, fields, ranges):
    elapsed = record.get("elapsed_ms")
    if type(elapsed) not in (int, float) or elapsed < 0 or elapsed > 1e15:
        raise ValueError("Invalid source latency")
    error = record.get("error")
    if error == "invalid_answer_schema":
        error = None  # The scoring function checks the schema again.
    if error is not None and (
        record["answer"] is not None
        or not isinstance(error, str)
        or not re.fullmatch(r"connection_or_timeout|invalid_response|http_[0-9]{3}", error)
    ):
        raise ValueError("Invalid transport error in source")
    row = make_row(
        case,
        model,
        repeat,
        record["answer"],
        elapsed,
        error,
        record.get("usage"),
        record.get("finish_reason"),
        fields=fields,
        ranges=ranges,
    )
    if record.get("decision") != row["decision"] or record.get("error") != row["error"]:
        raise ValueError(f"Original strict result disagrees with saved answer for {case['id']}")
    row["started_utc"] = record.get("started_utc")
    return row


def _recorded_revision(config):
    """Recognize the local helper's structured model note, never guess from free text."""
    notes = config.get("model_notes")
    if (
        len(config["models"]) != 1
        or not isinstance(notes, str)
        or not notes.lstrip().startswith("{")
    ):
        return None
    try:
        model = parse_json_strict(notes).get("model")
    except ValueError:
        return None
    if not isinstance(model, dict) or model.get("id") != config["models"][0]:
        return None
    digest = model.get("digest")
    if isinstance(digest, str) and re.fullmatch(r"(?:sha256:)?[0-9a-f]{64}", digest):
        return digest.removeprefix("sha256:")
    return None


def replay_reports(
    paths,
    cases,
    digest,
    *,
    fields=frozenset(),
    ranges=frozenset(),
    include_answers=False,
    resources=(),
):
    """Rebuild one full grid and keep per-model provenance separate from report fields."""
    case_map = {c["id"]: c for c in cases}
    rows, sources, models = [], [], []
    provenance = {}
    shared = None
    if resources and len(resources) != len(paths):
        raise ValueError("Supply one --resources CSV per --report, in order")
    for index, path in enumerate(paths):
        first_row = len(rows)
        raw = path.read_bytes()
        report = parse_json_strict(raw.decode("utf-8"))
        batch, settings = _live_settings(report, digest, cases)
        if shared is not None and shared != settings:
            raise ValueError(
                "Reports use different prompts, repeats, limits, timeout, temperature or reasoning effort"
            )
        if set(batch).intersection(models):
            raise ValueError("A model ID occurs in multiple reports")
        shared = settings
        models.extend(batch)
        seen = set()
        for record in report["rows"]:
            key = model, cid, repeat = _key(record, case_map, live=True)
            if model not in batch or repeat >= settings["repeats"] or key in seen:
                raise ValueError("Unexpected or duplicate live prediction")
            seen.add(key)
            if settings["prompt_version"] == selection.VERSION:
                if "selection" not in record:
                    raise ValueError("Missing original source selection")
                expanded = selection.expand_selection(
                    case_map[cid], record["selection"], record.get("finish_reason")
                )
                if expanded != record["answer"]:
                    raise ValueError("Saved answer does not match source selection")
            row = _replay_row(record, case_map[cid], model, repeat, fields, ranges)
            if include_answers:
                row["answer"] = record["answer"]
            rows.append(row)
        sources.append(
            {
                "report_sha256": hashlib.sha256(raw).hexdigest(),
                "models": batch,
                "benchmark_version": report.get("benchmark_version"),
                "created_utc": report.get("created_utc"),
            }
        )
        revision = _recorded_revision(report["config"])
        for model in batch:
            provenance[model] = {
                "recorded_hash": "prompts_sha256" in report["config"],
                "revision": revision,
            }
        if resources:
            sources[-1]["resources_sha256"] = join_resources(rows[first_row:], resources[index])
    return rows, {"mode": "replay", "sources": sources, "models": models, **shared}, provenance


def compare(args, cases, digest):
    fields, ranges = scoring_fields(args, cases)
    rows, config, _ = replay_reports(
        args.report,
        cases,
        digest,
        fields=fields,
        ranges=ranges,
        include_answers=args.include_answers,
        resources=args.resources,
    )
    return rows, config
