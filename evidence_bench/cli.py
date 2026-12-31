"""Run a benchmark against a chat-completions API or score recorded predictions."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import http.client
import os
import platform
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .files import atomic_write, check_output, parse_json_strict
from .budget import check_budget
from .values import datetime_fields
from . import __version__
from .core import load_dataset, prompt, score, summarize, PROMPT_VERSION


def utc_now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def call_model(endpoint, model, messages, max_tokens, timeout, api_key):
    body = json.dumps({"model":model, "messages":messages,
                       "temperature":0, "max_tokens":max_tokens, "stream":False}).encode()
    headers = {"Content-Type":"application/json"}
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
        return answer, None, (time.monotonic()-start)*1000, usage, finish
    except urllib.error.HTTPError as e:
        error = f"http_{e.code}"
    except (OSError, http.client.HTTPException):
        error = "connection_or_timeout"
    except (ValueError, KeyError, TypeError, IndexError, UnicodeError):
        error = "invalid_response"
    return None, error, (time.monotonic()-start)*1000, usage, finish


LOOPBACK = ("localhost", "127.0.0.1", "::1")


def check_endpoint(base, allow_remote):
    u = urllib.parse.urlsplit(base)
    if (u.scheme not in ("http", "https") or not u.hostname or u.username is not None
            or u.password is not None or u.query or u.fragment or u.port == 0
            or any(ord(char) < 33 or ord(char) > 126 or char in "\\?#" for char in base)):

        raise ValueError("base URL must be an HTTP(S) URL without credentials, query or fragment")
    if u.hostname not in LOOPBACK and not allow_remote:
        raise ValueError("Remote endpoint requires --allow-remote: documents will be transmitted to it")
    if u.scheme != "https" and u.hostname not in LOOPBACK:
        print("Warning: remote HTTP transmits documents and credentials without TLS.",file=sys.stderr)
    return base.rstrip("/") + "/chat/completions"


def make_row(case, model, repeat, answer, elapsed=None, transport_error=None, usage=None, finish=None, *, fields=frozenset()):
    row = {"case_id":case["id"], "field":case["field"], "model":model, "repeat":repeat,
           "elapsed_ms":elapsed, "usage":usage, "finish_reason":finish, **score(case,answer,datetime_fields=fields)}
    if transport_error:
        row["error"] = transport_error
        row["failure_reasons"] = [transport_error]
    return row


def run(args, cases):
    fields = datetime_fields(cases, getattr(args, "datetime_field", None))
    endpoint = check_endpoint(args.base_url, args.allow_remote)
    if any(not m.strip() for m in args.model) or len(set(args.model)) != len(args.model):
        raise ValueError("model names must be nonempty and distinct")
    if args.repeats < 1 or args.max_chars < 1 or args.max_tokens < 1 or args.timeout <= 0 or not math.isfinite(args.timeout):
        raise ValueError("repeats, max-chars, max-tokens and timeout must be positive")
    prompts = {c["id"]:prompt(c) for c in cases}
    for cid, msgs in prompts.items():
        if sum(len(m["content"]) for m in msgs) > args.max_chars:
            raise ValueError(f"{cid}: oversize prompt; refusing to truncate or run a partial comparison")
    budget = check_budget(args, prompts)
    key_env = args.api_key_env
    if key_env is None and urllib.parse.urlsplit(endpoint).hostname not in LOOPBACK:
        key_env = "OPENAI_API_KEY"
    api_key = os.environ.get(key_env) if key_env else None
    rows = []
    for repeat in range(args.repeats):
        order = args.model[repeat % len(args.model):] + args.model[:repeat % len(args.model)]
        for c in cases:
            for model in order:
                started = utc_now()
                answer, error, elapsed, usage, finish = call_model(
                    endpoint, model, prompts[c["id"]], args.max_tokens, args.timeout, api_key)
                row = make_row(c,model,repeat,answer,elapsed,error,usage,finish,fields=fields)
                row["started_utc"] = started
                if args.include_answers:
                    row["answer"] = answer
                rows.append(row)
                print(f"{model} | {c['id']} | {row['decision']}",file=sys.stderr)
    return rows, {"mode":"live", "models":args.model,"endpoint":endpoint,"repeats":args.repeats,
                  "token_budget":budget,"temperature":0,"max_tokens":args.max_tokens,"max_chars":args.max_chars,
                  "timeout_seconds":args.timeout, "model_notes":args.model_notes}


def offline(args,cases):
    fields = datetime_fields(cases, getattr(args, "datetime_field", None))
    case_map = {c["id"]:c for c in cases}
    rows, seen = [], set()
    for line in args.predictions.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = parse_json_strict(line)
        if not isinstance(r,dict) or "answer" not in r:
            raise ValueError("prediction must be an object containing answer (null for a failure)")
        model,cid,rep = r.get("model"),r.get("case_id"),r.get("repeat",0)
        if not isinstance(model,str) or not model.strip() or not isinstance(cid,str) or cid not in case_map or type(rep) is not int or rep < 0:
            raise ValueError("invalid prediction identifier")
        key = (model,cid,rep)
        if key in seen:
            raise ValueError(f"duplicate prediction: {key}")
        seen.add(key)
        row = make_row(case_map[cid],model,rep,r.get("answer"),fields=fields)
        if args.include_answers:
            row["answer"] = r.get("answer")
        rows.append(row)
    if not rows:
        raise ValueError("no predictions")
    # Require a full suite for every observed model/repeat combination.
    model_repeats = {(r["model"],r["repeat"]) for r in rows}
    repeats_by_model = {m: {r for mm,r in model_repeats if mm==m} for m,_ in model_repeats}
    if len({frozenset(reps) for reps in repeats_by_model.values()}) != 1:
        raise ValueError("all models must have identical repeat sets")
    missing = [(m,cid,r) for m,r in sorted(model_repeats) for cid in case_map if (m,cid,r) not in seen]
    if missing:
        raise ValueError(f"missing {len(missing)} predictions; first: {missing[0]}")
    return rows, {"mode":"recorded_predictions", "predictions_note":"No live inference performed"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command",required=True)
    for name in ("run","score"):
        sub = subs.add_parser(name)
        sub.add_argument("--dataset",type=Path,required=True)
        sub.add_argument("--output",type=Path,required=True)
        sub.add_argument("--datetime-field", action="append", default=[], metavar="NAME",
                         help="Also score omitted zero seconds for this exact field (repeatable)")
        sub.add_argument("--include-answers",action="store_true",help="Include model answers; can contain private text")
        if name == "run":
            sub.add_argument("--base-url",default="http://127.0.0.1:1234/v1")
            sub.add_argument("--model",action="append",required=True,help="Exact server model ID; repeat for comparisons")
            sub.add_argument("--repeats",type=int,default=3)
            sub.add_argument("--max-tokens",type=int,default=1024)
            sub.add_argument("--tokenizer", type=Path, help="Local Hugging Face tokenizer directory")
            sub.add_argument("--context-window", type=int, help="Total input and output tokens")
            sub.add_argument("--max-chars",type=int,default=24000)
            sub.add_argument("--timeout",type=float,default=180)
            sub.add_argument("--api-key-env", help="Key variable (default: none locally, OPENAI_API_KEY remotely)")
            sub.add_argument("--allow-remote",action="store_true")
            sub.add_argument("--model-notes",default="",help="Record quantization, backend, hardware, context, warm/cold")
        else:
            sub.add_argument("--predictions",type=Path,required=True)
    args = parser.parse_args(argv)
    try:
        inputs = [args.dataset]
        if args.command == "score":
            inputs.append(args.predictions)
        check_output(args.output, inputs)
        cases,digest = load_dataset(args.dataset)
        rows,config = run(args,cases) if args.command=="run" else offline(args,cases)
        config["datetime_fields"] = sorted(set(args.datetime_field))
        report = {"benchmark_version":__version__,"prompt_version":PROMPT_VERSION,
                  "dataset_sha256":digest,"created_utc":utc_now(),
                  "python":platform.python_version(),"host_platform":platform.system(),
                  "case_count":len(cases),"config":config,"summary":summarize(rows),"rows":rows}
        atomic_write(args.output, json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False)+"\n")
        print(json.dumps(report["summary"],indent=2,ensure_ascii=False,allow_nan=False))
        return 0
    except (ValueError,OSError) as exc:
        print(f"Error: {exc}",file=sys.stderr)
        return 2

if __name__ == "__main__":
    raise SystemExit(main())
