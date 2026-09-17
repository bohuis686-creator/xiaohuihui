"""Bounded network probes. No credentials, request bodies, redirects or retries."""
from __future__ import annotations

import json
import http.client
import os
import socket
import ssl
import subprocess
import sys
from urllib.parse import urlsplit

from .core import finding, parse_proxy

DEFAULT_ENDPOINTS = ("https://chatgpt.com/", "https://auth.openai.com/", "https://api.openai.com/v1/models")


def validate_endpoint(value):
    try:
        p = urlsplit(value)
        if (p.scheme != "https" or not p.hostname or p.username is not None or p.password is not None
                or p.query or p.fragment or any(c.isspace() or ord(c) < 32 for c in value)):
            raise ValueError()
        if p.port is not None and not 1 <= p.port <= 65535:
            raise ValueError()
    except (ValueError, TypeError):
        raise ValueError("Endpoint must be an HTTPS URL without credentials, query or fragment.") from None
    return value


def worker(payload):
    """Runs in a killable subprocess so OS DNS cannot hang the parent."""
    timeout = payload["timeout"]
    if payload["kind"] == "tcp":
        try:
            with socket.create_connection((payload["host"], payload["port"]), timeout=timeout):
                return {"kind": "tcp_ok"}
        except socket.gaierror:
            return {"kind": "dns"}
        except (TimeoutError, socket.timeout):
            return {"kind": "timeout"}
        except OSError:
            return {"kind": "connect"}
    connection = None
    try:
        # http.client never consults environment/registry proxies and never follows redirects.
        target = urlsplit(validate_endpoint(payload["url"]))
        proxy_url = payload.get("proxy")
        proxy = parse_proxy(proxy_url) if proxy_url else None
        if proxy_url and (not proxy or proxy["credentials"] or proxy["scheme"] != "http"):
            return {"kind": "unknown"}
        context = ssl.create_default_context()
        if proxy:
            connection = http.client.HTTPSConnection(proxy["host"], proxy["port"], timeout=timeout, context=context)
            connection.set_tunnel(target.hostname, target.port or 443)
        else:
            connection = http.client.HTTPSConnection(target.hostname, target.port or 443, timeout=timeout, context=context)
        connection.request("HEAD", target.path or "/", headers={"User-Agent": "AgentConnectionDoctor/0.1 (connectivity check)"})
        response = connection.getresponse()
        return {"kind": "http", "status": response.status}
    except (ssl.SSLCertVerificationError, ssl.SSLError):
        return {"kind": "tls"}
    except socket.gaierror:
        return {"kind": "dns"}
    except (TimeoutError, socket.timeout):
        return {"kind": "timeout"}
    except (OSError, http.client.HTTPException):
        return {"kind": "connect"}
    except Exception:
        # Error strings can contain proxy URLs, private paths and response contents.
        return {"kind": "unknown"}
    finally:
        if connection is not None:
            connection.close()


def probe(payload):
    command = ([sys.executable, "--network-worker"] if getattr(sys, "frozen", False)
               else [sys.executable, "-m", "agent_doctor", "--network-worker"])
    try:
        result = subprocess.run(command, input=json.dumps(payload).encode("utf-8"),
                                capture_output=True, timeout=payload["timeout"] + 2)
        if result.returncode != 0:
            return {"kind": "worker_error"}
        parsed = json.loads(result.stdout)
        return parsed if isinstance(parsed, dict) else {"kind": "worker_error"}
    except subprocess.TimeoutExpired:
        return {"kind": "timeout"}
    except (OSError, ValueError):
        return {"kind": "worker_error"}


def describe_result(result, label, route):
    title = f"{label} · {route}"
    kind = result.get("kind")
    if kind == "http":
        status = result["status"]
        evidence = f"收到 HTTP {status}。未发送登录凭据、未读取响应正文。"
        if status in (401, 405) or 200 <= status < 400:
            return finding("network.http", "pass", title, evidence,
                           "仅说明探测请求收到了 HTTP 响应；不验证登录、模型权限、流式连接或服务完整可用性。")
        return finding("network.http_rejected", "warn", title, evidence,
                       "收到拒绝/错误响应，来源可能是目标服务或中间网关；单凭状态码不能确认根因。")
    messages = {
        "dns": ("名称解析失败。", "检查此路线上的 DNS；使用代理时，失败可能发生在代理主机解析阶段。"),
        "tls": ("TLS 握手或证书验证失败。", "核对系统时间、可信证书和代理证书配置；不要关闭证书验证。"),
        "timeout": ("在时间上限内未完成。", "可能是网络、代理或 DNS 延迟；本次结果不能进一步区分。"),
        "connect": ("连接未建立或在传输中中断。", "核对代理端口、防火墙与网络状态；未确认唯一原因。"),
        "worker_error": ("诊断子进程无法完成。", "检查 Python 运行环境或打包程序，不能据此判断网络故障。"),
        "unknown": ("探测未完成，原因尚未确定。", "结合目标工具实际日志继续检查。"),
    }
    evidence, advice = messages.get(kind, messages["unknown"])
    return finding("network." + str(kind), "warn" if kind == "worker_error" else "fail", title, evidence, advice)


def check_network(endpoints, proxy, timeout, run_probe=probe):
    out = []
    routes = [("直连探测", None)]
    if proxy:
        if proxy["credentials"]:
            out.append(finding("network.proxy_auth", "info", "跳过带认证的代理", "不向网络探测子进程传递代理用户名或密码。"))
        else:
            tcp = run_probe(dict(kind="tcp", host=proxy["host"], port=proxy["port"], timeout=timeout))
            if tcp.get("kind") == "tcp_ok":
                out.append(finding("proxy.port_open", "pass", "代理端口可连接", "TCP 连接成功，不等于代理协议或上游服务正常。"))
                if proxy["scheme"] == "http":
                    routes.append(("HTTP 代理探测", proxy["url"]))
                else:
                    out.append(finding("network.proxy_unsupported", "info", "未进行此代理协议的 HTTPS 请求", "当前只实现 HTTP CONNECT 代理；HTTPS/SOCKS 代理仅检查端口。"))
            else:
                out.append(finding("proxy.port_failed", "warn", "代理端口探测未成功", "当前环境中无法完成到代理端口的 TCP 连接。", "确认代理程序已启动，并核对端口；这不证明 Codex 正在使用该代理。"))
    for index, url in enumerate(endpoints, 1):
        validate_endpoint(url)
        label = urlsplit(url).hostname if url in DEFAULT_ENDPOINTS else f"自定义目标 {index}（地址不写入报告）"
        for route, proxy_url in routes:
            result = run_probe(dict(kind="https", url=url, proxy=proxy_url, timeout=timeout))
            out.append(describe_result(result, label, route))
    out.append(finding("network.scope", "info", "网络结果仅代表本诊断程序", "Python 的证书库和代理处理可能与 Codex 不同；直连仍可能经过 TUN/透明代理。默认目标是公共端点，未推断你的实际服务商。"))
    return out
