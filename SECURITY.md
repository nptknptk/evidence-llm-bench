# Security

This benchmark sends source text to the configured endpoint. Use trusted providers and documents you are authorized to process. Non-loopback endpoints require explicit opt-in. Credentials should be provided by environment variables, never included in examples or committed reports.

Local servers do not receive the default cloud key. Supply a dedicated key
through `--api-key-env` if required. The core runner refuses redirects and
bypasses proxies for loopback connections. Verify the backend and any
downstream routing separately.

Keep review sheets, SQLite checkpoints, original reports and setup records
private. `--include-answers` can retain source text. The optional local
Ollama helper saves answers for every dataset, including custom ones. Reports
without answers can still contain names, identifiers and usage metadata.
The HTML view includes model and case IDs. Inspect artifacts before sharing.

Use trusted local tokenizer directories and checkpoint files. Treat the
benchmark dataset and model outputs as untrusted text, never as commands.
Use a dedicated local server for scripts that warm or unload models.

Please report security problems privately using GitHub's private vulnerability reporting if enabled. If unavailable, open a minimal issue requesting a private channel without disclosing sensitive details.
