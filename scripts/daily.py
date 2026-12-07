#!/usr/bin/env python3
"""Daily AI GitHub Trending & Video Track pipeline."""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

# Ensure scripts/ is importable regardless of cwd
sys.path.insert(0, str(Path(__file__).resolve().parent))

from classifier import detect_milestone, format_wan_or_int, is_ai_repo, is_video_ai_repo
from config import (
    CAT_DAILY_HN,
    CAT_DAILY_NEW,
    CAT_DAILY_PAPERS,
    CAT_DAILY_SPIKE,
    CAT_VIDEO,
    DAILY_DIR,
    TZ,
)
from fetchers import (
    HFPaper,
    HFVideoModel,
    HFVideoSpace,
    HNStory,
    TrendingRepo,
    fetch_github_repos_batch,
    fetch_github_trending,
    fetch_hacker_news_ai,
    fetch_hf_daily_papers,
    fetch_hf_video_models,
    fetch_hf_video_spaces,
    search_github_video_repos,
)
from llm import fallback_summary, summarize_daily_with_llm
from renderers import (
    load_seen_state,
    render_daily_markdown,
    save_seen_state,
    update_readme_daily,
    upsert_docs_report,
)


def _merge_trending(
    all_list: list[TrendingRepo],
    py_list: list[TrendingRepo],
    ts_list: list[TrendingRepo],
) -> dict[str, dict[str, Any]]:
    """Merge Trending All / Python / TypeScript entries by repo slug."""
    merged: dict[str, dict[str, Any]] = {}
    for repo in all_list + py_list + ts_list:
        if not is_ai_repo(repo.name, repo.description, repo.topics):
            continue
        entry = merged.setdefault(
            repo.name,
            {
                "repo": repo,
                "boards": {},
                "best_period_stars": 0,
            },
        )
        entry["boards"][repo.board] = repo.rank
        if repo.period_stars > entry["best_period_stars"]:
            entry["best_period_stars"] = repo.period_stars
        if repo.stars > entry["repo"].stars:
            entry["repo"].stars = repo.stars
        if not entry["repo"].description and repo.description:
            entry["repo"].description = repo.description
        if not entry["repo"].language and repo.language:
            entry["repo"].language = repo.language
    return merged


def _format_rank_note(boards: dict[str, int]) -> str:
    parts = []
    if "all" in boards:
        parts.append(f"总榜 #{boards['all']}")
    if "python" in boards:
        parts.append(f"Python #{boards['python']}")
    if "typescript" in boards:
        parts.append(f"TS #{boards['typescript']}")
    return " / ".join(parts) if parts else "GitHub Trending"


def run_daily(target_date: str, force: bool = False, dry_run: bool = False) -> int:
    now_dt = datetime.now(TZ)
    daily_file = DAILY_DIR / f"{target_date}.md"
    state = load_seen_state()
    seen_repos: dict[str, dict[str, Any]] = state["repos"]
    prev_date = state.get("updated_at") or ""

    print(f"[info] Running daily pipeline for {target_date} (prev state: {prev_date or 'none'})")

    # Fetch all sources concurrently
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        fut_all = pool.submit(fetch_github_trending, "daily", "")
        fut_py = pool.submit(fetch_github_trending, "daily", "python")
        fut_ts = pool.submit(fetch_github_trending, "daily", "typescript")
        fut_vid_gh = pool.submit(search_github_video_repos, 15)
        fut_t2v = pool.submit(fetch_hf_video_models, "text-to-video", 12)
        fut_i2v = pool.submit(fetch_hf_video_models, "image-to-video", 12)
        fut_spaces = pool.submit(fetch_hf_video_spaces, 40)
        fut_papers = pool.submit(fetch_hf_daily_papers, True)
        fut_hn = pool.submit(fetch_hacker_news_ai, 60, 30)

        all_trending = fut_all.result()
        py_trending = fut_py.result()
        ts_trending = fut_ts.result()
        gh_video_search = fut_vid_gh.result()
        hf_t2v = fut_t2v.result()
        hf_i2v = fut_i2v.result()
        hf_spaces = fut_spaces.result()
        papers = fut_papers.result()
        hn_stories = fut_hn.result()

    print(
        f"[info] Fetched: trending(all={len(all_trending)}, py={len(py_trending)}, ts={len(ts_trending)}), "
        f"gh_video={len(gh_video_search)}, hf_t2v={len(hf_t2v)}, hf_i2v={len(hf_i2v)}, "
        f"hf_spaces={len(hf_spaces)}, papers={len(papers)}, hn={len(hn_stories)}"
    )

    merged_trending = _merge_trending(all_trending, py_trending, ts_trending)

    # Refresh top recently seen repos (excluding already fetched ones) to catch off-board spikes
    cutoff_date = (datetime.strptime(target_date, "%Y-%m-%d").date() - timedelta(days=7)).isoformat()
    candidate_refresh = [
        (slug, meta)
        for slug, meta in seen_repos.items()
        if slug not in merged_trending
        and (meta.get("last_seen") or "") >= cutoff_date
        and meta.get("stars") is not None
        and (meta.get("stars") or 0) >= 1000
        and meta.get("source") != "HF Video Trending"
    ]
    candidate_refresh.sort(key=lambda kv: kv[1].get("stars") or 0, reverse=True)
    refreshed_meta = fetch_github_repos_batch([slug for slug, _ in candidate_refresh[:25]])

    # Classify Trending repos into new_all, new_lang, spikes
    new_all: list[dict[str, Any]] = []
    new_lang: list[dict[str, Any]] = []
    spikes: list[dict[str, Any]] = []
    llm_inputs: list[dict[str, Any]] = []

    for slug, info in merged_trending.items():
        repo: TrendingRepo = info["repo"]
        boards: dict[str, int] = info["boards"]
        period_stars: int = info["best_period_stars"]
        rank_note = _format_rank_note(boards)

        if slug not in seen_repos:
            item = {
                "id": f"gh:{slug}",
                "name": slug,
                "url": repo.url,
                "language": repo.language,
                "stars": repo.stars,
                "period_stars": period_stars,
                "rank_note": rank_note,
                "source": repo.source,
                "raw_desc": repo.description,
                "is_video": is_video_ai_repo(slug, repo.description, repo.topics),
            }
            llm_inputs.append({"id": item["id"], "name": slug, "desc": repo.description, "stars": repo.stars})
            if "all" in boards:
                new_all.append(item)
            else:
                new_lang.append(item)
        else:
            prev_stars = seen_repos[slug].get("stars")
            net_delta = (repo.stars - prev_stars) if (prev_stars is not None and repo.stars > prev_stars) else 0
            effective_delta = net_delta if net_delta > 0 else period_stars
            milestone = detect_milestone(prev_stars, repo.stars)
            if net_delta >= 80 or period_stars >= 150 or milestone:
                note_parts = [rank_note]
                if milestone:
                    note_parts.append(f"**{milestone}**")
                if repo.description:
                    note_parts.append(fallback_summary(repo.description, ""))
                delta_text = f"+{net_delta:,}" if net_delta > 0 else f"+{period_stars:,} (日榜)"
                spikes.append({
                    "id": f"gh:{slug}",
                    "name": slug,
                    "url": repo.url,
                    "language": repo.language,
                    "stars": repo.stars,
                    "sort_delta": effective_delta,
                    "delta_text": delta_text,
                    "delta_label": f"{delta_text} 净增",
                    "note": "，".join([p for p in note_parts if p]),
                    "source": "GitHub Trending",
                    "raw_desc": repo.description,
                    "is_video": is_video_ai_repo(slug, repo.description, repo.topics),
                })
                llm_inputs.append({"id": f"gh:{slug}", "name": slug, "desc": repo.description, "stars": repo.stars})

    # Off-board spikes from refreshed recently seen repos
    for slug, meta in refreshed_meta.items():
        prev_stars = seen_repos.get(slug, {}).get("stars")
        curr_stars = meta["stars"]
        net_delta = (curr_stars - prev_stars) if (prev_stars is not None and curr_stars > prev_stars) else 0
        milestone = detect_milestone(prev_stars, curr_stars)
        if net_delta >= 120 or milestone:
            is_vid = seen_repos.get(slug, {}).get("source") in ("GitHub Video", "video-track", "github-video-search") or is_video_ai_repo(slug, meta.get("description", ""), meta.get("topics"))
            note = f"**{milestone}**" if milestone else fallback_summary(meta.get("description", ""), "持续快速增长")
            if not is_vid:
                spikes.append({
                    "id": f"gh:{slug}",
                    "name": slug,
                    "url": meta["url"],
                    "language": meta.get("language") or "",
                    "stars": curr_stars,
                    "sort_delta": net_delta,
                    "delta_text": f"+{net_delta:,}",
                    "delta_label": f"+{net_delta:,} 净增",
                    "note": note,
                    "source": "GitHub",
                    "raw_desc": meta.get("description") or "",
                    "is_video": False,
                })
                llm_inputs.append({"id": f"gh:{slug}", "name": slug, "desc": meta.get("description") or "", "stars": curr_stars})

    new_all.sort(key=lambda x: x["period_stars"], reverse=True)
    new_lang.sort(key=lambda x: (x["period_stars"], x["stars"]), reverse=True)
    spikes.sort(key=lambda x: x["sort_delta"], reverse=True)
    spikes = spikes[:18]

    # Video track: HF models + HF Spaces + GitHub video repos
    hf_models_out: list[dict[str, Any]] = []
    seen_hf_ids: set[str] = set()
    for m in (hf_t2v[:6] + hf_i2v[:6]):
        if m.name in seen_hf_ids:
            continue
        seen_hf_ids.add(m.name)
        is_new_hf = m.name not in seen_repos
        dl_label = f"{format_wan_or_int(m.downloads)} 下载"
        hf_models_out.append({
            "id": f"hf:{m.name}",
            "name": m.name,
            "url": m.url,
            "task": m.task,
            "rank": m.rank,
            "trending_score": m.trending_score,
            "likes": m.likes,
            "downloads": m.downloads,
            "downloads_label": dl_label,
            "is_new": is_new_hf,
            "raw_desc": f"Hugging Face {m.task} 热门模型（{dl_label}）",
        })

    hf_spaces_out: list[dict[str, Any]] = []
    for s in hf_spaces[:8]:
        hf_spaces_out.append({
            "id": f"hfs:{s.name}",
            "name": s.name,
            "url": s.url,
            "rank": s.rank,
            "trending_score": s.trending_score,
            "likes": s.likes,
            "is_new": s.name not in seen_repos,
            "raw_desc": s.title or "Hugging Face 视频生成 / 超分体验空间",
        })

    video_new: list[dict[str, Any]] = []
    video_spikes: list[dict[str, Any]] = []
    video_seen_slugs: set[str] = set()

    # Combine trending video items + GitHub video search + refreshed video items
    for it in new_all + new_lang:
        if it["is_video"] and it["name"] not in video_seen_slugs:
            video_seen_slugs.add(it["name"])
            video_new.append(it)
    for it in spikes:
        if it.get("is_video") and it["name"] not in video_seen_slugs:
            video_seen_slugs.add(it["name"])
            video_spikes.append({
                "id": it["id"],
                "name": it["name"],
                "url": it["url"],
                "language": it["language"],
                "stars": it["stars"],
                "delta_text": f"净增 {it['delta_text']}",
                "raw_desc": it["raw_desc"],
                "source": it["source"],
            })

    for repo in gh_video_search:
        if repo.name in video_seen_slugs:
            continue
        if not is_video_ai_repo(repo.name, repo.description, repo.topics):
            continue
        if repo.name not in seen_repos:
            video_seen_slugs.add(repo.name)
            video_new.append({
                "id": f"vid:{repo.name}",
                "name": repo.name,
                "url": repo.url,
                "language": repo.language,
                "stars": repo.stars,
                "period_stars": 0,
                "source": "GitHub Search",
                "raw_desc": repo.description,
            })
            llm_inputs.append({"id": f"vid:{repo.name}", "name": repo.name, "desc": repo.description, "stars": repo.stars})
        else:
            prev_stars = seen_repos[repo.name].get("stars")
            net_delta = (repo.stars - prev_stars) if (prev_stars is not None and repo.stars > prev_stars) else 0
            milestone = detect_milestone(prev_stars, repo.stars)
            if net_delta >= 50 or milestone:
                video_seen_slugs.add(repo.name)
                delta_str = f"净增 +{net_delta:,}" if net_delta > 0 else milestone
                video_spikes.append({
                    "id": f"vid:{repo.name}",
                    "name": repo.name,
                    "url": repo.url,
                    "language": repo.language,
                    "stars": repo.stars,
                    "delta_text": delta_str,
                    "raw_desc": repo.description or milestone,
                    "source": "GitHub",
                })
                llm_inputs.append({"id": f"vid:{repo.name}", "name": repo.name, "desc": repo.description, "stars": repo.stars})

    for slug, meta in refreshed_meta.items():
        if slug in video_seen_slugs:
            continue
        is_vid = seen_repos.get(slug, {}).get("source") in ("GitHub Video", "video-track", "github-video-search")
        if not is_vid:
            continue
        prev_stars = seen_repos.get(slug, {}).get("stars")
        curr_stars = meta["stars"]
        net_delta = (curr_stars - prev_stars) if (prev_stars is not None and curr_stars > prev_stars) else 0
        milestone = detect_milestone(prev_stars, curr_stars)
        if net_delta >= 50 or milestone:
            video_seen_slugs.add(slug)
            delta_str = f"净增 +{net_delta:,}" + (f"（{milestone}）" if milestone else "")
            video_spikes.append({
                "id": f"vid:{slug}",
                "name": slug,
                "url": meta["url"],
                "language": meta.get("language") or "",
                "stars": curr_stars,
                "delta_text": delta_str.strip(),
                "raw_desc": meta.get("description") or milestone,
                "source": "GitHub",
            })

    video_new = video_new[:18]
    video_spikes = video_spikes[:15]

    # HN top AI stories
    hn_out: list[dict[str, Any]] = []
    for st in hn_stories[:10]:
        hid = f"hn:{st.story_id}"
        hn_out.append({
            "id": hid,
            "title": st.title,
            "url": st.url,
            "hn_url": st.hn_url,
            "score": st.score,
            "comments": st.comments,
            "rank": st.rank,
            "github_repo": st.github_repo,
            "raw_desc": st.title,
        })
        llm_inputs.append({"id": hid, "name": st.title, "desc": f"HN #{st.rank}, {st.score} pts, {st.comments} comments"})

    # HF Daily Papers with GitHub links
    papers_out: list[dict[str, Any]] = []
    for p in papers:
        if not p.github_repo:
            continue
        pid = f"paper:{p.paper_id}"
        papers_out.append({
            "id": pid,
            "paper_id": p.paper_id,
            "title": p.title,
            "paper_url": p.paper_url,
            "upvotes": p.upvotes,
            "github_repo": p.github_repo,
            "github_url": p.github_url,
            "github_stars": p.github_stars,
            "is_new": p.github_repo not in seen_repos,
            "raw_desc": p.summary or p.title,
        })
        llm_inputs.append({"id": pid, "name": p.github_repo, "desc": f"{p.title}: {p.summary[:220]}"})
    papers_out = papers_out[:12]

    # Optional LLM summarization
    stats_summary = {
        "date": target_date,
        "new_trending_count": len(new_all) + len(new_lang),
        "spikes_count": len(spikes),
        "hn_count": len(hn_out),
        "papers_count": len(papers_out),
        "video_new_count": len(video_new),
        "top_new": [x["name"] for x in (new_all + new_lang)[:5]],
        "top_spikes": [f"{x['name']} ({x['delta_text']})" for x in spikes[:4]],
    }
    llm_res = summarize_daily_with_llm(llm_inputs, stats_summary)
    llm_summaries: dict[str, str] = (llm_res or {}).get("summaries") or {}

    def _get_summary(item_id: str, raw_desc: str, default_text: str) -> str:
        s = llm_summaries.get(item_id)
        if isinstance(s, str) and s.strip():
            return s.strip()
        return fallback_summary(raw_desc, default_text)

    for it in new_all + new_lang:
        it["summary"] = _get_summary(it["id"], it["raw_desc"], "GitHub Trending 新晋 AI 开源项目").replace("|", "｜")
    for it in spikes:
        if not it.get("note"):
            it["note"] = _get_summary(it["id"], it["raw_desc"], "星数持续快速增长")
        it["note"] = it["note"].replace("|", "｜")
        it["summary"] = _get_summary(it["id"], it["raw_desc"], it["note"]).replace("|", "｜")
    for st in hn_out:
        st["summary"] = _get_summary(st["id"], st["raw_desc"], f"Hacker News 热门 AI 讨论（{st['score']} pts / {st['comments']} comments）")
    for p in papers_out:
        p["summary"] = _get_summary(p["id"], p["raw_desc"], p["title"])
    for m in hf_models_out:
        m["summary"] = _get_summary(m["id"], m["raw_desc"], f"Hugging Face {m['task']} 热门视频模型")
    for s in hf_spaces_out:
        s["summary"] = _get_summary(s["id"], s["raw_desc"], "Hugging Face 热门视频生成/超分 Space")
    for v in video_spikes + video_new:
        v["summary"] = _get_summary(v["id"], v["raw_desc"], "AI 视频生成与剪辑开源项目")

    new_total = len(new_all) + len(new_lang)
    default_overview = (
        f"今日 GitHub Trending 总榜与语言分榜共收录 **{new_total} 个**新晋 AI 开源项目"
        + (f"（含 `{new_all[0]['name']}` 等总榜新面孔）" if new_all else "")
        + f"，另有 **{len(spikes)} 个**已收录项目出现明显星数异动或里程碑突破。"
        + f"跨源追踪到 **{len(hn_out)} 条** Hacker News 高热度 AI 讨论与 **{len(papers_out)} 篇**附开源仓库的 HF Daily Papers；"
        + f"**🎬 视频赛道**共追踪 {len(hf_models_out)} 个 HF 热门视频模型、{len(hf_spaces_out)} 个热门视频 Space 与 {len(video_new)} 个 GitHub 新晋视频项目。"
    )
    overview = ((llm_res or {}).get("overview") or "").strip() or default_overview

    top_new_names = "、".join(x["name"].split("/")[-1] for x in (new_all + new_lang)[:3])
    default_subtitle = (
        f"{new_total} 个新晋 AI 项目"
        + (f"（{top_new_names}）" if top_new_names else "")
        + f" + {len(spikes)} 个星数异动 + 🎬 {len(video_new)} 个视频新项目"
    )
    subtitle = ((llm_res or {}).get("subtitle") or "").strip() or default_subtitle

    # Render Markdown
    daily_md = render_daily_markdown(
        date_str=target_date,
        overview=overview,
        new_all=new_all,
        new_lang=new_lang,
        spikes=spikes,
        hn_stories=hn_out,
        papers=papers_out,
        hf_models=hf_models_out,
        hf_spaces=hf_spaces_out,
        video_spikes=video_spikes,
        video_new=video_new,
        prev_date=prev_date,
    )

    # Build docs/data.json report items
    docs_items: list[dict[str, Any]] = []
    for it in new_all + new_lang:
        delta_lbl = f"+{it['period_stars']:,} 今日 ({it['rank_note']})" if it.get("period_stars") else it["rank_note"]
        docs_items.append({
            "name": it["name"],
            "url": it["url"],
            "category": CAT_DAILY_NEW,
            "language": it["language"] or "Unknown",
            "stars": it["stars"],
            "delta_label": delta_lbl,
            "is_new": True,
            "source": "GitHub Trending" if "总榜" in it["rank_note"] or it["source"] == "GitHub Trending" else it["source"],
            "summary": it["summary"],
        })
    for it in spikes:
        docs_items.append({
            "name": it["name"],
            "url": it["url"],
            "category": CAT_DAILY_SPIKE,
            "language": it["language"] or "Unknown",
            "stars": it["stars"],
            "delta_label": it["delta_label"],
            "is_new": False,
            "source": it["source"],
            "summary": it["summary"],
        })
    for st in hn_out[:6]:
        docs_items.append({
            "name": st["title"],
            "url": st["url"],
            "category": CAT_DAILY_HN,
            "language": "Discussion",
            "stars": st["score"],
            "delta_label": f"{st['score']} pts · {st['comments']} cmt",
            "is_new": True,
            "source": "Hacker News",
            "summary": st["summary"],
        })
    for p in papers_out[:6]:
        docs_items.append({
            "name": p["github_repo"],
            "url": p["github_url"],
            "category": CAT_DAILY_PAPERS,
            "language": "Paper",
            "stars": p["github_stars"],
            "delta_label": f"👍 {p['upvotes']}" + (f" · {p['github_stars']}⭐" if p.get("github_stars") is not None else ""),
            "is_new": p["is_new"],
            "source": "HF Daily Papers",
            "summary": p["summary"],
        })
    for m in hf_models_out[:6]:
        docs_items.append({
            "name": m["name"],
            "url": m["url"],
            "category": CAT_VIDEO,
            "language": f"HF {m['task']}",
            "stars": m["likes"],
            "delta_label": f"Trending {m['trending_score']:g} ({m['task']} #{m['rank']})",
            "is_new": m["is_new"],
            "source": "Hugging Face",
            "summary": m["summary"],
        })
    for s in hf_spaces_out[:3]:
        docs_items.append({
            "name": s["name"],
            "url": s["url"],
            "category": CAT_VIDEO,
            "language": "HF Space",
            "stars": s["likes"],
            "delta_label": f"Space #{s['rank']} (score {s['trending_score']:g})",
            "is_new": s["is_new"],
            "source": "Hugging Face Spaces",
            "summary": s["summary"],
        })
    for v in video_spikes[:6]:
        docs_items.append({
            "name": v["name"],
            "url": v["url"],
            "category": CAT_VIDEO,
            "language": v.get("language") or "Unknown",
            "stars": v["stars"],
            "delta_label": v["delta_text"],
            "is_new": False,
            "source": v.get("source") or "GitHub",
            "summary": v["summary"],
        })
    for v in video_new[:8]:
        docs_items.append({
            "name": v["name"],
            "url": v["url"],
            "category": CAT_VIDEO,
            "language": v.get("language") or "Unknown",
            "stars": v["stars"],
            "delta_label": "新晋视频项目",
            "is_new": True,
            "source": v.get("source") or "GitHub Search",
            "summary": v["summary"],
        })

    docs_report = {
        "id": target_date,
        "type": "daily",
        "date": target_date,
        "title": f"{target_date} 增量日报",
        "subtitle": subtitle,
        "markdown_path": f"daily/{target_date}.md",
        "items": docs_items,
    }

    # Validate JSON serializability before writing
    json.dumps(docs_report, ensure_ascii=False)

    if dry_run:
        print(f"[dry-run] Daily Markdown lines: {len(daily_md.splitlines())}, docs_items: {len(docs_items)}")
        print(f"[dry-run] Subtitle: {subtitle}")
        return 0

    if daily_file.exists() and not force:
        print(
            f"[info] {daily_file} already exists and --force was not passed. "
            "Full fetch & validation succeeded; skipping overwrite to preserve existing report."
        )
        return 0

    # Write daily markdown
    DAILY_DIR.mkdir(parents=True, exist_ok=True)
    daily_file.write_text(daily_md, encoding="utf-8")

    # Update seen-repos.json
    state["updated_at"] = target_date
    for slug, info in merged_trending.items():
        repo = info["repo"]
        boards = info["boards"]
        src = "github-trending" if "all" in boards else ("github-trending-py" if "python" in boards else "github-trending-ts")
        existing = seen_repos.get(slug)
        if existing:
            existing["last_seen"] = target_date
            if repo.stars:
                existing["stars"] = max(existing.get("stars") or 0, repo.stars)
        else:
            seen_repos[slug] = {
                "first_seen": target_date,
                "last_seen": target_date,
                "stars": repo.stars,
                "source": src,
            }

    for v in video_new + video_spikes:
        slug = v["name"]
        existing = seen_repos.get(slug)
        if existing:
            existing["last_seen"] = target_date
            if v.get("stars"):
                existing["stars"] = max(existing.get("stars") or 0, v["stars"])
        else:
            seen_repos[slug] = {
                "first_seen": target_date,
                "last_seen": target_date,
                "stars": v.get("stars"),
                "source": "video-track",
            }

    for m in hf_models_out:
        slug = m["name"]
        existing = seen_repos.get(slug)
        if existing:
            existing["last_seen"] = target_date
            existing["stars"] = m["likes"]
        else:
            seen_repos[slug] = {
                "first_seen": target_date,
                "last_seen": target_date,
                "stars": m["likes"],
                "source": "HF Video Trending",
            }

    for p in papers_out:
        slug = p["github_repo"]
        if not slug:
            continue
        existing = seen_repos.get(slug)
        if existing:
            existing["last_seen"] = target_date
            if p.get("github_stars") is not None:
                existing["stars"] = p["github_stars"]
        else:
            seen_repos[slug] = {
                "first_seen": target_date,
                "last_seen": target_date,
                "stars": p.get("github_stars"),
                "source": "hf-daily-papers",
            }

    for st in hn_out:
        slug = st.get("github_repo")
        if slug and slug not in seen_repos:
            seen_repos[slug] = {
                "first_seen": target_date,
                "last_seen": target_date,
                "stars": None,
                "source": "hacker-news",
            }

    save_seen_state(state)

    # Update docs/data.json
    upsert_docs_report(docs_report, generated_at=now_dt.isoformat(timespec="seconds"))

    # Update README.md
    new_preview = "、".join(f"[{x['name']}]({x['url']})" for x in (new_all + new_lang)[:4]) or "暂无新增"
    spike_preview = "、".join(f"[{x['name']}]({x['url']})（{x['delta_text']}⭐）" for x in spikes[:3]) or "暂无显著异动"
    hn_preview = "、".join(f"[{x['title']}]({x['url']})（{x['score']} pts）" for x in hn_out[:2]) or "暂无"
    vid_preview = "、".join(f"[{x['name']}]({x['url']})" for x in (hf_models_out[:2] + video_new[:2])) or "暂无"

    new_line = (
        f"- **GitHub 新晋项目**：{new_preview} 等共 **{new_total} 个** AI 开源项目首次进入日报收录"
        if new_total > 0
        else "- **GitHub 新晋项目**：今日热榜暂无首次收录新面孔，焦点集中于已收录项目的星数异动"
    )
    highlights = [
        new_line,
        f"- **星数异动与里程碑**：{spike_preview}",
        f"- **HN 与论文动态**：{hn_preview}；HF Daily Papers 收录 **{len(papers_out)} 篇**附开源仓库论文",
        f"- **🎬 AI 视频生成 & 剪辑赛道**：{vid_preview} 等（HF 热门模型 {len(hf_models_out)} 个 / 视频新项目 {len(video_new)} 个）",
    ]
    latest_label = f"{new_total} 个新晋 AI 项目 / {len(spikes)} 个异动 + 🎬 {len(video_new)} 个视频新项目"
    update_readme_daily(
        date_str=target_date,
        latest_label=latest_label,
        history_desc=f"增量日报（{latest_label}）",
        highlights=highlights,
    )

    print(f"[ok] Daily report generated: {daily_file} ({len(docs_items)} items)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate daily AI GitHub trending report.")
    parser.add_argument("--date", default="", help="Target date YYYY-MM-DD (defaults to today in Asia/Shanghai)")
    parser.add_argument("--force", action="store_true", help="Overwrite if today's report already exists")
    parser.add_argument("--dry-run", action="store_true", help="Fetch & validate without writing files")
    args = parser.parse_args()

    target_date = args.date.strip() or datetime.now(TZ).strftime("%Y-%m-%d")
    return run_daily(target_date=target_date, force=args.force, dry_run=args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
