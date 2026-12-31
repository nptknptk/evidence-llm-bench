"""Small, explicit value equivalences. The original strict score never uses these."""

from __future__ import annotations

import re
from datetime import datetime

# Keep the offset as text. Converting to UTC would accept answers that fail
# an instruction to preserve the stated local time and offset.
_TIMESTAMP = re.compile(
    r"(?P<minute>[0-9]{4}-[0-9]{2}-[0-9]{2}T(?:[01][0-9]|2[0-3]):[0-5][0-9])"
    r"(?::(?P<second>[0-5][0-9]))?"
    r"(?P<offset>Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?"
)


def timestamp_key(text: str) -> tuple[datetime, str | None] | None:
    match = _TIMESTAMP.fullmatch(text)
    if not match:
        return None
    try:
        local = datetime.fromisoformat(match["minute"] + ":" + (match["second"] or "00"))
    except ValueError:
        return None
    return local, match["offset"]


def same_timestamp(expected: str, actual: str) -> bool:
    key = timestamp_key(expected)
    return key is not None and key == timestamp_key(actual)


def datetime_fields(cases: list[dict], names: list[str] | None) -> frozenset[str]:
    """Fail on misspellings or an incompatible gold value before sending requests."""
    fields = frozenset(names or ())
    if not fields:
        return fields
    unknown = fields.difference(case["field"] for case in cases)
    if unknown:
        raise ValueError(f"Unknown --datetime-field: {sorted(unknown)}")
    for case in cases:
        gold = case["gold"]
        if (
            case["field"] in fields
            and gold["found"]
            and timestamp_key(gold["value"].strip()) is None
        ):
            raise ValueError(f"{case['id']}: gold is not a supported date-time")
    return fields
