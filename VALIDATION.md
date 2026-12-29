# Local validation

The Linux container passed the following checks using the source tree with `PYTHONPATH=src`.

| Check | Python 3.11.2 | Python 3.12.16 |
| --- | --- | --- |
| Compile source and tests with compileall | Passed | Passed |
| unittest discovery | 53 passed | 53 passed |
| Validate config.example.json | 1 valid task | 1 valid task |
| Audit repository | 0 findings | 0 findings |

The host compatibility checks cover native runner arguments, optional effort, private HTTP endpoint validation, JSON and SSE replies, and preservation of writer locks during archive pruning. Tests use synthetic runner processes, temporary SQLite databases, a local HTTP server and a synthetic upload command.

Hosted CI and live worker integrations remain untested in this checkout.
