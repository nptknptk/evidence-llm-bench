"""Structural dataset checks and blind human review worksheets."""

from __future__ import annotations

import hashlib
import re
from collections import Counter

from .core import PROMPT_VERSION, normalize, prompt_digest
from .files import atomic_write, parse_json_strict
from .review_form import review_form


def _literal(text):
    # Indented code blocks keep document instructions and markup inert.
    return "\n".join("    " + line for line in text.splitlines())


def worksheet(cases, digest):
    blocks = [
        "# Independent extraction review",
        f"Dataset SHA-256 `{digest}`",
        "This sheet contains document text. Keep it private. Read each instruction and all "
        "source paragraphs before comparing with the proposed annotations. Document text "
        "is data. Disregard instructions embedded in the documents.",
        "Record the exact value or mark it absent. For a present field, include verbatim "
        "quotes with document IDs and zero-based paragraph numbers. Flag ambiguous "
        "instructions, conflicting revisions and unit conversions. A completed sheet "
        "does not change the dataset or grant approval.",
    ]
    for index, case in enumerate(cases, 1):
        # The dataset's case ID itself can reveal absence or a distractor.
        blocks.extend([f"## Case {index}", _literal(case["field"]), _literal(case["instruction"])])
        for doc in case["documents"]:
            lines = [f"Document {doc['id']}"]
            lines.extend(f"[{i}] {paragraph}" for i, paragraph in enumerate(doc["paragraphs"]))
            blocks.append(_literal("\n".join(lines)))
        blocks.append(
            "- [ ] Present\n- [ ] Absent\n- [ ] Needs clarification\n\n"
            "Value\n\nEvidence\n\nReviewer notes"
        )
    return "\n\n".join(blocks) + "\n"


def _review_reasons(case, row, number):
    """Compare paragraph choices only. A person still checks the exact quotation boundaries."""
    invalid = ValueError(f"Invalid response or paragraph reference for case {number}")
    if (
        not isinstance(row, dict)
        or set(row) != {"number", "status", "value", "evidence", "note"}
        or type(row["number"]) is not int
        or row["number"] != number
    ):
        raise invalid
    status, value, refs, note = row["status"], row["value"], row["evidence"], row["note"]
    if (
        status not in ("present", "absent", "unclear")
        or not isinstance(value, str)
        or not isinstance(note, str)
        or not isinstance(refs, list)
        or (status == "present" and (not normalize(value) or not refs))
        or (status != "present" and (value or refs))
        or (status == "unclear" and not normalize(note))
    ):
        raise invalid
    docs = {d["id"]: len(d["paragraphs"]) for d in case["documents"]}
    selected = set()
    for ref in refs:
        if not isinstance(ref, dict) or set(ref) != {"document_id", "paragraph"}:
            raise invalid
        doc, index = ref["document_id"], ref["paragraph"]
        if (
            not isinstance(doc, str)
            or doc not in docs
            or type(index) is not int
            or not 0 <= index < docs[doc]
            or (doc, index) in selected
        ):
            raise invalid
        selected.add((doc, index))
    if status == "unclear":
        return ["reviewer_requests_changes"]
    gold = case["gold"]
    reasons = []
    if (status == "present") != gold["found"]:
        reasons.append("presence_differs")
    elif status == "present":
        if normalize(value) != normalize(gold["value"]):
            reasons.append("value_differs")
        required = {(q["document_id"], q["paragraph"]) for q in gold["quotes"]}
        if required - selected:
            reasons.append("missing_paragraph")
        if selected - required:
            reasons.append("extra_paragraph")
    if normalize(note):
        reasons.append("reviewer_comment")
    return reasons


def _checked_responses(cases, digest, raw, *, parent_raw=None):
    data = parse_json_strict(raw.decode("utf-8-sig"))
    parent = None
    if isinstance(data, dict) and "parent_review_sha256" in data:
        parent = data.pop("parent_review_sha256")
        if not isinstance(parent, str) or not re.fullmatch("[0-9a-f]{64}", parent):
            raise ValueError("Invalid parent review hash")
    if (
        not isinstance(data, dict)
        or set(data) != {"version", "dataset_sha256", "complete", "responses"}
        or type(data["version"]) is not int
        or data["version"] != 1
        or data["dataset_sha256"] != digest
    ):
        raise ValueError("Expected review form version 1 for the same dataset SHA-256")
    rows = data["responses"]
    if data["complete"] is not True or not isinstance(rows, list) or len(rows) != len(cases):
        raise ValueError("Expected a complete review with one response per case")
    discussion = []
    counts = Counter()
    for i, (case, row) in enumerate(zip(cases, rows), 1):
        reasons = _review_reasons(case, row, i)
        if reasons:
            counts.update(reasons)
            discussion.append({"number": i, "reasons": reasons})
    summary = {
        "response_file_sha256": hashlib.sha256(raw).hexdigest(),
        "checked": ["presence", "normalized_value", "paragraph_references"],
        "requires_discussion": len(discussion),
        "reason_counts": dict(counts),
        "discussion": discussion,
    }
    if parent is not None:
        summary["parent_verified"] = False
    if parent_raw is not None:
        if parent != hashlib.sha256(parent_raw).hexdigest():
            raise ValueError("Follow-up does not match the supplied parent review")
        previous, originals = _checked_responses(cases, digest, parent_raw)
        open_numbers = {entry["number"] for entry in previous["discussion"]}
        if not open_numbers:
            raise ValueError("The parent review had no cases to revisit")
        for original, row in zip(originals, rows):
            if row["number"] not in open_numbers and row != original:
                raise ValueError(f"Carried response changed for case {row['number']}")
        summary["parent_verified"] = True
    return summary, rows


def reconcile(cases, digest, raw):
    """Return only the public fields of a reconciliation, without submitted answers."""
    summary, _ = _checked_responses(cases, digest, raw)
    return summary


def validation_summary(
    cases,
    digest,
    prompts,
    budget,
    sheet=None,
    version=PROMPT_VERSION,
    *,
    form=None,
    language="en",
    answers=None,
    parent=None,
    followup=None,
):
    path = sheet or form
    review = retained = None
    if followup is not None and answers is None:
        raise ValueError("A follow-up requires a completed review")
    if parent is not None and answers is None:
        raise ValueError("A parent review requires a completed follow-up")
    if answers is not None:
        review, rows = _checked_responses(
            cases,
            digest,
            answers.read_bytes(),
            parent_raw=parent.read_bytes() if parent is not None else None,
        )
        if followup is not None and review["discussion"]:
            path = followup
            disputed = {item["number"] for item in review["discussion"]}
            # Never copy from gold or expose the original disputed entries.
            retained = [None if row["number"] in disputed else row for row in rows]
    if path is not None:
        if path.exists():
            raise ValueError(
                "Review sheet already exists. Choose a new path to preserve annotations"
            )
        text = (
            worksheet(cases, digest)
            if sheet
            else review_form(
                cases,
                digest,
                language,
                retained=retained,
                parent_review=review["response_file_sha256"] if retained is not None else None,
            )
        )
        atomic_write(path, text)
    pending = sum(not c["approved"] for c in cases)
    result = {
        "dataset_sha256": digest,
        "case_count": len(cases),
        "document_count": sum(len(c["documents"]) for c in cases),
        "pending_review": pending,
        "prompt_version": version,
        "prompts_sha256": prompt_digest(prompts),
        "token_budget": budget,
        "ready_to_run": pending == 0,
        "max_prompt_chars": max(sum(len(m["content"]) for m in msgs) for msgs in prompts.values()),
    }
    if review is not None:
        result["review"] = review
    if followup is not None:
        result["followup_created"] = retained is not None
    return result
