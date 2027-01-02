# Compare installed Ollama models

This optional helper runs the twelve bundled synthetic cases by default.
Use `--dataset` for another approved local file. Run the helper from a
source checkout or unpacked source distribution. It connects to a dedicated
Ollama server on `127.0.0.1` and records **the parsed answers and quotations**
in a private run directory. It does not install models or start a server.

## Before measuring

Use an idle server for this example. Other clients can change the active
model, cache and timings. The helper checks the active model at the start
and end of each run, but it cannot detect every concurrent request.
It will unload the model it warmed when the measured block is done.
Do not use it on a shared server.

Choose exact model IDs already listed by your instance. Use models that
run entirely on this machine. The helper rejects inventory entries with
`remote_host` or `remote_model`. Check the server configuration before
using sensitive documents, since a local address alone cannot establish
where inference takes place. Check readiness without loading a model or
writing an experiment directory.

```bash
python -m tools.ollama_suite --check --model qwen3:8b --model qwen3:14b
```

If a model is already active, wait for the dedicated server to become idle.
If the check reports an uninstalled ID, use an ID available locally.
Use `--port` for a non-default loopback port.

### Use your own dataset

Finish [human review](../CONTRIBUTING.md#dataset-changes) first. Preserve
the reviewed draft and keep the approved version in a separate private
file. Only the approved dataset belongs in `--dataset`. A returned review
JSON is a worksheet and cannot be used in its place.

```bash
python -m tools.ollama_suite --check --dataset reports/approved.json --prompt-version 2 \
  --model qwen3:14b --model qwen3:8b
```

Check the reported SHA-256 against the approved file. The readiness check
also renders the prompts and checks the character limit (24,000 by default,
adjustable with `--max-chars`). It prints the
prompt version, prompt hash and case count. For the actual measurement,
pass the same `--dataset reports/approved.json`, prompt version and model IDs.
Every case must have `approved: true`, including during `--check`. The
helper validates the dataset before contacting Ollama. Do not edit the
file during the run.

## Run

Replace the hardware description with the actual machine. Use a new directory
for each independent experiment. The helper never overwrites an existing run.

```bash
python -m tools.ollama_suite \
  --model qwen3:8b --model qwen3:14b \
  --hardware "Apple M5 Pro, 24 GiB, macOS 26.7.1" \
  --prompt-version 1 --max-tokens 2048 --repeats 3 \
  --output-dir reports/pair-v1
```

Add `--html-lang ru` for Russian. To capture process-tree measurements,
install `python -m pip install '.[monitor]'` and pass `--server-pid` with
the PID of the server handling this port. Verify the process and port
yourself. Matching the process name alone cannot establish that association.

Use `--prompt-version 4` to evaluate the line selection tool. A model
returns numbered references. The client copies those lines from the source
and checks the value and evidence against the same annotations. Compare
the resulting workflow with direct replies using `diff`. If a model spends
its output allowance on reasoning, run a separate experiment with
`--no-thinking`. This asks a compatible server for `reasoning_effort=none`.
Check the number of length stops and the actual answers before drawing
conclusions.

1. For each model in argument order, check the idle state. If sampling,
   collect approximately five seconds of idle observations first.
2. Warm the model with a separate request capped at 16 output tokens. The
   warm-up is excluded from all scores and request latency statistics.
3. Record the active model digest, quantization, reported context and
   backend. Wait five seconds before the measured requests.
4. Send all repeats for this model sequentially at temperature zero,
   retaining each attempt in a private checkpoint. A 2048 token allowance
   applies to the response. Ensure the actual server context also has room
   for the prompt. No model-specific tokenizer is assumed here.
5. Check the setup again and unload the warmed model. Run the next model
   separately to avoid per-question load costs. The order can still affect
   temperature and caches. Reverse it in a separate experiment when comparing
   performance.
6. Re-score the saved responses, optionally align samples and write the
   combined report. Both scores use the same evidence requirements. Only
   the default example enables omitted zero seconds in its two deadline
   fields. With an explicit `--dataset` both scores are strict. To explore
   other format rules, re-score the saved responses with `compare` and
   keep the output separate from the original measurement.

## Inspect the files

| Output | Contents |
|---|---|
| `comparison.html` | Offline case view, metrics and failure filters |
| `comparison.json` | Replayed rows without answers, input hashes and counts |
| `setup-N.json` | Private model and hardware record, warm-up metrics and timestamps |
| `run-N.json` | Original private report with answers and setup notes |
| `run-N.sqlite` | Local progress including answers and quotations |
| `run-N.csv` | Optional process measurements, including warm-up |

If a run failed, inspect the output directory before starting another.
Use the core `run` command with `--checkpoint` and `--resume` when you need
manual control of a resumable experiment. The helper requires a fresh
directory to avoid mixing hardware and sample logs across sessions.

## Compare two suites

Repeat the example above with `--prompt-version 3` and a new output
directory, `reports/pair-v3`. Keep the model IDs and limits fixed. Use
the private run files from both directories for an offline comparison.

```bash
python -m evidence_bench diff --dataset examples/synthetic.json \
  --baseline reports/pair-v1/run-1.json --baseline reports/pair-v1/run-2.json \
  --candidate reports/pair-v3/run-1.json --candidate reports/pair-v3/run-2.json \
  --output reports/changes.json --html reports/changes.html
```

For a custom dataset, pass the same approved file to both suites and
to `diff`. The command pairs attempts by model ID, case ID and repeat.
Inspect `config.reported_revision_match` and the private setup files if
the model behind a tag might have changed. Check regressions even when
total accuracy is unchanged. See [the field guide](../README.md#find-regressions-between-runs).

The comparison is descriptive. Three repeats of the same dozen example
cases are still twelve distinct tasks. Neither high quote validity nor
perfect scores on this small set establish performance on production documents.
A quote can exist at its cited location yet omit the part that identifies
the field. Inspect evidence recall and schema errors alongside accuracy.
