# Changelog

## 0.1.0 (2026-12-02)

First release.

- An append-only, hash-chained incident log. `log`, `import`, `update`, `note`, `report`, `action`, `action-done`, `root-cause`, `close` and `reopen` each append an event; incidents are rebuilt from the log on every read. `verify` recomputes the chain.
- Triage from a YAML rules file: Article 3(49) harms and other flags set by a person, severity levels S1 to S3, and five built-in reporting clocks (EU AI Act Article 73(2), 73(3), 73(4), a deployer's duty to inform the provider under Article 26(5), and GDPR Article 33). Clocks are `running`, `due-soon`, `overdue`, `met`, `late` or `superseded`, measured at `--as-of` or now.
- `close` is refused while a root cause, a corrective action, a binding report or the complete report under Article 73(5) is outstanding.
- `list`, `show` and `clocks` (with `--fail-on-overdue`), a single-file HTML board with JSON export, and Markdown drafts of the serious-incident report and an ISO/IEC 42001 clause 10.2 nonconformity record.
- Six synthetic incidents at a made-up insurer.
