"""Build a self-contained Python zip application from the public runtime files."""

from __future__ import annotations

import argparse
import io
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
# Include only runtime files. Do not copy an entire checkout or a user's examples directory.
RUNTIME = """
__init__.py __main__.py app.py app.css app.html app.js budget.py checkpoint.py cli.py
client.py core.py diff.py extract.py files.py ollama.py records.py report.css report.py
resources.py review.css review.js review.py review_form.py values.py workspace.py
""".split()
ENTRY = b"""import sys
if sys.version_info < (3, 10):
    raise SystemExit("Evidence LLM Bench needs Python 3.10 or later")
from evidence_bench.cli import main
raise SystemExit(main(sys.argv[1:] or ["app"]))
"""


def build(target):
    data = io.BytesIO()
    with ZipFile(data, "w") as archive:

        def add(name, raw):
            # Fixed entry dates and permissions keep machine-specific metadata out.
            info = ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, raw, compress_type=ZIP_DEFLATED)

        add("__main__.py", ENTRY)
        add("LICENSE", (ROOT / "LICENSE").read_bytes())
        for name in sorted(RUNTIME):
            path = ROOT / "evidence_bench" / name
            add("evidence_bench/" + name, path.read_bytes())
        add(
            "evidence_bench/examples/synthetic.json",
            (ROOT / "examples/synthetic.json").read_bytes(),
        )

    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as handle:
        handle.write(data.getvalue())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("dist/evidence-bench.pyz"))
    args = parser.parse_args()
    try:
        build(args.output)
    except OSError as exc:
        parser.error(str(exc))
    print(args.output)


if __name__ == "__main__":
    main()
