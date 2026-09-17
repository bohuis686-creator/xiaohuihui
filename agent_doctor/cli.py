from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import platform
import sys
import tempfile
import webbrowser
from pathlib import Path

from . import __version__
from .core import check_config, check_install, check_log, check_proxy, finding
from .network import DEFAULT_ENDPOINTS, check_network, validate_endpoint, worker
from .report import LABELS, write_report


def demo_findings():
    return [
        finding("install.found", "pass", "已找到 Codex CLI 启动入口", "发现 1 个安装目录。模拟数据。"),
        finding("config.valid", "pass", "用户配置 TOML 语法有效", "配置可解析；不代表所有选项均生效。模拟数据。"),
        finding("proxy.port_failed", "warn", "代理端口探测未成功", "HTTPS_PROXY 指向 loopback:7890，该端口无法完成 TCP 连接。模拟数据。", "确认代理程序已启动，并核对它实际监听的端口。"),
        finding("network.timeout", "fail", "api.openai.com · 直连探测", "在 6 秒内未完成；不能单独确定根因。模拟数据。", "检查网络和代理，再运行体检；本工具不会自动更改设置。"),
        finding("config.scope", "info", "没有读取登录令牌", "未读取 auth.json、系统凭据或聊天记录。模拟数据。"),
    ]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv == ["--network-worker"]:
        try:
            payload = json.loads(sys.stdin.buffer.read(65536))
            print(json.dumps(worker(payload)))
            return 0
        except Exception:
            print('{"kind":"worker_error"}')
            return 2
    parser = argparse.ArgumentParser(description="Codex CLI 连接体检 / read-only connection diagnostics (Python 3.11+)")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--demo", action="store_true", help="生成模拟报告；不读取配置、不联网")
    parser.add_argument("--offline", action="store_true", help="跳过所有网络测试")
    parser.add_argument("--config", type=Path, help="指定要检查的 config.toml（不会读取 auth.json）")
    parser.add_argument("--log", type=Path, help="可选：指定日志，只统计模式，不导出原文")
    parser.add_argument("--endpoint", action="append", help="替换默认探测目标；HTTPS，无凭据/查询参数；最多 3 个")
    parser.add_argument("--timeout", type=float, default=6, help="每条路线超时秒数，1–15（默认 6）")
    parser.add_argument("--check-version", action="store_true", help="可选：运行 PATH 中的原生 Codex 程序 --version")
    parser.add_argument("--output", type=Path, help="报告目录（已有 report.* 时拒绝覆盖）")
    parser.add_argument("--open", action="store_true", help="完成后用浏览器打开本地报告")
    parser.add_argument("--strict", action="store_true", help="存在检查失败时退出码为 1")
    args = parser.parse_args(argv)
    if not math.isfinite(args.timeout) or not 1 <= args.timeout <= 15:
        parser.error("--timeout must be between 1 and 15 seconds")
    endpoints = args.endpoint or DEFAULT_ENDPOINTS
    if len(endpoints) > 3:
        parser.error("At most 3 endpoints are supported")
    for url in endpoints:
        try:
            validate_endpoint(url)
        except ValueError:
            parser.error("--endpoint requires HTTPS, without credentials, query or fragment")
    # No raw exception, path, config value or log text is printed.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    print("Agent Connection Doctor v" + __version__, flush=True)
    if args.demo:
        findings = demo_findings()
    else:
        print("检查本地安装、配置和代理变量…", flush=True)
        env = dict(os.environ)
        findings = check_install(env, args.check_version) + check_config(env, args.config)
        proxy_findings, proxy = check_proxy(env)
        findings.extend(proxy_findings)
        if args.log:
            findings.extend(check_log(args.log))
        if args.offline:
            findings.append(finding("network.offline", "info", "已跳过网络测试", "离线模式不会建立诊断网络连接。"))
        else:
            print("正在发送无凭据 HEAD 请求；每条路线有超时上限，请稍候…", flush=True)
            findings.extend(check_network(endpoints, proxy, args.timeout))
    report = dict(schema_version=1, version=__version__, created_at=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                  platform=platform.system(), mode="demo" if args.demo else "offline" if args.offline else "live", findings=findings)
    try:
        directory = args.output or Path(tempfile.mkdtemp(prefix="agent-doctor-"))
        html_path = write_report(report, directory)
    except OSError:
        print("无法写入报告：请指定可写的新目录（已有报告不会被覆盖）。", file=sys.stderr)
        return 2
    for f in findings:
        print(f"[{LABELS[f['status']]}] {f['title']}")
    print("\n本地报告 / Local report: " + str(html_path.resolve()))
    if args.open:
        try:
            webbrowser.open(html_path.resolve().as_uri())
        except webbrowser.Error:
            print("请手动打开报告。")
    return 1 if args.strict and any(f["status"] == "fail" for f in findings) else 0
