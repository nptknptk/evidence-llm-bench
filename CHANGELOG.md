# Changelog

## Unreleased · 0.2.0.dev0

### Evaluation

- Preserve the original prompt by default. Select experimental prompt 2
  explicitly. Record a digest of the rendered requests in live reports.
- Keep strict accuracy unchanged and add a separate, field-specific
  score for omitted zero seconds in ISO date-times or optional positive
  signs in integer ranges.
- Measure evidence precision on distinct citations. Report schema problems,
  invalid quote locations, incomplete evidence and server length stops.
- Re-score compatible saved live reports with `compare`. Check the dataset
  and prompts, model IDs, repeat grid, request limits and original decisions.

### Workflow

- Export a blind Markdown worksheet or a fillable offline HTML form.
  Check returned JSON against the same dataset without changing approvals.
  The new industrial draft remains unapproved.
- Prepare a private follow-up form for the original reviewer. Preserve
  their undisputed responses and show only open cases with original numbers.
  Use `--review-parent` to verify the previous file and carried responses.
- Offer optional practice with three independent examples in both languages.
  Practice does not affect the saved responses or progress.
- Optionally check the prompt and reserved output against a local chat
  tokenizer before starting inference.
- Resume live runs from per-attempt SQLite checkpoints.
- Reject conflicting JSON, HTML and checkpoint paths before inference,
  including new names that refer to the same file on the destination volume.
- Aggregate token usage with sample counts. Join optional process monitoring
  CSVs to request intervals. See the dedicated local Ollama example.
- Restart CPU sampling after a missing observation and use consistent
  floating-point summation across supported Python versions.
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
