"""HTTP fetchers and parsers for GitHub, Hugging Face, and Hacker News."""

from __future__ import annotations

import concurrent.futures
import html as html_lib
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from classifier import is_hn_ai_story, is_video_ai_repo
from config import GITHUB_VIDEO_SEARCH_QUERIES, HTTP_TIMEOUT, USER_AGENT


@dataclass
class TrendingRepo:
    name: str
    url: str
    description: str = ""
    language: str = ""
    stars: int = 0
    period_stars: int = 0
    rank: int = 0
    board: str = "all"  # "all", "python", "typescript"
    source: str = "GitHub Trending"
    topics: list[str] = field(default_factory=list)


@dataclass
class HFVideoModel:
    name: str
    url: str
    task: str  # "T2V" or "I2V"
    rank: int
    trending_score: float
    likes: int
    downloads: int
    description: str = ""


@dataclass
class HFVideoSpace:
    name: str
    url: str
    rank: int
    trending_score: float
    likes: int
    title: str = ""
    description: str = ""


@dataclass
class HFPaper:
    paper_id: str
    title: str
    summary: str
    paper_url: str
    upvotes: int
    github_url: str = ""
    github_repo: str = ""
    github_stars: int | None = None


@dataclass
class HNStory:
    story_id: int
    title: str
    url: str
    hn_url: str
    score: int
    comments: int
    rank: int
    github_repo: str = ""


def _http_get(url: str, headers: dict[str, str] | None = None, timeout: int = HTTP_TIMEOUT) -> str:
    req_headers = {"User-Agent": USER_AGENT}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _http_get_json(url: str, headers: dict[str, str] | None = None, timeout: int = HTTP_TIMEOUT) -> Any:
    raw = _http_get(url, headers=headers, timeout=timeout)
    return json.loads(raw)


def _github_headers() -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _clean_html(raw: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw)
    text = html_lib.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _parse_int(raw: str | None) -> int:
    if not raw:
        return 0
    digits = re.sub(r"[^\d]", "", raw)
    return int(digits) if digits else 0


def fetch_github_trending(since: str = "daily", language: str = "") -> list[TrendingRepo]:
    """Scrape GitHub Trending page for `since` in ('daily', 'weekly') and optional `language`."""
    lang_path = f"/{urllib.parse.quote(language)}" if language else ""
    url = f"https://github.com/trending{lang_path}?since={urllib.parse.quote(since)}"
    try:
        page = _http_get(url)
    except Exception as exc:
        print(f"[warn] Failed to fetch GitHub Trending ({url}): {exc}")
        return []

    articles = re.findall(r'<article class="Box-row">(.*?)</article>', page, re.S)
    results: list[TrendingRepo] = []

    board = language.lower() if language else "all"
    if board == "all":
        source_label = "GitHub Trending" if since == "daily" else "GitHub Weekly"
    elif board == "python":
        source_label = "GitHub Trending Python" if since == "daily" else "GitHub Weekly Python"
    elif board == "typescript":
        source_label = "GitHub Trending TypeScript" if since == "daily" else "GitHub Weekly TypeScript"
    else:
        source_label = f"GitHub Trending {board}"

    for idx, art in enumerate(articles, start=1):
        h2_match = re.search(r"<h2[^>]*>.*?href=\"/([^\"]+)\"", art, re.S)
        if not h2_match:
            continue
        repo_name = h2_match.group(1).strip().strip("/")
        if "/" not in repo_name:
            continue

        desc_match = re.search(r"<p class=\"[^\"]*color-fg-muted[^\"]*\"[^>]*>(.*?)</p>", art, re.S)
        description = _clean_html(desc_match.group(1)) if desc_match else ""

        lang_match = re.search(r'itemprop="programmingLanguage">(.*?)</span>', art, re.S)
        repo_lang = _clean_html(lang_match.group(1)) if lang_match else ""

        stars_match = re.search(
            r'href="/' + re.escape(repo_name) + r'/stargazers"[^>]*>.*?([\d,]+)\s*</a>',
            art,
            re.S,
        )
        stars = _parse_int(stars_match.group(1)) if stars_match else 0

        delta_match = re.search(
            r"([\d,]+)\s+stars?\s+(?:today|this week|this month)",
            art,
            re.I,
        )
        period_stars = _parse_int(delta_match.group(1)) if delta_match else 0

        results.append(
            TrendingRepo(
                name=repo_name,
                url=f"https://github.com/{repo_name}",
                description=description,
                language=repo_lang,
                stars=stars,
                period_stars=period_stars,
                rank=idx,
                board=board,
                source=source_label,
            )
        )
    return results


def fetch_github_repo_info(full_name: str) -> tuple[dict[str, Any] | None, bool]:
    """Fetch repository metadata from GitHub REST API; returns (info, rate_limited)."""
    url = f"https://api.github.com/repos/{full_name}"
    try:
        data = _http_get_json(url, headers=_github_headers(), timeout=12)
        if not isinstance(data, dict) or "stargazers_count" not in data:
            return None, False
        return {
            "name": data.get("full_name") or full_name,
            "url": data.get("html_url") or f"https://github.com/{full_name}",
            "stars": int(data.get("stargazers_count") or 0),
            "language": data.get("language") or "",
            "description": data.get("description") or "",
            "topics": data.get("topics") or [],
        }, False
    except urllib.error.HTTPError as exc:
        if exc.code in (403, 429):
            return None, True
        return None, False
    except Exception:
        return None, False


def fetch_github_repos_batch(full_names: list[str], max_workers: int = 8) -> dict[str, dict[str, Any]]:
    """Concurrently fetch metadata for a bounded list of GitHub repos."""
    if not full_names:
        return {}
    # Probe first item to avoid spamming requests if unauthenticated rate limit is exhausted
    first_res, rate_limited = fetch_github_repo_info(full_names[0])
    if rate_limited:
        print(f"[warn] GitHub API rate-limited; skipping batch metadata refresh for {len(full_names)} repos")
        return {}

    out: dict[str, dict[str, Any]] = {}
    if first_res:
        out[full_names[0]] = first_res

    remaining = full_names[1:]
    if not remaining:
        return out

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(fetch_github_repo_info, name): name for name in remaining}
        for fut in concurrent.futures.as_completed(futures):
            name = futures[fut]
            try:
                res, limited = fut.result()
                if limited:
                    print("[warn] GitHub API rate-limit reached mid-batch; returning partial metadata")
                    break
                if res:
                    out[name] = res
            except Exception:
                pass
    return out


def search_github_video_repos(per_query: int = 15) -> list[TrendingRepo]:
    """Search GitHub for active AI video generation and editing repositories."""
    seen: dict[str, TrendingRepo] = {}
    headers = _github_headers()

    for query in GITHUB_VIDEO_SEARCH_QUERIES:
        encoded_q = urllib.parse.quote(query)
        url = f"https://api.github.com/search/repositories?q={encoded_q}&sort=updated&order=desc&per_page={per_query}"
        try:
            payload = _http_get_json(url, headers=headers, timeout=15)
        except Exception as exc:
            print(f"[warn] GitHub video search failed for '{query}': {exc}")
            continue

        for idx, item in enumerate(payload.get("items") or [], start=1):
            full_name = item.get("full_name")
            if not full_name or full_name in seen:
                continue
            seen[full_name] = TrendingRepo(
                name=full_name,
                url=item.get("html_url") or f"https://github.com/{full_name}",
                description=item.get("description") or "",
                language=item.get("language") or "",
                stars=int(item.get("stargazers_count") or 0),
                period_stars=0,
                rank=idx,
                board="video-search",
                source="GitHub Search",
                topics=item.get("topics") or [],
            )

    return sorted(seen.values(), key=lambda r: r.stars, reverse=True)


def fetch_hf_video_models(pipeline_tag: str, limit: int = 12) -> list[HFVideoModel]:
    """Fetch trending Hugging Face video models by pipeline_tag."""
    task_label = "T2V" if pipeline_tag == "text-to-video" else "I2V"
    url = (
        f"https://huggingface.co/api/models?"
        f"pipeline_tag={urllib.parse.quote(pipeline_tag)}&sort=trendingScore&direction=-1&limit={limit}"
    )
    try:
        items = _http_get_json(url)
    except Exception as exc:
        print(f"[warn] Failed to fetch HF {pipeline_tag} models: {exc}")
        return []

    models: list[HFVideoModel] = []
    for idx, m in enumerate(items or [], start=1):
        model_id = m.get("id")
        if not model_id:
            continue
        models.append(
            HFVideoModel(
                name=model_id,
                url=f"https://huggingface.co/{model_id}",
                task=task_label,
                rank=idx,
                trending_score=float(m.get("trendingScore") or 0),
                likes=int(m.get("likes") or 0),
                downloads=int(m.get("downloads") or 0),
            )
        )
    return models


def fetch_hf_video_spaces(limit: int = 40) -> list[HFVideoSpace]:
    """Fetch trending Hugging Face Spaces and keep video/SR/animation ones."""
    url = f"https://huggingface.co/api/spaces?sort=trendingScore&direction=-1&limit={limit}"
    try:
        items = _http_get_json(url)
    except Exception as exc:
        print(f"[warn] Failed to fetch HF Spaces: {exc}")
        return []

    spaces: list[HFVideoSpace] = []
    for idx, s in enumerate(items or [], start=1):
        space_id = s.get("id")
        if not space_id:
            continue
        card = s.get("cardData") or {}
        title = str(card.get("title") or "")
        tags = [str(t) for t in (s.get("tags") or [])]
        if is_video_ai_repo(space_id, title, tags):
            spaces.append(
                HFVideoSpace(
                    name=space_id,
                    url=f"https://huggingface.co/spaces/{space_id}",
                    rank=idx,
                    trending_score=float(s.get("trendingScore") or 0),
                    likes=int(s.get("likes") or 0),
                    title=title,
                )
            )
    return spaces


def _extract_github_repo_from_text(text: str) -> str:
    m = re.search(r"https?://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", text or "")
    if not m:
        return ""
    slug = m.group(1).rstrip(".,);]")
    if slug.endswith(".git"):
        slug = slug[:-4]
    return slug


def fetch_hf_daily_papers(enrich_stars: bool = True) -> list[HFPaper]:
    """Fetch Hugging Face Daily Papers and extract linked GitHub repos."""
    url = "https://huggingface.co/api/daily_papers"
    try:
        items = _http_get_json(url)
    except Exception as exc:
        print(f"[warn] Failed to fetch HF daily papers: {exc}")
        return []

    papers: list[HFPaper] = []
    gh_repos_to_fetch: list[str] = []

    for entry in items or []:
        pa = entry.get("paper") or {}
        paper_id = str(pa.get("id") or "")
        title = str(pa.get("title") or entry.get("title") or "").strip()
        summary = str(pa.get("ai_summary") or pa.get("summary") or entry.get("summary") or "").strip()
        gh_url = str(pa.get("githubRepo") or "").strip()
        gh_repo = _extract_github_repo_from_text(gh_url) if gh_url else _extract_github_repo_from_text(summary)
        if gh_repo and not gh_url:
            gh_url = f"https://github.com/{gh_repo}"

        if not title or not paper_id:
            continue
        paper = HFPaper(
            paper_id=paper_id,
            title=title,
            summary=summary,
            paper_url=f"https://huggingface.co/papers/{paper_id}",
            upvotes=int(pa.get("upvotes") or 0),
            github_url=gh_url,
            github_repo=gh_repo,
        )
        papers.append(paper)
        if gh_repo and gh_repo not in gh_repos_to_fetch:
            gh_repos_to_fetch.append(gh_repo)

    if enrich_stars and gh_repos_to_fetch:
        # Cap at 20 repos to stay courteous on GitHub API quota
        meta = fetch_github_repos_batch(gh_repos_to_fetch[:20])
        for p in papers:
            if p.github_repo in meta:
                p.github_stars = meta[p.github_repo]["stars"]

    papers.sort(key=lambda p: ((p.github_stars or 0), p.upvotes), reverse=True)
    return papers


def fetch_hacker_news_ai(top_n: int = 60, min_score: int = 30) -> list[HNStory]:
    """Fetch top Hacker News stories and filter for AI/LLM/ML relevance."""
    try:
        story_ids = _http_get_json("https://hacker-news.firebaseio.com/v0/topstories.json")
    except Exception as exc:
        print(f"[warn] Failed to fetch HN topstories: {exc}")
        return []

    target_ids = list(enumerate((story_ids or [])[:top_n], start=1))

    def _fetch_one(pair: tuple[int, int]) -> HNStory | None:
        rank, sid = pair
        try:
            item = _http_get_json(f"https://hacker-news.firebaseio.com/v0/item/{sid}.json", timeout=10)
        except Exception:
            return None
        if not item or item.get("type") != "story":
            return None
        title = str(item.get("title") or "").strip()
        score = int(item.get("score") or 0)
        url = str(item.get("url") or f"https://news.ycombinator.com/item?id={sid}")
        if score < min_score or not is_hn_ai_story(title, url):
            return None
        return HNStory(
            story_id=sid,
            title=title,
            url=url,
            hn_url=f"https://news.ycombinator.com/item?id={sid}",
            score=score,
            comments=int(item.get("descendants") or 0),
            rank=rank,
            github_repo=_extract_github_repo_from_text(url),
        )

    stories: list[HNStory] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        for res in pool.map(_fetch_one, target_ids):
            if res:
                stories.append(res)

    stories.sort(key=lambda s: s.score, reverse=True)
    return stories
