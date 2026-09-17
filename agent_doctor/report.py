"""Self-contained HTML + structured JSON; no remote assets or scripts."""
import html
import json
from pathlib import Path

LABELS = {"pass": "检查通过", "warn": "需要核对", "fail": "检查失败", "info": "范围说明"}
CSS = """
:root{color-scheme:dark;--bg:#0b1220;--panel:#121e30;--line:#26354a;--text:#edf4ff;--muted:#aabbd1;--mint:#63e3b0}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:16px/1.7 system-ui,'Segoe UI','Microsoft YaHei',sans-serif}
main{max-width:1080px;margin:auto;padding:48px 28px}header{border-bottom:1px solid var(--line);padding-bottom:32px}
.eyebrow{font-size:12px;letter-spacing:.16em;color:var(--mint);font-weight:700}h1{font-size:clamp(28px,5vw,48px);line-height:1.15;margin:16px 0}h2{font-size:23px;margin:32px 0 16px}p{margin:8px 0}.sub,small{color:var(--muted)}.stamp{font-size:12px;margin-top:16px;color:var(--muted)}
.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:28px 0}.stat{padding:18px;background:var(--panel);border:1px solid var(--line);border-radius:12px}.number{font-size:32px;line-height:1.2;font-weight:700}
.finding{padding:20px 24px;background:var(--panel);border:1px solid var(--line);border-radius:12px;margin:12px 0;overflow-wrap:anywhere}.row{display:flex;align-items:center;gap:12px;flex-wrap:wrap}.title{font-size:17px;font-weight:650}.badge{font-size:12px;padding:2px 10px;border-radius:20px;background:#24344c;white-space:nowrap}.pass{color:var(--mint)}.warn{color:#ffcc76}.fail{color:#ff9595}.info{color:#9eb9ec}.next{border-top:1px solid var(--line);padding-top:10px;margin-top:12px;color:var(--muted);font-size:14px}.notice{padding:16px 20px;border-left:3px solid var(--mint);background:#132735;margin:20px 0}.demo{background:#382a17;border-color:#ffcc76;color:#ffdb9c}footer{padding-top:30px;color:var(--muted);font-size:13px}code{font-size:12px;color:var(--muted)}
@media(max-width:600px){main{padding:24px 16px}.stats{grid-template-columns:repeat(2,1fr)}.finding{padding:16px}h1{font-size:30px}}
@media print{body{background:white;color:#111}.finding,.stat{background:white;break-inside:avoid}.sub,small,.next,footer,code,.stamp{color:#444}.badge{background:#eee;color:#222}}
"""


def render_html(report):
    esc = lambda value: html.escape(str(value), quote=True)
    counts = {s: sum(f["status"] == s for f in report["findings"]) for s in LABELS}
    stats = "".join(f'<div class="stat"><div class="number {s}">{counts[s]}</div><small>{label}</small></div>' for s, label in LABELS.items())
    cards = []
    # Surface actionable failures before neutral observations, preserve order within groups.
    for f in sorted(report["findings"], key=lambda f: ["fail", "warn", "pass", "info"].index(f["status"])):
        status = f["status"]
        advice = f'<div class="next">下一步 · {esc(f["next_step"])}</div>' if f["next_step"] else ""
        cards.append(f'<article class="finding"><div class="row"><span class="badge {status}">{LABELS[status]}</span><span class="title">{esc(f["title"])}</span></div><p>{esc(f["evidence"])}</p>{advice}<code>{esc(f["code"])}</code></article>')
    demo = '<div class="notice demo">演示报告 · 全部内容为模拟数据，不是你的电脑检测结果。</div>' if report["mode"] == "demo" else ""
    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"><title>Agent Connection Doctor · 诊断报告</title><style>{CSS}</style></head><body><main>
<header><div class="eyebrow">AGENT CONNECTION DOCTOR / V{esc(report['version'])}</div><h1>连接失败，从哪里开始查？</h1><p class="sub">Codex CLI 连接体检 · 证据、检查范围与下一步建议</p><div class="stamp">{esc(report['created_at'])} · {esc(report['platform'])} · {esc(report['mode'])}</div></header>
{demo}<div class="stats">{stats}</div><div class="notice">不读取登录令牌，不修改系统配置。报告不包含配置原文、日志原文、本机路径或自定义目标地址。分享前请自行检查。</div>
<h2>检查结果</h2>{''.join(cards)}<footer>通过 ≠ 账号可用。状态码与日志模式不能单独证明根因。报告仅保存在本地，没有遥测或自动上传。<br>Independent community project · Not affiliated with OpenAI.</footer></main></body></html>'''


def write_report(report, directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    # Exclusive creation prevents accidentally replacing any user file.
    paths = [directory / "report.json", directory / "report.html"]
    if any(p.exists() for p in paths):
        raise FileExistsError("Report already exists; choose a new output directory.")
    with paths[0].open("x", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    with paths[1].open("x", encoding="utf-8") as handle:
        handle.write(render_html(report))
    return paths[1]
