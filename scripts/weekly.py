#!/usr/bin/env python3
"""Weekly AI GitHub Trends summary pipeline."""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import re
import sys
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from classifier import format_wan_or_int, is_ai_repo, is_video_ai_repo
from config import (
    CAT_DAILY_HN,
    CAT_DAILY_PAPERS,
    CAT_VIDEO,
    CAT_WEEKLY_EVERGREEN,
    CAT_WEEKLY_HN_PAPERS,
    CAT_WEEKLY_RISING,
    TZ,
    WEEKLY_DIR,
)
from fetchers import (
    fetch_github_trending,
    fetch_hacker_news_ai,
    fetch_hf_daily_papers,
    fetch_hf_video_models,
    fetch_hf_video_spaces,
)
from llm import fallback_summary, summarize_weekly_with_llm
from renderers import (
    load_docs_data,
    render_weekly_markdown,
    update_readme_weekly,
    upsert_docs_report,
)


def _extract_numeric_delta(delta_label: str) -> int:
    m = re.search(r"\+([\d,]+)", delta_label or "")
    return int(m.group(1).replace(",", "")) if m else 0


def run_weekly(target_date: str, force: bool = False, dry_run: bool = False) -> int:
    now_dt = datetime.now(TZ)
    end_d = datetime.strptime(target_date, "%Y-%m-%d").date()
    start_d = end_d - timedelta(days=end_d.weekday())  # Monday of the ISO week
    iso_year, iso_week, _ = end_d.isocalendar()
    week_id = f"{iso_year}-W{iso_week:02d}"
    start_str = start_d.isoformat()
    end_str = end_d.isoformat()
    range_label = f"{start_d.strftime('%m/%d')} – {end_d.strftime('%m/%d')}"
    weekly_file = WEEKLY_DIR / f"{week_id}.md"

    print(f"[info] Running weekly pipeline for {week_id} ({start_str} to {end_str})")

    # Load this week's daily reports from docs/data.json
    docs_data = load_docs_data()
    week_dailies = [
        r
        for r in (docs_data.get("reports") or [])
        if r.get("type") == "daily" and start_str <= (r.get("date") or "") <= end_str
    ]

    # Fetch GitHub Weekly Trending + HF Video + HN/Papers
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        fut_w_all = pool.submit(fetch_github_trending, "weekly", "")
        fut_w_py = pool.submit(fetch_github_trending, "weekly", "python")
        fut_w_ts = pool.submit(fetch_github_trending, "weekly", "typescript")
        fut_t2v = pool.submit(fetch_hf_video_models, "text-to-video", 10)
        fut_i2v = pool.submit(fetch_hf_video_models, "image-to-video", 10)
        fut_spaces = pool.submit(fetch_hf_video_spaces, 30)
        fut_papers = pool.submit(fetch_hf_daily_papers, True)
        fut_hn = pool.submit(fetch_hacker_news_ai, 60, 50)

        w_all = fut_w_all.result()
        w_py = fut_w_py.result()
        w_ts = fut_w_ts.result()
        hf_t2v = fut_t2v.result()
        hf_i2v = fut_i2v.result()
        hf_spaces = fut_spaces.result()
        papers = fut_papers.result()
        hn_stories = fut_hn.result()

    # Aggregate daily items from this week
    appearances: Counter[str] = Counter()
    daily_item_map: dict[str, dict[str, Any]] = {}
    daily_delta_sum: Counter[str] = Counter()
    hn_pool: dict[str, dict[str, Any]] = {}
    paper_pool: dict[str, dict[str, Any]] = {}
    gh_video_pool: dict[str, dict[str, Any]] = {}

    for rep in sorted(week_dailies, key=lambda r: r.get("date") or ""):
        for it in rep.get("items") or []:
            name = it.get("name") or ""
            cat = it.get("category") or ""
            src = it.get("source") or ""
            if cat == CAT_DAILY_HN or src == "Hacker News":
                hn_pool[name] = it
            elif cat == CAT_DAILY_PAPERS or src == "HF Daily Papers":
                paper_pool[name] = it
            elif cat == CAT_VIDEO and "github.com" in (it.get("url") or ""):
                gh_video_pool[name] = it
            elif "github.com" in (it.get("url") or ""):
                appearances[name] += 1
                daily_delta_sum[name] += _extract_numeric_delta(it.get("delta_label") or "")
                daily_item_map[name] = it

    # Weekly GitHub Trending AI projects
    weekly_map: dict[str, dict[str, Any]] = {}
    for repo in w_all + w_py + w_ts:
        if not is_ai_repo(repo.name, repo.description, repo.topics):
            continue
        cur = weekly_map.get(repo.name)
        if not cur or repo.period_stars > cur["period_stars"]:
            weekly_map[repo.name] = {
                "id": f"w:{repo.name}",
                "name": repo.name,
                "url": repo.url,
                "language": repo.language or "Unknown",
                "stars": repo.stars,
                "period_stars": repo.period_stars,
                "delta_label": f"+{repo.period_stars:,} 本周" if repo.period_stars else "周榜上榜",
                "source": repo.source,
                "raw_desc": repo.description,
                "is_video": is_video_ai_repo(repo.name, repo.description, repo.topics),
            }

    # Build Evergreen list (multi-day appearances or highest weekly deltas)
    evergreen: list[dict[str, Any]] = []
    evergreen_names: set[str] = set()
    for name, count in appearances.most_common(12):
        if count < 2:
            continue
        it = daily_item_map[name]
        w_info = weekly_map.get(name)
        stars = (w_info or {}).get("stars") or it.get("stars") or 0
        cum_delta = daily_delta_sum[name]
        w_delta = (w_info or {}).get("period_stars") or 0
        if w_delta > cum_delta and w_delta > 0:
            delta_lbl = f"+{w_delta:,} 本周 ({count}日)"
        elif cum_delta > 0:
            delta_lbl = f"+{cum_delta:,} ({count}日)"
        else:
            delta_lbl = f"上榜 {count} 日"
        evergreen_names.add(name)
        evergreen.append({
            "id": f"ev:{name}",
            "name": name,
            "url": it.get("url") or f"https://github.com/{name}",
            "language": (w_info or {}).get("language") or it.get("language") or "",
            "stars": stars,
            "delta_label": delta_lbl,
            "raw_desc": it.get("summary") or (w_info or {}).get("raw_desc") or "",
        })

    # If early in week (<2 multi-day items), seed evergreen from top weekly trending
    if len(evergreen) < 5:
        for it in sorted(weekly_map.values(), key=lambda x: x["period_stars"], reverse=True):
            if it["name"] in evergreen_names:
                continue
            evergreen_names.add(it["name"])
            evergreen.append({
                "id": f"ev:{it['name']}",
                "name": it["name"],
                "url": it["url"],
                "language": it["language"],
                "stars": it["stars"],
                "delta_label": it["delta_label"],
                "raw_desc": it["raw_desc"],
            })
            if len(evergreen) >= 8:
                break

    weekly_rising = [
        it for it in sorted(weekly_map.values(), key=lambda x: (x["period_stars"], x["stars"]), reverse=True)
        if it["name"] not in evergreen_names
    ][:14]

    # HN & Papers highlights (combine weekly archive + live fallback)
    for st in hn_stories[:6]:
        if st.title not in hn_pool:
            hn_pool[st.title] = {
                "name": st.title,
                "url": st.url,
                "stars": st.score,
                "delta_label": f"{st.score} pts · {st.comments} cmt",
                "summary": st.title,
            }
    hn_highlights = sorted(hn_pool.values(), key=lambda x: x.get("stars") or 0, reverse=True)[:8]

    for p in papers[:6]:
        if p.github_repo and p.github_repo not in paper_pool:
            paper_pool[p.github_repo] = {
                "name": p.github_repo,
                "url": p.github_url,
                "stars": p.github_stars,
                "delta_label": f"👍 {p.upvotes}" + (f" · {p.github_stars}⭐" if p.github_stars is not None else ""),
                "summary": p.title,
            }
    paper_highlights = list(paper_pool.values())[:10]

    # Video track weekly highlights
    hf_models_out: list[dict[str, Any]] = []
    seen_hf: set[str] = set()
    for m in hf_t2v[:4] + hf_i2v[:4]:
        if m.name in seen_hf:
            continue
        seen_hf.add(m.name)
        hf_models_out.append({
            "id": f"whf:{m.name}",
            "name": m.name,
            "url": m.url,
            "stars": m.likes,
            "delta_label": f"{m.task} #{m.rank} · Trending {m.trending_score:g} · {format_wan_or_int(m.downloads)} 下载",
            "raw_desc": f"Hugging Face {m.task} 热门视频模型（{m.likes:,} likes）",
        })

    hf_spaces_out = [
        {
            "id": f"whfs:{s.name}",
            "name": s.name,
            "url": s.url,
            "stars": s.likes,
            "delta_label": f"Space #{s.rank} · score {s.trending_score:g}",
            "raw_desc": s.title or "Hugging Face 热门视频生成/超分 Space",
        }
        for s in hf_spaces[:4]
    ]

    for it in weekly_map.values():
        if it["is_video"] and it["name"] not in gh_video_pool:
            gh_video_pool[it["name"]] = it
    gh_video_out = sorted(
        gh_video_pool.values(),
        key=lambda x: (_extract_numeric_delta(x.get("delta_label") or ""), x.get("stars") or 0),
        reverse=True,
    )[:10]

    # Optional LLM synthesis
    llm_context = {
        "week_id": week_id,
        "range": range_label,
        "daily_reports_count": len(week_dailies),
        "evergreen": [{"id": x["id"], "name": x["name"], "delta": x["delta_label"], "desc": x["raw_desc"][:140]} for x in evergreen[:8]],
        "weekly_rising": [{"id": x["id"], "name": x["name"], "delta": x["delta_label"], "desc": x["raw_desc"][:140]} for x in weekly_rising[:10]],
        "hn": [x["name"] for x in hn_highlights[:5]],
        "papers": [x["name"] for x in paper_highlights[:5]],
        "video": [x["name"] for x in (hf_models_out[:4] + gh_video_out[:4])],
    }
    llm_res = summarize_weekly_with_llm(llm_context)
    llm_summaries: dict[str, str] = (llm_res or {}).get("summaries") or {}

    for it in evergreen + weekly_rising + hf_models_out + hf_spaces_out:
        s = llm_summaries.get(it["id"])
        raw_sum = s.strip() if isinstance(s, str) and s.strip() else fallback_summary(it["raw_desc"], "本周热门 AI 开源项目")
        it["summary"] = raw_sum.replace("|", "｜")

    for v in gh_video_out:
        if not v.get("summary"):
            v["summary"] = fallback_summary(v.get("raw_desc", ""), "AI 视频生成与剪辑开源项目")

    default_trends = [
        {
            "title": "Coding Agent & Agent Skills 持续普及",
            "detail": f"本周周榜中多个 Agent 工作流、MCP 服务与 Skill 仓库持续高增长（如 {', '.join(x['name'] for x in (evergreen + weekly_rising)[:3])}）。",
        },
        {
            "title": "本地推理与量化端侧优化加速",
            "detail": "消费级硬件与 Apple Silicon 本地推理引擎、GGUF/NVFP4/INT4 低显存量化方案受到开发者高度关注。",
        },
        {
            "title": "🎬 AI 视频生成与 Agent 自动剪辑双线并进",
            "detail": f"Hugging Face 上 {', '.join(m['name'] for m in hf_models_out[:2])} 领跑视频生成模型热度，GitHub 上代码驱动/Agent 视频剪辑工具链同步扩张。",
        },
    ]
    trends = (llm_res or {}).get("trends") or default_trends

    default_overview = (
        f"{week_id}（{start_str} 至 {end_str}）汇总本周 **{len(week_dailies)} 期**日报与 GitHub 周榜数据。"
        f"常青项目由 {', '.join(x['name'] for x in evergreen[:3])} 等领衔，"
        f"GitHub 周榜新增 {', '.join(x['name'] for x in weekly_rising[:3])} 等高增长项目；"
        f"跨源追踪 {len(hn_highlights)} 条 HN 热议与 {len(paper_highlights)} 篇附开源代码论文，**🎬 AI 视频赛道**持续活跃。"
    )
    overview = ((llm_res or {}).get("overview") or "").strip() or default_overview
    subtitle = ((llm_res or {}).get("subtitle") or "").strip() or (
        f"常青领跑 {', '.join(x['name'].split('/')[-1] for x in evergreen[:2])} · 周榜高增长 {len(weekly_rising)} 项 · 🎬 视频生成与剪辑专题"
    )

    weekly_md = render_weekly_markdown(
        week_id=week_id,
        range_label=range_label,
        start_date=start_str,
        end_date=end_str,
        overview=overview,
        trends=trends,
        evergreen=evergreen,
        weekly_rising=weekly_rising,
        hn_highlights=hn_highlights,
        paper_highlights=paper_highlights,
        hf_models=hf_models_out,
        hf_spaces=hf_spaces_out,
        gh_video=gh_video_out,
    )

    docs_items: list[dict[str, Any]] = []
    for it in evergreen:
        docs_items.append({
            "name": it["name"],
            "url": it["url"],
            "category": CAT_WEEKLY_EVERGREEN,
            "language": it["language"] or "Unknown",
            "stars": it["stars"],
            "delta_label": it["delta_label"],
            "is_new": False,
            "source": "GitHub Trending",
            "summary": it["summary"],
        })
    for it in weekly_rising:
        docs_items.append({
            "name": it["name"],
            "url": it["url"],
            "category": CAT_WEEKLY_RISING,
            "language": it["language"] or "Unknown",
            "stars": it["stars"],
            "delta_label": it["delta_label"],
            "is_new": True,
            "source": "GitHub Weekly",
            "summary": it["summary"],
        })
    for st in hn_highlights[:5]:
        docs_items.append({
            "name": st["name"],
            "url": st["url"],
            "category": CAT_WEEKLY_HN_PAPERS,
            "language": "Discussion",
            "stars": st.get("stars"),
            "delta_label": st.get("delta_label") or "",
            "is_new": True,
            "source": "Hacker News",
            "summary": st.get("summary") or st["name"],
        })
    for p in paper_highlights[:5]:
        docs_items.append({
            "name": p["name"],
            "url": p["url"],
            "category": CAT_WEEKLY_HN_PAPERS,
            "language": "Paper",
            "stars": p.get("stars"),
            "delta_label": p.get("delta_label") or "",
            "is_new": True,
            "source": "HF Daily Papers",
            "summary": p.get("summary") or p["name"],
        })
    for m in hf_models_out[:5]:
        docs_items.append({
            "name": m["name"],
            "url": m["url"],
            "category": CAT_VIDEO,
            "language": "HF Model",
            "stars": m["stars"],
            "delta_label": m["delta_label"],
            "is_new": False,
            "source": "Hugging Face",
            "summary": m["summary"],
        })
    for v in gh_video_out[:6]:
        docs_items.append({
            "name": v["name"],
            "url": v["url"],
            "category": CAT_VIDEO,
            "language": v.get("language") or "Unknown",
            "stars": v.get("stars"),
            "delta_label": v.get("delta_label") or "视频热点",
            "is_new": bool(v.get("is_new")),
            "source": v.get("source") or "GitHub",
            "summary": v.get("summary") or "",
        })

    docs_report = {
        "id": week_id,
        "type": "weekly",
        "date": end_str,
        "title": f"{week_id} 趋势周报（{range_label}）",
        "subtitle": subtitle,
        "markdown_path": f"weekly/{week_id}.md",
        "items": docs_items,
    }
    json.dumps(docs_report, ensure_ascii=False)

    if dry_run:
        print(f"[dry-run] Weekly Markdown lines: {len(weekly_md.splitlines())}, docs_items: {len(docs_items)}")
        print(f"[dry-run] Subtitle: {subtitle}")
        return 0

    if weekly_file.exists() and not force:
        print(
            f"[info] {weekly_file} already exists and --force was not passed. "
            "Full weekly fetch & validation succeeded; skipping overwrite."
        )
        return 0

    WEEKLY_DIR.mkdir(parents=True, exist_ok=True)
    weekly_file.write_text(weekly_md, encoding="utf-8")
    upsert_docs_report(docs_report, generated_at=now_dt.isoformat(timespec="seconds"))
    update_readme_weekly(
        week_id=week_id,
        range_label=range_label,
        latest_label=subtitle,
        history_desc=f"趋势周报（{subtitle}）",
    )

    print(f"[ok] Weekly report generated: {weekly_file} ({len(docs_items)} items)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate weekly AI GitHub trends report.")
    parser.add_argument("--date", default="", help="Reference end date YYYY-MM-DD (defaults to today in Asia/Shanghai)")
    parser.add_argument("--force", action="store_true", help="Overwrite if this week's report already exists")
    parser.add_argument("--dry-run", action="store_true", help="Fetch & validate without writing files")
    args = parser.parse_args()

    target_date = args.date.strip() or datetime.now(TZ).strftime("%Y-%m-%d")
    return run_weekly(target_date=target_date, force=args.force, dry_run=args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
