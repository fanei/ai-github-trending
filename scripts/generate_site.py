#!/usr/bin/env python3
"""Generate crawlable report pages and sitemap from docs/data.json."""
from __future__ import annotations
import html
import json
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
BASE = "https://fanei.github.io/ai-github-trending/"
ANALYTICS = """<!-- Cloudflare Web Analytics -->
<script type='module' src='https://static.cloudflareinsights.com/beacon.min.js' data-cf-beacon='{"token": "ff2a7071e5fa4dc1a8d227ede6874048"}'></script>
<!-- End Cloudflare Web Analytics -->"""

def esc(value: object) -> str:
    return html.escape(str(value or ""), quote=True)

def report_page(report: dict) -> str:
    rid = str(report.get("id", ""))
    kind = "日报" if report.get("type") == "daily" else "周报"
    title = str(report.get("title") or f"{rid} AI GitHub 热榜{kind}")
    summary = str(report.get("subtitle") or title)
    canonical = BASE + "report-" + quote(rid, safe="-W") + ".html"
    items = report.get("items") or []
    cards = []
    for item in items:
        name = esc(item.get("name", "未命名条目"))
        url = esc(item.get("url", ""))
        source = esc(item.get("source", ""))
        desc = esc(item.get("summary", ""))
        category = esc(item.get("category", ""))
        bits = [category, esc(item.get("language", "")), esc(item.get("delta_label", ""))]
        stars = item.get("stars")
        raw_source = str(item.get("source") or "")
        if stars is not None and raw_source != "Hacker News":
            label = "赞" if (raw_source.startswith("Hugging Face") or (raw_source.startswith("HF ") and raw_source != "HF Daily Papers")) else "⭐"
            value = f"{stars:,}" if isinstance(stars, int) else esc(stars)
            bits.append(f"{value} {label}")
        bits = [x for x in bits if x]
        link = f'<a href="{url}" rel="noopener noreferrer">{name}</a>' if url else name
        cards.append(f'<article><h2>{link}</h2><p>{desc}</p><p class="meta">{ " · ".join(bits) }{ " · " if bits else ""}{source}</p></article>')
    repo_url = "https://github.com/fanei/ai-github-trending"
    markdown_path = str(report.get("markdown_path") or "")
    markdown_link = ""
    if markdown_path and not markdown_path.startswith(("/", "\\")) and ".." not in Path(markdown_path).parts:
        markdown_link = f'<a href="{repo_url}/blob/main/{quote(markdown_path, safe="/-")}">Markdown 原文</a>'
    jsonld = {"@context":"https://schema.org", "@type":"Article", "headline":title, "description":summary, "datePublished":str(report.get("date") or rid), "mainEntityOfPage":canonical}
    jsonld_text = json.dumps(jsonld, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(title)} · AI GitHub 热榜雷达</title><meta name="description" content="{esc(summary)}"><link rel="canonical" href="{esc(canonical)}"><meta property="og:type" content="article"><meta property="og:title" content="{esc(title)}"><meta property="og:description" content="{esc(summary)}"><meta property="og:url" content="{esc(canonical)}"><script type="application/ld+json">{jsonld_text}</script><style>:root{{color-scheme:light dark;font-family:system-ui,-apple-system,"Segoe UI",sans-serif}}body{{max-width:900px;margin:0 auto;padding:24px 18px;line-height:1.7;color:#0f172a;background:#f8fafc}}a{{color:#2563eb}}.intro,article{{background:#fff;border:1px solid #e2e8f0;border-radius:12px;padding:16px;margin:14px 0}}h1{{line-height:1.3}}h2{{font-size:1.12rem;margin:0}}.meta,small{{color:#475569;font-size:.9rem}}nav{{display:flex;gap:16px;flex-wrap:wrap;margin:20px 0}}@media(prefers-color-scheme:dark){{body{{color:#f1f5f9;background:#0b1120}}.intro,article{{background:#111827;border-color:#1f2937}}.meta,small{{color:#94a3b8}}}}</style></head>
<body><nav><a href="{BASE}">返回首页</a>{markdown_link}<a href="{repo_url}">项目仓库</a></nav><main><h1>{esc(title)}</h1><div class="intro"><p>{esc(summary)}</p><p><time datetime="{esc(report.get('date') or rid)}">报告日期：{esc(report.get('date') or rid)}</time> · {kind} · {len(items)} 条目</p></div><section aria-label="报告条目">{''.join(cards) if cards else '<p>本期暂无条目。</p>'}</section></main><footer><small>报告内容与条目来自项目公开数据文件 <a href="{BASE}data.json">data.json</a>；外链指向各条目提供的来源。</small></footer>{ANALYTICS}</body></html>'''

def main() -> None:
    data = json.loads((DOCS / "data.json").read_text(encoding="utf-8"))
    reports = data.get("reports") or []
    out = DOCS
    for report in reports:
        rid = str(report.get("id", ""))
        if not rid or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-W" for c in rid):
            raise ValueError(f"Unsafe report id: {rid!r}")
        (out / f"report-{rid}.html").write_text(report_page(report), encoding="utf-8")
    index_path = DOCS / "index.html"
    index = index_path.read_text(encoding="utf-8")
    archive_rows = "\n".join(
        f'<li><a href="report-{quote(str(r["id"]), safe="-W")}.html">{esc(r.get("title") or r["id"])}</a> — {esc(r.get("subtitle") or "")}</li>'
        for r in reports if r.get("id")
    )
    import re
    archive = '<nav aria-label="报告归档" id="report-archive"><h2>日报与周报归档</h2><p>选择任一期查看独立静态报告页面：</p><ul>\n' + archive_rows + '\n    </ul></nav>'
    index, count = re.subn(r'<nav aria-label="报告归档" id="report-archive">.*?</nav>', lambda _: archive, index, count=1, flags=re.S)
    if count != 1:
        raise RuntimeError("Could not locate report archive navigation in docs/index.html")
    index_path.write_text(index, encoding="utf-8")
    urls = [BASE] + [BASE + "report-" + quote(str(r["id"]), safe="-W") + ".html" for r in reports if r.get("id")]
    sitemap = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + "".join(f"  <url><loc>{html.escape(url)}</loc></url>\n" for url in dict.fromkeys(urls)) + "</urlset>\n"
    (DOCS / "sitemap.xml").write_text(sitemap, encoding="utf-8")
    print(f"Generated {len(reports)} report pages and sitemap.xml")

if __name__ == "__main__":
    main()
