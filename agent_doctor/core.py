"""Collect allowlisted observations, never raw config, credentials or logs."""
from __future__ import annotations

import os
import re
import subprocess
import tomllib
from pathlib import Path
from urllib.parse import urlsplit


def finding(code, status, title, evidence, next_step=""):
    return dict(code=code, status=status, title=title, evidence=evidence, next_step=next_step)


def installations(env):
    """Search PATH only; never execute scripts or scan the user's disk."""
    results = []
    seen = set()
    names = ("codex.exe", "codex.cmd", "codex.bat", "codex.ps1") if os.name == "nt" else ("codex",)
    for folder in env.get("PATH", "").split(os.pathsep):
        if not folder:
            continue
        for name in names:
            p = Path(folder.strip('"')) / name
            try:
                # npm's cmd/ps1 launchers in the same folder are ONE installation.
                key = os.path.normcase(str(p.parent.resolve()))
                if p.is_file() and (os.name == "nt" or os.access(p, os.X_OK)) and key not in seen:
                    seen.add(key)
                    results.append(p)
            except OSError:
                continue
    return results


def check_install(env, run_version=False):
    paths = installations(env)
    if not paths:
        return [finding("install.missing", "warn", "PATH 中未找到 Codex CLI", "仅检查了当前进程的 PATH；不代表桌面应用未安装。", "在出现故障的终端运行本工具，检查 Codex CLI 的安装和 PATH。")]
    out = [finding("install.found", "pass", "已找到 Codex CLI 启动入口", f"发现 {len(paths)} 个不同安装目录；报告不包含本机路径。")]
    if len(paths) > 1:
        out.append(finding("install.multiple", "warn", "存在多个启动入口", "多个 PATH 目录包含 Codex；这不一定是故障。", "在 PowerShell 用 Get-Command codex -All 核对实际启动位置。"))
    if run_version:
        path = paths[0]
        if path.suffix.lower() in (".cmd", ".bat", ".ps1"):
            out.append(finding("version.script", "info", "未执行脚本启动器", "为避免启动 shell，本工具只执行原生程序的 --version。", "请在自己的终端手动运行 codex --version。"))
        else:
            try:
                result = subprocess.run([str(path), "--version"], capture_output=True, timeout=5, env=dict(env))
                # Do not echo unexpected output from local executables.
                match = re.search(rb"codex(?:-cli)?\s+(\d+\.\d+\.\d+(?:[-+][a-zA-Z0-9.]+)?)", result.stdout[:4096])
                if result.returncode == 0 and match:
                    out.append(finding("version.ok", "pass", "版本读取成功", "Codex " + match[1].decode("ascii")))
                else:
                    out.append(finding("version.unknown", "warn", "版本读取未成功", "命令失败或输出格式未识别；原始输出未保存。"))
            except (OSError, subprocess.TimeoutExpired):
                out.append(finding("version.failed", "warn", "版本命令未完成", "无法启动或超过 5 秒；未保存错误中的本机信息。"))
    return out


def check_config(env, config=None):
    p = Path(config) if config else Path(env.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml"
    if p.name.lower() == "auth.json":
        return [finding("config.credentials_skipped", "info", "拒绝读取登录文件", "请指定 config.toml；本工具不检查 auth.json。")]
    out = []
    try:
        with p.open("rb") as handle:
            raw = handle.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            return [finding("config.large", "warn", "配置文件过大，已跳过", "读取上限为 1 MiB。")]
        data = tomllib.loads(raw.decode("utf-8-sig"))
    except FileNotFoundError:
        return [finding("config.absent", "info", "未发现用户配置文件", "Codex 可以使用默认配置；缺少文件本身不是故障。")]
    except (tomllib.TOMLDecodeError, UnicodeError):
        return [finding("config.syntax", "fail", "配置文件无法解析", "TOML 或 UTF-8 格式不合法；为保护敏感信息，不输出原始错误行。", "检查引号、重复键和 Windows 路径转义；先备份再编辑。")]
    except OSError:
        return [finding("config.unreadable", "warn", "无法读取配置文件", "文件不可访问；未保存本机路径。")]
    out.append(finding("config.valid", "pass", "用户配置 TOML 语法有效", "只验证语法，不表示所有选项均适用于当前 Codex 版本。"))
    if any(key in data for key in ("model_provider", "model_providers", "openai_base_url", "chatgpt_base_url", "profile", "profiles")):
        out.append(finding("config.custom", "info", "发现提供商或配置档案设置", "默认网络检查不代表自定义服务或配置档案的实际请求路径。", "需要测自定义地址时，使用 --endpoint 明确指定不含密钥的 HTTPS 地址。"))
    out.append(finding("config.scope", "info", "本次只检查指定的用户配置", "未合并项目、配置档案、系统配置及 CLI 覆盖；未读取 auth.json 或系统凭据。"))
    for key in ("OPENAI_BASE_URL", "OPENAI_API_BASE"):
        if env.get(key):
            out.append(finding("config.env_endpoint", "info", "发现服务地址环境变量", f"{key} 已设置；值不写入报告，也不自动访问。"))
    return out


def parse_proxy(value):
    """Validate without including input in exceptions or reports."""
    try:
        p = urlsplit(value if "://" in value else "http://" + value)
        if p.scheme.lower() not in ("http", "https", "socks5", "socks5h", "socks4") or not p.hostname:
            raise ValueError()
        port = p.port if p.port is not None else {"http": 80, "https": 443}.get(p.scheme.lower(), 1080)
        if not 1 <= port <= 65535 or p.query or p.fragment or p.path not in ("", "/"):
            raise ValueError()
        local = p.hostname.lower() in ("localhost", "127.0.0.1", "::1")
        label = f"{p.scheme.lower()}://{'loopback' if local else '<proxy-host>'}:{port}"
        return {"url": p.geturl(), "scheme": p.scheme.lower(), "host": p.hostname, "port": port,
                "credentials": p.username is not None or p.password is not None, "label": label}
    except (ValueError, TypeError):
        return None


def check_proxy(env):
    out = []
    # This is a documented probe selection, NOT a claim about Codex precedence.
    selected = None
    selected_key = None
    for key in ("https_proxy", "HTTPS_PROXY", "all_proxy", "ALL_PROXY", "http_proxy", "HTTP_PROXY"):
        value = env.get(key)
        if not value:
            continue
        p = parse_proxy(value)
        if not p:
            out.append(finding("proxy.invalid", "warn", "代理地址格式未识别", f"{key} 已设置，但无法解析；值未保存。", "检查协议、主机和端口格式。"))
        else:
            out.append(finding("proxy.found", "info", "发现代理环境变量", f"{key}: {p['label']}" + ("（含认证信息，网络测试将跳过）" if p["credentials"] else "")))
        if selected_key is None:
            selected_key, selected = key, p
    for lower in ("http_proxy", "https_proxy", "all_proxy", "no_proxy"):
        upper = lower.upper()
        if lower in env and upper in env and env[lower] != env[upper]:
            out.append(finding("proxy.conflict", "warn", "大小写代理变量不一致", f"{lower} 与 {upper} 不同。各程序处理方式可能不同。", "在发生故障的终端核对两项设置。"))
    if env.get("NO_PROXY") or env.get("no_proxy"):
        out.append(finding("proxy.bypass", "info", "存在代理绕过规则", "为比较线路，本工具的显式代理测试忽略 NO_PROXY；Codex 的实际路线可能不同。"))
    if not selected_key:
        out.append(finding("proxy.absent", "info", "当前环境没有代理变量", "不代表没有 Windows 系统代理、PAC、TUN 或透明代理；本版本不检测这些设置。"))
    elif selected:
        out.append(finding("proxy.selection", "info", "代理比较路线已选择", f"本工具选择 {selected_key}；此优先级仅适用于本次诊断。"))
    return out, selected


LOG_RULES = (
    ("connection", r"connection failed|error sending request|connection refused", "连接错误", "检查代理端口和网络结果；日志命中不能证明根因。"),
    ("certificate", r"certificate verify failed|self.signed certificate|unable to get local issuer", "证书错误", "核对可信 CA 与应用证书设置；不要关闭证书验证。"),
    ("auth", r"\b401\b|invalid.api.key|unauthorized", "认证相关线索", "确认所用登录方式及凭据状态；本工具不读取或验证凭据。"),
    ("forbidden", r"\b403\b|forbidden", "访问被拒绝线索", "403 可能来自服务或中间网关，不能直接推断封号或地区限制。"),
    ("rate", r"\b429\b|rate.limit", "限流相关线索", "核对重试提示、服务状态及账户配额。"),
    ("timeout", r"timed?\s*out|timeout", "超时线索", "比较直连和代理路线，确认是否持续出现。"),
)


def check_log(path):
    if Path(path).name.lower() == "auth.json":
        return [finding("log.credentials_skipped", "info", "拒绝读取登录文件", "auth.json 不是诊断日志。")]
    try:
        with Path(path).open("rb") as handle:
            handle.seek(0, 2)
            length = handle.tell()
            handle.seek(max(0, length - 256 * 1024))
            text = handle.read(256 * 1024).decode("utf-8", "replace")
    except OSError:
        return [finding("log.unreadable", "warn", "无法读取指定日志", "仅读取用户通过 --log 指定的文件。")]
    out = [finding("log.scope", "info", "已检查指定日志的末尾", "最多读取 256 KiB；只输出固定类别与计数，不输出文件名、原文或对话。命中可能来自旧记录。")]
    for code, pattern, label, advice in LOG_RULES:
        count = len(re.findall(pattern, text, re.I))
        if count:
            out.append(finding("log." + code, "warn", label, f"匹配到 {count} 处文本线索，尚未确认根因。", advice))
    if len(out) == 1:
        out.append(finding("log.no_match", "info", "未命中已知日志模式", "不代表没有故障。"))
    return out
