# Architecture and diagnostic boundaries

## Data flow

`cli.py` selects demo/offline/live mode. `core.py` reads bounded input and emits fixed finding dictionaries. `network.py` runs each probe in a killable subprocess. `report.py` writes HTML and JSON locally; there is no server or upload path.

The report schema is versioned (`schema_version: 1`). Each finding contains `code`, `status`, `title`, `evidence`, and `next_step`. Codes are intended for bug reports; text is currently Chinese.

## Why no automatic repair?

Connection failures are ambiguous. A closed loopback port proves that a connection attempt failed at that moment, not that Codex actually uses that proxy. An HTTP 403 could come from the service or an intermediary. We provide evidence and manual next steps without editing configuration.

## Collection contract

- Config: max 1 MiB, TOML parse only, no raw values/errors exported.
- Log: explicitly selected file, last 256 KiB, fixed regex categories/counts only; not a temporal correlation or deduplicated error count.
- Installation: PATH directory search; npm's cmd/ps1 siblings count as one directory. No recursive disk scan or arbitrary executable launch by default.
- Proxy: environment variables only; no Windows registry/PAC/TUN detection. Remote hostnames and credentials omitted from output. Authenticated proxies skipped.
- HTTPS: HEAD with no credentials, no redirects/body reads. Explicit HTTP CONNECT route and explicit direct route. Each subprocess receives its endpoint through stdin, not command-line arguments.
- Timing: worker subprocess deadline = user timeout + 2 seconds. Worker socket timeout alone would not reliably bound OS DNS, hence the parent deadline.
- Output: local files created exclusively; HTML escapes all dynamic text and applies a restrictive Content Security Policy. No JavaScript or external assets in generated reports.

## Known gaps

This first release does not emulate the Codex network stack. It does not merge project/profile/managed config, validate account access or credentials, check model availability, test long-lived streams, or inspect Windows proxy settings. Multiple PATH directories need manual interpretation. Native binary version probing is opt-in and shell launchers are deliberately skipped.

## References

- [Codex config basics](https://developers.openai.com/codex/config-basic/)
- [Codex config reference](https://developers.openai.com/codex/config-reference/)
- [Python http.client](https://docs.python.org/3/library/http.client.html)
- [Python subprocess](https://docs.python.org/3/library/subprocess.html)

Config documentation checked when implementing v0.1.0. Later upstream changes may require adapting detection rules.
