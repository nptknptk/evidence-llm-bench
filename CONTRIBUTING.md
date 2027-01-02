# Contributing to Evidence LLM Bench

Issues and pull requests are welcome. Explain the problem using the
smallest reproducible **synthetic** input. Include the benchmark and
Python versions, expected outcome and observed decision. Remove endpoint
URLs, keys, private document text and all personal information. Report
security concerns through the [private reporting process](SECURITY.md).

## Code changes

Use Python 3.10 or later. Keep the default evaluation workflow free of
third-party dependencies. Put optional integrations behind explicit flags
or in `tools/`.

```bash
python -m unittest discover -s tests -v
python -m evidence_bench validate --dataset examples/synthetic.json
python -m evidence_bench score --dataset examples/synthetic.json \
  --predictions examples/scripted_predictions.jsonl \
  --output reports/check.json --html reports/check.html
```

The tests use loopback mock servers. They require neither installed models
nor access to the internet. Run `ruff check evidence_bench tests tools` and
`ruff format --check evidence_bench tests tools` when Ruff is available.

For the optional chat integration, install `python -m pip install '.[mcp]'`
in a virtual environment and run `python -m unittest tests.test_assistant -v`.
The SDK test launches the portable archive as a subprocess and exercises
both inline text and bound files. It skips when the SDK is absent.

For changes to the review forms, an optional browser check uses a temporary
synthetic dataset and an offline browser context. With Playwright and
Chromium installed, run `python tests/browser_review.py` from the repository
root. Pass `--channel chrome` to use an installed Chrome browser. The
standard test suite and CLI do not require Playwright.

For the local app, run `python -m tests.browser_app` with the same browser
prerequisites. It uses a disposable loopback server and scripted replies.
It covers model selection, report download, extraction across files, source
navigation and the two interface languages. Pass `--channel chrome` to use
an installed Chrome. Keep any screenshots outside the tracked source tree.
When adding runtime files, update the portable build allowlist in
`tools/build_app.py` and the package settings in `pyproject.toml`.

- Show how a scoring change affects strict accuracy, errors and evidence
  denominators. Add regression tests for correct, missing and malformed data.
- Assign a new version to changed model instructions. Preserve old prompts
  for replay. Keep gold, approval flags, case IDs and reviewer notes out of
  requests.
- Check privacy defaults and failure handling. Keep reports, checkpoints,
  reviewer worksheets and environment files out of commits.

## Dataset changes

Use synthetic examples or appropriately licensed sources with permission to
redistribute them. Include provenance and any transformations. Submit new
cases as drafts with `approved: false`. Use stable IDs and zero-based
paragraph indices. Give exact output instructions, the canonical value
and enough verbatim evidence to identify the field. Include negative
cases, revisions and plausible distractors where relevant.

1. Run `validate --allow-drafts` and resolve all structural failures.
2. Generate a new `--review-sheet` or offline `--review-form`. Have a human
   reviewer record the answer and locations before seeing the proposed gold.
3. Match the dataset hash and compare results. For a completed HTML form,
   use `--review-answers` with the returned JSON. Check exact quotation
   boundaries yourself. Resolve ambiguity in instructions, units, dates
   and evidence. To revisit open cases on the same dataset, use
   `--review-followup` only with the original reviewer. Check the returned
   file with `--review-answers` and the preceding file with `--review-parent`
   in the same command. Re-review changed cases using a fresh form.
4. Only then mark the reviewed cases approved. Describe the review in the
   pull request without posting private notes or personal data.

## Reporting experiments

Include the exact model ID and revision, quantization, backend version,
hardware, active context, benchmark and prompt versions, dataset hash,
temperature, limits, warm-up, order, number of cases and repeats. State
the error count and timing sample count. Label scripted predictions and
mock servers explicitly. Repeats are repeated measures of the same cases.
Keep development examples separate from held-out evaluations. A small
smoke test does not justify broad ranking claims.
