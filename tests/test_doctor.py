import contextlib
import io
import json
import os
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent_doctor.cli import main
from agent_doctor.core import check_config, check_install, check_log, check_proxy, parse_proxy
from agent_doctor.network import check_network, describe_result, probe, validate_endpoint, worker
from agent_doctor.report import render_html, write_report


class DoctorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def config(self, content):
        p = self.root / "config.toml"
        p.write_text(content, encoding="utf-8")
        return p

    def test_missing_config_is_not_failure(self):
        rows = check_config({}, self.root / "missing.toml")
        self.assertEqual(rows[0]["status"], "info")

    def test_toml_parse_failure_does_not_leak_secret(self):
        p = self.config('token = "TOP_SECRET\n')
        rows = check_config({}, p)
        self.assertEqual(rows[0]["status"], "fail")
        self.assertNotIn("TOP_SECRET", json.dumps(rows))

    def test_valid_config_is_not_dumped_or_mutated(self):
        p = self.config('model_provider = "private-provider"\napi_key = "TOP_SECRET"\n')
        before = p.read_bytes()
        rows = check_config({}, p)
        self.assertIn("config.custom", [r["code"] for r in rows])
        self.assertNotIn("TOP_SECRET", json.dumps(rows))
        self.assertNotIn("private-provider", json.dumps(rows))
        self.assertEqual(p.read_bytes(), before)

    def test_custom_codex_home(self):
        self.config('model = "example"')
        self.assertEqual(check_config({"CODEX_HOME": str(self.root)})[0]["code"], "config.valid")

    def test_config_size_limit(self):
        p = self.config("#" * (1024 * 1024 + 1))
        self.assertEqual(check_config({}, p)[0]["code"], "config.large")

    def test_proxy_forms(self):
        for value, port in [("127.0.0.1:7890", 7890), ("http://[::1]:7897", 7897), ("socks5://localhost:1080", 1080)]:
            self.assertEqual(parse_proxy(value)["port"], port)
        for value in ["http://", "http://localhost:bad", "http://localhost:0", "http://localhost:99999", "file:///tmp/proxy", "http://host/?key=secret"]:
            self.assertIsNone(parse_proxy(value))

    def test_proxy_conflict_and_credentials_redacted(self):
        env = {"HTTPS_PROXY": "http://user:password@private.example:7890", "https_proxy": "http://127.0.0.1:7897"}
        rows, selected = check_proxy(env)
        serialized = json.dumps(rows)
        for secret in ["password", "private.example", "user:"]:
            self.assertNotIn(secret, serialized)
        self.assertIn("proxy.conflict", [r["code"] for r in rows])
        self.assertEqual(selected["port"], 7897)

    def test_proxy_no_proxy_is_disclosed(self):
        rows, _ = check_proxy({"NO_PROXY": "private.example"})
        self.assertIn("proxy.bypass", [r["code"] for r in rows])
        self.assertNotIn("private.example", json.dumps(rows))

    def test_invalid_selected_proxy_does_not_silently_fallback(self):
        _, selected = check_proxy({"https_proxy": "http://", "ALL_PROXY": "http://localhost:7890"})
        self.assertIsNone(selected)

    def test_log_only_emits_counts_and_never_raw_text(self):
        p = self.root / "private.log"
        p.write_text("TOP_SECRET Connection failed\nBearer VERY_SECRET 403\nprivate@example.com timeout", encoding="utf-8")
        rows = check_log(p)
        for secret in ("TOP_SECRET", "VERY_SECRET", "private@example.com", "private.log"):
            self.assertNotIn(secret, json.dumps(rows))
        self.assertIn("log.forbidden", [r["code"] for r in rows])

    def test_log_scans_tail_only(self):
        p = self.root / "big.log"
        p.write_bytes(b"Connection failed\n" + b" " * (256 * 1024))
        self.assertIn("log.no_match", [r["code"] for r in check_log(p)])

    def test_endpoint_validation(self):
        self.assertEqual(validate_endpoint("https://example.com/v1"), "https://example.com/v1")
        for value in ("http://example.com", "https://u:p@example.com", "https://example.com/?key=x", "https://example.com/#x", "https://example.com:99999", "https://example.com/\n"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_endpoint(value)

    def test_http_status_not_misdiagnosed(self):
        for code in (200, 301, 401, 405):
            self.assertEqual(describe_result({"kind": "http", "status": code}, "target", "direct")["status"], "pass")
        for code in (403, 429, 500, 502):
            row = describe_result({"kind": "http", "status": code}, "target", "direct")
            self.assertEqual(row["status"], "warn")
            self.assertIn("不能确认根因", row["next_step"])

    def test_direct_and_proxy_are_separate(self):
        calls = []
        def fake(payload):
            calls.append(payload)
            return {"kind": "tcp_ok"} if payload["kind"] == "tcp" else {"kind": "http", "status": 401}
        rows = check_network(["https://example.com/private"], parse_proxy("http://localhost:7890"), 2, fake)
        self.assertEqual(len(calls), 3)
        self.assertIsNone(calls[1]["proxy"])
        self.assertEqual(calls[2]["proxy"], "http://localhost:7890")
        self.assertNotIn("example.com", json.dumps(rows))
        self.assertNotIn("/private", json.dumps(rows))

    def test_auth_proxy_never_probed(self):
        calls = []
        def fake(payload):
            calls.append(payload)
            return {"kind": "http", "status": 200}
        rows = check_network(["https://example.com"], parse_proxy("http://user:SECRET@localhost:7890"), 2, fake)
        self.assertEqual(len(calls), 1)
        self.assertIsNone(calls[0]["proxy"])
        self.assertNotIn("SECRET", json.dumps(rows) + json.dumps(calls))

    def test_unsupported_proxy_reports_limitation(self):
        def fake(payload):
            return {"kind": "tcp_ok"} if payload["kind"] == "tcp" else {"kind": "http", "status": 200}
        rows = check_network([], parse_proxy("socks5://localhost:1080"), 2, fake)
        self.assertIn("network.proxy_unsupported", [r["code"] for r in rows])

    def test_worker_tcp_loopback(self):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            payload = dict(kind="tcp", host="127.0.0.1", port=listener.getsockname()[1], timeout=1)
            self.assertEqual(probe(payload), {"kind": "tcp_ok"})

    def test_worker_hard_timeout(self):
        import subprocess
        with patch("agent_doctor.network.subprocess.run", side_effect=subprocess.TimeoutExpired("worker", 3)):
            self.assertEqual(probe({"timeout": 1}), {"kind": "timeout"})

    def test_worker_does_not_follow_redirects(self):
        with patch("agent_doctor.network.http.client.HTTPSConnection") as conn:
            conn.return_value.getresponse.return_value.status = 302
            result = worker(dict(kind="https", url="https://example.com", proxy=None, timeout=1))
            self.assertEqual(result, {"kind": "http", "status": 302})
            conn.return_value.request.assert_called_once()
            args, kwargs = conn.return_value.request.call_args
            self.assertEqual(args[0], "HEAD")
            self.assertEqual(set(kwargs["headers"]), {"User-Agent"})

    def test_worker_tls_error_sanitized(self):
        import ssl
        with patch("agent_doctor.network.http.client.HTTPSConnection") as conn:
            conn.return_value.request.side_effect = ssl.SSLCertVerificationError("SECRET")
            self.assertEqual(worker(dict(kind="https", url="https://example.com", proxy=None, timeout=1)), {"kind": "tls"})

    def test_connect_proxy_uses_target_for_tunnel(self):
        with patch("agent_doctor.network.http.client.HTTPSConnection") as conn:
            conn.return_value.getresponse.return_value.status = 401
            worker(dict(kind="https", url="https://example.com:444/v1/models", proxy="http://localhost:7890", timeout=1))
            self.assertEqual(conn.call_args.args, ("localhost", 7890))
            conn.return_value.set_tunnel.assert_called_once_with("example.com", 444)
            self.assertEqual(conn.return_value.request.call_args.args, ("HEAD", "/v1/models"))

    def test_auth_file_is_skipped(self):
        p = self.root / "auth.json"
        p.write_text('{"key": "SECRET"}', encoding="utf-8")
        self.assertEqual(check_config({}, p)[0]["code"], "config.credentials_skipped")
        self.assertEqual(check_log(p)[0]["code"], "log.credentials_skipped")

    def test_offline_never_calls_network(self):
        output = self.root / "offline"
        with patch.dict(os.environ, {"PATH": "", "CODEX_HOME": str(self.root)}, clear=True), patch("agent_doctor.cli.check_network") as network, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["--offline", "--output", str(output)]), 0)
            network.assert_not_called()
        self.assertTrue((output / "report.html").exists())

    def test_demo_never_reads_host_or_network(self):
        with patch("agent_doctor.cli.check_config") as config, patch("agent_doctor.cli.check_network") as net, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["--demo", "--output", str(self.root / "demo"), "--strict"]), 1)
            config.assert_not_called()
            net.assert_not_called()

    def test_report_html_escapes_untrusted_text(self):
        report = dict(version="test", mode="demo", platform="test", created_at="test", findings=[dict(code="test", status="info", title="<script>alert(1)</script>", evidence='<img src=x onerror="x">', next_step="")])
        output = render_html(report)
        self.assertNotIn("<script>", output)
        self.assertIn("&lt;script&gt;", output)
        self.assertIn("Content-Security-Policy", output)

    def test_reports_never_overwrite(self):
        p = self.root / "report.html"
        p.write_text("KEEP", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            write_report({}, self.root)
        self.assertEqual(p.read_text(), "KEEP")

    def test_missing_install_is_not_claim_about_desktop(self):
        rows = check_install({"PATH": ""})
        self.assertEqual(rows[0]["status"], "warn")
        self.assertIn("桌面", rows[0]["evidence"])

    def test_nan_timeout_rejected(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
            main(["--timeout", "nan"])
        self.assertEqual(cm.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
