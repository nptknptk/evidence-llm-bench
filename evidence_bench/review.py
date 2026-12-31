"""Structural dataset checks and blind human review worksheets."""

from __future__ import annotations

from .core import PROMPT_VERSION, prompt_digest
from .files import atomic_write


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


def validation_summary(cases, digest, prompts, budget, sheet=None, version=PROMPT_VERSION):
    if sheet is not None:
        if sheet.exists():
            raise ValueError(
                "Review sheet already exists. Choose a new path to preserve annotations"
            )
        atomic_write(sheet, worksheet(cases, digest))
    pending = sum(not c["approved"] for c in cases)
    return {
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
