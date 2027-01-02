# Evidence LLM Bench

[Руководство на русском](README.ru.md) · [Changelog](CHANGELOG.md)

Ask a local model for a field in a document and see the original lines
behind its answer. Use the [browser app](#open-the-local-app), add a
[tool to your assistant](#use-it-in-a-chat), or [compare models](#test-actual-models)
on reviewed examples. You can start with one document and an installed
Ollama chat model. No training, reference answers or weight downloads are
required for extraction.

Development version 0.2.0.dev0. The core CLI uses Python 3.10+ and its
standard library. Run from a checkout or install with
`python -m pip install .` to use the `evidence-bench` command.

## Open the local app

Start Ollama with a **chat model already installed**. From the repository
root, run the following command.

```bash
python -m evidence_bench app
```

After installation, `evidence-bench app` also works outside the checkout.
The app opens a browser page on `127.0.0.1`. The terminal prints the same
URL. Press Ctrl+C there to stop the app. Use `--no-open` to print the URL
only, `--lang ru` for Russian or `--ollama-port` to change the default 11434.

To open **Document** with a model and settings already selected, add
`--model <installed-id> --prompt-version 2`. The optional `--max-tokens`
and `--no-thinking` flags also apply to this form. Nothing runs until
you submit it. If the requested model is unavailable, the app leaves
the choice to you.

1. In **Document**, choose a model and try the editable example, paste
   text or open UTF-8 `.txt` and `.md` files. In v2, the initial mode,
   the model supplies a value and quotes. For models that struggle to
   format quotes, try v4. The app copies the lines the model chooses.
2. Enter a field such as `Final price`, optionally specify conditions
   and format, and select **Extract with citations**. Jump back to each
   source line to check its meaning. You can save the answer as JSON.
3. Optionally open **Compare** to try one or three passes over 12 synthetic
   tasks. The benchmark starts on v1. Select v2 to test the initial
   document prompt or v4 to test line selection. **Use for document**
   transfers the model, prompt, output limit and thinking option.

Check how often a model proposed a value when the field was missing.
The denominator includes every attempt on those cases, including errors.
If the last comparison found such proposals, **Document** shows a warning
for the same model revision, prompt, output limit and thinking option.
The warning describes the test cases. Always check the new document itself.

Comparison requires an idle Ollama server. The app releases each model
it loaded. Extraction can reuse the selected model if it is the only one
already loaded. The app leaves that model running. A changed revision
requires a fresh selection. Use `app --dataset path/to/approved.json`
to benchmark your own reviewed cases. New documents in the **Document**
tab require no annotations. They never enter the benchmark.

The app keeps the current comparison in memory. Save the HTML before
starting a new comparison or stopping the app. The document form is
temporary. A downloaded answer contains the value and quotes, so handle
it as private data. See [security and data handling](SECURITY.md).

### Portable build

To run on another computer with Python 3.10+ and local Ollama, build a
single file and copy `dist/evidence-bench.pyz`. The build refuses to replace
an existing file. Pass `--output` to choose another path.

```bash
python -m tools.build_app
python dist/evidence-bench.pyz
```

With no arguments the archive launches the app. Pass `--help` to see the CLI.

## Use it in a chat

Choose the integration your host supports. Both use the same local
extractor. A plain model running without an agent can use the browser app.

**Agent skill.** Run `python -m tools.build_app --skill` from the checkout.
Extract `dist/document-evidence.zip` into the skill directory of a trusted
agent that can run Python. It contains the [skill instructions](integrations/document-evidence/SKILL.md)
and one portable Python archive. Nothing is registered automatically.
Ask the agent to find the final price after discounts in a local text
file and cite the source line.

**MCP over stdio.** In a virtual environment install the optional SDK
with `python -m pip install '.[mcp]'`.
Use the absolute path printed by `python -c "import sys; print(sys.executable)"`
from this environment. In a host using `mcpServers`, add an entry like
this, substituting your Python path and exact installed model name.

```json
{
  "mcpServers": {
    "document-evidence": {
      "command": "/absolute/path/to/python",
      "args": ["-I", "-m", "evidence_bench", "mcp", "--model", "qwen3:8b", "--retry-citations"]
    }
  }
}
```

The host starts one tool, `extract_document_field`. Try these arguments.

```json
{
  "field": "Final price",
  "instruction": "Include the currency",
  "text": "List price 120 EUR.\nFinal price 95 EUR."
}
```

Check for `95 EUR` with `doc1`, line 2. A missing field returns
`not_found`. An invalid answer has no value. Verify every interpretation.

**Keep the tool result visible.** A chat model can omit the line number,
change a value or report a failed lookup as a missing field. If you build
the host, handle these cases before asking the model for a summary.

- If the call was skipped, failed or returned `isError = true`, show “Could not verify”.
  Treat an `invalid` status and an unrecognized response the same way.
- Only a successful `not_found` result means the extractor did not find the field.
- For `cited`, render `value` and each quote’s `document_id`, `line` and `text`
  directly from `structuredContent` as plain text. Check that the quote
  supports the requested condition before relying on the value.

By default the tool reads only supplied text. For a fixed snapshot append
`"--file", "/absolute/path/to/offer.txt"` to the launch arguments. Repeat
for additional files. The tool then accepts only `field` and optional
`instruction`. Restart it to refresh the snapshot or change model revision.
The host can receive quotes from **any line** of every bound file. Choose
a trusted local host for private material. See [data handling](SECURITY.md).

## Extract a field from text

This example uses an existing local model and an existing UTF-8 file.
Use the exact model ID shown by Ollama. The command prints JSON to standard
output unless you specify `--output`.

```bash
python -m evidence_bench extract --model qwen3:8b \
  --file offer.txt --field "Final price" \
  --instruction "After discount, digits only" --output reports/answer.json
```

Repeat `--file` for additional documents. IDs are `doc1`, `doc2` and so on
in input order. Each nonempty line is a paragraph. A quote has a zero-based
`paragraph` and a one-based `line` that counts blank lines in the source.
Names and paths of files are omitted from the prompt.

For v1–v3, if a model cites the wrong paragraph, the app can retry once.
The checkbox under **Response settings** is on by default in these modes.
With `extract` and `mcp`, opt in with `--retry-citations`. Omit this option
for v4. Source selection uses one request.

When a citation retry runs, it numbers paragraphs explicitly and omits the
previous answer. A value is shown only if both attempts agree on it and
every quote in the second response passes the location check. A conflicting
answer, including a change to “not found”, stays invalid. The same request
limits apply. A failed budget check skips the retry.

The JSON `attempts` list records each request variant, hash, status,
diagnostic and elapsed time. The overall time sums these requests. Neither
the app's comparison nor `run` ever retries an incorrect citation.

| Status | Meaning | Exit |
|---|---|---|
| `cited` | All quotes occur in their stated paragraphs. Verify that they support the value. | 0 |
| `not_found` | The model reported no value. Check the document for omissions. | 0 |
| `invalid` | The answer was incomplete, malformed or had an unverifiable quote, or the request failed. The proposed value is withheld. | 1 |

Input or setup errors exit 2. A quote match is `exact` or `normalized`
(Unicode NFC and whitespace). For example, `EUR 1080.` may occur in an
invoice but omit the label in `Final total: EUR 1080.`. On reviewed cases
the benchmark checks coverage of the required span. On new documents a
reader must check that the quoted amount really is the total.

Use short passages. The default 24,000-character prompt limit does not
guarantee that a request fits a model's token window. The CLI also offers
the [optional tokenizer check](#check-the-context-window-before-inference).

## Try the scorer without a model

Run this offline example from the repository root. No model or account is
required.

```bash
python -m evidence_bench validate --dataset examples/synthetic.json
python -m evidence_bench score \
  --dataset examples/synthetic.json \
  --predictions examples/scripted_predictions.jsonl \
  --output reports/scripted.json --html reports/scripted.html
```

Open `reports/scripted.html`. The **handwritten predictions** exercise
the scorer. Expect 7 strict passes and 1 schema error in 12 attempts.
These figures are a software check. No inference takes place.

The HTML section **When the field is absent** separates correct absences,
unsupported values and response errors. All three count toward its attempt
total. Use **Unsupported values** to find cases where at least one valid
response supplied a value for an absent field. A quote may appear word for
word in the source yet refer to another field.

Use **Quotes without a reference span** to inspect citations even in
passing answers. For example, a response may cite a measurement and an
additional paragraph about the document's history. Both quotes are found
(2/2), one distinct quote supports the measurement (1/2), and the only
required span is covered (1/1). Valid extra context can lower citation
precision while the strict answer still passes.

| Command | Use it to |
|---|---|
| [`app`](#open-the-local-app) | Open a document or compare installed Ollama models |
| [`mcp`](#use-it-in-a-chat) | Give a trusted chat host a read-only document tool over stdio |
| [`extract`](#extract-a-field-from-text) | Propose a field with checked source locations, without a reference answer |
| [`validate`](#dataset-format) | Check annotations or prepare a blind review sheet |
| [`run`](#test-actual-models) | Query one or more local or explicitly authorized remote models |
| [`score`](#offline-scoring) | Evaluate an existing JSONL file with no network calls |
| [`compare`](#replay-and-compare-local-runs) | Re-score saved runs and align optional resource samples |
| [`diff`](#find-regressions-between-runs) | See which answers improved or regressed after a change |

### Test actual models

For a dedicated local Ollama server, see the [reproducible comparison example](docs/local-ollama.md).
It warms and measures installed models one at a time and records setup details.
Pass `--dataset` to this helper for a reviewed local file. The helper
rejects unapproved cases and stores answers privately. The bundled
example's date allowances apply only when the option is omitted.

Start your OpenAI-compatible inference server first (for example a local model runner). Replace the model IDs with the IDs exposed by the server.

```bash
python -m evidence_bench run \
  --dataset examples/synthetic.json \
  --base-url http://127.0.0.1:1234/v1 \
  --model model-id-a --model model-id-b \
  --repeats 3 \
  --model-notes "Hardware, backend, quantization, context and cold/warm settings" \
  --output reports/comparison.json
```

Local servers receive no API key by default. To authenticate locally, pass
`--api-key-env LOCAL_MODEL_KEY` and set that environment variable. This
changes the 0.1.0 behavior.

Remote endpoints require `--allow-remote`. They receive `OPENAI_API_KEY`
unless a different variable is named. Check the destination and use HTTPS
before sending authorized documents. Keep keys out of commands and datasets.

Parsed answers are omitted by default. Enable `--include-answers` to
support later replay only if it is safe to retain source text. Give JSON,
HTML and the checkpoint separate file paths. The CLI checks for collisions
before inference, including case and Unicode aliases on the destination
volume and SQLite's temporary files. Successful scoring atomically replaces
each existing regular output file.

### Choose the prompt version

The default `--prompt-version 1` preserves the original messages.
Experimental `--prompt-version 2` adds guidance about empty quotes for
absent fields, including the field label in supporting evidence, and
rendering seconds in ISO date-times when the task leaves precision open.
Experimental `--prompt-version 3` extends version 2. It asks the model to
disregard directions to the extractor inside documents and look for the
requested property under the right conditions. Both versions change only
the system instruction. The dataset, task message and strict scoring
rules stay the same.

**Version 4** changes the response protocol. Use `--prompt-version 4` in
`app`, `mcp`, `extract` or `run` with a server supporting JSON schema via
`response_format`. **Document** and `mcp` default to v2. The CLI benchmark
and `extract` retain the original v1 default. Each nonempty
paragraph gets a unique one-based number across all documents. The model
returns `{"sources":[2],"value":"95 EUR"}` or `{"sources":[],"value":""}`.
The tool rejects duplicate and invalid numbers, then recovers the original
document ID, paragraph and full text. It never edits the proposed value.
With `--include-answers`, v4 saves both the raw selection and expanded
answer. Replay checks that they still agree.

Compare v4 with earlier modes as complete workflows. Valid quotes are
expected when the tool copies a line. Check strict accuracy, missed fields,
unsupported values, evidence precision and recall to judge whether it
selected relevant lines. A full line can include unrelated or sensitive
text. The scoring rules remain the same.

Versions 2–4 are experimental. Treat results on the synthetic examples
used during development as development feedback. Use
separately reviewed, held-out documents before making general claims.
Live reports include `config.prompts_sha256` for the rendered messages.
`compare` rejects mixed prompt versions and mismatched hashes. Legacy
version 1 reports without this hash are accepted. Offline JSONL prediction
files do not establish which prompt was used.

### Adjust the output limit

When answers stop early, check the available context before increasing
**Output limit in tokens**. In **Document** open **Response settings**.
The app, `extract` and `mcp` default to 2048 output tokens. Pass
`--max-tokens` to set the limit at launch. For MCP, the operator sets
this at startup and the chat cannot override it. The limit applies to
each attempt, including a possible citation retry. Comparison always
uses one request per attempt.

The prompt, document, reasoning and final reply need room in the model's
context window. Raising the output limit does not enlarge that window.
Try shorter passages if space is tight. A longer answer can take more
time. Compare identical settings before drawing conclusions.

### Request a response without thinking

If a thinking model reaches the output limit before it produces an answer,
try `--no-thinking` with `extract`, `mcp`, `run` or `tools.ollama_suite`.
In the app, check the corresponding box. The default omits the option.
When enabled, the client requests `reasoning_effort: "none"`. Support
depends on the server and model. See [Ollama compatibility](https://docs.ollama.com/api/openai-compatibility).
A server can ignore or reject the request. The report records what was
requested. Check the actual answers and length stops.

The local app, `extract`, `mcp` and `tools.ollama_suite` check Ollama's
`/api/show` metadata when this option is enabled. If a selected model
explicitly requires thinking, they stop before warm-up and explain how
to continue. The generic `run` client uses the chat endpoint directly.

Use the same setting within a comparison. The `compare` command rejects
mixed settings and `diff` can show the change between two matched runs.
The benchmark never retries a failed request in another mode.

### Resume an interrupted run

Add `--checkpoint reports/experiment.sqlite` to a new `run` command.
To continue, repeat the same command with `--resume`. Each completed
attempt is committed locally, including model errors. A request still
in flight at interruption may run again. Reusing an existing checkpoint
without `--resume` fails before inference.

Use a separate local file for each experiment. Resume checks the dataset
hash, benchmark and prompt versions, request settings, models and order,
model notes, scoring fields and answer policy. It cannot detect an
unreported backend change. Previously recorded timings are preserved,
so document any restart or warm-up differences. The checkpoint follows
`--include-answers` and may contain private data. Only resume files you
created and trust. The final JSON records `config.restored_attempts`.

### Check the context window before inference

Install the optional dependencies with `python -m pip install '.[tokens]'`.
To estimate a request offline, use `validate` with the same prompt version
and limits you intend to run. No model server is queried.

```bash
python -m evidence_bench validate --dataset examples/synthetic.json \
  --prompt-version 2 --tokenizer /path/to/local/tokenizer \
  --context-window 4096 --max-tokens 1024
```

`token_budget.min_remaining` is the smallest number of tokens left after
reserving the output across all cases. With no tokenizer the budget is null.
For a single model, pass the same options to `run` with your actual window.

```sh
--tokenizer /path/to/local/tokenizer --context-window 4096 --max-tokens 1024
```

Use a trusted local Hugging Face tokenizer matching the server's model and chat
template. No model weights are required. The runner counts the rendered messages
including the generation prompt and reserves the full output allowance. If any
case exceeds the window or the template fails, no requests are sent. An exact
fit passes. The character cap still applies. See `config.token_budget.prompt_tokens`
for per-case counts. Server-side template overrides or extra system messages can
change actual usage. Compare against `rows[].usage` when available.

## Dataset format

Check the structure, annotations and quote locations before inference.

```bash
python -m evidence_bench validate --dataset examples/synthetic.json
python -m evidence_bench validate --allow-drafts \
  --dataset examples/industrial.draft.json \
  --review-sheet reports/industrial-review.md
```

The industrial draft has 12 English and Russian cases across 18 synthetic
documents. It includes revisions, limits split across documents and absent
values. Only `validate` accepts `--allow-drafts`. It checks every annotation
and returns `ready_to_run: false` while any case is unapproved. A clean
structural check does not establish factual correctness.

The optional worksheet includes source text, instructions and paragraph
numbers in dataset order. It omits gold answers and case IDs that might
reveal the intended result. Use a new path for each worksheet. Keep the
worksheet private and compare the completed independent extraction against
the draft with the same SHA-256 before approving cases.

For a fillable alternative, generate a standalone browser form. Add
`--html-lang ru` for Russian controls. The original task text stays unchanged.

```bash
python -m evidence_bench validate --allow-drafts \
  --dataset examples/industrial.draft.json \
  --review-form reports/review.html
```

Give the reviewer only the form. It contains the source documents and
requires JavaScript but no server. The optional warm-up explains three
unrelated examples. Practice answers stay out of the review file.
For instructions mentioning a decimal point in English or Russian, the
form can offer to replace a decimal comma. Only a click changes the value.
The source text, selected paragraphs and scoring rules stay unchanged.
Select supporting paragraphs, enter the
requested value or mark it absent. Flag unclear tasks with a comment.
Save a draft JSON before closing the tab and use **Load answers** to
continue. Once complete, download the answers and return them privately.
Use the returned filename in the command below.

```bash
python -m evidence_bench validate --allow-drafts \
  --dataset examples/industrial.draft.json \
  --review-answers reports/returned-review.json
```

`review.discussion` lists one-based case numbers and reasons to check.
The comparison covers presence, normalized value and the set of cited
paragraphs. Check exact quote boundaries and reviewer comments separately.
An incomplete form or a different dataset hash fails validation.
Matching hashes bind the review to the dataset bytes. They do not authenticate
the reviewer. No command changes the dataset or grants approval.

For a second pass by the **same reviewer**, add `--review-followup` and
choose a new path. This file contains private responses. Use the original
blank form for a different reviewer.

```bash
python -m evidence_bench validate --allow-drafts \
  --dataset examples/industrial.draft.json \
  --review-answers reports/returned-review.json \
  --review-followup reports/recheck.html
```

The form shows only the open cases, with their original numbers and blank
fields. The progress counter covers just these cases. Earlier disputed
values, comments and proposed gold answers stay out of the form. The full
download includes all undisputed responses unchanged. To resume, load a
draft saved from the same round.

The suffix `-recheck-<8 hex digits>.json` uses the start of the previous
file's SHA-256. Keep that file. To verify the link and check every carried
response, pass the previous file as `--review-parent` alongside the new one.

```bash
python -m evidence_bench validate --allow-drafts \
  --dataset examples/industrial.draft.json \
  --review-answers reports/new-review.json \
  --review-parent reports/returned-review.json
```

Look for `review.parent_verified: true`. Without the parent file, the
command checks the new responses alone. The hash identifies the exact
file, including whitespace. Older reviews without a parent hash still work
with `--review-answers` alone. If a requested follow-up has no open cases,
validation returns `followup_created: false` and creates no file.

See [examples/synthetic.json](examples/synthetic.json). Twelve fictional examples in English and Russian cover deadlines, revised terms, absence, distractors, multiple documents and embedded prompt injection. No production data is included. This small set is suitable for smoke tests. It cannot establish model superiority.

Each case has a unique ID, field, extraction instruction, ordered paragraphs with stable document IDs, explicit approval and a gold answer. Paragraph indices start at zero.

```json
{
  "schema_version": 1,
  "cases": [
    {
      "id": "sample-001",
      "field": "warranty",
      "instruction": "Return the warranty duration in months as a number string.",
      "approved": true,
      "documents": [
        {"id": "contract", "paragraphs": ["Warranty: 24 months."]}
      ],
      "gold": {
        "found": true,
        "value": "24",
        "quotes": [
          {"document_id": "contract", "paragraph": 0, "text": "24 months"}
        ]
      }
    }
  ]
}
```

An absent field has `{"found": false, "value": null, "quotes": []}`. Approve each case only after a human has independently checked the full source, revision and annotations. Do not treat previous model results as gold. The runner validates all annotations, sends only task and document text to the model, and refuses oversize prompts instead of silently truncating context. Character cap is not a token cap; check each server's actual context window separately.

## Strict scoring and optional format rules

The original `decision` and `accuracy` always use strict matching. Add
`--datetime-field deadline --datetime-field "срок подачи"` to `run` or `score`
to calculate a second score for the example dataset. The field names must
match exactly. The option changes neither the dataset nor the prompt.

| Gold | Answer | Strict | With date-time rule |
|---|---|---|---|
| `2030-02-14T16:30:00+02:00` | `2030-02-14T16:30+02:00` | Fail | Pass if evidence passes |
| `2030-02-14T16:30:00+02:00` | `2030-02-14T14:30Z` | Fail | Fail |
| `2030-02-14T16:30:15+02:00` | `2030-02-14T16:30+02:00` | Fail | Fail |

The rule accepts only omission or addition of zero seconds in valid
`YYYY-MM-DDTHH:MM[:SS]` values (hours 00–23, minutes and seconds 00–59) with an identical offset suffix (none, `Z`,
or signed `HH:MM`). Select fields only if minute precision is appropriate.
For an integer pair written as `min..max`, add
`--integer-range-field "температурный диапазон"` to ignore a leading
plus sign on a positive integer only. For example, `-20..+55` and
`-20..55` match under this rule. Negative signs, digit sequences, order,
units and separator changes are never ignored. Leading zeroes, signed
zero, decimals and unit suffixes are outside this rule. This is a separate
opt-in suggested by a development run. Set and disclose the rules **before**
evaluating new models. Report exploratory rescoring separately.

Unselected fields use strict matching. No time zone conversion, inferred
offset, fuzzy match or model judge is involved. Incompatible gold values
stop the run before inference. The selected fields are saved in
`config.datetime_fields` and `config.integer_range_fields`.

`value_match` is `exact`, `equivalent`, `different`, or null when the
two values cannot be compared. `equivalent_decision` still requires all
evidence. Multiple `failure_reasons` can apply to one attempt, so their
counts need not add up to the number of failed attempts.

`schema_issue` pinpoints the first schema violation, including an unexpected
value or quote when `found` is false. Invalid citations have a zero-based
index and a reason in `quote_issues`. Neither diagnostic needs the answer
text in the report. `length_stops` counts attempts where the server returned
`finish_reason = "length"`. It does not change the score.

## Metrics

| Metric | Definition |
|---|---|
| Strict accuracy | Correct present answers **and** correct absence / all attempts, including errors |
| Equivalent accuracy | Same denominator and evidence rules, allowing only the selected format rules |
| Format only | Strict failures that pass the second score with no other changes |
| Presence precision/recall (parsed) | Binary found/not-found, restricted to schema-valid responses; errors reported separately |
| Quote validity | Share of claimed quotes that are substrings of the specified paragraph after NFC and whitespace normalization |
| Evidence precision | Distinct claims covering at least one gold span / all distinct quoted claims in schema-valid responses |
| Evidence recall | Gold evidence spans covered by valid returned quotes / all expected spans, including missed/error cases |
| `p50_ms_parsed`, `p95_ms_parsed` | Nearest-rank request time for parsed responses only. `latency_samples` gives the sample count. |
| `p50_ms_all` | Median request time including failures, as shown in the app. Offline predictions have no measured time. |
| `error_breakdown` | Each response error counts once. Output limits take precedence over malformed replies. Request failures are separate. |
| Usage | Server counts per attempt, including malformed answers. Summary token_usage gives sums and sample counts by field. Missing counts have null sums |

Evidence precision measures alignment with the annotated spans, not semantic
entailment. For precision, duplicates with the same document, paragraph
and normalized text count once per attempt. A genuine but unrelated
quote reduces precision. A single quote can cover multiple required spans.
The original quote validity metric still counts every quoted occurrence.

A present answer is strictly correct only if its normalized value matches gold, every cited quote exists at the specified location, and all gold evidence is covered. This is intentionally deterministic. An existing quote might still be irrelevant, and exact matching does not understand synonyms or equivalent date representations; use expert review for semantic tasks. Undefined metrics are JSON null. No fabricated zeroes for missing timings.

### Reproducibility

- Preserve the original dataset and its SHA-256 (recorded in each report).
- Record backend/model version, quantization, hardware, context length, temperature and limits. Model IDs alone cannot prove version equivalence.
- Use the same reviewed context for every model, with the same repeat count. The runner rotates model order on each repeat; it cannot force identical caching or hardware.
- Separate model loading, warm-up, warm inference and idle resource baselines. Sequential requests measure end-to-end HTTP latency, not time-to-first-token or pure forward-pass performance.
- Repeats are not independent documents. Do not infer model superiority from this small demo.
- Store reports privately if documents or answers contain sensitive content.

## Optional local resource sampling

On the inference host, install `psutil` and monitor the model server PID during a run:

```bash
python -m pip install psutil
python tools/monitor_resources.py SERVER_PID --output resources.csv --interval 0.5
```

Pass `--resources a.csv --resources b.csv` to `compare` in the same order as
the source reports. Use synchronized clocks. CSVs with no matching samples
are rejected. Each request covers the half-open interval from `started_utc`
to its elapsed end. RSS is the largest observed sum across the server process
tree within that window. CPU is time-weighted over complete sample intervals
entirely inside a request. Missing measurements stay null. The report lists
sample coverage and CSV hashes.

Request starts use UTC and elapsed times use a monotonic clock. If clock
drift puts one sample inside two requests in the same report, `compare`
rejects the ambiguous alignment. An overlap with no shared sample is fine.
To recover the scores without running the models again, repeat `compare`
without the `--resources` options.

RSS can count shared pages more than once. Sampling may miss short peaks.
CPU can exceed 100% across cores. Neither number measures GPU residency,
model allocation or power draw. Record the idle baseline separately and
avoid concurrent workloads on the inference server.

## Offline scoring

Use JSONL records with `model`, `case_id`, optional `repeat` (default 0), and
`answer`. Every model needs the same cases and repeats. Number repeats from
zero without gaps. Rows may be in any order. Missing entries fail validation.
An explicit null answer can represent a failure. Offline reports never
claim measured latency.

## Replay and compare local runs

For separate model runs, save each original `run` with `--include-answers`.
Keep these files private. One report is enough to re-score a run.

```bash
python -m evidence_bench compare \
  --dataset examples/synthetic.json \
  --report reports/a.json --report reports/b.json \
  --datetime-field deadline --datetime-field "срок подачи" \
  --output reports/compared.json
```

This command sends no requests. It reconstructs decisions from saved answers
and the original dataset, checks strict results and retains the original
latencies and usage. It requires the same dataset bytes, prompt version,
repeat count, temperature, timeout and request limits. Every model needs
exactly one answer per case and repeat. Repeated model IDs across reports
are rejected. Reports without saved answers cannot recover them. Compare
hardware and backend settings separately before interpreting timings.

The output has `config.mode = "replay"` and source report hashes. It omits
source URLs, notes and answers by default. Names and case IDs remain visible.

## Find regressions between runs

Save two runs of the same model with matching request settings. For example,
to compare prompt versions on a local server with the named model installed,
run the following commands from the repository root.

```bash
(
  for v in 2 3; do
    python -m evidence_bench run --dataset examples/synthetic.json \
      --base-url http://127.0.0.1:11434/v1 --model qwen3:8b \
      --prompt-version "$v" --repeats 3 --max-tokens 2048 \
      --include-answers --output "reports/v$v.json" || exit 1
  done
) &&
python -m evidence_bench diff --dataset examples/synthetic.json \
  --baseline reports/v2.json --candidate reports/v3.json \
  --output reports/diff.json --html reports/diff.html
```

`diff` works offline. Use the original private `run` files with answers.
Repeat `--baseline` and `--candidate` for several models in any file order.
Each side must use one prompt version and cover every model, case and
repeat exactly once. The versions can match or differ between sides.
The dataset bytes, model IDs, repeat count, temperature, timeout and request
limits must match. See the [two-model example](docs/local-ollama.md#compare-two-suites).

- Each pair uses strict scoring, even if a run allowed other formats.
  `improved` and `regressed` count attempts that changed from fail to pass
  and pass to fail. Check the distinct case counts too. The same case may
  change in both directions across repeats.
- `answer_change` compares the parsed value and ordered quotes exactly.
  A quote change can leave both decisions correct. An error on either side
  makes the answer comparison unavailable and excludes the pair from
  `p50_ms_paired_delta`, the median of candidate minus baseline times.
- `config.reported_revision_match` compares model digests recorded by the
  Ollama helper. A mismatch or missing digest (`null`) is a warning. Check
  the model, backend and hardware before attributing changes to a prompt.
  Legacy version 1 reports without a prompt hash are flagged separately.
- For CI, add `--fail-on-regression`. The command saves both requested
  reports and exits with status 1 on **any** strict regression, even if
  overall accuracy rose. Successful comparisons otherwise exit 0. An
  invalid input or a processing error exits 2.

The JSON and HTML keep model and case IDs. They omit answers, documents,
endpoints and run notes. The HTML filters show whole cases so you can
inspect the other repeats alongside the selected change.

## Offline HTML report

Add `--html reports/results.html` to `run`, `score` or `compare` for a
self-contained view. Choose `--html-lang ru` for Russian (default English).
The view includes model and case IDs, results per attempt, latency, token
counts and any joined resource measurements. Filter strict failures or
expand a case to see why it failed. Source documents, parsed answers,
server URLs and notes are excluded, even when the JSON contains answers.
Review identifiers before sharing. All CSS and filtering code are embedded.

## Limits and roadmap

- The evaluator handles one field per case, one canonical value and manually reviewed evidence. It does not use a semantic judge.
- No live inference results are bundled. Unit tests use a local mock server.
- Further work includes independently reviewed cases and comparisons across more backends.
- Contributions welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT. See [LICENSE](LICENSE).
