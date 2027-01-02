# Changelog

## Unreleased · 0.2.0.dev0

### Checkpoint compatibility

- Resume a run when the same timeout was originally recorded as either
  an integer or a floating-point number. Changed timeouts still fail
  before a model request.

### Document assistant

- Start in **Document** with v2. Keep **Compare** available as a separate check.
- Preselect document settings with `app --model`, `--prompt-version`,
  `--max-tokens` and `--no-thinking`. Opening the app does not load the model.
- Carry the tested output limit into document extraction. Record the limit
  in the saved answer. MCP accepts the same limit at startup.
- Add `mcp` as an optional stdio integration for inline text or a fixed
  snapshot of operator-selected UTF-8 files. Pin the model revision during a session.
  Use v2 by default. Allow an optional citation retry in direct modes.
- Build a portable `document-evidence` skill with `python -m tools.build_app --skill`.
- Add v4 to choose source lines through JSON schema. The program copies
  selected text and rejects invalid or duplicate references. Saved v4 runs
  with answers include the original selection for offline replay. Direct
  modes v1–v3 and the strict scoring rules remain unchanged.
- Request `reasoning_effort=none` with `--no-thinking` or the app checkbox.
  Keep the request visible in the report and separate from server defaults.
  Warn before a local run if the selected revision requires thinking.
- Separate output limits, invalid replies and failed requests. Show median
  request time including failures in the app and preserve the original
  parsed-response metrics in reports.
- Show how often a model proposed a value for a missing field. Bring that
  warning into the document view only for the matching revision and settings.

### Local application

- Start `evidence-bench app` to compare installed Ollama models on a
  reviewed dataset and carry a model and prompt into document extraction.
  The local browser interface supports English and Russian. A synthetic
  dataset ships with the wheel and the portable Python archive.
- Use `extract` on new UTF-8 documents without a reference answer. Check
  each quote against its paragraph and locate it by source line. Withhold
  the value if a quote is invalid or the response is incomplete.
- Offer one independent retry with numbered paragraphs for extraction
  when the model gives an invalid citation location. Keep both attempt
  diagnostics. Reject conflicting results. Benchmark scoring is unchanged.
- Reuse a selected, already loaded model for extraction without unloading
  it. Reject known remote aliases and changed model revisions.

### Evaluation

- Keep the original prompt as the default. Experimental prompt 2 clarifies
  output conventions. Prompt 3 adds a check on the source and conditions.
  Record a digest of the rendered requests in live reports.
- Keep strict accuracy unchanged and add a separate, field-specific
  score for omitted zero seconds in ISO date-times or optional positive
  signs in integer ranges.
- Measure evidence precision on distinct citations. Report schema problems,
  invalid quote locations, incomplete evidence and server length stops.
- Separate correct absences, unsupported values and failed responses in
  offline HTML. Filter cases with unsupported values across all attempts.
- Show per-attempt citation precision and flag quotes without a reference
  span, including extra context in otherwise correct answers.
- Re-score compatible saved live reports with `compare`. Check the dataset
  and prompts, model IDs, repeat grid, request limits and original decisions.
- Pair runs offline with `diff` to find gains, losses and changed citations
  across prompt versions. Add `--fail-on-regression` to return a failing
  status after saving the reports when any strict pass becomes a failure.
- Reject JSONL predictions with a missing first or intermediate repeat,
  even when every model is missing the same full set of answers.

### Workflow

- Export a blind Markdown worksheet or a fillable offline HTML form.
  Check returned JSON against the same dataset without changing approvals.
  The new industrial draft remains unapproved.
- Prepare a private follow-up form for the original reviewer. Preserve
  their undisputed responses and show only open cases with original numbers.
  Use `--review-parent` to verify the previous file and carried responses.
- Offer optional practice with three independent examples in both languages.
  Practice does not affect the saved responses or progress.
- Offer a manual comma-to-point edit when the task mentions a decimal
  point. Preserve the reviewer's original input until they choose the edit.
- Optionally check the prompt and reserved output against a local chat
  tokenizer before starting inference.
- Resume live runs from per-attempt SQLite checkpoints.
- Reject conflicting JSON, HTML and checkpoint paths before inference,
  including new names that refer to the same file on the destination volume.
- Aggregate token usage with sample counts. Join optional process monitoring
  CSVs to request intervals. See the dedicated local Ollama example.
- Run the local Ollama helper on an approved `--dataset`. Reject drafts
  before server access and keep the bundled date rules out of custom runs.
- Restart CPU sampling after a missing observation and use consistent
  floating-point summation across supported Python versions.
- Reject resource alignment if a sample would count toward two requests
  in one run. Saved responses can still be scored without the CSV.
- Export offline HTML in English or Russian without embedding answers.
  Source archives now include the examples and local measurement tools.

### Compatibility

- Local endpoints no longer receive `OPENAI_API_KEY` by default. Supply
  `--api-key-env` explicitly when a local endpoint requires authentication.
- Dataset and prediction parsing rejects duplicate JSON keys, non-finite
  numbers and malformed text. A failed offline prediction needs an explicit
  `"answer": null`. Leaving out the key fails validation.
- Reports from `score` use a null prompt version because the JSONL does not
  identify the generating prompt. Live version 1 reports without a prompt
  hash remain replayable if they include the original parsed answers.

## 0.1.0

- Initial single-field extraction benchmark, synthetic English and Russian
  cases, scripted predictions, chat-completions runner and process sampler.
