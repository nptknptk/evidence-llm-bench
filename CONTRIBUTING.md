# Contributing

Issues and pull requests are welcome. Explain the problem, include a minimal reproducible example, and run `python -m unittest discover -s tests -v`.

Datasets should be independently reviewed, synthetic or appropriately licensed, with no confidential text, credentials, personal information, or production endpoints. New fixtures should include a clear extraction instruction, canonical expected value, and source-grounded quotes. Include negative examples and explain any ambiguous cases.

Do not publish real model benchmarks without exact model ID, backend/version, dataset hash, configuration, number of cases/repeats, errors, and hardware notes. Mark mocks and scripted predictions explicitly.

Maintainer roadmap:
- improve validation and regression cases;
- add resource sampling and reproducible hardware metadata;
- add an optional self-hosted orchestration example;
- improve report aggregation without sacrificing deterministic scoring.
