# Agent Connection Doctor

**Find where an AI coding tool's connection breaks: installation, config, proxy, or network.**

[中文文档](README.md) · [Source ZIP](https://github.com/bohuis686-creator/xiaohuihui/archive/refs/heads/main.zip) · [Windows builds](https://github.com/bohuis686-creator/xiaohuihui/actions/workflows/ci.yml)

An early, read-only diagnostic tool for **Codex CLI**, with local HTML/JSON reports and zero third-party runtime dependencies. Windows-first; also runnable on Linux. Python 3.11+. The v0.1 interface and reports are primarily in Chinese.

## Quick start

Download and extract the source, then run from its directory:

```bash
python run_doctor.py --demo --open    # simulated data; no config reads or network
python run_doctor.py --open           # real local checks and HTTPS probes
python run_doctor.py --offline        # no network probes
```

On Windows you can use `py -3` instead of `python`, or double-click `Start-Windows.cmd`. To diagnose a specific terminal, run in that terminal so the inherited environment matches.

A Windows x64 executable is built by CI. After a successful [workflow run](https://github.com/bohuis686-creator/xiaohuihui/actions/workflows/ci.yml), download its `AgentConnectionDoctor-Windows-x64` artifact (GitHub login required; 30-day retention). Extract and run `AgentConnectionDoctor.exe --open` in PowerShell. Builds are unsigned; do not disable security software. Source remains available for review and execution.

## Scope

- Detect missing/multiple Codex PATH directories without executing discovered programs by default.
- Parse user `config.toml` (honors `CODEX_HOME`); flag invalid syntax. Missing config is informational.
- Detect proxy syntax errors and conflicting uppercase/lowercase environment variables.
- Probe a selected proxy's TCP port; compare direct HTTPS and HTTP CONNECT proxy routes.
- Classify DNS, TLS, timeout and HTTP outcomes without guessing account state.
- Optionally count known error patterns in the last 256 KiB of a user-selected log.

**HTTP response received does not mean the account works.** In particular, an unauthenticated 401 is evidence of a response, not evidence of invalid stored credentials. A 403 does not identify its cause. Proxies or gateways may produce responses.

## Options

```bash
python run_doctor.py --config /path/to/config.toml --log /path/to/codex-tui.log
python run_doctor.py --endpoint https://example.com/v1/models --timeout 4
python run_doctor.py --output reports/run-1 --strict
python run_doctor.py --check-version
```

`--endpoint` replaces the three default public endpoints; up to three HTTPS URLs, no userinfo, query or fragment. Never put secrets in URL paths. Custom target addresses are omitted from reports. `--check-version` explicitly opts into running a native Codex binary with `--version`; shell launchers are skipped.

Output defaults to a unique folder under the system temporary directory. Use `--output` for lasting reports. Existing report files are never overwritten. Exit codes: 0 report completed; 2 argument/write error; with `--strict`, 1 if a finding has `fail` status.

## Privacy and limitations

No API keys required; no telemetry, automatic upload, persistent configuration changes, automatic fixes, or certificate-verification bypasses. No automatic reads of credentials, `auth.json`, keychains or chats. Reports contain allowlisted observations, not raw config/log text or local paths. Inspect before sharing.

Live mode makes unauthenticated HEAD requests to `chatgpt.com`, `auth.openai.com` and `api.openai.com/v1/models`, unless overridden. No cookies, auth headers, request bodies, response bodies or redirects. Credential-bearing proxies are skipped. SOCKS/HTTPS proxies get a port check only. Probe subprocesses impose a wall-clock bound including DNS.

Explicit comparison routes are not a reconstruction of Codex routing: probe proxy precedence is `https_proxy`, `HTTPS_PROXY`, `all_proxy`, `ALL_PROXY`, `http_proxy`, `HTTP_PROXY`; explicit proxy probes ignore `NO_PROXY`. Direct probes can still traverse TUN/transparent proxies. Python trust stores may differ from Codex. Windows system proxy/PAC, project/profile/system configuration merging, login validity, model requests, SSE and WebSocket are out of scope.

## Development

```bash
python -m unittest discover -s tests -v
```

CI covers Python 3.11/3.12 on Windows/Linux and smoke-tests the packaged Windows executable. Tests do not need external services or accounts. Real-world diagnostic effectiveness is not yet established. See [architecture](docs/architecture.md), [contributing](CONTRIBUTING.md), and [security](SECURITY.md).

MIT · Independent community project, not affiliated with OpenAI.
