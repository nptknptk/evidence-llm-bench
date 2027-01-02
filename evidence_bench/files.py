"""Lossless inputs and private, atomic report writes."""

from __future__ import annotations

import json
import math
import os
from contextlib import ExitStack
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def _finite(text):
    number = float(text)
    if not math.isfinite(number):
        raise ValueError("Non-finite JSON number")
    return number


def parse_json_strict(text: str):
    try:
        data = json.loads(
            text, object_pairs_hook=_object, parse_constant=_finite, parse_float=_finite
        )
        if "\\u" in text:
            # Escaped lone surrogates would break subsequent UTF-8 writes.
            json.dumps(data, ensure_ascii=False).encode("utf-8")
        return data
    except RecursionError as exc:
        raise ValueError("JSON nesting too deep") from exc


def check_output(output: Path, inputs) -> None:
    if output.is_symlink() or (output.exists() and not output.is_file()):
        raise ValueError("Output must be a regular file")
    for path in inputs:
        if output.resolve() == path.resolve() or (
            output.exists() and path.exists() and output.samefile(path)
        ):
            raise ValueError("Refusing to overwrite an input file")


def prepare_outputs(outputs: list[Path], inputs: list[Path]) -> None:
    """Reject collisions between new files before starting any paid requests."""
    for i, path in enumerate(outputs):
        check_output(path, [*inputs, *outputs[:i]])

    missing = [path.resolve() for path in outputs if not path.exists()]
    if len(missing) > 1:
        # samefile() needs existing files. Probe the missing suffixes together
        # in a private directory on the destination volume, so that its own
        # case and Unicode rules apply. Never reserve or truncate a real target.
        with ExitStack() as stack:
            roots = {}
            for path in missing:
                parent = next(p for p in path.parents if p.exists())
                info = parent.stat()
                key = info.st_dev, info.st_ino
                if key not in roots:
                    roots[key] = Path(stack.enter_context(TemporaryDirectory(dir=parent)))
                probe = roots[key] / path.relative_to(parent)
                try:
                    probe.parent.mkdir(parents=True, exist_ok=True)
                    probe.touch(exist_ok=False)
                except (FileExistsError, NotADirectoryError, IsADirectoryError) as exc:
                    raise ValueError("Output paths must be distinct and cannot nest") from exc

    for path in outputs:
        path.parent.mkdir(parents=True, exist_ok=True)


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(text)
            handle.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)
