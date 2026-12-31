# Compare installed Ollama models

This optional example runs only the twelve bundled synthetic cases. It uses
a dedicated local Ollama server on `127.0.0.1` and records **the parsed answers**
in a private run directory. Run it from a source checkout or unpacked source
distribution. It does not install models, start a server or contact a remote API.

## Before measuring

Use an idle server for this example. Other clients can change the active
model, cache and timings. The helper checks the active model at the start
and end of each run, but it cannot detect every concurrent request.
It will unload the model it warmed when the measured block is done.
Do not use it on a shared server.

Choose exact model IDs already listed by your instance. Check readiness
without loading a model or writing an experiment directory.

```bash
python -m tools.ollama_suite --check --model qwen3:8b --model qwen3:14b
```

If a model is already active, wait for the dedicated server to become idle.
If the check reports an uninstalled ID, use an ID available locally.
Use `--port` for a non-default loopback port.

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
   combined report. Both scores use the same evidence requirements. The
   second score permits omitted zero seconds in the two deadline fields.

## Inspect the files

| Output | Contents |
|---|---|
| `comparison.html` | Offline case view, metrics and failure filters |
| `comparison.json` | Replayed rows without answers, input hashes and counts |
| `setup-N.json` | Private model and hardware record, warm-up metrics and timestamps |
| `run-N.json` | Original private report with answers and setup notes |
| `run-N.sqlite` | Local progress including synthetic answers |
| `run-N.csv` | Optional process measurements, including warm-up |

If a run failed, inspect the output directory before starting another.
Use the core `run` command with `--checkpoint` and `--resume` when you need
manual control of a resumable experiment. The helper requires a fresh
directory to avoid mixing hardware and sample logs across sessions.

The comparison is descriptive. Three repeats of the same dozen cases
are still twelve distinct tasks. Neither high quote validity nor perfect
scores on this small set establish performance on production documents.
A quote can exist at its cited location yet omit the part that identifies
the field. Inspect evidence recall and schema errors alongside accuracy.
