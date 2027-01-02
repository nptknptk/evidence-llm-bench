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


_INTEGER = r"(?:0|[+-]?[1-9][0-9]*)"
_RANGE = re.compile(rf"({_INTEGER})\.\.({_INTEGER})")


def range_key(text: str) -> tuple[str, str] | None:
    match = _RANGE.fullmatch(text)
    if not match:
        return None
    return match[1].removeprefix("+"), match[2].removeprefix("+")


def same_range(expected: str, actual: str) -> bool:
    key = range_key(expected)
    return key is not None and key == range_key(actual)


def _checked_fields(cases, names, name, key):
    """Fail on misspellings or an incompatible gold value before sending requests."""
    fields = frozenset(names or ())
    if not fields:
        return fields
    unknown = fields.difference(case["field"] for case in cases)
    if unknown:
        raise ValueError(f"Unknown --{name}-field: {sorted(unknown)}")
    for case in cases:
        gold = case["gold"]
        if case["field"] in fields and gold["found"] and key(gold["value"].strip()) is None:
            raise ValueError(f"{case['id']}: gold is not a supported {name}")
    return fields


def datetime_fields(cases: list[dict], names: list[str] | None) -> frozenset[str]:
    return _checked_fields(cases, names, "datetime", timestamp_key)


def scoring_fields(args, cases):
    dates = datetime_fields(cases, getattr(args, "datetime_field", None))
    ranges = _checked_fields(
        cases, getattr(args, "integer_range_field", None), "integer-range", range_key
    )
    if dates.intersection(ranges):
        raise ValueError("Choose only one rule for each field")
    return dates, ranges
