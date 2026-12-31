"""Run a benchmark against a chat-completions API or score recorded predictions."""

from __future__ import annotations

import argparse
import datetime as dt
import http.client
import json
import math
import os
import platform
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import __version__
from .budget import check_budget
from .checkpoint import progress
from .core import PROMPT_VERSION, PROMPT_VERSIONS, load_dataset, prompt, prompt_digest, summarize
from .files import atomic_write, check_output, parse_json_strict
from .records import compare, make_row, offline
from .report import render_html
from .review import validation_summary
from .values import datetime_fields


def utc_now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def call_model(endpoint, model, messages, max_tokens, timeout, api_key):
    body = json.dumps(
        {
            "model": model,
            "messages": messages,
            "temperature": 0,
            "max_tokens": max_tokens,
            "stream": False,
        }
    ).encode()
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = "Bearer " + api_key
    req = urllib.request.Request(endpoint, data=body, headers=headers, method="POST")
    usage = finish = None
    start = time.monotonic()
    try:
        # Never forward credentials or documents to an HTTP redirect destination.
        handlers = [NoRedirect()]
        if urllib.parse.urlsplit(endpoint).hostname in LOOPBACK:
            handlers.append(urllib.request.ProxyHandler({}))
        with urllib.request.build_opener(*handlers).open(req, timeout=timeout) as response:
            raw = response.read(8 * 1024 * 1024 + 1)
        if len(raw) > 8 * 1024 * 1024:
            raise ValueError("response too large")
        data = parse_json_strict(raw.decode("utf-8"))
        choice = data["choices"][0]
        usage = data.get("usage")
        if isinstance(choice, dict):
            finish = choice.get("finish_reason")
        content = choice["message"]["content"]
        if not isinstance(content, str):
            raise ValueError("invalid content")
        answer = parse_json_strict(content)
        return answer, None, (time.monotonic() - start) * 1000, usage, finish
    except urllib.error.HTTPError as e:
        error = f"http_{e.code}"
    except (OSError, http.client.HTTPException):
        error = "connection_or_timeout"
    except (ValueError, KeyError, TypeError, IndexError, UnicodeError):
        error = "invalid_response"
    return None, error, (time.monotonic() - start) * 1000, usage, finish


LOOPBACK = ("localhost", "127.0.0.1", "::1")


def check_endpoint(base, allow_remote):
    u = urllib.parse.urlsplit(base)
    if (
        u.scheme not in ("http", "https")
        or not u.hostname
        or u.username is not None
        or u.password is not None
        or u.query
        or u.fragment
        or u.port == 0
        or any(ord(char) < 33 or ord(char) > 126 or char in "\\?#" for char in base)
    ):
        raise ValueError("base URL must be an HTTP(S) URL without credentials, query or fragment")
    if u.hostname not in LOOPBACK and not allow_remote:
        raise ValueError(
            "Remote endpoint requires --allow-remote: documents will be transmitted to it"
        )
    if u.scheme != "https" and u.hostname not in LOOPBACK:
        print(
            "Warning: remote HTTP transmits documents and credentials without TLS.", file=sys.stderr
        )
    return base.rstrip("/") + "/chat/completions"


def schedule(models, cases, repeats):
    for repeat in range(repeats):
        start = repeat % len(models)
        order = models[start:] + models[:start]
        for case in cases:
            for model in order:
                yield repeat, case, model


def run(args, cases, digest=None):
    fields = datetime_fields(cases, getattr(args, "datetime_field", None))
    endpoint = check_endpoint(args.base_url, args.allow_remote)
    if any(not m.strip() for m in args.model) or len(set(args.model)) != len(args.model):
        raise ValueError("model names must be nonempty and distinct")
    if (
        args.repeats < 1
        or args.max_chars < 1
        or args.max_tokens < 1
        or args.timeout <= 0
        or not math.isfinite(args.timeout)
    ):
        raise ValueError("repeats, max-chars, max-tokens and timeout must be positive")
    version = getattr(args, "prompt_version", PROMPT_VERSION)
    prompts = {c["id"]: prompt(c, version) for c in cases}
    for cid, msgs in prompts.items():
        if sum(len(m["content"]) for m in msgs) > args.max_chars:
            raise ValueError(
                f"{cid}: oversize prompt; refusing to truncate or run a partial comparison"
            )
    budget = check_budget(args, prompts)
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
    plan = schedule(args.model, cases, args.repeats)
    with progress(args.checkpoint, args.resume, config, digest, args.include_answers, plan) as (
        rows,
        save,
    ):
        if save is not None:
            config["restored_attempts"] = len(rows)
        for repeat, case, model in plan:
            started = utc_now()
            answer, error, elapsed, usage, finish = call_model(
                endpoint, model, prompts[case["id"]], args.max_tokens, args.timeout, api_key
            )
            row = make_row(
                case, model, repeat, answer, elapsed, error, usage, finish, fields=fields
            )
            row["started_utc"] = started
            if args.include_answers:
                row["answer"] = answer
            if save is not None:
                save(len(rows), row)
            rows.append(row)
            result = row["error"] or row["decision"]
            suffix = " (length)" if finish == "length" else ""
            print(f"{model} | {case['id']} | {result}{suffix}", file=sys.stderr)
    return rows, config


def main(argv=None):
    parser = argparse.ArgumentParser(prog="evidence-bench", description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    validate = subs.add_parser(
        "validate", help="Check annotations offline, optionally prepare blind review"
    )
    validate.add_argument("--prompt-version", choices=PROMPT_VERSIONS, default=PROMPT_VERSION)
    validate.add_argument("--dataset", type=Path, required=True)
    validate.add_argument(
        "--allow-drafts", action="store_true", help="Check explicitly unapproved cases too"
    )
    validate.add_argument(
        "--review-sheet", type=Path, help="New Markdown file with source documents, without gold"
    )
    for name, description in (
        ("run", "Query a chat-completions server"),
        ("score", "Score recorded JSONL predictions"),
        ("compare", "Re-score one or more matching live reports offline"),
    ):
        sub = subs.add_parser(name, help=description)
        sub.add_argument("--dataset", type=Path, required=True)
        sub.add_argument("--output", type=Path, required=True)
        sub.add_argument("--html", type=Path, help="Also write a standalone HTML report")
        sub.add_argument(
            "--html-lang", choices=("en", "ru"), default="en", help="HTML report language"
        )
        sub.add_argument(
            "--datetime-field",
            action="append",
            default=[],
            metavar="NAME",
            help="Also score omitted zero seconds for this exact field (repeatable)",
        )
        sub.add_argument(
            "--include-answers",
            action="store_true",
            help="Include model answers; can contain private text",
        )
        if name == "run":
            sub.add_argument(
                "--prompt-version",
                choices=PROMPT_VERSIONS,
                default=PROMPT_VERSION,
                help="1: original (default), 2: explicit output conventions",
            )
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
            sub.add_argument("--max-tokens", type=int, default=1024)
            sub.add_argument(
                "--tokenizer", type=Path, help="Local Hugging Face tokenizer directory"
            )
            sub.add_argument("--context-window", type=int, help="Total input and output tokens")
            sub.add_argument("--max-chars", type=int, default=24000)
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
        if args.command == "validate":
            cases, digest = load_dataset(args.dataset, allow_drafts=args.allow_drafts)
            if args.review_sheet:
                check_output(args.review_sheet, [args.dataset])
            print(
                json.dumps(
                    validation_summary(cases, digest, args.review_sheet, args.prompt_version),
                    indent=2,
                )
            )
            return 0
        inputs = [args.dataset]
        if args.command == "run" and args.checkpoint:
            check_output(args.checkpoint, inputs)
            inputs.append(args.checkpoint)
        if args.command == "score":
            inputs.append(args.predictions)
        elif args.command == "compare":
            inputs.extend(args.report)
            inputs.extend(args.resources)
        check_output(args.output, inputs)
        if args.html:
            check_output(args.html, [*inputs, args.output])
        cases, digest = load_dataset(args.dataset)
        if args.command == "run":
            rows, config = run(args, cases, digest)
        elif args.command == "score":
            rows, config = offline(args, cases)
        else:
            rows, config = compare(args, cases, digest)
        config["datetime_fields"] = sorted(set(args.datetime_field))
        report = {
            "benchmark_version": __version__,
            "prompt_version": config.pop("prompt_version", None),
            "dataset_sha256": digest,
            "created_utc": utc_now(),
            "python": platform.python_version(),
            "host_platform": platform.system(),
            "case_count": len(cases),
            "config": config,
            "summary": summarize(rows),
            "rows": rows,
        }
        if args.html:
            atomic_write(args.html, render_html(report, args.html_lang))
        atomic_write(
            args.output, json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
        )
        print(json.dumps(report["summary"], indent=2, ensure_ascii=False, allow_nan=False))
        return 0
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
    except (ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
