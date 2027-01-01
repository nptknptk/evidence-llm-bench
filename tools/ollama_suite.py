"""Measure installed models on an approved dataset using a dedicated idle Ollama server."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

from evidence_bench import __version__
from evidence_bench.budget import prepare_prompts
from evidence_bench.cli import NoRedirect, utc_now
from evidence_bench.cli import main as bench
from evidence_bench.core import PROMPT_VERSIONS, load_dataset, prompt_digest
from evidence_bench.files import atomic_write, parse_json_strict

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "examples/synthetic.json"
WARMUP = "Reply with the single word OK."


class LocalServer:
    def __init__(self, port):
        self.url = f"http://127.0.0.1:{port}"
        self.opener = urllib.request.build_opener(NoRedirect(), urllib.request.ProxyHandler({}))

    def api(self, route, data=None):
        body = json.dumps(data).encode() if data is not None else None
        req = urllib.request.Request(
            self.url + "/api/" + route, body, {"Content-Type": "application/json"}
        )
        with self.opener.open(req, timeout=180) as response:
            payload = response.read(8 * 1024**2 + 1)
        if len(payload) > 8 * 1024**2:
            raise ValueError("Ollama response too large")
        result = parse_json_strict(payload.decode("utf-8"))
        if not isinstance(result, dict) or result.get("error"):
            raise ValueError(f"Ollama API error on {route}")
        return result

    def idle(self):
        if self.api("ps")["models"] != []:
            raise ValueError("Expected a dedicated idle server. No existing model will be unloaded")

    def snapshot(self, model):
        current = self.api("ps")["models"]
        if (
            len(current) != 1
            or current[0]["name"] != model["name"]
            or current[0]["digest"] != model["digest"]
        ):
            raise ValueError("Unexpected active models or model revision")
        active = current[0]
        return {
            "id": model["name"],
            "digest": active["digest"],
            "quantization": model["details"]["quantization_level"],
            "parameters": model["details"].get("parameter_size"),
            "context_window": active.get("context_length"),
            "runner": active.get("runner"),
        }

    @contextmanager
    def warmed(self, model):
        self.idle()
        name = model["name"]
        warm = self.api(
            "chat",
            {
                "model": name,
                "stream": False,
                "messages": [{"role": "user", "content": WARMUP}],
                "options": {"temperature": 0, "num_predict": 16},
            },
        )
        setup = self.snapshot(model)
        try:
            yield setup, {k: v for k, v in warm.items() if k.endswith(("_duration", "_count"))}
        finally:
            # Never unload another model or a changed revision.
            if self.snapshot(model) != setup:
                raise ValueError("Server settings changed while measuring")
            self.api("generate", {"model": name, "keep_alive": 0, "stream": False})


@contextmanager
def sampling(pid, target):
    if pid is None:
        yield
        return
    process = subprocess.Popen(
        [
            sys.executable,
            str(ROOT / "tools/monitor_resources.py"),
            str(pid),
            "--output",
            str(target),
            "--interval",
            "0.5",
        ]
    )
    try:
        time.sleep(5)
        if process.poll() is not None:
            raise ValueError("The optional resource monitor did not start")
        yield
        if process.poll() is not None:
            raise ValueError("The monitor stopped before inference finished")
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait()


def _run_cli(arguments):
    if bench([str(item) for item in arguments]) != 0:
        raise ValueError("Benchmark did not finish. Inspect the private run directory")


def suite(args):
    server = LocalServer(args.port)
    dataset = args.dataset or DATA
    cases, dataset_hash = load_dataset(dataset)
    prompts, _ = prepare_prompts(args, cases)
    prompts_hash = prompt_digest(prompts)
    available = {m["name"]: m for m in server.api("tags")["models"]}
    backend = server.api("version")["version"]
    if len(set(args.model)) != len(args.model):
        raise ValueError("Duplicate model ID")
    for name in args.model:
        if name not in available:
            raise ValueError(f"Local model is not installed: {name}")
        if available[name].get("remote_host") or available[name].get("remote_model"):
            raise ValueError(f"Expected a local model, found a remote model: {name}")
    server.idle()
    if args.check:
        print(
            json.dumps(
                {
                    "ollama_version": backend,
                    "dataset_sha256": dataset_hash,
                    "case_count": len(cases),
                    "prompt_version": args.prompt_version,
                    "prompts_sha256": prompts_hash,
                    "models": {m: available[m]["digest"] for m in args.model},
                },
                indent=2,
            )
        )
        return
    out = args.output_dir
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    common = ["--dataset", dataset]
    if args.dataset is None:
        # The example's field-specific allowances do not generalize to other datasets.
        common.extend(["--datetime-field", "deadline", "--datetime-field", "срок подачи"])
    compare = [
        "compare",
        *common,
        "--output",
        out / "comparison.json",
        "--html",
        out / "comparison.html",
        "--html-lang",
        args.html_lang,
    ]
    for i, name in enumerate(args.model, 1):
        if load_dataset(dataset)[1] != dataset_hash:
            raise ValueError("Dataset changed before measurement")
        report = out / f"run-{i}.json"
        csv = out / f"run-{i}.csv"
        with sampling(args.server_pid, csv):
            with server.warmed(available[name]) as (setup, warm):
                time.sleep(5)
                if load_dataset(dataset)[1] != dataset_hash:
                    raise ValueError("Dataset changed during warm-up")
                meta = {
                    "benchmark_version": __version__,
                    "dataset_sha256": dataset_hash,
                    "prompt_version": args.prompt_version,
                    "prompts_sha256": prompts_hash,
                    "model": setup,
                    "hardware": args.hardware,
                    "ollama_version": backend,
                    "warmup": warm,
                    "warmup_prompt": WARMUP,
                    "measured_start": utc_now(),
                }
                notes = json.dumps(
                    {
                        "model": setup,
                        "hardware": args.hardware,
                        "ollama_version": backend,
                        "warm": True,
                    },
                    ensure_ascii=False,
                )
                _run_cli(
                    [
                        "run",
                        *common,
                        "--model",
                        name,
                        "--prompt-version",
                        args.prompt_version,
                        "--base-url",
                        server.url + "/v1",
                        "--include-answers",
                        "--checkpoint",
                        out / f"run-{i}.sqlite",
                        "--output",
                        report,
                        "--model-notes",
                        notes,
                        "--repeats",
                        args.repeats,
                        "--max-tokens",
                        args.max_tokens,
                        "--max-chars",
                        args.max_chars,
                    ]
                )
                meta["measured_end"] = utc_now()
                if (
                    server.api("version")["version"] != backend
                    or load_dataset(dataset)[1] != dataset_hash
                ):
                    raise ValueError("Server version or dataset changed during measurement")
                atomic_write(
                    out / f"setup-{i}.json", json.dumps(meta, indent=2, ensure_ascii=False) + "\n"
                )
        compare.extend(["--report", report])
        if args.server_pid is not None:
            compare.extend(["--resources", csv])
        time.sleep(3)
    _run_cli(compare)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--model", action="append", required=True, help="Exact installed ID, repeatable"
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        help="Approved local dataset without field allowances (default: bundled example with its date rules)",
    )
    parser.add_argument(
        "--output-dir", type=Path, help="New private directory, includes answers and quotations"
    )
    parser.add_argument("--hardware", help="Hardware description for the private setup records")
    parser.add_argument("--server-pid", type=int, help="Optional Ollama PID for process monitoring")
    parser.add_argument("--port", type=int, default=11434)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--max-tokens", type=int, default=2048)
    parser.add_argument("--max-chars", type=int, default=24000, help="Per-prompt character limit")
    parser.add_argument("--html-lang", choices=("en", "ru"), default="en")
    parser.add_argument("--prompt-version", choices=PROMPT_VERSIONS, default="1")
    parser.add_argument(
        "--check", action="store_true", help="Only check the model inventory and idle state"
    )
    args = parser.parse_args(argv)
    if not args.check and (not args.hardware or not args.hardware.strip() or not args.output_dir):
        parser.error("--hardware and --output-dir are required to run the suite")
    if min(args.max_tokens, args.max_chars, args.repeats, args.port) <= 0 or args.port > 65535:
        parser.error("Use a valid port and positive limits")
    if args.server_pid is not None:
        try:
            import psutil
        except ImportError:
            parser.error("Install psutil to sample resources")
        try:
            if psutil.Process(args.server_pid).name().lower() not in ("ollama", "ollama.exe"):
                parser.error("--server-pid must identify Ollama")
        except (psutil.Error, ValueError):
            parser.error("Cannot inspect the specified Ollama PID")
    try:
        suite(args)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        print(f"Suite stopped: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
