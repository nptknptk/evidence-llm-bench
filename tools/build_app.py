"""Build a portable Python application or a self-contained document skill."""

from __future__ import annotations

import argparse
import io
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
# Include only runtime files. Do not copy an entire checkout or a user's examples directory.
RUNTIME = """
__init__.py __main__.py app.py app.css app.html app.js assistant.py budget.py checkpoint.py cli.py
client.py core.py diff.py extract.py files.py ollama.py records.py report.css report.py
resources.py review.css review.js review.py review_form.py selection.py values.py workspace.py
""".split()
ENTRY = b"""import sys
if sys.version_info < (3, 10):
    raise SystemExit("Evidence LLM Bench needs Python 3.10 or later")
from evidence_bench.cli import main
raise SystemExit(main(sys.argv[1:] or ["app"]))
"""


def _archive(entries):
    data = io.BytesIO()
    with ZipFile(data, "w") as archive:
        for name, raw in entries:
            # Fixed entry dates and permissions keep machine-specific metadata out.
            info = ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, raw, compress_type=ZIP_DEFLATED)
    return data.getvalue()


def build(target, *, skill=False):
    entries = [("__main__.py", ENTRY), ("LICENSE", (ROOT / "LICENSE").read_bytes())]
    for name in sorted(RUNTIME):
        path = ROOT / "evidence_bench" / name
        entries.append(("evidence_bench/" + name, path.read_bytes()))
    entries.append(
        ("evidence_bench/examples/synthetic.json", (ROOT / "examples/synthetic.json").read_bytes())
    )
    payload = _archive(entries)
    if skill:
        guide = ROOT / "integrations" / "document-evidence" / "SKILL.md"
        payload = _archive(
            [
                ("document-evidence/SKILL.md", guide.read_bytes()),
                ("document-evidence/scripts/evidence-bench.pyz", payload),
            ]
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as handle:
        handle.write(payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--skill", action="store_true", help="Package the document-evidence skill")
    args = parser.parse_args()
    target = args.output or Path("dist") / (
        "document-evidence.zip" if args.skill else "evidence-bench.pyz"
    )
    try:
        build(target, skill=args.skill)
    except OSError as exc:
        parser.error(str(exc))
    print(target)


if __name__ == "__main__":
    main()
