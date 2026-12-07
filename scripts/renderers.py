"""State management and Markdown / JSON / README renderers."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from config import DOCS_DATA_FILE, README_FILE, REPO_SLUG, STATE_FILE


def load_seen_state(path: Path = STATE_FILE) -> dict[str, Any]:
    if not path.exists():
        return {"updated_at": "", "repos": {}}
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if "repos" not in data or not isinstance(data["repos"], dict):
        data["repos"] = {}
    return data


def save_seen_state(state: dict[str, Any], path: Path = STATE_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
        f.write("\n")


def load_docs_data(path: Path = DOCS_DATA_FILE) -> dict[str, Any]:
    if not path.exists():
        return {
            "generated_at": "",
            "repo": REPO_SLUG,
            "latest_daily": "",
            "latest_weekly": "",
            "reports": [],
        }
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def upsert_docs_report(
    report: dict[str, Any],
    generated_at: str,
    path: Path = DOCS_DATA_FILE,
) -> None:
    """Insert or replace a report in docs/data.json, sorted newest first."""
    data = load_docs_data(path)
    data["generated_at"] = generated_at
    data["repo"] = REPO_SLUG

    if report["type"] == "daily":
        data["latest_daily"] = max(data.get("latest_daily") or "", report["id"])
    elif report["type"] == "weekly":
        data["latest_weekly"] = max(data.get("latest_weekly") or "", report["id"])

    reports = [r for r in (data.get("reports") or []) if r.get("id") != report["id"]]
    reports.append(report)
    # Sort by date desc, with weekly before daily on identical end-date if needed
    reports.sort(key=lambda r: (r.get("date") or "", 1 if r.get("type") == "daily" else 0, r.get("id") or ""), reverse=True)
    data["reports"] = reports

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def update_readme_daily(
    date_str: str,
    latest_label: str,
    history_desc: str,
    highlights: list[str],
    path: Path = README_FILE,
) -> None:
    """Update README.md with the latest daily report summary and archive entry."""
    if not path.exists():
        return
    text = path.read_text(encoding="utf-8")

    new_latest_line = f"- **最新日报**：[{date_str}（{latest_label}）](daily/{date_str}.md)"
    text = re.sub(r"^- \*\*最新日报\*\*：.*$", new_latest_line, text, count=1, flags=re.M)

    highlights_block = (
        f"### {date_str} 精选速览\n\n"
        + "\n".join(highlights)
        + "\n\n## 历史归档"
    )
    text = re.sub(
        r"### \d{4}-\d{2}-\d{2} 精选速览\s*\n.*?\n## 历史归档",
        highlights_block,
        text,
        count=1,
        flags=re.S,
    )

    entry_line = f"- [{date_str}](daily/{date_str}.md) — {history_desc}"
    daily_header = "### 日报（Daily）\n"
    if daily_header in text:
        before, after = text.split(daily_header, 1)
        weekly_marker = "\n### 周报（Weekly）"
        if weekly_marker in after:
            daily_body, rest = after.split(weekly_marker, 1)
        else:
            daily_body, rest = after, ""
        lines = [
            ln for ln in daily_body.splitlines()
            if ln.strip() and not ln.startswith(f"- [{date_str}](")
        ]
        lines.insert(0, entry_line)
        text = before + daily_header + "\n".join(lines) + "\n" + (weekly_marker + rest if weekly_marker in after else "")

    path.write_text(text.rstrip() + "\n", encoding="utf-8")


def update_readme_weekly(
    week_id: str,
    range_label: str,
    latest_label: str,
    history_desc: str,
    path: Path = README_FILE,
) -> None:
    """Update README.md with the latest weekly report link and archive entry."""
    if not path.exists():
        return
    text = path.read_text(encoding="utf-8")

    new_latest_line = f"- **最新周报**：[{week_id}（{range_label}：{latest_label}）](weekly/{week_id}.md)"
    text = re.sub(r"^- \*\*最新周报\*\*：.*$", new_latest_line, text, count=1, flags=re.M)

    entry_line = f"- [{week_id}（{range_label}）](weekly/{week_id}.md) — {history_desc}"
    weekly_header = "### 周报（Weekly）\n"
    if weekly_header in text:
        before, after = text.split(weekly_header, 1)
        lines = [
            ln for ln in after.splitlines()
            if ln.strip() and not ln.startswith(f"- [{week_id}")
        ]
        lines.insert(0, entry_line)
        text = before + weekly_header + "\n".join(lines)

    path.write_text(text.rstrip() + "\n", encoding="utf-8")


def render_daily_markdown(
    date_str: str,
    overview: str,
    new_all: list[dict[str, Any]],
    new_lang: list[dict[str, Any]],
    spikes: list[dict[str, Any]],
    hn_stories: list[dict[str, Any]],
    papers: list[dict[str, Any]],
    hf_models: list[dict[str, Any]],
    hf_spaces: list[dict[str, Any]],
    video_spikes: list[dict[str, Any]],
    video_new: list[dict[str, Any]],
    prev_date: str = "",
) -> str:
    """Render daily/YYYY-MM-DD.md matching existing repository conventions."""
    lines: list[str] = [
        f"# AI GitHub 增量热榜日报 · {date_str}",
        "",
        f"> **增量总览**：{overview}",
        "",
        "---",
        "",
        "## 1. 今日新上榜（GitHub Trending 总榜 & 语言分榜）",
        "",
    ]

    if new_all:
        lines.extend([
            "### 总榜（Trending All）新晋 AI 项目",
            "| 项目 | 语言 | 总 Star | 今日增量 | 简介 |",
            "| --- | --- | ---: | ---: | --- |",
        ])
        for it in new_all:
            lang = it["language"] or "—"
            delta_s = f"**+{it['period_stars']:,}**" if it.get("period_stars") else "—"
            lines.append(
                f"| [{it['name']}]({it['url']}) | {lang} | {it['stars']:,} | {delta_s} | {it['rank_note']}：{it['summary']} |"
            )
        lines.append("")
    else:
        lines.extend(["### 总榜（Trending All）新晋 AI 项目", "- 今日总榜暂未出现新的未收录 AI 项目。", ""])

    if new_lang:
        lines.append("### Python & TypeScript 分榜新晋 AI 项目")
        for it in new_lang:
            lang = it["language"] or "Unknown"
            delta_part = f" · 今日 +{it['period_stars']:,}⭐" if it.get("period_stars") else ""
            lines.append(
                f"- **[{it['name']}]({it['url']})**（{lang} · **{it['stars']:,}⭐**{delta_part} · {it['rank_note']}）— {it['summary']}"
            )
        lines.append("")

    lines.extend([
        "---",
        "",
        "## 2. 已上榜项目星数明显异动与里程碑",
        "",
    ])
    if spikes:
        compare_hint = f"对比前期快照（`{prev_date}`）" if prev_date else "对比历史快照"
        lines.extend([
            f"{compare_hint}，以下 **{len(spikes)} 个**已收录项目今日出现显著增速或跨越关键星数里程碑：",
            "",
            "| 项目 | 总 Star | 净增 / 今日增量 | 异动说明 |",
            "| --- | ---: | ---: | --- |",
        ])
        for it in spikes:
            lines.append(
                f"| [{it['name']}]({it['url']}) | {it['stars']:,} | **{it['delta_text']}** | {it['note']} |"
            )
    else:
        lines.append("今日已收录项目暂无明显星数异动或里程碑跨越。")

    lines.extend([
        "",
        "---",
        "",
        "## 3. Hacker News AI 开源项目与热门讨论",
        "",
    ])
    if hn_stories:
        for st in hn_stories:
            lines.append(
                f"- **[{st['title']}]({st['url']})**（**{st['score']} pts** · {st['comments']} comments · `#{st['rank']} HN`）— {st['summary']}"
            )
    else:
        lines.append("- 今日 HN 首页暂未检索到高热度 AI 讨论。")

    lines.extend([
        "",
        "---",
        "",
        "## 4. Hugging Face Daily Papers 动态",
        "",
    ])
    if papers:
        for p in papers:
            star_str = f"**{p['github_stars']:,}⭐** · " if p.get("github_stars") is not None else ""
            repo_link = f"[{p['github_repo']}]({p['github_url']})" if p.get("github_repo") else f"[{p['title']}]({p['paper_url']})"
            lines.append(
                f"- **{repo_link}**（{star_str}👍 {p['upvotes']} · [Paper]({p['paper_url']})）— *{p['title']}*：{p['summary']}"
            )
    else:
        lines.append("- 今日 Hugging Face Daily Papers 暂未发布新批次或暂无附开源仓库条目。")

    lines.extend([
        "",
        "---",
        "",
        "## 5. 常规持续上榜说明",
        "",
        "前期已收录且今日未发生显著排名跃迁或里程碑突破的项目已在 `state/seen-repos.json` 中刷新 `last_seen` 与最新星数，此处不再重复展开。",
        "",
        "---",
        "",
        "## 6. 🎬 AI 视频生成 & 剪辑专属榜单（今日增量与异动）",
        "",
        "### A. Hugging Face 视频模型 & Spaces 热度",
        "",
    ])
    if hf_models:
        lines.append("**热门视频生成模型（T2V / I2V）：**")
        for m in hf_models:
            lines.append(
                f"- **[{m['name']}]({m['url']})**（**{m['task']} #{m['rank']} · Trending {m['trending_score']:g}** · **{m['likes']:,} likes** · {m['downloads_label']}）— {m['summary']}"
            )
        lines.append("")
    if hf_spaces:
        lines.append("**热门视频 & 超分 Spaces：**")
        for s in hf_spaces:
            lines.append(
                f"- **[{s['name']}]({s['url']})**（全站 Space **#{s['rank']}** · score {s['trending_score']:g} · {s['likes']:,} likes）— {s['summary']}"
            )
        lines.append("")

    lines.append("### B. GitHub 视频生成与 Agent 剪辑（异动 + 新晋）")
    lines.append("")
    if video_spikes:
        lines.append("**已收录视频项目星数增长：**")
        for v in video_spikes:
            lines.append(f"- **[{v['name']}]({v['url']})**（**{v['stars']:,}⭐** · **{v['delta_text']}**）— {v['summary']}")
        lines.append("")
    if video_new:
        lines.append(f"**今日新晋视频赛道开源项目（{len(video_new)} 个）：**")
        for v in video_new:
            lang = v.get("language") or "Unknown"
            lines.append(f"- **[{v['name']}]({v['url']})**（{lang} · **{v['stars']:,}⭐**）— {v['summary']}")
        lines.append("")
    if not video_spikes and not video_new:
        lines.append("- 今日 GitHub 视频赛道暂无新增或显著异动项目。")

    return "\n".join(lines).rstrip() + "\n"


def render_weekly_markdown(
    week_id: str,
    range_label: str,
    start_date: str,
    end_date: str,
    overview: str,
    trends: list[dict[str, str]],
    evergreen: list[dict[str, Any]],
    weekly_rising: list[dict[str, Any]],
    hn_highlights: list[dict[str, Any]],
    paper_highlights: list[dict[str, Any]],
    hf_models: list[dict[str, Any]],
    hf_spaces: list[dict[str, Any]],
    gh_video: list[dict[str, Any]],
) -> str:
    """Render weekly/YYYY-Www.md matching existing weekly report format."""
    lines: list[str] = [
        f"# AI GitHub 趋势周报 · {week_id}（{range_label}）",
        "",
        f"> **周报概览**：{overview}",
        "",
        "---",
        "",
        "## 1. 本周核心技术方向与主题变化",
        "",
    ]
    for idx, t in enumerate(trends, start=1):
        lines.append(f"{idx}. **{t['title']}**：{t['detail']}")

    lines.extend([
        "",
        "---",
        "",
        "## 2. 连续多天霸榜的常青项目（周内累计增长）",
        "",
        f"以下项目在 `{start_date}` 至 `{end_date}` 期间高频上榜或录得显著星数增长：",
        "",
        "| 项目 | 语言 | 当前总 Star | 本周追踪亮点 | 趋势说明 |",
        "| --- | --- | ---: | ---: | --- |",
    ])
    for it in evergreen:
        lines.append(
            f"| [{it['name']}]({it['url']}) | {it['language'] or '—'} | {it['stars']:,} | **{it['delta_label']}** | {it['summary']} |"
        )

    lines.extend([
        "",
        "---",
        "",
        "## 3. 本周新晋黑马与 GitHub 周榜高增长项目",
        "",
        "### GitHub 周榜（`since=weekly`）高增长 AI 项目",
    ])
    for it in weekly_rising:
        lang = it.get("language") or "Unknown"
        lines.append(
            f"- **[{it['name']}]({it['url']})**（{lang} · {it['stars']:,}⭐ · **{it['delta_label']}**）— {it['summary']}"
        )

    lines.extend([
        "",
        "---",
        "",
        "## 4. 值得关注的 HN / 论文开源动向",
        "",
        "### Hacker News 本周高热度 AI 讨论",
    ])
    for st in hn_highlights:
        lines.append(f"- **[{st['name']}]({st['url']})**（{st['delta_label']}）— {st['summary']}")

    lines.extend(["", "### Hugging Face Daily Papers 本周开源亮点"])
    for p in paper_highlights:
        lines.append(f"- **[{p['name']}]({p['url']})**（{p['delta_label']}）— {p['summary']}")

    lines.extend([
        "",
        "---",
        "",
        "## 5. 🎬 AI 视频生成 & 剪辑周度专题",
        "",
        "### A. 本周热门视频模型与 Hugging Face Spaces",
    ])
    for m in hf_models:
        lines.append(f"- **[{m['name']}]({m['url']})**（{m['delta_label']}）— {m['summary']}")
    for s in hf_spaces:
        lines.append(f"- **[{s['name']}]({s['url']})**（{s['delta_label']}）— {s['summary']}")

    lines.extend(["", "### B. Agent 剪辑工具与 GitHub 高增长视频仓库"])
    for v in gh_video:
        lines.append(f"- **[{v['name']}]({v['url']})**（{v['stars']:,}⭐ · {v['delta_label']}）— {v['summary']}")

    return "\n".join(lines).rstrip() + "\n"
