"""Optional transactional progress for long local runs."""

from __future__ import annotations

import hashlib
import json
import os
from contextlib import closing, contextmanager

from . import __version__
from .files import parse_json_strict


def _fingerprint(config, digest, include_answers):
    # Store only a compatibility fingerprint. Paths, credentials and notes
    # are not needed to recover an attempt.
    settings = [__version__, digest, config, include_answers]
    return hashlib.sha256(
        json.dumps(settings, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def _fingerprints(config, digest, include_answers):
    yield _fingerprint(config, digest, include_answers)
    # Older checkpoints encode the default timeout as 180 but --timeout 180 as 180.0.
    # Accept both spellings of the same duration, leaving all other settings intact.
    timeout = config.get("timeout_seconds")
    if type(timeout) is float and timeout.is_integer():
        equivalent = int(timeout)
    elif type(timeout) is int and float(timeout) == timeout:
        equivalent = float(timeout)
    else:
        return
    yield _fingerprint(dict(config, timeout_seconds=equivalent), digest, include_answers)


def _restore(db, fingerprints, schedule):
    stored = db.execute("SELECT fingerprint FROM run").fetchall()
    if len(stored) != 1 or stored[0][0] not in fingerprints:
        raise ValueError(
            "Checkpoint does not match the dataset, version, settings or answer policy"
        )
    expected = iter(schedule)
    rows = []
    for index, raw in db.execute("SELECT ordinal, payload FROM attempts ORDER BY ordinal"):
        item = next(expected, None)
        if item is None or index != len(rows) or not isinstance(raw, str):
            raise ValueError("Incomplete checkpoint sequence")
        repeat, case, model = item
        row = parse_json_strict(raw)
        if (
            not isinstance(row, dict)
            or row.get("repeat") != repeat
            or row.get("case_id") != case["id"]
            or row.get("model") != model
        ):
            raise ValueError("Checkpoint attempts are out of order")
        rows.append(row)
    return rows


@contextmanager
def progress(path, resume, config, digest, include_answers, schedule):
    if path is None:
        if resume:
            raise ValueError("--resume requires --checkpoint")
        yield [], None
        return

    import sqlite3

    fingerprints = tuple(_fingerprints(config, digest, include_answers))
    if resume:
        if not path.is_file():
            raise ValueError("No checkpoint to resume")
    else:
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError as exc:
            raise ValueError("Checkpoint exists. Use --resume or choose a new path") from exc

    try:
        with closing(sqlite3.connect(path, timeout=0, isolation_level=None)) as db:
            db.execute("PRAGMA trusted_schema = OFF")
            db.execute("BEGIN IMMEDIATE")
            if not resume:
                db.execute("CREATE TABLE run (fingerprint TEXT NOT NULL)")
                db.execute(
                    "CREATE TABLE attempts (ordinal INTEGER PRIMARY KEY, payload TEXT NOT NULL)"
                )
                db.execute("INSERT INTO run VALUES (?)", (fingerprints[0],))
                db.commit()
                db.execute("BEGIN IMMEDIATE")
            rows = _restore(db, fingerprints, schedule)

            def save(index, row):
                raw = json.dumps(row, ensure_ascii=False, allow_nan=False)
                db.execute("INSERT INTO attempts VALUES (?, ?)", (index, raw))
                db.commit()
                # Hold the single writer slot while the next request is in flight.
                db.execute("BEGIN IMMEDIATE")

            yield rows, save
    except sqlite3.Error as exc:
        raise ValueError(f"Cannot use local checkpoint: {exc}") from exc
