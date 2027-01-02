"""Extract a field without a reference answer. Never score or silently repair the reply."""

from __future__ import annotations

import json
from types import SimpleNamespace

from . import __version__, selection
from .budget import prepare_prompts, validate_prompts
from .client import call_model
from .core import PROMPT_VERSION, documents, normalize, prompt_digest, quote_issue, schema_issue
from .files import atomic_write, prepare_outputs
from .ollama import LocalServer

DEFAULT_INSTRUCTION = "Extract the requested field as written, including its units if present."
DOCUMENT_VERSION = "2"
DOCUMENT_MAX_TOKENS = 2048


def output_limit(value):
    if type(value) is not int or value < 1:
        raise ValueError("The output token limit must be a positive integer")
    return value


def check_citation_mode(version, retry_citations):
    if retry_citations and version == selection.VERSION:
        raise ValueError("Source selection uses a single request. Omit --retry-citations for v4")


def _document(text, index):
    if not isinstance(text, str) or "\0" in text:
        raise ValueError("Expected plain text documents")
    text = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    lines = [(i, s) for i, s in enumerate(text.split("\n"), 1) if s.strip()]
    if not lines:
        raise ValueError("Each document needs at least one non-empty line")
    name = f"doc{index}"
    return {"id": name, "paragraphs": [s for _, s in lines]}, [i for i, _ in lines]


def prepare_extraction(
    texts,
    field,
    instruction="",
    *,
    version=PROMPT_VERSION,
    max_tokens=DOCUMENT_MAX_TOKENS,
    max_chars=24000,
    tokenizer=None,
    context_window=None,
):
    if not isinstance(texts, list) or not texts:
        raise ValueError("Supply at least one plain text document")
    if not isinstance(field, str) or not field.strip() or not isinstance(instruction, str):
        raise ValueError("A field name and a text instruction are required")
    if "\0" in field or "\0" in instruction:
        raise ValueError("Invalid field or instruction")
    case = {
        "id": "request",
        "field": field.strip(),
        "instruction": instruction.strip() or DEFAULT_INSTRUCTION,
        "documents": [],
    }
    line_map = {}
    for i, text in enumerate(texts, 1):
        document, lines = _document(text, i)
        case["documents"].append(document)
        line_map[document["id"]] = lines
    settings = SimpleNamespace(
        prompt_version=version,
        max_tokens=output_limit(max_tokens),
        max_chars=max_chars,
        tokenizer=tokenizer,
        context_window=context_window,
    )
    prompts, _ = prepare_prompts(settings, [case])
    return case, line_map, prompts, settings


def check_extraction(answer, docs, line_map, *, error=None, finish=None):
    """Expose the proposed value only when every stated location can be checked."""
    result = {"status": "invalid", "value": None, "quotes": [], "reason": None}
    reason = "length" if finish == "length" else error
    if not reason and finish not in (None, "stop"):
        reason = "incomplete_response"
    reason = reason or schema_issue(answer)
    if reason:
        return {**result, "reason": reason}
    if not answer["found"]:
        return {**result, "status": "not_found"}
    quotes = []
    for quote in answer["quotes"]:
        issue = quote_issue(quote, docs)
        if issue:
            return {**result, "reason": issue}
        doc, index = quote["document_id"], quote["paragraph"]
        quotes.append(
            {
                **quote,
                "line": line_map[doc][index],
                "match": "exact" if quote["text"] in docs[doc][index] else "normalized",
            }
        )
    return {**result, "status": "cited", "value": answer["value"], "quotes": quotes}


def _numbered(prompts):
    """Rebuild from the original documents, without showing the model its first answer."""
    system, task = prompts["request"]
    guidance = (
        " The previous response cited a location that could not be verified. "
        "Extract the field again independently. Paragraphs now carry explicit numbers. "
        "For each quote, copy document_id from the document id, paragraph from the matching "
        "paragraph's number, and the quoted words from that same paragraph's text. "
        "Never include a paragraph number as part of the quoted words unless it occurs in the text."
    )
    data = json.loads(task["content"])
    for doc in data["documents"]:
        doc["paragraphs"] = [
            {"number": i, "text": text} for i, text in enumerate(doc["paragraphs"])
        ]
    return {
        "request": [
            {"role": "system", "content": system["content"] + guidance},
            {
                "role": "user",
                "content": json.dumps(data, ensure_ascii=False, separators=(",", ":")),
            },
        ]
    }


def extract(server, name, request, *, revision=None, retry_citations=False, no_thinking=False):
    case, line_map, prompts, settings = request
    selecting = settings.prompt_version == selection.VERSION
    check_citation_mode(settings.prompt_version, retry_citations)
    model = server.require_local(server.inventory(), name, revision)
    if no_thinking:
        server.check_no_thinking(model)
    attempts = []

    def ask(messages, variant):
        server.require_local(server.inventory(), name, model["digest"])
        answer, error, elapsed, _, finish = call_model(
            server.url + "/v1/chat/completions",
            name,
            messages["request"],
            settings.max_tokens,
            180,
            None,
            **selection.request_options(settings.prompt_version, no_thinking),
        )
        if selecting and not error:
            answer = selection.expand_selection(case, answer, finish)
            if answer is None:
                error = "invalid_selection"
        result = check_extraction(answer, documents(case), line_map, error=error, finish=finish)
        attempts.append(
            {
                "variant": variant,
                "prompts_sha256": prompt_digest(messages),
                "status": result["status"],
                "reason": result["reason"],
                "elapsed_ms": elapsed,
            }
        )
        return result, answer

    with server.warmed(model, reuse=True):
        result, first = ask(prompts, "source_lines" if selecting else "original")
        if retry_citations and result["reason"] in {
            "invalid_paragraph",
            "unknown_document",
            "text_not_in_paragraph",
        }:
            numbered = _numbered(prompts)
            try:
                validate_prompts(settings, numbered)
            except ValueError:
                result["retry_skipped"] = "prompt_budget"
            else:
                second, _ = ask(numbered, "numbered_v1")
                if second["status"] == "not_found" or (
                    second["status"] == "cited"
                    and normalize(second["value"]) != normalize(first["value"])
                ):
                    result["reason"] = "inconsistent_retry"
                else:
                    result = second
    return {
        "mode": "extraction",
        "benchmark_version": __version__,
        "model": name,
        "model_digest": model["digest"],
        "prompt_version": settings.prompt_version,
        "max_tokens": settings.max_tokens,
        "prompts_sha256": attempts[0]["prompts_sha256"],
        "field": case["field"],
        "elapsed_ms": sum(a["elapsed_ms"] for a in attempts),
        "attempts": attempts,
        **({"reasoning_effort": "none"} if no_thinking else {}),
        **result,
    }


def read_documents(paths, max_chars):
    """Read operator-selected UTF-8 files. Never interpret text as a path or URL."""
    texts = []
    for path in paths:
        if not path.is_file():
            raise ValueError("Expected a regular UTF-8 input file")
        with path.open("rb") as stream:
            raw = stream.read(4 * max_chars + 4)
        if len(raw) > 4 * max_chars + 3:
            raise ValueError("Input file exceeds the character budget. Use a smaller excerpt")
        texts.append(raw.decode("utf-8-sig"))
    return texts


def extract_files(args):
    if args.max_chars < 1:
        raise ValueError("max-chars must be positive")
    if args.output:
        prepare_outputs([args.output], args.file)
    texts = read_documents(args.file, args.max_chars)
    request = prepare_extraction(
        texts,
        args.field,
        args.instruction,
        version=args.prompt_version,
        max_tokens=args.max_tokens,
        max_chars=args.max_chars,
        tokenizer=args.tokenizer,
        context_window=args.context_window,
    )
    result = extract(
        LocalServer(args.ollama_port),
        args.model,
        request,
        retry_citations=args.retry_citations,
        no_thinking=args.no_thinking,
    )
    data = json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False)
    if args.output:
        atomic_write(args.output, data + "\n")
    else:
        print(data)
    return 1 if result["status"] == "invalid" else 0
