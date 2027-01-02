"""Compare language models and extract fields with source citations from local documents."""

from __future__ import annotations

import argparse
import datetime as dt
import http.client
import json
import math
import os
import platform
import sys
import urllib.parse
from pathlib import Path

from . import __version__, selection
from .budget import prepare_prompts
from .checkpoint import progress
from .client import LOOPBACK, call_model, check_endpoint
from .core import PROMPT_VERSION, PROMPT_VERSIONS, load_dataset, prompt_digest, summarize
from .diff import diff, summarize_diff
from .extract import DOCUMENT_MAX_TOKENS, DOCUMENT_VERSION, extract_files
from .files import atomic_write, check_output, prepare_outputs
from .files import parse_json_strict as parse_json_strict
from .records import compare, make_row, offline
from .report import render_html
from .review import validation_summary
from .values import scoring_fields


def utc_now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def schedule(models, cases, repeats):
    for repeat in range(repeats):
        start = repeat % len(models)
        order = models[start:] + models[:start]
        for case in cases:
            for model in order:
                yield repeat, case, model


def run(args, cases, digest=None, *, before_request=None, on_result=None):
    fields, ranges = scoring_fields(args, cases)
    endpoint = check_endpoint(args.base_url, args.allow_remote)
    if any(not m.strip() for m in args.model) or len(set(args.model)) != len(args.model):
        raise ValueError("model names must be nonempty and distinct")
    if args.repeats < 1 or args.timeout <= 0 or not math.isfinite(args.timeout):
        raise ValueError("repeats and timeout must be positive")
    version = getattr(args, "prompt_version", PROMPT_VERSION)
    prompts, budget = prepare_prompts(args, cases)
    key_env = args.api_key_env
    if key_env is None and urllib.parse.urlsplit(endpoint).hostname not in LOOPBACK:
        key_env = "OPENAI_API_KEY"
    api_key = os.environ.get(key_env) if key_env else None
    config = {
        "mode": "live",
        "prompt_version": version,
        "prompts_sha256": prompt_digest(prompts),
        "models": args.model,
        "endpoint": endpoint,
        "repeats": args.repeats,
        "token_budget": budget,
        "temperature": 0,
        "max_tokens": args.max_tokens,
        "max_chars": args.max_chars,
        "timeout_seconds": args.timeout,
        "model_notes": args.model_notes,
        "datetime_fields": sorted(fields),
    }
    if ranges:
        config["integer_range_fields"] = sorted(ranges)
    options = selection.request_options(version, getattr(args, "no_thinking", False))
    config.update(options)
    plan = schedule(args.model, cases, args.repeats)
    with progress(args.checkpoint, args.resume, config, digest, args.include_answers, plan) as (
        rows,
        save,
    ):
        if save is not None:
            config["restored_attempts"] = len(rows)
        for repeat, case, model in plan:
            if before_request is not None:
                before_request()
            started = utc_now()
            reply, error, elapsed, usage, finish = call_model(
                endpoint,
                model,
                prompts[case["id"]],
                args.max_tokens,
                args.timeout,
                api_key,
                **options,
            )
            answer = (
                selection.expand_selection(case, reply, finish)
                if version == selection.VERSION
                else reply
            )
            row = make_row(
                case,
                model,
                repeat,
                answer,
                elapsed,
                error,
                usage,
                finish,
                fields=fields,
                ranges=ranges,
            )
            row["started_utc"] = started
            if args.include_answers:
                row["answer"] = answer
                if version == selection.VERSION:
                    row["selection"] = reply
            if save is not None:
                save(len(rows), row)
            rows.append(row)
            if on_result is not None:
                on_result(row)
                continue
            result = row["error"] or row["decision"]
            suffix = " (length)" if finish == "length" else ""
            print(f"{model} | {case['id']} | {result}{suffix}", file=sys.stderr)
    return rows, config


def make_report(rows, config, digest, case_count):
    config = dict(config)
    return {
        "benchmark_version": __version__,
        "prompt_version": config.pop("prompt_version", None),
        "dataset_sha256": digest,
        "created_utc": utc_now(),
        "python": platform.python_version(),
        "host_platform": platform.system(),
        "case_count": case_count,
        "config": config,
        "summary": summarize_diff(rows) if config["mode"] == "diff" else summarize(rows),
        "rows": rows,
    }


def _prompt_options(parser):
    parser.add_argument(
        "--prompt-version",
        choices=PROMPT_VERSIONS,
        default=PROMPT_VERSION,
        help="1: original, 2: output conventions, 3: source relevance, 4: select source lines (JSON schema)",
    )
    parser.add_argument("--max-tokens", type=int, default=1024, help="Reserved output tokens")
    parser.add_argument("--tokenizer", type=Path, help="Local Hugging Face tokenizer directory")
    parser.add_argument("--context-window", type=int, help="Total input and output tokens")
    parser.add_argument("--max-chars", type=int, default=24000)


def _thinking_option(parser):
    parser.add_argument(
        "--no-thinking",
        action="store_true",
        help="Request reasoning_effort=none from a compatible server (default: leave unchanged)",
    )


def _citation_option(parser):
    parser.add_argument(
        "--retry-citations",
        action="store_true",
        help="For v1–v3, retry a misplaced quote once with explicit paragraph numbers",
    )


def main(argv=None):
    parser = argparse.ArgumentParser(prog="evidence-bench", description=__doc__)
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subs = parser.add_subparsers(dest="command", required=True)
    app = subs.add_parser("app", help="Open the local Ollama document and comparison workspace")
    mcp = subs.add_parser(
        "mcp", help="Serve a document extraction tool over stdio (optional MCP SDK)"
    )
    _thinking_option(mcp)
    _citation_option(mcp)
    for subcommand in (app, mcp):
        subcommand.add_argument(
            "--max-tokens",
            type=int,
            default=DOCUMENT_MAX_TOKENS,
            help="Output token limit for document requests (default: %(default)s)",
        )
    mcp.add_argument("--model", required=True, help="Exact locally installed Ollama model ID")
    mcp.add_argument("--ollama-port", type=int, default=11434)
    mcp.add_argument(
        "--prompt-version",
        choices=PROMPT_VERSIONS,
        default=DOCUMENT_VERSION,
        help="Extraction prompt (default: %(default)s)",
    )
    mcp.add_argument(
        "--file",
        type=Path,
        action="append",
        help="Bind a UTF-8 file at startup (repeatable). The host can obtain quotes from it.",
    )
    app.add_argument("--lang", choices=("en", "ru"), default="en")
    app.add_argument("--model", help="Preselect an installed model in the Document tab")
    app.add_argument(
        "--prompt-version",
        choices=PROMPT_VERSIONS,
        default=DOCUMENT_VERSION,
        help="Initial Document prompt (default: %(default)s)",
    )
    app.add_argument(
        "--no-thinking",
        action="store_true",
        help="Initially request a response without thinking in the Document tab",
    )
    app.add_argument("--dataset", type=Path, help="Approved benchmark (default: bundled example)")
    app.add_argument("--port", type=int, default=0, help="Loopback web port (default: automatic)")
    app.add_argument("--ollama-port", type=int, default=11434)
    app.add_argument(
        "--no-open", action="store_true", help="Print the URL without opening a browser"
    )
    extract = subs.add_parser("extract", help="Find one field with citations in local UTF-8 text")
    _prompt_options(extract)
    _thinking_option(extract)
    extract.set_defaults(max_tokens=DOCUMENT_MAX_TOKENS)
    extract.add_argument("--model", required=True, help="Exact locally installed Ollama model ID")
    extract.add_argument("--ollama-port", type=int, default=11434)
    _citation_option(extract)
    extract.add_argument("--field", required=True, help="Which field to extract")
    extract.add_argument("--instruction", default="", help="Optional conditions and output format")
    extract.add_argument(
        "--file", type=Path, action="append", required=True, help="UTF-8 input (repeatable)"
    )
    extract.add_argument(
        "--output", type=Path, help="Private JSON with value and quotes (default: stdout)"
    )
    validate = subs.add_parser(
        "validate", help="Check annotations offline, optionally prepare blind review"
    )
    _prompt_options(validate)
    validate.add_argument("--dataset", type=Path, required=True)
    validate.add_argument(
        "--allow-drafts", action="store_true", help="Check explicitly unapproved cases too"
    )
    review = validate.add_mutually_exclusive_group()
    review.add_argument(
        "--review-sheet", type=Path, help="New Markdown file with source documents, without gold"
    )
    review.add_argument(
        "--review-form", type=Path, help="New offline HTML form for independent human review"
    )
    review.add_argument(
        "--review-answers", type=Path, help="Check a completed review JSON without approving cases"
    )
    validate.add_argument(
        "--review-parent",
        type=Path,
        help="Verify a follow-up against the exact earlier JSON used to create its form",
    )
    validate.add_argument(
        "--review-followup",
        type=Path,
        help="With --review-answers, write new private HTML retaining only undisputed responses",
    )
    validate.add_argument("--html-lang", choices=("en", "ru"), default="en", help="Form language")
    for name, description in (
        ("run", "Query a chat-completions server"),
        ("score", "Score recorded JSONL predictions"),
        ("compare", "Re-score one or more matching live reports offline"),
        (
            "diff",
            "Find strict regressions and gains between two saved runs, including prompt changes",
        ),
    ):
        sub = subs.add_parser(name, help=description)
        sub.add_argument("--dataset", type=Path, required=True)
        sub.add_argument("--output", type=Path, required=True)
        sub.add_argument("--html", type=Path, help="Also write a standalone HTML report")
        sub.add_argument(
            "--html-lang", choices=("en", "ru"), default="en", help="HTML report language"
        )
        if name == "diff":
            sub.add_argument(
                "--fail-on-regression",
                action="store_true",
                help="Write the requested reports, then exit 1 if any strict pass became a failure",
            )
            for side in ("baseline", "candidate"):
                sub.add_argument(
                    f"--{side}",
                    type=Path,
                    action="append",
                    required=True,
                    metavar="REPORT",
                    help=f"Original {side} run saved with --include-answers (repeatable)",
                )
            continue
        sub.add_argument(
            "--datetime-field",
            action="append",
            default=[],
            metavar="NAME",
            help="Also score omitted zero seconds for this exact field (repeatable)",
        )
        sub.add_argument(
            "--integer-range-field",
            action="append",
            default=[],
            metavar="NAME",
            help="Also allow optional plus signs on positive integers in min..max pairs",
        )
        sub.add_argument(
            "--include-answers",
            action="store_true",
            help="Include model answers; can contain private text",
        )
        if name == "run":
            _prompt_options(sub)
            _thinking_option(sub)
            sub.add_argument("--checkpoint", type=Path, help="Local SQLite progress file (private)")
            sub.add_argument(
                "--resume", action="store_true", help="Continue the specified checkpoint"
            )
            sub.add_argument("--base-url", default="http://127.0.0.1:1234/v1")
            sub.add_argument(
                "--model",
                action="append",
                required=True,
                help="Exact server model ID; repeat for comparisons",
            )
            sub.add_argument("--repeats", type=int, default=3)
            sub.add_argument("--timeout", type=float, default=180)
            sub.add_argument(
                "--api-key-env",
                help="Key variable (default: none locally, OPENAI_API_KEY remotely)",
            )
            sub.add_argument("--allow-remote", action="store_true")
            sub.add_argument(
                "--model-notes",
                default="",
                help="Record quantization, backend, hardware, context, warm/cold",
            )
        elif name == "compare":
            sub.add_argument(
                "--resources",
                type=Path,
                action="append",
                default=[],
                metavar="CSV",
                help="One process monitor CSV per --report, in the same order",
            )
            sub.add_argument(
                "--report",
                type=Path,
                action="append",
                required=True,
                help="Live report saved with --include-answers (repeatable)",
            )
        else:
            sub.add_argument("--predictions", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "app":
            from .app import serve

            return serve(args)
        if args.command == "extract":
            return extract_files(args)
        if args.command == "mcp":
            from .assistant import serve_tool

            return serve_tool(args)
        if args.command == "validate":
            cases, digest = load_dataset(args.dataset, allow_drafts=args.allow_drafts)
            prompts, budget = prepare_prompts(args, cases)
            if args.review_followup and not args.review_answers:
                raise ValueError("--review-followup requires --review-answers")
            if args.review_parent and not args.review_answers:
                raise ValueError("--review-parent requires --review-answers")
            review_path = args.review_sheet or args.review_form or args.review_followup
            if review_path:
                sources = [args.dataset]
                if args.review_answers:
                    sources.append(args.review_answers)
                if args.review_parent:
                    sources.append(args.review_parent)
                check_output(review_path, sources)
            print(
                json.dumps(
                    validation_summary(
                        cases,
                        digest,
                        prompts,
                        budget,
                        args.review_sheet,
                        args.prompt_version,
                        form=args.review_form,
                        language=args.html_lang,
                        answers=args.review_answers,
                        parent=args.review_parent,
                        followup=args.review_followup,
                    ),
                    indent=2,
                )
            )
            return 0
        inputs = [args.dataset]
        outputs = [args.output]
        if args.html:
            outputs.append(args.html)
        if args.command == "run" and args.checkpoint:
            outputs.append(args.checkpoint)
            # SQLite owns these names, even between transactions when they
            # may be absent. Never let a dataset or report double as a journal.
            for suffix in ("-journal", "-wal", "-shm"):
                sidecar = args.checkpoint.with_name(args.checkpoint.name + suffix)
                if not args.resume and sidecar.exists():
                    raise ValueError("Existing SQLite sidecar. Choose a new checkpoint path")
                outputs.append(sidecar)
        if args.command == "score":
            inputs.append(args.predictions)
        elif args.command == "compare":
            inputs.extend(args.report)
            inputs.extend(args.resources)
        elif args.command == "diff":
            inputs.extend(args.baseline)
            inputs.extend(args.candidate)
        prepare_outputs(outputs, inputs)
        cases, digest = load_dataset(args.dataset)
        if args.command == "run":
            rows, config = run(args, cases, digest)
        elif args.command == "score":
            rows, config = offline(args, cases)
        elif args.command == "diff":
            rows, config = diff(args, cases, digest)
        else:
            rows, config = compare(args, cases, digest)
        if args.command != "diff":
            config["datetime_fields"] = sorted(set(args.datetime_field))
            config["integer_range_fields"] = sorted(set(args.integer_range_field))
        report = make_report(rows, config, digest, len(cases))
        if args.html:
            atomic_write(args.html, render_html(report, args.html_lang))
        atomic_write(
            args.output, json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
        )
        print(json.dumps(report["summary"], indent=2, ensure_ascii=False, allow_nan=False))
        if args.command == "diff" and args.fail_on_regression:
            if any(s["transitions"]["regressed"] for s in report["summary"]):
                return 1
        return 0
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
    except (ValueError, OSError, http.client.HTTPException, OverflowError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
