"""In-memory, single-operation workspace for the loopback application."""

from __future__ import annotations

import http.client
import threading
from contextlib import contextmanager
from importlib.resources import files
from pathlib import Path
from types import SimpleNamespace

from . import __version__, selection
from .budget import prepare_prompts
from .cli import make_report, run
from .core import PROMPT_VERSIONS, load_dataset
from .extract import (
    DOCUMENT_MAX_TOKENS,
    DOCUMENT_VERSION,
    extract,
    output_limit,
    prepare_extraction,
)
from .ollama import LocalServer, ThinkingRequired
from .report import render_html


class Problem(Exception):
    """Fixed codes only. Do not send backend messages or request text to the page."""


def example_path():
    packaged = files("evidence_bench").joinpath("examples").joinpath("synthetic.json")
    if packaged.is_file():
        return packaged
    # In a source checkout, use the same file that setuptools includes in the wheel.
    root = Path(__file__).resolve().parent
    if not (root.parent / "pyproject.toml").is_file():
        raise ValueError("Missing packaged example")
    return root.parent / "examples" / "synthetic.json"


def _selection(item):
    if not isinstance(item, dict):
        raise Problem("selection")
    name, digest = item.get("name"), item.get("digest")
    if not all(isinstance(s, str) and s for s in (name, digest)):
        raise Problem("selection")
    return name, digest


def _settings(data):
    version = data.get("version")
    no_thinking = data.get("no_thinking", False)
    if version not in PROMPT_VERSIONS or type(no_thinking) is not bool:
        raise Problem("settings")
    try:
        limit = output_limit(data.get("max_tokens", DOCUMENT_MAX_TOKENS))
    except ValueError as exc:
        raise Problem("settings") from exc
    return version, no_thinking, limit


def _available(server, selected):
    inventory = server.inventory()
    try:
        return [server.require_local(inventory, name, rev) for name, rev in selected]
    except ValueError as exc:
        raise Problem("changed") from exc


@contextmanager
def _backend():
    try:
        yield
    except (OSError, http.client.HTTPException) as exc:
        raise Problem("offline") from exc
    except ThinkingRequired as exc:
        raise Problem("thinking_required") from exc
    except (KeyError, ValueError, TypeError) as exc:
        raise Problem("backend") from exc


class Workspace:
    def __init__(
        self,
        dataset=None,
        ollama_port=11434,
        *,
        document_model=None,
        document_version=DOCUMENT_VERSION,
        document_max_tokens=DOCUMENT_MAX_TOKENS,
        document_no_thinking=False,
    ):
        if document_model is not None and (
            not document_model.strip() or not document_model.isprintable()
        ):
            raise ValueError("Supply the exact installed model name for --model")
        self.document_defaults = {
            "model": document_model,
            "version": document_version,
            "max_tokens": output_limit(document_max_tokens),
            "no_thinking": document_no_thinking,
        }
        _settings(self.document_defaults)
        self.cases, self.digest = load_dataset(dataset or example_path())
        self.bundled = dataset is None
        self.server = LocalServer(ollama_port)
        self.lock = threading.Lock()
        self.busy = threading.Lock()
        self.cancel = threading.Event()
        self.worker = None
        self.report = None
        self.state = {"phase": "idle", "results": []}

    def models(self, data):
        with _backend():
            inventory = self.server.inventory()
            active = self.server.active()
            models = []
            for name, info in sorted(inventory.items()):
                try:
                    self.server.require_local(inventory, name)
                except ValueError:
                    continue
                details = info.get("details") or {}
                if not isinstance(details, dict):
                    details = {}
                models.append(
                    {
                        "name": name,
                        "digest": info["digest"],
                        "parameters": details.get("parameter_size"),
                        "quantization": details.get("quantization_level"),
                        "size": info.get("size"),
                    }
                )
            return {
                "models": models,
                "active": [m.get("name") for m in active],
                "excluded": len(inventory) - len(models),
            }

    def info(self, data):
        return {
            "version": __version__,
            "cases": len(self.cases),
            "absent": sum(not c["gold"]["found"] for c in self.cases),
            "multi": sum(len(c["documents"]) > 1 for c in self.cases),
            "bundled": self.bundled,
            "dataset_sha256": self.digest,
            "ollama": self.server.url,
            "document_defaults": dict(self.document_defaults),
        }

    def status(self, data):
        with self.lock:
            return dict(self.state)

    def update(self, **fields):
        with self.lock:
            self.state.update(fields)

    def stop(self, data):
        self.cancel.set()
        return self.status(data)

    def close(self):
        self.cancel.set()
        if self.worker:
            self.worker.join()

    def document(self, data):
        name, revision = _selection(data.get("model"))
        version, no_thinking, limit = _settings(data)
        retry = data.get("retry_citations", False)
        if type(retry) is not bool or (retry and version == selection.VERSION):
            raise Problem("settings")
        try:
            request = prepare_extraction(
                data.get("texts"),
                data.get("field"),
                data.get("instruction", ""),
                version=version,
                max_tokens=limit,
            )
        except ValueError as exc:
            code = "too_large" if "oversize prompt" in str(exc) else "document"
            raise Problem(code) from exc
        if not self.busy.acquire(blocking=False):
            raise Problem("busy")
        try:
            with _backend():
                (model,) = _available(self.server, [(name, revision)])
                if self.server.active():
                    try:
                        self.server.snapshot(model)
                    except ValueError as exc:
                        raise Problem("occupied") from exc
                return extract(
                    self.server,
                    name,
                    request,
                    revision=revision,
                    retry_citations=retry,
                    no_thinking=no_thinking,
                )
        finally:
            self.busy.release()

    def start(self, data):
        version, no_thinking, limit = _settings(data)
        repeats = data.get("repeats")
        selection = data.get("models")
        if type(repeats) is not int or repeats not in (1, 3):
            raise Problem("settings")
        if not isinstance(selection, list) or not selection:
            raise Problem("selection")
        selected = [_selection(item) for item in selection]
        if len(set(name for name, _ in selected)) != len(selected):
            raise Problem("selection")
        args = SimpleNamespace(
            base_url=self.server.url + "/v1",
            allow_remote=False,
            api_key_env=None,
            prompt_version=version,
            no_thinking=no_thinking,
            repeats=repeats,
            max_tokens=limit,
            max_chars=24000,
            model_notes="",
            timeout=180,
            checkpoint=None,
            resume=False,
            include_answers=False,
        )
        try:
            prepare_prompts(args, self.cases)
        except ValueError as exc:
            raise Problem("too_large") from exc
        if not self.busy.acquire(blocking=False):
            raise Problem("busy")
        try:
            with _backend():
                models = _available(self.server, selected)
                if self.server.active():
                    raise Problem("occupied")
                if no_thinking:
                    for model in models:
                        self.server.check_no_thinking(model)
            self.cancel.clear()
            with self.lock:
                self.report = None
                self.state = {
                    "phase": "warming",
                    "name": models[0]["name"],
                    "done": 0,
                    "total": len(models) * len(self.cases) * repeats,
                    "version": version,
                    "max_tokens": limit,
                    "no_thinking": no_thinking,
                    "repeats": repeats,
                    "results": [],
                }
            self.worker = threading.Thread(target=self._measure, args=(args, models))
            self.worker.start()
        except BaseException:
            self.busy.release()
            raise
        return self.status(data)

    def _measure(self, args, models):
        complete = []
        results = []
        done = 0

        def check():
            if self.cancel.is_set():
                raise Problem("cancelled")

        def progress(row):
            nonlocal done
            done += 1
            self.update(done=done)

        try:
            with _backend():
                for model in models:
                    check()
                    name, rev = model["name"], model["digest"]
                    self.update(phase="warming", name=name)
                    args.model = [name]

                    def before():
                        check()
                        _available(self.server, [(name, rev)])
                        self.update(phase="running")

                    with self.server.warmed(model):
                        rows, config = run(
                            args, self.cases, self.digest, before_request=before, on_result=progress
                        )
                    complete.extend(rows)
                    config["models"] = [s["name"] for s in results] + [name]
                    report = make_report(complete.copy(), config, self.digest, len(self.cases))
                    score = report["summary"][-1]
                    results.append(
                        {
                            "name": name,
                            "digest": rev,
                            "version": args.prompt_version,
                            "max_tokens": args.max_tokens,
                            "no_thinking": args.no_thinking,
                            "n": score["n"],
                            "errors": score["errors"],
                            "error_breakdown": score["error_breakdown"],
                            "passed": score["decisions"]["correct"] + score["decisions"]["absent"],
                            "false_positives": score["failure_counts"].get("false_positive", 0),
                            "absent_attempts": sum(not r["expected_found"] for r in rows),
                            "missed": score["decisions"]["missed"],
                            "p50": score["p50_ms_parsed"],
                            "p50_all": score["p50_ms_all"],
                            "precision": score["evidence_precision"],
                        }
                    )
                    with self.lock:
                        self.report = report
                        self.state["results"] = results.copy()
            self.update(phase="complete")
        except Problem as exc:
            self.update(phase="cancelled" if str(exc) == "cancelled" else "failed", error=str(exc))
        except Exception:
            self.update(phase="failed", error="internal")
        finally:
            self.busy.release()

    def download(self, data):
        with self.lock:
            report = self.report
        lang = data.get("lang", "en")
        if not report or lang not in ("ru", "en"):
            raise Problem("report")
        return {"html": render_html(report, lang)}
